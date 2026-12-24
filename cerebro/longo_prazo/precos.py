"""Preço de fechamento de um papel, para a página da empresa: os últimos 12 meses e o fim de cada ano.

Lê só o papel pedido dos arquivos guardados da B3 (um por ano), para caber no servidor pequeno.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import date

from cerebro.coleta import cotahist
from cerebro.longo_prazo.metas import um_ano_antes


def _na_cota_de_hoje(con: sqlite3.Connection, ticker: str, linhas: dict[str, float], hoje: date) -> dict[str, float]:
    """Preço de antes de um desdobramento é dividido pelo fator."""
    fatores = con.execute("SELECT data, fator FROM lp_desdobramentos WHERE ticker = ? AND data <= ?",
                          (ticker, hoje.isoformat())).fetchall()

    def ajustar(dia: str, preco: float) -> float:
        for quando, fator in fatores:
            if quando > dia and fator:
                preco /= fator
        return preco
    return {d: ajustar(d, v) for d, v in sorted(linhas.items())}


def fechamentos(con: sqlite3.Connection, ticker: str, hoje: date) -> list[tuple[str, float]]:
    """[(dia, reais)] dos últimos 12 meses, na cota de hoje. Vazio = sem dado."""
    inicio = um_ano_antes(hoje)
    linhas = {d: v for d, v in cotahist.fechamentos(ticker, range(int(inicio[:4]), hoje.year + 1)).items() if inicio < d <= hoje.isoformat()}
    return list(_na_cota_de_hoje(con, ticker, linhas, hoje).items())


def no_fim_do_ano(con: sqlite3.Connection, ticker: str, anos: Iterable[int], hoje: date) -> dict[int, float]:
    """{ano: fechamento do último pregão, na cota de hoje}. Só entra quem negociou em dezembro: preço de antes
    não é o do fim do ano."""
    linhas = {d: v for d, v in cotahist.fechamentos(ticker, anos).items() if d[5:7] == "12"}
    return {int(d[:4]): v for d, v in _na_cota_de_hoje(con, ticker, linhas, hoje).items()}      # o último dia vence
