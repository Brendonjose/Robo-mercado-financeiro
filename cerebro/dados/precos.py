"""Monta a tabela final de preços ajustados das ações do universo.

Passos:
1. histórico bruto da B3 -> liga tickers antigos e novos (coluna 'ativo')
2. universo mensal (100 mais negociadas do mês anterior)
3. eventos de proventos do Yahoo para cada ativo que já esteve no universo
4. preços ajustados + diagnóstico de qualidade por ativo
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from cerebro.coleta import cotahist, yahoo
from cerebro.dados import ajuste, encadeamento, universo
from comum.config import RAIZ

log = logging.getLogger("dados.precos")

PASTA = RAIZ / "data" / "precos"
ARQ_AJUSTADOS = PASTA / "acoes_ajustadas.parquet"
ARQ_DIAGNOSTICO = PASTA / "ajuste_diagnostico.parquet"
ARQ_TROCAS = PASTA / "trocas_ticker.parquet"
LIMITE_DIA_MERCADO = 0.10   # mediana do mercado variando mais de 10% no dia


def dias_de_mercado_extremo(bruto: pd.DataFrame) -> set[str]:
    """Datas em que a ação mediana variou mais de 10% (crise geral, não erro de dado)."""
    b = bruto.sort_values("data")
    ret = b.groupby("ticker")["fechamento"].pct_change()
    mediana = ret.groupby(b["data"]).median()
    return {str(d.date()) for d in mediana[mediana.abs() > LIMITE_DIA_MERCADO].index}


def processar(baixar_yahoo: bool = True, n_universo: int = 100) -> dict:
    bruto = cotahist.carregar()
    trocas = encadeamento.encontrar_trocas(bruto)
    bruto = encadeamento.adicionar_ativo(bruto, trocas)
    PASTA.mkdir(parents=True, exist_ok=True)
    trocas.to_parquet(ARQ_TROCAS, index=False)

    uni = universo.calcular(bruto, n=n_universo)
    uni["ativo"] = uni["ticker"].map(dict(zip(bruto["ticker"], bruto["ativo"])))
    universo.salvar(uni)
    ativos = sorted(uni["ativo"].unique())
    log.info("Universo: %d meses, %d ativos distintos", uni["mes"].nunique(), len(ativos))

    resumo_yahoo = yahoo.atualizar_acoes(ativos) if baixar_yahoo else {}
    dias_mercado = dias_de_mercado_extremo(bruto)

    partes, diagnosticos = [], []
    for ativo in ativos:
        precos_ativo = bruto[bruto["ativo"] == ativo].sort_values("data")
        fatores, diag = ajuste.calcular_fatores(precos_ativo, yahoo.carregar_acao(ativo))
        individuais = [d for d in diag["saltos_suspeitos"] if d not in dias_mercado]
        diag.update(ativo=ativo, saltos_mercado=len(diag["saltos_suspeitos"]) - len(individuais),
                    saltos_individuais=individuais,
                    status="ok" if not individuais else "verificar",
                    tickers=", ".join(precos_ativo["ticker"].unique()),
                    inicio=str(precos_ativo["data"].min().date()),
                    fim=str(precos_ativo["data"].max().date()))
        diag.pop("saltos_suspeitos")
        diagnosticos.append(diag)
        partes.append(ajuste.aplicar(precos_ativo, fatores))

    tabela = pd.concat(partes, ignore_index=True)
    colunas = ["data", "ativo", "ticker", "abertura", "maxima", "minima", "media", "fechamento",
               "fechamento_bruto", "fator", "negocios", "quantidade", "volume"]
    tabela[colunas].sort_values(["data", "ativo"]).to_parquet(ARQ_AJUSTADOS, index=False)

    diag_df = pd.DataFrame(diagnosticos)
    diag_df["saltos_individuais"] = diag_df["saltos_individuais"].map(", ".join)
    diag_df.to_parquet(ARQ_DIAGNOSTICO, index=False)

    return {"ativos": len(ativos), "linhas": len(tabela), "trocas_ticker": len(trocas),
            "status": diag_df["status"].value_counts().to_dict(),
            "fonte_eventos": diag_df["fonte_eventos"].value_counts().to_dict(),
            "dias_mercado_extremo": sorted(dias_mercado), "yahoo": resumo_yahoo}


def carregar_ajustados() -> pd.DataFrame:
    return pd.read_parquet(ARQ_AJUSTADOS)
