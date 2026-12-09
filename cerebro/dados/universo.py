"""Universo de ações de cada mês, sem viés de sobrevivência.

Para cada mês, escolhe as N ações mais negociadas (mediana do volume
financeiro diário) usando SÓ os dados do mês anterior. Assim o backtest
nunca usa informação do futuro e inclui empresas que depois sumiram da bolsa.
"""

from __future__ import annotations

import pandas as pd

from comum.config import RAIZ

ARQUIVO = RAIZ / "data" / "precos" / "universo.parquet"


def calcular(precos: pd.DataFrame, n: int = 100, min_presenca: float = 0.8) -> pd.DataFrame:
    """precos: colunas data, ticker, isin, volume.

    Devolve: mes (1º dia do mês de uso), ticker, isin, posicao, volume_mediano.
    min_presenca: a ação precisa ter negociado em pelo menos 80% dos pregões do mês base.
    """
    df = precos[["data", "ticker", "isin", "volume"]].copy()
    df["mes_base"] = df["data"].dt.to_period("M")
    pregoes = df.groupby("mes_base")["data"].nunique()

    est = (df.groupby(["mes_base", "ticker"])
             .agg(isin=("isin", "last"), dias=("data", "nunique"), volume_mediano=("volume", "median"))
             .reset_index())
    est = est[est["dias"] >= est["mes_base"].map(pregoes) * min_presenca]
    est = est.sort_values(["mes_base", "volume_mediano"], ascending=[True, False])
    est["posicao"] = est.groupby("mes_base").cumcount() + 1
    est = est[est["posicao"] <= n]

    est["mes"] = (est["mes_base"] + 1).dt.to_timestamp()   # usado no mês SEGUINTE
    return est[["mes", "ticker", "isin", "posicao", "volume_mediano"]].reset_index(drop=True)


def salvar(universo: pd.DataFrame) -> None:
    ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    universo.to_parquet(ARQUIVO, index=False)


def carregar() -> pd.DataFrame:
    return pd.read_parquet(ARQUIVO)
