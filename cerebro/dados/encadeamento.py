"""Liga tickers antigos e novos da mesma empresa (ex.: BVMF3 -> B3SA3).

No Brasil o ISIN muda junto com o ticker, então a ligação é feita pela
continuidade: o código antigo para num pregão e o novo começa no pregão
seguinte, com a mesma classe (3, 4, 11...) e preço parecido.
"""

from __future__ import annotations

import re

import pandas as pd

TOLERANCIA_PRECO = 0.10   # preço de abertura do novo até 10% diferente do último fechamento


def classe(ticker: str) -> str:
    """Parte numérica final do ticker: PETR4 -> '4', TAEE11 -> '11'."""
    m = re.search(r"(\d+)[A-Z]?$", ticker)
    return m.group(1) if m else ""


def encontrar_trocas(precos: pd.DataFrame) -> pd.DataFrame:
    """Devolve as trocas de ticker detectadas: antigo, novo, data, variacao_preco."""
    calendario = sorted(precos["data"].unique())
    proximo = dict(zip(calendario[:-1], calendario[1:]))
    ultimo_pregao = calendario[-1]

    p = precos.sort_values("data")
    info = p.groupby("ticker").agg(inicio=("data", "first"), fim=("data", "last"),
                                   abertura_ini=("abertura", "first"),
                                   fechamento_fim=("fechamento", "last"))
    info["classe"] = [classe(t) for t in info.index]
    por_inicio = info.reset_index().groupby("inicio")

    trocas = []
    for antigo, a in info[info["fim"] < ultimo_pregao].iterrows():
        dia_seguinte = proximo.get(a["fim"])
        if dia_seguinte is None or dia_seguinte not in por_inicio.groups:
            continue
        cand = por_inicio.get_group(dia_seguinte)
        cand = cand[(cand["classe"] == a["classe"]) & (cand["ticker"] != antigo)].copy()
        if cand.empty or a["fechamento_fim"] <= 0:
            continue
        cand["variacao"] = (cand["abertura_ini"] / a["fechamento_fim"] - 1).abs()
        cand = cand[cand["variacao"] <= TOLERANCIA_PRECO].sort_values("variacao")
        if len(cand) == 1 or (len(cand) > 1 and cand["variacao"].iloc[1] > 2 * cand["variacao"].iloc[0] + 0.01):
            novo = cand.iloc[0]
            trocas.append({"antigo": antigo, "novo": novo["ticker"],
                           "data": dia_seguinte, "variacao_preco": round(novo["variacao"], 4)})
    df = pd.DataFrame(trocas, columns=["antigo", "novo", "data", "variacao_preco"])
    # fusão (dois antigos -> um novo): só o de preço mais próximo herda o histórico
    df = df.sort_values("variacao_preco").drop_duplicates("novo", keep="first")
    return df.sort_values("data").reset_index(drop=True)


def mapa_atual(trocas: pd.DataFrame) -> dict[str, str]:
    """ticker de qualquer época -> ticker mais recente da mesma empresa."""
    seguinte = dict(zip(trocas["antigo"], trocas["novo"]))
    mapa = {}
    for t in seguinte:
        atual, vistos = t, set()
        while atual in seguinte and atual not in vistos:
            vistos.add(atual)
            atual = seguinte[atual]
        mapa[t] = atual
    return mapa


def adicionar_ativo(precos: pd.DataFrame, trocas: pd.DataFrame) -> pd.DataFrame:
    """Acrescenta a coluna 'ativo' (ticker atual da empresa) a cada linha."""
    mapa = mapa_atual(trocas)
    precos = precos.copy()
    precos["ativo"] = precos["ticker"].map(lambda t: mapa.get(t, t))
    return precos
