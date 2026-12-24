"""Preço de fechamento de cada dia e dividendos por cota (tabelas inv_precos_dia e inv_eventos_cota).

Fonte: Yahoo Finance (via yfinance, código com .SA). O fechamento do Yahoo vem corrigido por
desdobramento, mas as cotas lançadas na carteira são as da época: a correção é desfeita antes de
gravar. O dividendo por cota fica como o Yahoo manda (na cota de hoje), porque a previsão
multiplica pelas cotas de hoje.

A primeira busca vem desde a primeira compra do ativo; as seguintes, só o final. Se aparecer um
desdobramento novo, busca tudo de novo. Se a busca falhar, o que já estava gravado continua.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Callable

from cerebro.investimentos import banco

log = logging.getLogger("investimentos.historico")

FOLGA_INICIO = 10        # dias antes da primeira compra (para haver preço anterior a ela)
SOBREPOSICAO = 30        # dias rebuscados a cada rodada (correções e atrasos do Yahoo)
DIAS_DIVIDENDOS = 400    # a previsão precisa de 12 meses, mesmo para ativo comprado ontem

# busca(ticker, desde ISO) -> {"precos": [(data, close)], "dividendos": [(data, v)],
#                              "desdobramentos": [(data, fator)]}
Busca = Callable[[str, str], dict]


def buscar_yahoo(ticker: str, desde: str) -> dict:
    import yfinance as yf
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    h = yf.Ticker(f"{ticker}.SA").history(start=desde, auto_adjust=False, actions=True)

    def coluna(nome: str) -> list[tuple[str, float]]:
        if h.empty or nome not in h:
            return []
        serie = h[nome].dropna()
        return [(d.strftime("%Y-%m-%d"), float(v)) for d, v in serie[serie > 0].items()]

    return {"precos": coluna("Close"), "dividendos": coluna("Dividends"),
            "desdobramentos": coluna("Stock Splits")}


def preco_da_epoca(precos: list[tuple[str, float]],
                   desdobramentos: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Desfaz a correção do Yahoo: multiplica cada fechamento pelos fatores com data posterior."""
    saida = []
    for dia, preco in precos:
        for quando, fator in desdobramentos:
            if quando > dia:
                preco *= fator
        saida.append((dia, round(preco, 4)))
    return saida


def _mais_dias(dia: str, n: int) -> str:
    return (date.fromisoformat(dia) + timedelta(days=n)).isoformat()


def _atualizar_ativo(con, ticker: str, primeira_compra: str, buscar: Busca) -> None:
    hoje = banco.agora()[:10]
    primeira_compra = max(primeira_compra, banco.DATA_MINIMA)       # ano digitado errado
    alvo = min(_mais_dias(primeira_compra, -FOLGA_INICIO), _mais_dias(hoje, -DIAS_DIVIDENDOS))
    inicio, fim = con.execute("SELECT MIN(data), MAX(data) FROM inv_precos_dia WHERE ticker = ?",
                              (ticker,)).fetchone()
    primeiro_evento = con.execute("SELECT MIN(data) FROM inv_eventos_cota WHERE ticker = ?",
                                  (ticker,)).fetchone()[0]
    tudo = min(d for d in (alvo, inicio, primeiro_evento) if d)
    # sem nada gravado, ou apareceu uma compra mais antiga que o histórico (importação)
    completo = inicio is None or inicio > _mais_dias(alvo, FOLGA_INICIO + 5)
    r = buscar(ticker, tudo if completo else _mais_dias(fim, -SOBREPOSICAO))
    if not completo:
        conhecidos = {linha[0] for linha in con.execute(
            "SELECT data FROM inv_eventos_cota WHERE ticker = ? AND tipo = 'desdobramento'", (ticker,))}
        if any(d not in conhecidos for d, _ in r["desdobramentos"]):
            r = buscar(ticker, tudo)
    if not r["precos"]:
        raise ValueError("o Yahoo não devolveu preços")

    with con:       # grava tudo do ativo ou nada
        con.executemany(
            "INSERT OR REPLACE INTO inv_precos_dia (ticker, data, fechamento) VALUES (?, ?, ?)",
            [(ticker, d, v) for d, v in preco_da_epoca(r["precos"], r["desdobramentos"])])
        con.executemany(
            "INSERT OR REPLACE INTO inv_eventos_cota (ticker, data, tipo, valor) VALUES (?, ?, ?, ?)",
            [(ticker, d, "dividendo", v) for d, v in r["dividendos"]]
            + [(ticker, d, "desdobramento", v) for d, v in r["desdobramentos"]])


def atualizar(con, buscar: Busca | None = None, so: set[str] | None = None) -> dict:
    """Atualiza o histórico de todos os ativos já comprados (inclusive os vendidos, que entram
    na evolução); renda fixa não tem preço na bolsa. `so`: apenas estes. Devolve {"ok": n, "falhas": [tickers]}."""
    banco.criar_tabelas(con)
    ativos = con.execute(
        "SELECT o.ticker, MIN(o.data) FROM inv_operacoes o LEFT JOIN inv_ativos a USING (ticker) "
        "WHERE COALESCE(a.tipo, '') <> 'Renda fixa' GROUP BY o.ticker ORDER BY o.ticker").fetchall()
    ok, falhas = 0, []
    for ticker, primeira_compra in ativos:
        if so is not None and ticker not in so:
            continue
        try:
            _atualizar_ativo(con, ticker, primeira_compra, buscar or buscar_yahoo)
            ok += 1
        except Exception as e:      # rede e yfinance levantam vários tipos de erro
            log.warning("Histórico de %s falhou: %s", ticker, e)
            falhas.append(ticker)
    return {"ok": ok, "falhas": falhas}
