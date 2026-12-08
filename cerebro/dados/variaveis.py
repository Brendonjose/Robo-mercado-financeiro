"""Variáveis (features) e rótulos para as estratégias de swing.

Regra de ouro: a variável da linha do dia t só usa informação conhecida no
FECHAMENTO de t. O rótulo olha para frente (t+1 em diante) e só serve para
treinar; nunca entra como variável.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from comum.config import RAIZ
from cerebro.dados.precos import carregar_ajustados
from cerebro.dados.universo import ARQUIVO as ARQ_UNIVERSO

PASTA_MACRO = RAIZ / "data" / "macro"
SALTO_SUSPEITO = 0.40

COLUNAS_MODELO = [
    "ret_1", "ret_5", "ret_20", "ret_60", "dist_mm20", "dist_mm50", "dist_mm200",
    "ifr2", "ifr14", "atr_pct", "vol_20", "vol_rel", "pos_canal_20",
    "ibov_ret_20", "ibov_dist_mm200",
]
# versão 2: força relativa ao Ibovespa, distância das máximas, gap e tendência de volume/volatilidade
COLUNAS_EXTRA = ["forca_rel_20", "forca_rel_60", "dist_max_60", "dist_max_250", "gap",
                 "vol_rel_5_60", "atr_tendencia", "ibov_ret_5"]
COLUNAS_V2 = COLUNAS_MODELO + COLUNAS_EXTRA


def ifr(fechamento: pd.Series, n: int) -> pd.Series:
    """Índice de Força Relativa (IFR/RSI) de Wilder, de 0 a 100."""
    d = fechamento.diff()
    alta = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    baixa = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    valor = 100 - 100 / (1 + alta / baixa.replace(0, np.nan))
    return valor.mask((baixa == 0) & (alta > 0), 100.0)


def _por_ativo(g: pd.DataFrame) -> pd.DataFrame:
    f, mx, mn = g["fechamento"], g["maxima"], g["minima"]
    anterior = f.shift(1)
    faixa = pd.concat([mx - mn, (mx - anterior).abs(), (mn - anterior).abs()], axis=1).max(axis=1)
    out = pd.DataFrame(index=g.index)
    for n in (1, 5, 20, 60):
        out[f"ret_{n}"] = f / f.shift(n) - 1
    for n in (20, 50, 200):
        out[f"mm{n}"] = f.rolling(n, min_periods=n).mean()
        out[f"dist_mm{n}"] = f / out[f"mm{n}"] - 1
    out["ifr2"] = ifr(f, 2)
    out["ifr14"] = ifr(f, 14)
    out["atr"] = faixa.rolling(14, min_periods=14).mean()
    out["atr_pct"] = out["atr"] / f
    out["vol_20"] = out["ret_1"].rolling(20, min_periods=20).std()
    out["vol_rel"] = g["volume"] / g["volume"].rolling(20, min_periods=20).mean()
    alto, baixo = mx.rolling(20, min_periods=20).max(), mn.rolling(20, min_periods=20).min()
    out["pos_canal_20"] = (f - baixo) / (alto - baixo).replace(0, np.nan)
    out["max_2"] = mx.rolling(2, min_periods=2).max()
    out["dist_max_60"] = f / mx.rolling(60, min_periods=60).max() - 1
    out["dist_max_250"] = f / mx.rolling(250, min_periods=250).max() - 1
    out["gap"] = g["abertura"] / anterior - 1
    vol = g["volume"]
    out["vol_rel_5_60"] = vol.rolling(5, min_periods=5).mean() / vol.rolling(60, min_periods=60).mean()
    out["atr_tendencia"] = out["atr"] / out["atr"].shift(20) - 1
    out["salto"] = out["ret_1"].abs() > SALTO_SUSPEITO
    return out


def _ibovespa() -> pd.DataFrame:
    ib = pd.read_parquet(PASTA_MACRO / "ibovespa.parquet").sort_values("data")
    x = ib["ibovespa"]
    return pd.DataFrame({"data": ib["data"], "ibov_ret_5": x / x.shift(5) - 1, "ibov_ret_20": x / x.shift(20) - 1,
                         "ibov_ret_60": x / x.shift(60) - 1,
                         "ibov_dist_mm200": x / x.rolling(200, min_periods=200).mean() - 1})


def calcular(precos: pd.DataFrame, universo: pd.DataFrame | None = None,
             ibov: pd.DataFrame | None = None) -> pd.DataFrame:
    """Uma linha por (data, ativo) com preços, variáveis e a marca 'no_universo'."""
    p = precos.sort_values(["ativo", "data"]).reset_index(drop=True)
    v = p.groupby("ativo", group_keys=False)[["abertura", "fechamento", "maxima", "minima", "volume"]].apply(_por_ativo)
    df = pd.concat([p, v], axis=1)
    if ibov is not None:
        df = df.merge(ibov, on="data", how="left")
        cols_ib = [c for c in ibov.columns if c != "data"]
        df[cols_ib] = df.groupby("ativo")[cols_ib].ffill()
        if "ibov_ret_60" in df:
            df["forca_rel_20"] = df["ret_20"] - df["ibov_ret_20"]
            df["forca_rel_60"] = df["ret_60"] - df["ibov_ret_60"]
    if universo is not None:
        # universo do mês M foi definido com dados do mês anterior: sem olhar o futuro
        u = universo.assign(chave=universo["mes"].dt.to_period("M"))[["chave", "ativo"]].drop_duplicates()
        df["chave"] = df["data"].dt.to_period("M")
        df = df.merge(u.assign(no_universo=True), on=["chave", "ativo"], how="left").drop(columns="chave")
        df["no_universo"] = df["no_universo"].fillna(False).astype(bool)
    else:
        df["no_universo"] = True
    return df.sort_values(["data", "ativo"]).reset_index(drop=True)


def rotular(df: pd.DataFrame, stop_atr: float = 2.0, alvo_atr: float = 3.0, horizonte: int = 10) -> pd.Series:
    """Rótulo de 'tripla barreira': comprando na abertura de t+1, o alvo
    (entrada + alvo_atr x ATR) é atingido antes do stop (entrada - stop_atr x ATR)
    em até `horizonte` pregões? 1 = sim, 0 = não (stop, ou o prazo acabou).
    Stop e alvo no mesmo dia contam como stop (conservador). NaN quando o
    futuro ainda não aconteceu."""
    rotulo = pd.Series(np.nan, index=df.index)
    for _, g in df.groupby("ativo"):
        ab, mx, mn, atr = (g[c].to_numpy(float) for c in ["abertura", "maxima", "minima", "atr"])
        n = len(g)
        res = np.full(n, np.nan)
        for t in range(n - 1):
            if np.isnan(atr[t]) or t + horizonte >= n:
                continue
            entrada = ab[t + 1]
            stop, alvo = entrada - stop_atr * atr[t], entrada + alvo_atr * atr[t]
            r = 0.0
            for k in range(t + 1, t + 1 + horizonte):
                if mn[k] <= stop:
                    break
                if mx[k] >= alvo:
                    r = 1.0
                    break
            res[t] = r
        rotulo.loc[g.index] = res
    return rotulo


def carregar_tudo() -> pd.DataFrame:
    """Lê preços ajustados, universo e Ibovespa e devolve a tabela de variáveis."""
    return calcular(carregar_ajustados(), pd.read_parquet(ARQ_UNIVERSO), _ibovespa())
