"""Rotina da noite do robô de longo prazo: atualiza os dados públicos, calcula o selo de cada papel e avisa.

- Cada fonte é uma etapa separada: se uma cai, as outras rodam e o selo usa os últimos dados dela.
- Arquivo da CVM que não mudou não é baixado de novo.
- Os dados públicos ficam em data/longo_prazo.db. Do banco pessoal, lê a carteira e a lista do mês, e nele
  anota só os avisos já dados.

Rodar à mão:  python -m cerebro.longo_prazo.rotina
"""

from __future__ import annotations

import calendar
import json
import logging
import sqlite3
import time
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from typing import Callable, Collection

import requests

from cerebro.coleta import b3_dividendos, cotahist, cvm
from cerebro.investimentos import carteira
from cerebro.investimentos.historico import Busca, buscar_yahoo
from cerebro.longo_prazo import avisos_mes, dividendos, ia, indicadores, mercado, selo, universo, vigia
from comum import avisos, pessoal_db, rede
from comum.calendario import tem_pregao
from comum.config import carregar_env
from comum.estado import FUSO
from comum.logs import configurar_logs

log = logging.getLogger("longo_prazo.rotina")

PRIMEIRO_ANO = 2020             # dos balanços: 5 anos fechados e o de antes, que prova quem já era aberta
PAUSA_YAHOO = 0.3               # segundos entre um papel e outro
MES_DO_ARQUIVO_NOVO = 6         # até maio, o arquivo do ano atual pode ainda não existir na CVM
# Aumente 1 quando mudar a regra de leitura em coleta/cvm.py: na noite seguinte, todos os arquivos são lidos de
# novo, mesmo os que não mudaram no site.
VERSAO_LEITURA = 1

CADASTRO, BALANCOS = "CVM (cadastro)", "CVM (balanços)"
INFORMES, FATOS = "CVM (informes de FII)", avisos_mes.FONTE_FATOS
PRECOS, SELOS = "Preços guardados", "Cálculo dos selos"
DIVIDENDOS, DIVIDENDOS_B3 = "Yahoo (dividendos)", "B3 (dividendos)"

Etapa = Callable[[], str]       # devolve até que dia vão os dados


# ---------- internet ----------

def _marca(url: str) -> str | None:
    """Versão do arquivo, sem baixar. None = não existe; '' = existe, mas o site não diz a versão."""
    for n in range(1, 4):
        try:
            r = requests.head(url, headers=rede.CABECALHOS, timeout=30, allow_redirects=True)
            if r.status_code == 404:
                return None
            if r.status_code in (405, 501):         # o site não aceita esse tipo de pergunta
                return ""
            r.raise_for_status()
            return r.headers.get("ETag") or r.headers.get("Last-Modified") or ""
        except requests.RequestException as e:
            if n == 3:
                raise rede.ErroDownload(f"{url}: {e}") from e
            time.sleep(2 * n)


def _baixar(url: str) -> bytes | None:
    return rede.baixar(url, timeout=120, aceitar_404=True)


@dataclass(frozen=True)
class Rede:
    """Tudo o que sai para a internet, junto para os testes trocarem."""
    marca: Callable[[str], str | None] = _marca
    baixar: cvm.Baixar = _baixar
    buscar: Busca = buscar_yahoo
    baixar_b3: b3_dividendos.Baixar | None = None       # None = sem a lista de dividendos da B3


REDE = Rede(baixar_b3=b3_dividendos.baixar)


# ---------- arquivos da CVM ----------

def _url(tipo: str, ano: int) -> str:
    if tipo == "fii":
        return cvm.URL_FII.format(nome=f"inf_mensal_fii_{ano}")
    return cvm.URL_CIA.format(tipo=tipo.upper(), nome=f"{tipo}_cia_aberta_{ano}")


def _mudou(con: sqlite3.Connection, hoje: date, ano: int, tipo: str, internet: Rede) -> str | None:
    """A versão do arquivo, se ele precisa ser baixado; None se não precisa ou se ainda não existe."""
    url = _url(tipo, ano)
    guardado = con.execute("SELECT marca, leitura, baixado_em FROM lp_arquivos WHERE url = ?", (url,)).fetchone()
    lido = guardado if guardado and guardado["leitura"] == VERSAO_LEITURA else None
    if lido and ano < hoje.year - 1:
        return None
    marca = internet.marca(url)
    if marca is None:
        cedo = ano == hoje.year and (tipo == "dfp" or hoje.month < MES_DO_ARQUIVO_NOVO)
        if guardado or not cedo:
            raise cvm.ErroCVM("não está no site da CVM")
        log.info("Ainda não publicado: %s", url)
        return None
    igual = lido and (lido["marca"] == marca if marca else lido["baixado_em"] == hoje.isoformat())
    return None if igual else marca


def _carregar(con: sqlite3.Connection, hoje: date, tipos_do_ano: dict[int, Collection[str]],
              ler: Callable[[int, cvm.Baixar], object], internet: Rede) -> None:
    """Baixa e grava o que mudou, um arquivo de cada vez. O que falha não impede os outros."""
    erros = []
    for ano, tipo in ((a, t) for a, tipos in sorted(tipos_do_ano.items()) for t in tipos):
        url = _url(tipo, ano)

        def baixar(pedido: str) -> bytes | None:
            if pedido != url:                   # o leitor de balanços pede DFP e ITR: aqui vai um de cada vez
                return None
            conteudo = internet.baixar(url)
            if conteudo is None:
                raise cvm.ErroCVM("sumiu na hora de baixar")
            return conteudo
        try:
            marca = _mudou(con, hoje, ano, tipo, internet)
            if marca is None:
                continue
            ler(ano, baixar)
            with con:
                con.execute("INSERT OR REPLACE INTO lp_arquivos VALUES (?, ?, ?, ?)",
                            (url, marca, VERSAO_LEITURA, hoje.isoformat()))
        except Exception as e:
            con.rollback()
            nome = url.rsplit("/", 1)[1]
            log.exception("%s: falhou", nome)
            erros.append(f"{nome}: {e}")
    if erros:
        raise cvm.ErroCVM("; ".join(erros))


# ---------- etapas ----------

def _maior(con: sqlite3.Connection, consulta: str, hoje: date) -> str:
    """A maior data da consulta (que recebe hoje como limite); hoje se não há nenhuma."""
    return con.execute(consulta, (hoje.isoformat(),)).fetchone()[0] or hoje.isoformat()


def _fim_do_mes(mes: str, hoje: date) -> str:
    ano, m = int(mes[:4]), int(mes[5:7])
    return min(date(ano, m, calendar.monthrange(ano, m)[1]), hoje).isoformat()


def _precos(con: sqlite3.Connection, hoje: date) -> str:
    """Só lê os arquivos da B3 que a coleta das 21h30 já guardou. Os FIIs têm fonte própria, na coleta."""
    if not universo.atualizar_precos(con, cotahist.PASTA_PRECOS, cotahist.PASTA_FIIS):
        raise RuntimeError("nenhum preço guardado pela coleta")
    ultimo = _pregoes(con).get("acao")
    if ultimo is None:
        raise RuntimeError("nenhum preço de ação guardado pela coleta")
    dias = cotahist.dias_uteis(date.fromisoformat(ultimo) + timedelta(days=1), hoje)
    if sum(tem_pregao(d) for d in dias) > mercado.carregar_periodos()["pregoes_sem_preco"]:
        raise RuntimeError(f"preços das ações parados em {ultimo[8:10]}/{ultimo[5:7]}")
    return ultimo


def _dividendos(con: sqlite3.Connection, hoje: date, da_carteira: Collection[str], buscar: Busca) -> str:
    """Primeiro os que já responderam um dia, do mais atrasado ao mais novo; depois os que nunca responderam.

    O Yahoo está fora com 10 falhas seguidas de quem já respondeu, ou nas 10 primeiras da noite. Código
    que nunca respondeu (BDR, código trocado) não conta: o problema é dele."""
    feitos = dict(con.execute("SELECT ticker, ultima_ok FROM lp_dividendos_busca").fetchall())
    faltam = sorted((p.ticker for p in universo.papeis(con, da_carteira) if feitos.get(p.ticker) != hoje.isoformat()),
                    key=lambda t: (t not in feitos, feitos.get(t, ""), t))
    seguidas, ok = 0, 0
    for ticker in faltam:
        if universo.atualizar_dividendos(con, [ticker], buscar)["ok"]:
            seguidas, ok = 0, ok + 1
        else:
            seguidas += ticker in feitos or not ok
        if seguidas == universo.FALHAS_SEGUIDAS_MAX:
            raise RuntimeError(f"{seguidas} falhas seguidas; {len(faltam) - ok} papéis sem resposta, busca interrompida")
        time.sleep(PAUSA_YAHOO)
    if faltam and not ok and hoje.isoformat() not in feitos.values():
        raise RuntimeError(f"nenhum dos {len(faltam)} papéis respondeu")
    return hoje.isoformat()


def _dividendos_b3(con: sqlite3.Connection, hoje: date, da_carteira: Collection[str], baixar: b3_dividendos.Baixar) -> str:
    """Só ações: os fundos não estão nessa lista."""
    acoes = [p.ticker for p in universo.papeis(con, da_carteira) if p.tipo != "fii"]
    dividendos.atualizar_da_b3(con, acoes, da_carteira, hoje, baixar)
    return hoje.isoformat()


def etapas_da_noite(con: sqlite3.Connection, hoje: date, da_carteira: Collection[str], internet: Rede) -> dict[str, Etapa]:
    recentes = (hoje.year - 1, hoje.year)

    def cadastro() -> str:
        _carregar(con, hoje, {a: ("fca",) for a in recentes}, lambda a, b: cvm.atualizar_cadastro(con, a, b), internet)
        return hoje.isoformat()

    def balancos() -> str:
        anos = {a: ("dfp", "itr") if a in recentes else ("dfp",) for a in range(PRIMEIRO_ANO, hoje.year + 1)}
        _carregar(con, hoje, anos, lambda a, b: cvm.atualizar_balancos(con, [a], b), internet)
        return _maior(con, "SELECT MAX(fim) FROM lp_balancos WHERE versao > 0 AND fim <= ?", hoje)

    def informes() -> str:
        _carregar(con, hoje, {a: ("fii",) for a in recentes}, lambda a, b: cvm.atualizar_fiis(con, [a], b), internet)
        return _fim_do_mes(_maior(con, "SELECT MAX(mes) FROM lp_fii_mes WHERE mes <= ?", hoje), hoje)

    def fatos() -> str:
        _carregar(con, hoje, {a: ("ipe",) for a in recentes}, lambda a, b: cvm.atualizar_fatos(con, a, b), internet)
        return _maior(con, "SELECT MAX(data) FROM lp_fatos WHERE data <= ?", hoje)

    etapas = {PRECOS: lambda: _precos(con, hoje), CADASTRO: cadastro, BALANCOS: balancos, INFORMES: informes,
              FATOS: fatos, DIVIDENDOS: lambda: _dividendos(con, hoje, da_carteira, internet.buscar)}
    if internet.baixar_b3:
        etapas[DIVIDENDOS_B3] = lambda: _dividendos_b3(con, hoje, da_carteira, internet.baixar_b3)
    return etapas


def _tentar(con: sqlite3.Connection, nome: str, etapa: Etapa, hoje: date) -> str | None:
    """Roda uma etapa e anota o resultado em lp_fontes. Devolve o erro, se houve."""
    inicio = time.time()
    try:
        ate = etapa()
        mercado.fonte_ok(con, nome, ate)
        log.info("%s: dados até %s (%.0f s)", nome, ate, time.time() - inicio)
        return None
    except Exception as e:
        con.rollback()
        erro = f"{type(e).__name__}: {e}"[:300]
        log.exception("%s: falhou", nome)
        try:
            mercado.fonte_falhou(con, nome, erro, hoje)
        except sqlite3.Error:
            log.exception("%s: nem a falha pôde ser anotada", nome)
        return erro


# ---------- selos ----------

def _pregoes(con: sqlite3.Connection) -> dict[str, str]:
    """O último pregão com preço guardado, de ações e de FIIs."""
    return dict(con.execute("SELECT tipo, MAX(data) FROM lp_mercado GROUP BY tipo").fetchall())


def _linha_do_selo(con: sqlite3.Connection, p: universo.Papel, hoje: date, pregao: str | None, limites: dict,
                   limites_ind: dict) -> tuple:
    ind = indicadores.calcular(con, p, hoje, limites_ind)
    s = selo.avaliar(ind, limites)
    dados = asdict(ind) | {"data_preco": p.data_preco, "pregao": pregao}
    return (hoje.isoformat(), p.ticker, p.nome, p.tipo, p.setor, s.nivel, s.nota,
            *(json.dumps(d, ensure_ascii=False) for d in ([asdict(i) for i in s.itens], s.alertas, dados)))


def gravar_selos(con: sqlite3.Connection, hoje: date, da_carteira: Collection[str]) -> int:
    """Selo de hoje de cada papel. O papel que dá erro fica com o selo anterior. Devolve quantos gravou."""
    limites, limites_ind = selo.carregar_limites(), indicadores.carregar_limites()
    papeis, pregoes = universo.papeis(con, da_carteira), _pregoes(con)
    linhas = []
    for p in papeis:
        try:
            pregao = pregoes.get("fii" if p.tipo == "fii" else "acao")
            linhas.append(_linha_do_selo(con, p, hoje, pregao, limites, limites_ind))
        except Exception:
            log.exception("%s: o selo não pôde ser calculado", p.ticker)
    if not linhas:
        raise RuntimeError(f"nenhum selo calculado ({len(papeis)} papéis)")
    with con:
        con.executemany(f"INSERT OR REPLACE INTO lp_selos ({COLUNAS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", linhas)
    log.info("Selos: %s", dict(Counter(linha[5] for linha in linhas)))
    return len(linhas)


def limpar_selos(con: sqlite3.Connection, hoje: date) -> int:
    """Dos selos com mais de 120 dias (config: dias_guardar_selos), deixa só o primeiro de cada mês de cada papel.

    O mais novo do papel nunca sai. Devolve quantos apagou."""
    limite = (hoje - timedelta(days=mercado.carregar_periodos()["dias_guardar_selos"])).isoformat()
    with con:
        apagados = con.execute(
            "DELETE FROM lp_selos WHERE rowid IN (SELECT s.rowid FROM lp_selos s WHERE s.data < ? "
            "AND EXISTS (SELECT 1 FROM lp_selos a WHERE a.ticker = s.ticker AND a.data < s.data "
            "            AND a.data >= substr(s.data, 1, 7)) "
            "AND EXISTS (SELECT 1 FROM lp_selos d WHERE d.ticker = s.ticker AND d.data > s.data))",
            (limite,)).rowcount
    log.info("Selos antigos apagados: %d", apagados)
    return apagados


def _nada_mudou(con: sqlite3.Connection) -> bool:
    """Já há selo feito com os preços do pregão mais novo."""
    ultimo = con.execute("SELECT MAX(json_extract(indicadores, '$.pregao')) FROM lp_selos "
                         "WHERE data = (SELECT MAX(data) FROM lp_selos)").fetchone()[0]
    return ultimo is not None and ultimo >= max(_pregoes(con).values(), default="")


def rodar(con: sqlite3.Connection, hoje: date, etapas: dict[str, Etapa] | None = None, *,
          da_carteira: Collection[str] = (), rede: Rede | None = None) -> dict:
    """Atualiza as fontes e grava os selos: {"ok": [etapas], "erros": {etapa: motivo}, "selos": quantos}.

    Com todas as fontes de fora caídas e sem pregão novo, o selo seria o mesmo com data de hoje:
    fica o anterior, com a data dele."""
    universo.criar_tabelas(con)
    if etapas is None:
        etapas = etapas_da_noite(con, hoje, da_carteira, rede or REDE)
    erros = {nome: erro for nome, etapa in etapas.items() if (erro := _tentar(con, nome, etapa, hoje))}
    feitos = 0

    def selos() -> str:
        nonlocal feitos
        feitos = gravar_selos(con, hoje, da_carteira)
        return hoje.isoformat()

    if all(nome in erros for nome in etapas if nome != PRECOS) and _nada_mudou(con):
        log.warning("Nenhuma fonte respondeu e não há pregão novo: ficam os selos anteriores")
    elif erro := _tentar(con, SELOS, selos, hoje):
        erros[SELOS] = erro
    try:
        limpar_selos(con, hoje)
    except Exception:                   # sobra espaço ocupado; os selos do dia já estão gravados
        con.rollback()
        log.exception("Os selos antigos não puderam ser apagados")
    return {"ok": [nome for nome in etapas if nome not in erros], "erros": erros, "selos": feitos}


# ---------- leitura (site, bot e análise) ----------

COLUNAS = "data, ticker, nome, tipo, setor, nivel, nota, itens, alertas, indicadores"


def _abrir(linha: sqlite3.Row) -> dict:
    return dict(linha) | {c: json.loads(linha[c]) for c in ("itens", "alertas", "indicadores")}


def _mais_novos(con: sqlite3.Connection, ate: str = "9999") -> list[dict]:
    """O selo mais novo de cada papel até o dia `ate`, em ordem de código."""
    return [_abrir(r) for r in con.execute(
        f"SELECT {COLUNAS} FROM lp_selos JOIN (SELECT ticker, MAX(data) AS data FROM lp_selos WHERE data <= ? "
        "GROUP BY ticker) USING (ticker, data) ORDER BY ticker", (ate,))]


def selo_atual(con: sqlite3.Connection, ticker: str) -> dict | None:
    linha = con.execute(f"SELECT {COLUNAS} FROM lp_selos WHERE ticker = ? ORDER BY data DESC LIMIT 1",
                        (ticker,)).fetchone()
    return _abrir(linha) if linha else None


def selos_do_dia(con: sqlite3.Connection, da_carteira: Collection[str] = ()) -> list[dict]:
    """O selo mais novo de cada papel, com a data dele.

    Quem parou de ser avaliado (pouca negociação) sai depois de alguns dias (config: dias_fora_da_lista), menos o que está na carteira.
    Os dias contam até a última rodada, e não até hoje: servidor desligado não esvazia a lista."""
    selos = _mais_novos(con)
    if not selos:
        return []
    ultima = date.fromisoformat(max(s["data"] for s in selos))
    limite = (ultima - timedelta(days=mercado.carregar_periodos()["dias_fora_da_lista"])).isoformat()
    return [s for s in selos if s["data"] >= limite or s["ticker"] in da_carteira]


def selos_de(con: sqlite3.Connection, dias_atras: int, hoje: date | None = None) -> list[dict]:
    """Os selos como estavam há pelo menos `dias_atras` dias, para dizer o que piorou."""
    hoje = hoje or datetime.now(FUSO).date()
    return _mais_novos(con, (hoje - timedelta(days=dias_atras)).isoformat())


# ---------- programa ----------

def papeis_da_carteira(con_pessoal: sqlite3.Connection) -> set[str]:
    return {p.ticker for p in carteira.calcular(con_pessoal) if p.tipo != "Renda fixa"}


def _tem_tabela(con: sqlite3.Connection, nome: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (nome,)).fetchone() is not None


def papeis_da_lista(con_pessoal: sqlite3.Connection) -> set[str]:
    """Os papéis do relatório mais novo, que vale até sair o próximo, e os que o Brendon marcou naquele mês
    para comprar ou acompanhar, menos os que ele marcou como "não quero". Vazio sem relatório.

    O que ele tem na carteira é acompanhado à parte, por `papeis_da_carteira`, qualquer que seja a decisão."""
    if not _tem_tabela(con_pessoal, "lp_relatorios"):
        return set()
    relatorio = con_pessoal.execute("SELECT mes, dados FROM lp_relatorios ORDER BY mes DESC LIMIT 1").fetchone()
    if not relatorio:
        return set()
    papeis = set(json.loads(relatorio["dados"])["papeis"])
    if _tem_tabela(con_pessoal, "lp_decisoes"):
        for ticker, decisao in con_pessoal.execute("SELECT ticker, decisao FROM lp_decisoes WHERE mes = ?",
                                                   (relatorio["mes"],)):
            if decisao == "nao_quero":
                papeis.discard(ticker)
            elif decisao in ("comprar", "acompanhar"):
                papeis.add(ticker)
    return papeis


def _ler_pessoal(o_que: str, ler: Callable[[sqlite3.Connection], set[str]]) -> set[str] | None:
    """None se não deu para ler."""
    try:
        con = pessoal_db.conectar()
        try:
            return ler(con)
        finally:
            con.close()
    except Exception:
        log.exception("%s: não deu para ler", o_que)
        return None


def _avisar(con: sqlite3.Connection, hoje: date, da_carteira: set[str] | None, da_lista: set[str]) -> None:
    con_pessoal = pessoal_db.conectar()
    try:
        avisos_mes.enviar_do_dia(con, con_pessoal, hoje, da_carteira, da_lista, avisos.enviar)
        vigia.completou(con_pessoal, hoje)
    finally:
        con_pessoal.close()


def main() -> int:
    """Devolve 0 se leu a carteira e a lista, gravou os selos e conferiu os avisos. Fonte fora do ar não é
    erro do programa."""
    configurar_logs("longo_prazo.log")
    carregar_env()                      # o token do Telegram, para os avisos
    hoje = datetime.now(FUSO).date()
    da_carteira = _ler_pessoal("Carteira", lambda c: papeis_da_carteira(c))
    da_lista = _ler_pessoal("Lista do mês", lambda c: papeis_da_lista(c))
    con = None
    try:
        if ruim := vigia.config_ruim():     # quem avisa é o ciclo, de dia
            log.error("A rotina não rodou. %s", ruim)
            return 1
        con = mercado.conectar()
        resumo = rodar(con, hoje, da_carteira=(da_carteira or set()) | (da_lista or set()))
        log.info("Rotina: %d selos; falhou: %s", resumo["selos"], ", ".join(resumo["erros"]) or "nada")
        _avisar(con, hoje, da_carteira, da_lista or set())
        ia.resumir_fatos(con, hoje, (da_carteira or set()) | (da_lista or set()))      # por último: não atrasa nada
        return 1 if SELOS in resumo["erros"] or da_carteira is None or da_lista is None else 0
    except Exception:
        log.exception("A rotina do longo prazo falhou")
        return 1
    finally:
        if con is not None:
            con.close()


if __name__ == "__main__":
    raise SystemExit(main())
