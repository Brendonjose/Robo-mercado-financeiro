"""Cotação atual dos ativos da carteira (cache na tabela inv_cotacoes).

Fonte: Yahoo Finance (via yfinance, código com .SA). Não oficial, mas serve para acompanhar
a carteira de longo prazo. Se a busca falhar, a última cotação fica guardada e a falha é
anotada (a página mostra a data da cotação para você saber se está velha).

Renda fixa não tem cotação na bolsa: o valor é informado à mão (definir_manual).

Rodar à mão:  python -m cerebro.investimentos.cotacoes
"""

from __future__ import annotations

import logging
from typing import Callable

from cerebro.investimentos import banco, carteira

log = logging.getLogger("investimentos.cotacoes")

# busca(tickers) -> {ticker: (data ISO, preço em reais)}; quem faltar no dicionário falhou
Busca = Callable[[list[str]], dict[str, tuple[str, float]]]


def buscar_yahoo(tickers: list[str]) -> dict[str, tuple[str, float]]:
    import yfinance as yf
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    saida: dict[str, tuple[str, float]] = {}
    for t in tickers:
        try:
            h = yf.Ticker(f"{t}.SA").history(period="10d", auto_adjust=False)
            h = h.dropna(subset=["Close"])
            if h.empty:
                continue
            saida[t] = (h.index[-1].strftime("%Y-%m-%d"), float(h["Close"].iloc[-1]))
        except Exception as e:      # yfinance levanta vários tipos de erro
            log.warning("Cotação %s falhou: %s", t, e)
    return saida


def atualizar_cotacoes(con=None, buscar: Busca | None = None) -> dict:
    """Atualiza a cotação de todos os ativos com posição aberta (menos renda fixa).

    Devolve {"ok": [tickers], "falhou": [tickers]}."""
    from comum import pessoal_db
    fechar = con is None
    con = con or pessoal_db.conectar()
    try:
        banco.criar_tabelas(con)
        tickers = [p.ticker for p in carteira.calcular(con) if p.tipo != "Renda fixa"]
        achados = (buscar or buscar_yahoo)(tickers) if tickers else {}
        agora = banco.agora()
        ok, falhou = [], []
        for t in tickers:
            if t in achados and achados[t][1] > 0:
                data, preco = achados[t]
                con.execute("INSERT INTO inv_cotacoes (ticker, data, preco, fonte, tentativa_em, erro) "
                            "VALUES (?, ?, ?, 'yahoo', ?, NULL) ON CONFLICT(ticker) DO UPDATE SET "
                            "data = excluded.data, preco = excluded.preco, fonte = excluded.fonte, "
                            "tentativa_em = excluded.tentativa_em, erro = NULL",
                            (t, data, round(preco * 100), agora))
                ok.append(t)
            else:
                con.execute("INSERT INTO inv_cotacoes (ticker, tentativa_em, erro) VALUES (?, ?, ?) "
                            "ON CONFLICT(ticker) DO UPDATE SET tentativa_em = excluded.tentativa_em, "
                            "erro = excluded.erro", (t, agora, "sem cotação na última busca"))
                falhou.append(t)
        con.commit()
        return {"ok": ok, "falhou": falhou}
    finally:
        if fechar:
            con.close()


def definir_manual(con, ticker: str, preco: int, data: str | None = None) -> None:
    """Valor por unidade informado à mão (renda fixa/Tesouro ou correção)."""
    banco.criar_tabelas(con)
    if preco <= 0:
        raise banco.ErroCampo("valor", "o valor precisa ser maior que zero")
    banco.conferir_valor(preco, "valor", "o valor")
    data = data or banco.agora()[:10]
    con.execute("INSERT INTO inv_cotacoes (ticker, data, preco, fonte, tentativa_em, erro) "
                "VALUES (?, ?, ?, 'manual', ?, NULL) ON CONFLICT(ticker) DO UPDATE SET data = excluded.data, "
                "preco = excluded.preco, fonte = 'manual', tentativa_em = excluded.tentativa_em, erro = NULL",
                (ticker, data, preco, banco.agora()))
    con.commit()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    r = atualizar_cotacoes()
    print(f"Cotações atualizadas: {len(r['ok'])}. Sem cotação: {len(r['falhou'])} {' '.join(r['falhou'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
