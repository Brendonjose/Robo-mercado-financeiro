"""Preço de fechamento de um papel nos últimos 12 meses, para o gráfico da página da empresa.

Lê só o papel pedido dos arquivos guardados da B3 (um por ano), para caber no servidor pequeno.
"""

from __future__ import annotations

import sqlite3
from datetime import date

import pandas as pd

from cerebro.coleta import cotahist
from cerebro.longo_prazo.metas import um_ano_antes


def fechamentos(con: sqlite3.Connection, ticker: str, hoje: date) -> list[tuple[str, float]]:
    """[(dia, reais)] na cota de hoje: preço de antes de um desdobramento é dividido pelo fator. Vazio = sem dado."""
    inicio = um_ano_antes(hoje)
    linhas: dict[str, float] = {}
    for pasta in (cotahist.PASTA_PRECOS, cotahist.PASTA_FIIS):
        for ano in range(int(inicio[:4]), hoje.year + 1):
            arquivo = cotahist.caminho_ano(ano, pasta)
            if not arquivo.exists():
                continue
            df = pd.read_parquet(arquivo, columns=["data", "fechamento"], filters=[("ticker", "==", ticker)])
            linhas |= {d.date().isoformat(): float(v) for d, v in zip(df["data"], df["fechamento"])}
        if linhas:
            break
    fatores = con.execute("SELECT data, fator FROM lp_desdobramentos WHERE ticker = ? AND data <= ?",
                          (ticker, hoje.isoformat())).fetchall()

    def na_cota_de_hoje(dia: str, preco: float) -> float:
        for quando, fator in fatores:
            if quando > dia and fator:
                preco /= fator
        return preco
    return [(d, na_cota_de_hoje(d, v)) for d, v in sorted(linhas.items()) if inicio < d <= hoje.isoformat()]
