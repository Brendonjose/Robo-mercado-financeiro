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
from contextlib import closing
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable

from cerebro.investimentos import carteira
from cerebro.longo_prazo import analise as regras
from cerebro.longo_prazo import busca, mercado, metas, objetivo
from cerebro.longo_prazo.selo import _curto, _pct, carregar_limites
from comum import avisos, pessoal_db
from comum.calendario import tem_pregao
from comum.config import carregar_env, env
from comum.datas import data_br, mes_e_ano
from comum.dinheiro import brl
from comum.estado import FUSO
from comum.logs import configurar_logs

log = logging.getLogger("longo_prazo.ciclo")

ABRE, FECHA, HORA_RELATORIO = 9, 20, 19
DIA_RELATORIO = 20
LEMBRETES = 2                   # dias úteis depois da pergunta
DIAS_TENTANDO = 5               # por quantos dias o relatório que falhou é tentado de novo
MAX_LISTA = 10
MAX_PROXIMOS = 5
DIAS_COMPARAR = 30              # o que piorou: selo de hoje contra o de um mês atrás
LIMITE_MENSAGEM = 4000
AVISO_FIXO = "Isto é uma sugestão feita com dados públicos, não é recomendação de investimento. A decisão é sua."
ICONES = {"aprovada": "🟢", "quase": "🟡", "atencao": "🟠", "fora": "🔴", "sem_dados": "⚪"}
DECISOES = {"comprar": "Vou comprar", "agora_nao": "Agora não"}     # a rotina da noite lê estes nomes

Enviar = Callable[..., bool]    # avisos.enviar(texto, arquivo=None, botoes=None)


# ---------- o que já foi feito ----------

def criar_tabelas(con: sqlite3.Connection) -> None:
    con.executescript("""
    CREATE TABLE IF NOT EXISTS lp_ciclo (
        mes TEXT, evento TEXT,          -- pergunta | lembrete AAAA-MM-DD | pdf | relatorio | erro; com mês '', ligado
        criado_em TEXT NOT NULL,
        PRIMARY KEY (mes, evento));
    CREATE TABLE IF NOT EXISTS lp_relatorios (
        mes TEXT PRIMARY KEY,
        dados TEXT NOT NULL,            -- JSON de montar_relatorio
        criado_em TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS lp_decisoes (
        mes TEXT, ticker TEXT,
        decisao TEXT NOT NULL,          -- comprar | agora_nao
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


def _mes_do_relatorio(con: sqlite3.Connection, momento: datetime) -> str | None:
    """O mês com relatório para mandar agora. Pedido feito nos últimos dias do mês pode sair no mês seguinte."""
    atual = momento.strftime("%Y-%m")
    anterior = (momento.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    for mes in (anterior, atual):
        sai = entrega(con, mes)
        if (sai and sai <= momento and momento.date() <= sai.date() + timedelta(days=DIAS_TENTANDO)
                and not _feito(con, mes, "relatorio")):
            return mes
    return None


def _sobre_o_pedido(con: sqlite3.Connection, hoje: date) -> str | None:
    mes = hoje.isoformat()[:7]
    if hoje >= dia_do_relatorio(mes) or objetivo.atual(con, mes):
        return None
    perguntado = _feito(con, mes, "pergunta")
    if not perguntado:
        return "perguntar" if _vale_desde(con, mes) or hoje == primeiro_dia_util(mes) else None
    dias = _dias_uteis_depois(perguntado.date(), hoje)
    if dias > LEMBRETES:
        return "assumir"
    return "lembrar" if dias and not _feito(con, mes, f"lembrete {hoje}") else None


def o_que_fazer(hoje: date, agora: time, con: sqlite3.Connection) -> str | None:
    """perguntar | lembrar | assumir | relatorio | None. Só lê."""
    if not tem_pregao(hoje) or not ABRE <= agora.hour <= FECHA:
        return None
    if _mes_do_relatorio(con, datetime.combine(hoje, agora.replace(tzinfo=None), FUSO)):
        return "relatorio"
    return _sobre_o_pedido(con, hoje)


def frase_da_entrega(con: sqlite3.Connection, mes: str, momento: datetime) -> str:
    """Quando o relatório do mês sai, ou por que não sai mais."""
    sai = entrega(con, mes)
    if _feito(con, mes, "relatorio"):
        return f"O relatório de {mes_e_ano(mes)} já foi enviado; o pedido novo fica guardado."
    if sai is None:
        return "Neste mês o relatório só sai se você fizer um pedido com /objetivo."
    if momento.date() > sai.date() + timedelta(days=DIAS_TENTANDO):
        return f"O prazo do relatório de {mes_e_ano(mes)} já passou; o próximo sai no mês que vem."
    if sai <= momento:
        return "O relatório sai na próxima hora cheia de um dia útil, entre 9h e 20h."
    return f"O relatório sai em {sai:%d/%m}, às {sai.hour}h."


# ---------- montar o relatório ----------

def _rotina():
    """A rotina da noite puxa as coletas inteiras: só é carregada na hora de ler os selos."""
    from cerebro.longo_prazo import rotina
    return rotina


def ler_selos(con: sqlite3.Connection, con_m: sqlite3.Connection) -> list[dict]:
    """O selo mais novo de cada papel. O que está na carteira vem mesmo se quase não negocia mais."""
    return _rotina().selos_do_dia(con_m, {p.ticker for p in carteira.calcular(con) if p.tipo != regras.RENDA_FIXA})


def analisar_carteira(con: sqlite3.Connection, con_m: sqlite3.Connection, selos: list[dict], limites: dict,
                      hoje: date) -> dict:
    return regras.analisar(con, selos, limites, hoje, selos_antes=_rotina().selos_de(con_m, DIAS_COMPARAR))


def _por_que_esperar(o: objetivo.Objetivo, selos: list[dict], passaram: list[dict], limites: dict) -> str:
    aprovadas = [s for s in passaram if s["nivel"] == "aprovada"]
    if not selos:
        return "Ainda não há avaliação das empresas."
    if not passaram:
        return "Nenhum ativo atende ao seu pedido."
    if not aprovadas:
        return "Nenhum dos que atendem ao pedido tem o selo Aprovada."
    if not any(0 < (s["indicadores"].get("preco") or 0) * 100 <= o.valor for s in aprovadas):
        return f"O valor do mês ({brl(o.valor)}) não paga nem 1 cota dos aprovados, ou eles estão sem preço."
    lim = limites["carteira"]
    return (f"Os aprovados que cabem no valor passariam do limite de {_pct(lim['ativo_max'])} por ativo ou "
            f"{_pct(lim['setor_max'])} por setor, ou não têm setor conhecido para conferir.")


def _fontes(con_m: sqlite3.Connection) -> list[dict]:
    return [{"nome": nome, "ate": f["dados_ate"], "falhas": f["falhas_seguidas"]}
            for nome, f in sorted(mercado.fontes(con_m).items())]


def montar_relatorio(con_p: sqlite3.Connection, con_m: sqlite3.Connection, hoje: date, mes: str | None = None) -> dict:
    """Tudo o que a mensagem, o PDF e o site mostram, com os últimos dados guardados e a data deles. Só lê.

    Dinheiro da carteira e das compras em centavos; `preco` em reais. A chave opcional "textos_ia"
    ({ticker: texto, "carteira": texto}) é posta por quem escreve com IA."""
    mes, limites = mes or hoje.isoformat()[:7], carregar_limites()
    selos, o = ler_selos(con_p, con_m), objetivo.efetivo(con_p, mes)
    analise, medidas = analisar_carteira(con_p, con_m, selos, limites, hoje), metas.medir(con_p, hoje)
    passaram = busca.filtrar(o, selos, analise, limites)
    lista = passaram[:MAX_LISTA]
    proximos = [] if passaram else busca.mais_proximos(o, selos, MAX_PROXIMOS, analise, limites)
    por_ticker = {s["ticker"]: s for s in passaram}
    compras = []
    for c in busca.sugerir(o, passaram, analise, limites, medidas["valor"]):
        s = por_ticker[c.ticker]
        compras.append({**asdict(c), "nome": s["nome"], "data_preco": s["indicadores"].get("data_preco") or s["data"]})
    rel = {"mes": mes, "feito_em": hoje.isoformat(), "objetivo": asdict(o),
           "dentro_da_meta": objetivo.dentro_da_meta(o, selos, analise)[1],
           "lista": lista, "total": len(passaram), "proximos": proximos,
           # os papéis que a rotina da noite acompanha durante o mês
           "papeis": list(dict.fromkeys(s["ticker"] for s in [*lista, *proximos, *compras])),
           "compras": compras, "espere": None if compras else _por_que_esperar(o, selos, passaram, limites),
           "analise": analise, "metas": limites["metas"], "medidas": medidas, "fontes": _fontes(con_m),
           "data_selos": max((s["data"] for s in selos), default=None)}
    return json.loads(json.dumps(rel))              # o mesmo formato de quando é lido do banco


def guardar_relatorio(con: sqlite3.Connection, rel: dict) -> None:
    criar_tabelas(con)
    with con:
        con.execute("INSERT OR REPLACE INTO lp_relatorios VALUES (?, ?, ?)",
                    (rel["mes"], json.dumps(rel, ensure_ascii=False), datetime.now(FUSO).isoformat(timespec="seconds")))


def ler_relatorio(con: sqlite3.Connection, mes: str) -> dict | None:
    criar_tabelas(con)
    linha = con.execute("SELECT dados FROM lp_relatorios WHERE mes = ?", (mes,)).fetchone()
    return json.loads(linha[0]) if linha else None


# ---------- textos (mensagem e PDF) ----------

def por_que_do_selo(s: dict) -> str:
    """O que não deixou o selo ser melhor; "" se passou em tudo."""
    partes = list(s["alertas"])
    partes += [f"{i['nome']}: {i['valor']} ({i['limite']})" for i in s["itens"] if i["situacao"] == "reprovou"]
    sem_dado = [i["nome"] for i in s["itens"] if i["situacao"] == "sem_dado"]
    if sem_dado:
        partes.append(f"sem dado de {', '.join(sem_dado)}")
    return "; ".join(partes)


def dividendo_nos_dois(dy: float) -> str:
    return f"{_pct(dy)} ao ano ({_pct(dy / 12)} ao mês)"


def linhas_do_pedido(o: dict) -> list[tuple[str, str]]:
    """O pedido em português: [(campo, resposta)]."""
    livre = "tanto faz"
    setor = "o que falta na carteira" if o["o_que_falta"] else " ou ".join(
        busca.setores_pedidos(objetivo.Objetivo(**o))) or "qualquer um"
    linhas = [("Setor", setor), ("Tipo", objetivo.NOMES[o["tipo"]]),
              ("Dividendo mínimo", livre if o["dy_min"] is None else dividendo_nos_dois(o["dy_min"]))]
    if o["tipo"] != "fiis":
        linhas += [("P/L máximo", livre if o["pl_max"] is None else _curto(o["pl_max"])),
                   ("ROE mínimo", livre if o["roe_min"] is None else _pct(o["roe_min"]))]
    return linhas + [("Valor do mês", brl(o["valor"]))]


def origem_do_pedido(o: dict) -> str:
    return {"repetido": "Sem resposta neste mês: repeti o seu último pedido.",
            "padrao": "Sem pedido seu até agora: usei só as metas da carteira, sem filtros."}.get(o["origem"], "")


def linhas_das_metas(medidas: dict, alvo: dict) -> list[tuple[str, str, str]]:
    """[(meta, como está, quanto é a meta)]."""
    def medido(v: float | None, periodo: str) -> str:
        return "não deu para medir" if v is None else f"{_pct(v)} {periodo}"
    return [("Dividendos", medido(medidas["dividendo_mes"], "ao mês"), f"{_pct(alvo['dividendo_mes'])} ao mês"),
            ("Crescimento, já com dividendos", medido(medidas["crescimento_12m"], "em 12 meses"),
             f"{_pct(alvo['crescimento_min'])} a {_pct(alvo['crescimento_max'])} ao ano")]


def linha_da_fonte(f: dict) -> str:
    texto = f"{f['nome']}: {data_br(f['ate']) if f['ate'] else 'sem dados'}"
    if f["falhas"]:
        texto += f" (fora do ar há {f['falhas']} {'dia' if f['falhas'] == 1 else 'dias'})"
    return texto


def como_lancar(c: dict) -> str:
    preco = f"{c['preco']:.2f}".replace(".", ",")
    return f"/compra {c['ticker']} {c['cotas']} {preco}"


def link_do_site(mes: str) -> str | None:
    dominio = env("PAINEL_DOMINIO")
    return f"https://{dominio}/longo-prazo/relatorio/{mes}" if dominio else None


def _cortar(texto: str, n: int) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= n else texto[:n - 1].rstrip() + "…"


def _cabeca(rel: dict, n: int) -> list[str]:
    """Pedido e compras sugeridas."""
    o, ia = rel["objetivo"], rel.get("textos_ia") or {}
    linhas = [f"📬 Relatório de {mes_e_ano(rel['mes'])}", "",
              "🎯 Seu pedido: " + _cortar("; ".join(f"{a}: {b}" for a, b in linhas_do_pedido(o)), 2 * n)]
    linhas += [origem_do_pedido(o)] if origem_do_pedido(o) else []
    if not rel["compras"]:
        return [*linhas, "", f"🛒 Este mês, espere. {rel['espere']}"]
    linhas += ["", "🛒 Sugestão de compra"]
    for c in rel["compras"]:
        linhas.append(f"• {c['cotas']} {c['ticker']} a {brl(round(c['preco'] * 100))} (preço de {data_br(c['data_preco'])}) "
                      f"= {brl(c['total'])}. {_cortar(c['motivo'], 2 * n)}")
        if ia.get(c["ticker"]):
            linhas.append(f"  🤖 Texto escrito por IA: {_cortar(ia[c['ticker']], n)}")
    total = sum(c["total"] for c in rel["compras"])
    return [*linhas, f"Total: {brl(total)} de {brl(o['valor'])}.",
            "Os botões só anotam a sua decisão: o robô não compra nada. Depois de comprar na corretora, lance com "
            f"{como_lancar(rel['compras'][0])}"]


def _lista(rel: dict, n: int) -> list[str]:
    if not rel["lista"]:
        return ["", "🏢 Ninguém atende ao pedido. Os mais próximos:",
                *(f"{ICONES[s['nivel']]} {s['ticker']}: {_cortar('; '.join(s['faltou']), n)}" for s in rel["proximos"])
                ] if rel["proximos"] else []
    linhas = ["", f"🏢 Atendem ao pedido: {rel['total']}"]
    for s in rel["lista"]:
        motivo = por_que_do_selo(s)
        linhas.append(f"{ICONES[s['nivel']]} {s['ticker']}, {regras.NOME_NIVEL[s['nivel']]}"
                      + (f". {_cortar(motivo, n)}" if motivo else ""))
    resto = rel["total"] - len(rel["lista"])
    return linhas + ([f"e mais {resto}"] if resto else [])


def _carteira_e_metas(rel: dict, n: int) -> list[str]:
    a, linhas = rel["analise"], ["", "📊 Sua carteira"]
    for titulo, grupo in (("Falta", a["falta"]), ("Passou do limite", a["passou"]), ("Piorou", a["piorou"])):
        if grupo:
            linhas.append(f"{titulo}: " + "; ".join(_cortar(i["titulo"], n) for i in grupo))
    linhas += [f"➡️ {_cortar(t, n)}" for t in a["estrategia"][:3]]
    linhas += [f"❔ {_cortar(t, n)}" for t in a["faltam"][:3]]
    if len(a["faltam"]) > 3:
        linhas.append(f"e mais {len(a['faltam']) - 3} no PDF")
    if (rel.get("textos_ia") or {}).get("carteira"):
        linhas.append(f"🤖 Texto escrito por IA: {_cortar(rel['textos_ia']['carteira'], 2 * n)}")
    return [*linhas, "", "🏁 Metas",
            *(f"{nome}: {atual} (meta {meta})" for nome, atual, meta in linhas_das_metas(rel["medidas"], rel["metas"]))]


def _pe(rel: dict, com_pdf: bool) -> list[str]:
    linhas = ["", "🗓️ Dados até: " + ("; ".join(map(linha_da_fonte, rel["fontes"])) or "sem registro das fontes")
              + (f". Selos de {data_br(rel['data_selos'])}." if rel["data_selos"] else ".")]
    link = link_do_site(rel["mes"])
    if not com_pdf:
        linhas.append("⚠️ O PDF não pôde ser enviado desta vez.")
    if link:
        linhas.append(f"🔗 {link}")
    return [*linhas, "", AVISO_FIXO]


def texto_telegram(rel: dict, com_pdf: bool = True) -> str:
    """O resumo do relatório. Se não cabe na mensagem, as frases compridas são encurtadas; o completo está no PDF."""
    pe = "\n".join(_pe(rel, com_pdf))
    for n in (300, 200, 140, 100, 70, 45):
        texto = "\n".join([*_cabeca(rel, n), *_lista(rel, n), *_carteira_e_metas(rel, n)])
        if len(texto) + 1 + len(pe) <= LIMITE_MENSAGEM:
            return f"{texto}\n{pe}"
    return f"{texto[:LIMITE_MENSAGEM - len(pe) - 2]}…\n{pe}"


# ---------- decisões ----------

def botoes_decisao(rel: dict) -> list[list[tuple[str, str]]]:
    return [[(f"{nome}: {c['ticker']}", f"lpd|{rel['mes']}|{c['ticker']}|{decisao}") for decisao, nome in DECISOES.items()]
            for c in rel["compras"]]


def decisoes(con: sqlite3.Connection, mes: str) -> dict[str, str]:
    criar_tabelas(con)
    return dict(con.execute("SELECT ticker, decisao FROM lp_decisoes WHERE mes = ? ORDER BY ticker", (mes,)).fetchall())


def decidir(con: sqlite3.Connection, mes: str, ticker: str, decisao: str) -> str:
    """Anota a decisão sobre uma compra sugerida e devolve a resposta. Nunca lança operação na carteira."""
    rel = ler_relatorio(con, mes)
    if rel is None:
        return f"O relatório de {mes_e_ano(mes)} não existe mais aqui. Nada mudou."
    compra = next((c for c in rel["compras"] if c["ticker"] == ticker), None)
    if compra is None or decisao not in DECISOES:
        raise ValueError(f"decisão que não é deste relatório: {ticker} {decisao}")
    if con.execute("SELECT MAX(mes) FROM lp_relatorios").fetchone()[0] > mes:
        return f"Este botão é do relatório de {mes_e_ano(mes)}, e já existe um mais novo. Nada mudou."
    repetida = decisoes(con, mes).get(ticker) == decisao
    if not repetida:
        with con:
            con.execute("INSERT OR REPLACE INTO lp_decisoes VALUES (?, ?, ?, ?)",
                        (mes, ticker, decisao, datetime.now(FUSO).isoformat(timespec="seconds")))
    comeco = f"“{DECISOES[decisao]}” {'já estava anotado' if repetida else 'anotado'} para {ticker}."
    if decisao == "agora_nao":
        return comeco
    return (f"{comeco} Eu não comprei nada: a compra é com você, na corretora. Depois de comprar, lance aqui com a "
            f"quantidade e o preço que pagou, por exemplo:\n{como_lancar(compra)}")


# ---------- fazer ----------

def _mandar_pergunta(con: sqlite3.Connection, mes: str, abertura: str, evento: str, momento: datetime,
                     enviar: Enviar) -> bool:
    """A pergunta em que a conversa do mês está (a primeira, se ainda não começou)."""
    from cerebro.telegram import cmd_longo_prazo as conversa
    r = conversa.pergunta_do_mes(con, mes)
    if not enviar(f"{abertura}\n\n{r.texto}", botoes=r.botoes):
        return False
    anotar(con, mes, evento, momento)
    return True


def _perguntar(con: sqlite3.Connection, con_m: sqlite3.Connection, momento: datetime, enviar: Enviar) -> bool:
    mes = momento.strftime("%Y-%m")
    return _mandar_pergunta(con, mes, f"🌱 Começou {mes_e_ano(mes)}. O que você procura para a carteira de longo prazo?",
                            "pergunta", momento, enviar)


def _lembrar(con: sqlite3.Connection, con_m: sqlite3.Connection, momento: datetime, enviar: Enviar) -> bool:
    mes = momento.strftime("%Y-%m")
    return _mandar_pergunta(con, mes, f"⏰ Ainda não tenho o seu pedido de {mes_e_ano(mes)}.",
                            f"lembrete {momento.date()}", momento, enviar)


def _assumir(con: sqlite3.Connection, con_m: sqlite3.Connection, momento: datetime, enviar: Enviar) -> bool:
    from cerebro.telegram import cmd_longo_prazo as conversa
    mes = momento.strftime("%Y-%m")
    o = objetivo.efetivo(con, mes)
    pedido = "\n".join(f"{a}: {b}" for a, b in linhas_do_pedido(asdict(o)))
    if not enviar(f"📌 {origem_do_pedido(asdict(o))}\n\n{pedido}\n\n{frase_da_entrega(con, mes, momento)} "
                  "Para mudar, mande /objetivo."):
        return False
    objetivo.gravar(con, o)
    conversa.encerrar(con, mes)
    return True


def _mandar_pdf(rel: dict, enviar: Enviar) -> bool:
    """O PDF que falha não segura o relatório."""
    try:
        from cerebro.relatorios import longo_prazo_pdf
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / f"longo-prazo-{rel['mes']}.pdf"
            arquivo.write_bytes(longo_prazo_pdf.gerar(rel))
            return enviar(f"📎 Relatório completo de {mes_e_ano(rel['mes'])}", arquivo)
    except Exception:
        log.exception("O PDF de %s não pôde ser feito", rel["mes"])
        return False


def _entregar(con: sqlite3.Connection, con_m: sqlite3.Connection, momento: datetime, enviar: Enviar) -> bool:
    mes = _mes_do_relatorio(con, momento)
    # se o PDF já foi e só o texto falhou, o texto tem de ser do mesmo relatório
    foi_pdf = _feito(con, mes, "pdf") is not None
    rel = ler_relatorio(con, mes) if foi_pdf else None
    if rel is None:
        try:
            rel = montar_relatorio(con, con_m, momento.date(), mes)
        except Exception:
            log.exception("O relatório de %s não pôde ser montado", mes)
            if not _feito(con, mes, "erro") and enviar(
                    f"⚠️ Não consegui montar o relatório de {mes_e_ano(mes)}. Tento de novo a cada hora, "
                    f"por até {DIAS_TENTANDO} dias. O erro ficou no registro do servidor."):
                anotar(con, mes, "erro", momento)
            return False
        guardar_relatorio(con, rel)
    if not foi_pdf and _mandar_pdf(rel, enviar):
        anotar(con, mes, "pdf", momento)
        foi_pdf = True
    if not enviar(texto_telegram(rel, com_pdf=foi_pdf), botoes=botoes_decisao(rel) or None):
        return False
    anotar(con, mes, "relatorio", momento)
    return True


ACOES = {"perguntar": _perguntar, "lembrar": _lembrar, "assumir": _assumir, "relatorio": _entregar}


def rodar(con: sqlite3.Connection, con_m: sqlite3.Connection, momento: datetime, enviar: Enviar) -> int:
    """Faz tudo o que está na hora. Devolve 0 se deu certo (ou se não havia nada) e 1 se algo ficou para depois."""
    criar_tabelas(con)
    anotar(con, "", "ligado", momento)
    for _ in ACOES:                                 # no pior caso, uma ação de cada tipo
        acao = o_que_fazer(momento.date(), momento.time(), con)
        if acao is None:
            break
        feito = ACOES[acao](con, con_m, momento, enviar)
        log.info("%s: %s", acao, "feito" if feito else "falhou, tento na próxima hora")
        if not feito:
            return 1
    return 0


def main() -> int:
    configurar_logs("longo_prazo.log")
    carregar_env()
    try:
        with closing(pessoal_db.conectar()) as con, closing(mercado.conectar()) as con_m:
            return rodar(con, con_m, datetime.now(FUSO), avisos.enviar)
    except Exception:
        log.exception("O ciclo do mês falhou")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
