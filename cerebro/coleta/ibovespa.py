"""Composição atual do índice Ibovespa (carteira do dia, publicada pela B3).

Não é cotação: é a lista oficial de ações do índice e o peso de cada uma.
A cada atualização guardamos uma "foto" com a data, formando daqui em diante
o nosso próprio histórico da composição.
"""

from __future__ import annotations

import base64
import json
import logging
from pathlib import Path

import pandas as pd

from comum.config import RAIZ
from comum.rede import baixar

log = logging.getLogger("coleta.ibovespa")

URL = "https://sistemaswebb3-listados.b3.com.br/indexProxy/indexCall/GetPortfolioDay/"
ARQ_ATUAL = RAIZ / "data" / "precos" / "ibovespa_composicao.parquet"
ARQ_HISTORICO = RAIZ / "data" / "precos" / "ibovespa_composicao_historico.parquet"


def _numero_br(texto: str | None) -> float | None:
    if not texto:
        return None
    return float(texto.replace(".", "").replace(",", "."))


def converter(resposta: dict) -> pd.DataFrame:
    data = pd.to_datetime(resposta["header"]["date"], format="%d/%m/%y")
    df = pd.DataFrame([{
        "data": data,
        "ticker": r["cod"].strip(),
        "nome": r["asset"].strip(),
        "tipo": " ".join(r["type"].split()),
        "participacao_pct": _numero_br(r["part"]),
        "quantidade_teorica": _numero_br(r["theoricalQty"]),
    } for r in resposta["results"]])
    return df.sort_values("participacao_pct", ascending=False).reset_index(drop=True)


def baixar_composicao(indice: str = "IBOV") -> pd.DataFrame:
    parametro = base64.b64encode(json.dumps({"language": "pt-br", "index": indice},
                                            separators=(",", ":")).encode()).decode()
    df = converter(json.loads(baixar(URL + parametro)))
    if len(df) < 50:
        raise RuntimeError(f"Composição do {indice} veio com só {len(df)} ações")
    return df


def atualizar(arq_atual: Path = ARQ_ATUAL, arq_historico: Path = ARQ_HISTORICO) -> dict:
    df = baixar_composicao()
    arq_atual.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(arq_atual, index=False)
    if arq_historico.exists():
        hist = pd.read_parquet(arq_historico)
        hist = pd.concat([hist[hist["data"] != df["data"].iloc[0]], df], ignore_index=True)
    else:
        hist = df
    hist.to_parquet(arq_historico, index=False)
    soma = round(float(df["participacao_pct"].sum()), 1)
    log.info("Ibovespa: %d ações (soma das participações %.1f%%)", len(df), soma)
    return {"acoes": len(df), "data": str(df["data"].iloc[0].date()), "soma_pct": soma}


def carregar() -> pd.DataFrame:
    return pd.read_parquet(ARQ_ATUAL)
