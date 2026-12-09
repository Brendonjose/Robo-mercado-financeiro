"""Yahoo Finance (via yfinance): proventos, desdobramentos e índice Ibovespa.

É fonte NÃO oficial: usamos só como reserva e para calcular o ajuste de
proventos. O preço oficial continua sendo o da B3.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import pandas as pd

from comum.config import RAIZ

log = logging.getLogger("coleta.yahoo")
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

PASTA_YAHOO = RAIZ / "data" / "precos" / "yahoo"
ARQ_IBOV = RAIZ / "data" / "macro" / "ibovespa.parquet"
INICIO = "2009-12-01"


def historico(simbolo: str, tentativas: int = 3) -> pd.DataFrame:
    """Histórico diário bruto do Yahoo. DataFrame vazio se o símbolo não existir."""
    import yfinance as yf

    espera = 2.0
    for n in range(1, tentativas + 1):
        try:
            h = yf.Ticker(simbolo).history(start=INICIO, auto_adjust=False,
                                           actions=True, repair=False)
            break
        except Exception as e:  # yfinance levanta vários tipos de erro
            log.warning("Yahoo %s falhou (tentativa %d/%d): %s", simbolo, n, tentativas, e)
            if n == tentativas:
                raise
            time.sleep(espera)
            espera *= 2
    if h is None or h.empty:
        return pd.DataFrame(columns=["data", "fechamento_yahoo", "fechamento_ajustado_yahoo", "desdobramento"])
    h = h.reset_index()
    return pd.DataFrame({
        "data": pd.to_datetime(h["Date"]).dt.tz_localize(None).dt.normalize(),
        "fechamento_yahoo": h["Close"].astype(float),
        "fechamento_ajustado_yahoo": h["Adj Close"].astype(float),
        "desdobramento": h["Stock Splits"].astype(float),
    })


def atualizar_acoes(tickers: list[str], pasta: Path = PASTA_YAHOO, pausa: float = 0.3) -> dict:
    """Baixa o histórico de cada ticker (código atual da empresa) e guarda em disco."""
    pasta.mkdir(parents=True, exist_ok=True)
    resumo = {"ok": 0, "sem_dados": [], "erro": []}
    for i, t in enumerate(tickers, 1):
        try:
            h = historico(f"{t}.SA")
        except Exception as e:
            resumo["erro"].append(t)
            log.warning("Yahoo %s: erro %s", t, e)
            continue
        if h.empty:
            resumo["sem_dados"].append(t)
        else:
            h.to_parquet(pasta / f"{t}.parquet", index=False)
            resumo["ok"] += 1
        if i % 25 == 0:
            log.info("Yahoo: %d/%d tickers", i, len(tickers))
        time.sleep(pausa)
    return resumo


def carregar_acao(ticker: str, pasta: Path = PASTA_YAHOO) -> pd.DataFrame | None:
    arq = pasta / f"{ticker}.parquet"
    return pd.read_parquet(arq) if arq.exists() else None


def atualizar_ibovespa(arquivo: Path = ARQ_IBOV) -> dict:
    h = historico("^BVSP")
    if h.empty:
        raise RuntimeError("Yahoo não devolveu o índice Ibovespa")
    df = h[["data", "fechamento_yahoo"]].rename(columns={"fechamento_yahoo": "ibovespa"})
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(arquivo, index=False)
    return {"linhas": len(df), "ultima_data": str(df["data"].max().date())}
