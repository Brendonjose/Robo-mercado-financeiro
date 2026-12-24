"""Ciclo do mês do robô de longo prazo: pergunta o objetivo no 1º dia útil e entrega o relatório por volta do dia 20
(desenho, seção 3).

Roda a cada hora cheia, das 9h às 20h, em dia útil; `o_que_fazer` decide. O que já foi feito fica em
data/pessoal.db (lp_ciclo) e só é anotado depois que o Telegram aceita: o que falhou é tentado de novo na hora seguinte.
O robô só sugere: nenhuma ordem e nenhuma operação saem daqui.

Rodar à mão:  python -m cerebro.longo_prazo.ciclo
"""

from __future__ import annotations

import json
import logging
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable

from cerebro.longo_prazo import analise as regras
from cerebro.longo_prazo import busca, ia, mercado, metas, objetivo, rotina, textos, vigia
from cerebro.longo_prazo.selo import _pct, carregar_limites
from comum import avisos, pessoal_db
from comum.calendario import tem_pregao
from comum.config import carregar_env
from comum.datas import mes_e_ano
from comum.dinheiro import brl
from comum.estado import FUSO
from comum.logs import configurar_logs

log = logging.getLogger("longo_prazo.ciclo")

ABRE, FECHA, HORA_RELATORIO = 9, 20, 19
DIA_RELATORIO = 20
LEMBRETES = 2                   # dias úteis depois da pergunta
DIAS_TENTANDO = 5               # no mínimo; o relatório atrasado é tentado até o último dia útil do mês
MAX_LISTA = 10
MAX_PROXIMOS = 5
DIAS_COMPARAR = 30              # o que piorou: selo de hoje contra o de um mês atrás

Enviar = Callable[..., bool]    # avisos.enviar(texto, arquivo=None, botoes=None)


# ---------- o que já foi feito ----------

def criar_tabelas(con: sqlite3.Connection) -> None:
    con.executescript("""
    CREATE TABLE IF NOT EXISTS lp_ciclo (
        mes TEXT, evento TEXT,          -- pergunta | lembrete AAAA-MM-DD | pdf | relatorio |
                                        -- erro | nao_saiu; com mês '', ligado
        criado_em TEXT NOT NULL,
        PRIMARY KEY (mes, evento));
    CREATE TABLE IF NOT EXISTS lp_relatorios (
        mes TEXT PRIMARY KEY,
        dados TEXT NOT NULL,            -- JSON de montar_relatorio
        criado_em TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS lp_decisoes (
        mes TEXT, ticker TEXT,
        decisao TEXT NOT NULL,          -- comprar | nao_quero | acompanhar
        criado_em TEXT NOT NULL,
        PRIMARY KEY (mes, ticker));
    """)
    objetivo.criar_tabelas(con)


def anotar(con: sqlite3.Connection, mes: str, evento: str, momento: datetime) -> None:
    """Guarda que `evento` aconteceu. O primeiro registro é o que vale."""
    with con:
        con.execute("INSERT OR IGNORE INTO lp_ciclo VALUES (?, ?, ?)",
                    (mes, evento, momento.isoformat(timespec="seconds")))


def _feito(con: sqlite3.Connection, mes: str, evento: str) -> datetime | None:
    linha = con.execute("SELECT criado_em FROM lp_ciclo WHERE mes = ? AND evento = ?", (mes, evento)).fetchone()
    return datetime.fromisoformat(linha[0]) if linha else None


# ---------- calendário ----------

def _dia_util(dia: date) -> date:
    """O próprio dia, ou o próximo dia útil."""
    while not tem_pregao(dia):
        dia += timedelta(days=1)
    return dia


def _do_mes(mes: str, dia: int) -> date:
    return _dia_util(date(int(mes[:4]), int(mes[5:7]), dia))


def primeiro_dia_util(mes: str) -> date:
    return _do_mes(mes, 1)


def dia_do_relatorio(mes: str) -> date:
    return _do_mes(mes, DIA_RELATORIO)


def _dias_uteis_depois(de: date, ate: date) -> int:
    return sum(tem_pregao(de + timedelta(days=n)) for n in range(1, (ate - de).days + 1))


def _as_19h(dia: date) -> datetime:
    return datetime.combine(dia, time(HORA_RELATORIO), FUSO)


# ---------- o que fazer agora ----------

def _vale_desde(con: sqlite3.Connection, mes: str) -> datetime | None:
    """Desde quando o robô trabalha neste mês. None = mês que não conta.

    O mês conta inteiro se o robô já estava ligado no 1º dia útil, ou se já houve pedido ou pergunta antes.
    Quando ele é ligado no meio do mês, só conta se o Brendon fizer /objetivo, e a partir daí."""
    comeco = datetime.combine(primeiro_dia_util(mes), time(0), FUSO)
    ligado = _feito(con, "", "ligado")
    antes = con.execute("SELECT EXISTS (SELECT 1 FROM lp_objetivos WHERE mes < ?) "
                        "OR EXISTS (SELECT 1 FROM lp_ciclo WHERE evento = 'pergunta' AND mes < ?)", (mes, mes)).fetchone()[0]
    if antes or (ligado and ligado.date() <= comeco.date()):
        return comeco
    pedido = con.execute("SELECT MIN(criado_em) FROM lp_objetivos WHERE mes = ?", (mes,)).fetchone()[0]
    return datetime.fromisoformat(pedido) if pedido else _feito(con, mes, "pergunta")


def entrega(con: sqlite3.Connection, mes: str) -> datetime | None:
    """Quando o relatório do mês sai: dia 20 às 19h, ou às 19h seguintes se o mês só passou a contar depois disso."""
    desde, prazo = _vale_desde(con, mes), _as_19h(dia_do_relatorio(mes))
    if desde is None or desde <= prazo:
        return prazo if desde else None
    dia = _dia_util(desde.date())
    return _as_19h(dia) if desde <= _as_19h(dia) else _as_19h(_dia_util(dia + timedelta(days=1)))


def _prazo_final(mes: str, sai: datetime) -> date:
    """Até quando o relatório atrasado ainda sai: o último dia útil do mês, e nunca menos de 5 dias de tentativa."""
    ultimo = (date(int(mes[:4]), int(mes[5:7]), 1) + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    while not tem_pregao(ultimo):
        ultimo -= timedelta(days=1)
    return max(ultimo, sai.date() + timedelta(days=DIAS_TENTANDO))


def _proxima_tentativa(con: sqlite3.Connection, mes: str, momento: datetime) -> datetime | None:
    """A próxima hora em que o robô trabalha; None se aí o prazo do relatório já acabou."""
    proxima = momento.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    if proxima.hour > FECHA or proxima.date() > momento.date():
        proxima = datetime.combine(_dia_util(momento.date() + timedelta(days=1)), time(ABRE), FUSO)
    return proxima if proxima.date() <= _prazo_final(mes, entrega(con, mes)) else None


def _do_relatorio(con: sqlite3.Connection, mes: str, momento: datetime) -> str | None:
    sai = entrega(con, mes)
    if sai is None or momento < sai:
        return None
    enviado, no_prazo = _feito(con, mes, "relatorio"), momento.date() <= _prazo_final(mes, sai)
    if no_prazo:
        return "relatorio" if not enviado else "pdf" if not _feito(con, mes, "pdf") else None
    return "nao_saiu" if not enviado and not _feito(con, mes, "nao_saiu") else None


def _sobre_o_pedido(con: sqlite3.Connection, hoje: date) -> str | None:
    mes = hoje.isoformat()[:7]
    if objetivo.atual(con, mes):
        return None
    perguntado, no_dia_do_relatorio = _feito(con, mes, "pergunta"), hoje >= dia_do_relatorio(mes)
    if not perguntado:
        pode = _vale_desde(con, mes) or hoje == primeiro_dia_util(mes)
        return "perguntar" if pode and not no_dia_do_relatorio else None
    dias = _dias_uteis_depois(perguntado.date(), hoje)
    if dias > LEMBRETES or no_dia_do_relatorio:
        return None if _feito(con, mes, "relatorio") else "assumir"
    return "lembrar" if dias and not _feito(con, mes, f"lembrete {hoje}") else None


def _pendencias(con: sqlite3.Connection, momento: datetime) -> list[tuple[str, str]]:
    """Tudo o que está na hora: [(ação, mês)]. Pedido feito no fim do mês pode ter o relatório no mês seguinte."""
    hoje = momento.date()
    if not tem_pregao(hoje) or not ABRE <= momento.hour <= FECHA:
        return []
    atual = momento.strftime("%Y-%m")
    anterior = (momento.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    # o pedido vem antes do relatório do mesmo mês, que usa o que for assumido
    todas = [(_do_relatorio(con, anterior, momento), anterior), (_sobre_o_pedido(con, hoje), atual),
             (_do_relatorio(con, atual, momento), atual)]
    return [(acao, mes) for acao, mes in todas if acao]


def o_que_fazer(hoje: date, agora: time, con: sqlite3.Connection) -> str | None:
    """perguntar | lembrar | assumir | relatorio | pdf (só ele falhou) | nao_saiu | None. Só lê."""
    pendencias = _pendencias(con, datetime.combine(hoje, agora.replace(tzinfo=None), FUSO))
    return pendencias[0][0] if pendencias else None


def frase_da_entrega(con: sqlite3.Connection, mes: str, momento: datetime) -> str:
    """Quando o relatório do mês sai, ou por que não sai mais."""
    sai = entrega(con, mes)
    if _feito(con, mes, "relatorio"):
        rel, pedido = ler_relatorio(con, mes), objetivo.atual(con, mes)
        novo = rel and pedido and asdict(pedido) != rel["objetivo"]
        return f"O relatório de {mes_e_ano(mes)} já foi enviado{'; o pedido novo fica guardado' if novo else ''}."
    if sai is None:
        return "Neste mês o relatório só sai se você fizer um pedido com /objetivo."
    if momento.date() > _prazo_final(mes, sai):
        return f"O prazo do relatório de {mes_e_ano(mes)} já passou; o próximo sai no mês que vem."
    if sai <= momento:
        return "O relatório sai na próxima hora cheia de um dia útil, entre 9h e 20h."
    return f"O relatório sai em {sai:%d/%m}, às {sai.hour}h."


# ---------- montar o relatório ----------

def ler_selos(con: sqlite3.Connection, con_m: sqlite3.Connection) -> list[dict]:
    """O selo mais novo de cada papel. O que está na carteira vem mesmo se quase não negocia mais."""
    return rotina.selos_do_dia(con_m, rotina.papeis_da_carteira(con))


def analisar_carteira(con: sqlite3.Connection, con_m: sqlite3.Connection, selos: list[dict], limites: dict,
                      hoje: date) -> dict:
    return regras.analisar(con, selos, limites, hoje, selos_antes=rotina.selos_de(con_m, DIAS_COMPARAR, hoje))


def _dia_do_dado(s: dict) -> str:
    """O mais velho entre o selo e o preço usado nele."""
    return min(s["data"], s["indicadores"].get("data_preco") or s["data"])


def parados_desde(selos: list[dict], hoje: date, limites: dict) -> str | None:
    """O dia do dado mais novo destes papéis, se já é velho demais para sugerir compra (config: dias_dados_max).

    Dias corridos: a maior parada normal da bolsa, o Carnaval, deixa o preço com 5."""
    ultimo = max(map(_dia_do_dado, selos), default=None)
    limite = (hoje - timedelta(days=limites["objetivo"]["dias_dados_max"])).isoformat()
    return ultimo if ultimo and ultimo < limite else None


CAUSAS = ("parado", "dividendo", "valor", "preco", "setor", "limite")


def _causa(s: dict, o: objetivo.Objetivo, limites: dict, hoje: date) -> str:
    """Por que este aprovado não foi sugerido, quando nenhum foi. O que não é das outras causas é limite da carteira."""
    preco = round((s["indicadores"].get("preco") or 0) * 100)
    if parados_desde([s], hoje, limites):
        return "parado"
    if preco <= 0:
        return "preco"
    if busca.cai_do_minimo(s, limites):
        return "dividendo"
    if regras.setor_do_selo(s) == regras.SEM_SETOR:
        return "setor"
    return "valor" if preco > o.valor else "limite"


def frase_das_causas(quantos: dict[str, int], valor: int, limites: dict) -> str:
    lim, dias = limites["carteira"], limites["indicadores"]["dividendo_dias_a_frente"]
    frases = {
        "parado": f"com selo ou preço de mais de {limites['objetivo']['dias_dados_max']} dias",
        "dividendo": f"com o dividendo de 12 meses para cair do mínimo do selo em {dias} dias, se não vier outro pagamento",
        "valor": f"com a cota acima do valor do mês ({brl(valor)})",
        "preco": "sem preço", "setor": "sem setor conhecido para conferir o limite",
        "limite": f"que {{}} do limite de {_pct(lim['ativo_max'])} por ativo ou {_pct(lim['setor_max'])} por setor"}
    partes = [f"{quantos[c]} " + frases[c].format("passaria" if quantos[c] == 1 else "passariam")
              for c in CAUSAS if quantos.get(c)]
    return f"Nenhum ativo de selo Aprovada pode ser sugerido agora: {'; '.join(partes)}."


def _por_que_esperar(o: objetivo.Objetivo, selos: list[dict], passaram: list[dict], limites: dict, hoje: date,
                     parado: str | None) -> str:
    aprovadas = [s for s in passaram if s["nivel"] == "aprovada"]
    if not selos:
        return "Ainda sem dados do mercado."
    if parado:
        return textos.dados_parados(parado)
    if not passaram:
        return "Nenhum ativo atende ao seu pedido."
    if not aprovadas:
        return "Nenhum dos que atendem ao pedido tem o selo Aprovada."
    return frase_das_causas(Counter(_causa(s, o, limites, hoje) for s in aprovadas), o.valor, limites)


def _fontes(con_m: sqlite3.Connection) -> list[dict]:
    return [{"nome": nome, "ate": f["dados_ate"], "falhas": f["falhas_seguidas"]}
            for nome, f in sorted(mercado.fontes(con_m).items())]


def montar_relatorio(con_p: sqlite3.Connection, con_m: sqlite3.Connection, hoje: date, mes: str | None = None) -> dict:
    """Tudo o que a mensagem, o PDF e o site mostram, com os últimos dados guardados e a data deles. Só lê.

    Dinheiro da carteira e das compras em centavos; `preco` em reais. A chave opcional "textos_ia"
    ({ticker: texto, "carteira": texto}) vem depois, de `com_textos_da_ia`."""
    mes, limites = mes or hoje.isoformat()[:7], carregar_limites()
    selos, o = ler_selos(con_p, con_m), objetivo.efetivo(con_p, mes)
    analise, medidas = analisar_carteira(con_p, con_m, selos, limites, hoje), metas.medir(con_p, hoje)
    passaram = busca.filtrar(o, selos, analise, limites)
    lista = busca.primeiros(o, passaram, MAX_LISTA)
    proximos = [] if passaram else busca.mais_proximos(o, selos, MAX_PROXIMOS, analise, limites)
    por_ticker = {s["ticker"]: s for s in passaram}
    parado = parados_desde(selos, hoje, limites) or parados_desde([s for s in passaram if s["nivel"] == "aprovada"], hoje, limites)
    com_dado_novo = [s for s in passaram if not parados_desde([s], hoje, limites)]
    compras = []
    for c in busca.sugerir(o, com_dado_novo, analise, limites, medidas["valor"]):
        s = por_ticker[c.ticker]
        compras.append({**asdict(c), "nome": s["nome"], "data_preco": s["indicadores"].get("data_preco") or s["data"]})
    papeis = list(dict.fromkeys(s["ticker"] for s in [*lista, *proximos, *compras]))
    ressalvas = {s["ticker"]: r for s in [*passaram, *proximos]
                 if s["ticker"] in papeis and (r := busca.ressalva_dividendo(s, limites))}
    rel = {"mes": mes, "feito_em": hoje.isoformat(), "objetivo": asdict(o),
           "dentro_da_meta": objetivo.dentro_da_meta(o, selos, analise)[1],
           "lista": lista, **busca.contar(passaram), "proximos": proximos, "ressalvas": ressalvas,
           # os papéis que a rotina da noite acompanha durante o mês
           "papeis": papeis,
           "compras": compras, "espere": None if compras else _por_que_esperar(o, selos, passaram, limites, hoje, parado),
           "parado_desde": parado,
           "analise": analise, "metas": limites["metas"], "medidas": medidas, "fontes": _fontes(con_m),
           "data_selos": max((s["data"] for s in selos), default=None)}
    return json.loads(json.dumps(rel))              # o mesmo formato de quando é lido do banco


def com_textos_da_ia(con_m: sqlite3.Connection, rel: dict) -> dict:
    """O relatório pronto, mais os textos que a IA conseguiu escrever; sem nenhum, igual ao que era.

    Primeiro as compras sugeridas, depois os outros papéis."""
    selos = {s["ticker"]: s for s in [*rel["lista"], *rel["proximos"]]}
    ordem = dict.fromkeys([*(c["ticker"] for c in rel["compras"]), *rel["papeis"]])
    escolhidos = [s for t in ordem if (s := selos.get(t) or rotina.selo_atual(con_m, t))]
    prontos = ia.textos_do_relatorio(con_m, escolhidos, rel["analise"])
    return {**rel, "textos_ia": prontos} if prontos else rel


def guardar_relatorio(con: sqlite3.Connection, rel: dict) -> None:
    criar_tabelas(con)
    with con:
        con.execute("INSERT OR REPLACE INTO lp_relatorios VALUES (?, ?, ?)",
                    (rel["mes"], json.dumps(rel, ensure_ascii=False), datetime.now(FUSO).isoformat(timespec="seconds")))


def ler_relatorio(con: sqlite3.Connection, mes: str) -> dict | None:
    criar_tabelas(con)
    linha = con.execute("SELECT dados FROM lp_relatorios WHERE mes = ?", (mes,)).fetchone()
    return json.loads(linha[0]) if linha else None


# ---------- decisões ----------

def decisoes(con: sqlite3.Connection, mes: str) -> dict[str, str]:
    criar_tabelas(con)
    return dict(con.execute("SELECT ticker, decisao FROM lp_decisoes WHERE mes = ? ORDER BY ticker", (mes,)).fetchall())


def decidir(con: sqlite3.Connection, mes: str, ticker: str, decisao: str) -> str:
    """Anota a decisão sobre um papel do relatório e devolve a resposta. Vale a última; nunca lança operação."""
    rel = ler_relatorio(con, mes)
    if rel is None:
        return f"O relatório de {mes_e_ano(mes)} não existe mais aqui. Nada mudou."
    if ticker not in rel["papeis"] or decisao not in textos.DECISOES:
        raise ValueError(f"decisão que não é deste relatório: {ticker} {decisao}")
    if con.execute("SELECT MAX(mes) FROM lp_relatorios").fetchone()[0] > mes:
        return f"Este botão é do relatório de {mes_e_ano(mes)}, e já existe um mais novo. Nada mudou."
    repetida = decisoes(con, mes).get(ticker) == decisao
    if not repetida:
        with con:
            con.execute("INSERT OR REPLACE INTO lp_decisoes VALUES (?, ?, ?, ?)",
                        (mes, ticker, decisao, datetime.now(FUSO).isoformat(timespec="seconds")))
    return textos.resposta_da_decisao(rel, ticker, decisao, repetida)


# ---------- fazer ----------
# Cada ação recebe (con, con_m, mês, momento, enviar) e devolve se deu certo.

def _mandar_pergunta(con: sqlite3.Connection, mes: str, abertura: str, evento: str, momento: datetime,
                     enviar: Enviar) -> bool:
    """A pergunta em que a conversa do mês está (a primeira, se ainda não começou)."""
    from cerebro.telegram import cmd_longo_prazo as conversa
    r = conversa.pergunta_do_mes(con, mes)
    if not enviar(f"{abertura}\n\n{r.texto}", botoes=r.botoes):
        return False
    anotar(con, mes, evento, momento)
    return True


def _perguntar(con, con_m, mes: str, momento: datetime, enviar: Enviar) -> bool:
    return _mandar_pergunta(con, mes, f"🌱 Começou {mes_e_ano(mes)}. O que você procura para a carteira de longo prazo?",
                            "pergunta", momento, enviar)


def _lembrar(con, con_m, mes: str, momento: datetime, enviar: Enviar) -> bool:
    return _mandar_pergunta(con, mes, f"⏰ Ainda não tenho o seu pedido de {mes_e_ano(mes)}.",
                            f"lembrete {momento.date()}", momento, enviar)


def _assumir(con, con_m, mes: str, momento: datetime, enviar: Enviar) -> bool:
    """Sem confirmação: vale o que ele já respondeu; sem nenhuma resposta, o último pedido."""
    from cerebro.telegram import cmd_longo_prazo as conversa
    respondido = conversa.sem_confirmacao(con, mes)
    o = respondido or objetivo.efetivo(con, mes)
    porque = ("Usei o que você respondeu, sem confirmação. O que faltou responder ficou como “tanto faz”."
              if respondido else textos.origem_do_pedido(asdict(o)))
    pedido = "\n".join(f"{a}: {b}" for a, b in textos.linhas_do_pedido(asdict(o)))
    if not enviar(f"📌 {porque}\n\n{pedido}\n\n{frase_da_entrega(con, mes, momento)} Para mudar, mande /objetivo."):
        return False
    with con:
        con.execute("BEGIN IMMEDIATE")              # se ele confirmou enquanto a mensagem saía, vale o dele
        if objetivo.atual(con, mes) is None:
            objetivo.gravar(con, o)
    conversa.encerrar(con, mes)
    return True


def _mandar_pdf(con, con_m, mes: str, momento: datetime, enviar: Enviar) -> bool:
    """O PDF do relatório guardado. Se falhar, não segura o texto."""
    from cerebro.relatorios import longo_prazo_pdf
    try:
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / f"longo-prazo-{mes}.pdf"
            arquivo.write_bytes(longo_prazo_pdf.gerar(ler_relatorio(con, mes)))
            if not enviar(f"📎 Relatório completo de {mes_e_ano(mes)}", arquivo):
                return False
    except Exception:
        log.exception("O PDF de %s não pôde ser feito", mes)
        return False
    anotar(con, mes, "pdf", momento)
    return True


def _montar_e_guardar(con, con_m, mes: str, momento: datetime, enviar: Enviar) -> bool:
    try:
        rel = montar_relatorio(con, con_m, momento.date(), mes)
        guardar_relatorio(con, rel)
    except Exception:
        log.exception("O relatório de %s não pôde ser montado", mes)
        if not _feito(con, mes, "erro") and enviar(
                f"⚠️ Não consegui montar o relatório de {mes_e_ano(mes)}. "
                f"{textos.tentativa(_proxima_tentativa(con, mes, momento))} O erro ficou no registro do servidor."):
            anotar(con, mes, "erro", momento)
        return False
    try:
        guardar_relatorio(con, com_textos_da_ia(con_m, rel))
    except Exception as e:          # sem os textos da IA, vale o que já está guardado
        log.error("Os textos da IA de %s falharam (%s)", mes, type(e).__name__)
    return True


def _entregar(con, con_m, mes: str, momento: datetime, enviar: Enviar) -> bool:
    foi_pdf = _feito(con, mes, "pdf") is not None
    # se o PDF já foi e só o texto falhou, o texto tem de ser do mesmo relatório
    if not foi_pdf:
        if not _montar_e_guardar(con, con_m, mes, momento, enviar):
            return False
        foi_pdf = _mandar_pdf(con, con_m, mes, momento, enviar)
    rel, sai = ler_relatorio(con, mes), entrega(con, mes)
    if not enviar(textos.texto_telegram(rel, foi_pdf, sai if momento.date() > sai.date() else None,
                                        _proxima_tentativa(con, mes, momento)),
                  botoes=textos.botoes_decisao(rel) or None):
        return False
    anotar(con, mes, "relatorio", momento)
    return True


def _dizer_que_nao_saiu(con, con_m, mes: str, momento: datetime, enviar: Enviar) -> bool:
    prazo = _prazo_final(mes, entrega(con, mes))
    if not enviar(f"⚠️ O relatório de {mes_e_ano(mes)} não foi enviado: tentei até {prazo:%d/%m} e não consegui."):
        return False
    anotar(con, mes, "nao_saiu", momento)
    return True


ACOES = {"perguntar": _perguntar, "lembrar": _lembrar, "assumir": _assumir, "relatorio": _entregar, "pdf": _mandar_pdf,
         "nao_saiu": _dizer_que_nao_saiu}


def rodar(con: sqlite3.Connection, con_m: sqlite3.Connection, momento: datetime, enviar: Enviar) -> int:
    """Faz tudo o que está na hora; o que falha não impede o resto. Devolve 0 se nada ficou para a próxima hora."""
    criar_tabelas(con)
    anotar(con, "", "ligado", momento)
    tentadas: set[tuple[str, str]] = set()
    while faltam := [p for p in _pendencias(con, momento) if p not in tentadas]:
        acao, mes = faltam[0]
        tentadas |= {(acao, mes)} | ({("pdf", mes)} if acao == "relatorio" else set())      # o PDF já foi tentado junto
        try:
            feito = ACOES[acao](con, con_m, mes, momento, enviar)
        except Exception:
            con.rollback()
            log.exception("%s de %s: erro", acao, mes)
            feito = False
        log.info("%s de %s: %s", acao, mes, "feito" if feito else "falhou, tento na próxima hora")
    return int(bool(_pendencias(con, momento)))


def _vigiar(con: sqlite3.Connection, momento: datetime) -> bool:
    try:
        return vigia.vigiar(con, momento, avisos.enviar)
    except Exception:                       # defeito no vigia não pode segurar o relatório
        con.rollback()
        log.exception("O vigia falhou")
        return False


def main() -> int:
    configurar_logs("longo_prazo.log")
    carregar_env()
    try:
        momento = datetime.now(FUSO)
        with closing(pessoal_db.conectar()) as con:
            if _vigiar(con, momento):
                return 1                    # sem os limites ou sem o banco, nada daqui funciona
            with closing(mercado.conectar()) as con_m:
                return rodar(con, con_m, momento, avisos.enviar)
    except Exception:
        log.exception("O ciclo do mês falhou")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
