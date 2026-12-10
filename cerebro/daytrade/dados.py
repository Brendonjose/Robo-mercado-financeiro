"""Dados intradiários do MT5 para o estudo de day trade (barras de 5 ou 15 minutos).

O que este módulo resolve:
- Os preços do MT5 vêm AJUSTADOS por proventos (como o nosso histórico diário). Para custos e
  tamanho de lote precisamos do preço NEGOCIADO de verdade: o fator vem do histórico oficial da B3
  (fechamento bruto / fechamento do MT5, mediana móvel para não pegar ruído).
- O horário do pregão muda com o horário de verão dos EUA: termina 16h55 em parte do ano e 17h55
  na outra. O fim do pregão de cada dia é descoberto pelos próprios dados (última barra regular).
- Barras depois do fim do pregão (leilão de fechamento, after-market) são descartadas.
- O campo "spread" do MT5 é o MENOR spread visto na barra e não é confiável para custo: o
  simulador usa um spread estimado (configurável), com no mínimo 1 centavo.

Horário: o do servidor da Rico, que é o de Brasília.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from comum.config import RAIZ

PASTA = RAIZ / "data" / "intradiario"
PRECOS_B3 = RAIZ / "data" / "precos" / "acoes_ajustadas.parquet"
INDICES = {"WIN_N", "WDO_N", "WIN_", "WDO_"}          # contínuos de futuros: só contexto


def ativos_disponiveis(tempo: str = "M5", pasta: Path = PASTA) -> list[str]:
    return sorted(p.stem for p in (pasta / tempo).glob("*.parquet") if p.stem not in INDICES)


ULTIMA_BARRA_MAX = 17 * 60 + 55         # nada depois de 17h55 é pregão contínuo (leilão/after)


def fim_do_pregao(barras: pd.DataFrame) -> pd.Series:
    """Início da última barra regular de cada dia, pelo MERCADO todo (moda entre os ativos).

    Assim um ativo com barras faltando não "encerra" o pregão cedo. O leilão de fechamento
    (ex.: barra das 18h05) fica fora pelo limite de 17h55.
    """
    b = barras[barras["minuto"] <= ULTIMA_BARRA_MAX - 5]
    ultimo = b.groupby(["dia", "ativo"])["minuto"].max()
    return ultimo.groupby(level="dia").agg(lambda x: x.mode().max())


def carregar_ativo(ativo: str, tempo: str = "M5", pasta: Path = PASTA) -> pd.DataFrame:
    d = pd.read_parquet(pasta / tempo / f"{ativo}.parquet")
    d = d.rename(columns={"open": "abertura", "high": "maxima", "low": "minima", "close": "fechamento",
                          "real_volume": "volume", "tick_volume": "negocios"})
    d["time"] = pd.to_datetime(d["time"])
    d = d.sort_values("time").drop_duplicates("time", keep="last")
    d["dia"] = d["time"].dt.normalize()
    d["minuto"] = d["time"].dt.hour * 60 + d["time"].dt.minute
    d = d[(d["minuto"] >= 600) & (d["volume"] > 0) & (d["maxima"] >= d["minima"]) & (d["abertura"] > 0)]
    d["ativo"] = ativo
    return d.reset_index(drop=True)


def fator_bruto(ativo: str, fech_dia_mt5: pd.Series, precos_b3: pd.DataFrame | None = None) -> pd.Series:
    """Fator para converter preço do MT5 (ajustado) em preço negociado: bruto = mt5 x fator.

    Mediana móvel de 15 pregões da razão (fechamento bruto da B3 / último preço do MT5 no dia).
    Sem dado da B3: fator 1 (preço do MT5 tomado como o negociado).
    """
    if precos_b3 is None:
        precos_b3 = pd.read_parquet(PRECOS_B3, columns=["data", "ativo", "fechamento_bruto"])
    b = precos_b3[precos_b3["ativo"] == ativo].set_index("data")["fechamento_bruto"]
    b.index = pd.to_datetime(b.index)
    r = (b.reindex(fech_dia_mt5.index) / fech_dia_mt5).replace([np.inf, -np.inf], np.nan)
    r = r.rolling(15, min_periods=1, center=True).median()
    return r.ffill().bfill().fillna(1.0)


def carregar(ativos: list[str] | None = None, tempo: str = "M5", pasta: Path = PASTA) -> pd.DataFrame:
    """Todas as barras regulares, com o preço negociado de referência (preco_bruto_ref)."""
    ativos = ativos or ativos_disponiveis(tempo, pasta)
    b3 = pd.read_parquet(PRECOS_B3, columns=["data", "ativo", "fechamento_bruto"]) if PRECOS_B3.exists() else None
    partes = []
    for a in ativos:
        d = carregar_ativo(a, tempo, pasta)
        fech = d.groupby("dia")["fechamento"].last()
        fat = fator_bruto(a, fech, b3) if b3 is not None else pd.Series(1.0, index=fech.index)
        d["fator_bruto"] = d["dia"].map(fat).astype(float)
        partes.append(d)
    tudo = pd.concat(partes, ignore_index=True)
    tudo["fim_pregao"] = tudo["dia"].map(fim_do_pregao(tudo))
    return tudo[tudo["minuto"] <= tudo["fim_pregao"]].reset_index(drop=True)


def resumo_qualidade(barras: pd.DataFrame, tempo: str = "M5") -> pd.DataFrame:
    """Uma linha por ativo: dias, barras por dia, spread típico (em % do preço negociado)."""
    minutos = int(tempo[1:])
    linhas = []
    for a, g in barras.groupby("ativo"):
        por_dia = g.groupby("dia").size()
        esperado = (g.groupby("dia")["fim_pregao"].first() - 600) // minutos + 1
        bruto = g["fechamento"] * g["fator_bruto"]
        spread_pct = 100 * g["spread"] * 0.01 / bruto
        linhas.append({"ativo": a, "dias": len(por_dia), "inicio": g["dia"].min().date(),
                       "barras_faltando_pct": round(100 * (1 - por_dia.sum() / esperado.sum()), 2),
                       "preco_medio": round(float(bruto.median()), 2),
                       "spread_mediano_pct": round(float(spread_pct.median()), 3),
                       "volume_dia_mi": round(float((g["volume"] * bruto).groupby(g["dia"]).sum().median() / 1e6), 1)})
    return pd.DataFrame(linhas)
