"""Indicadores do Banco Central (API SGS): Selic, CDI, IPCA e dólar PTAX.

A API aceita no máximo 10 anos por consulta em séries diárias, então
buscamos em blocos de 5 anos. As séries são pequenas: baixamos tudo de novo
a cada atualização (mais simples e corrige revisões do BC).
"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

import pandas as pd

from comum.config import RAIZ
from comum.rede import baixar

log = logging.getLogger("coleta.bcb")

PASTA_MACRO = RAIZ / "data" / "macro"
URL = ("https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"
       "?formato=json&dataInicial={ini:%d/%m/%Y}&dataFinal={fim:%d/%m/%Y}")

SERIES = {
    "selic_diaria": {"codigo": 11, "descricao": "Selic diária (% ao dia)"},
    "cdi_diario": {"codigo": 12, "descricao": "CDI diário (% ao dia)"},
    "ipca_mensal": {"codigo": 433, "descricao": "IPCA mensal (%)"},
    "dolar_ptax": {"codigo": 1, "descricao": "Dólar PTAX venda (R$)"},
}


def blocos(inicio: date, fim: date, anos: int = 5) -> list[tuple[date, date]]:
    """Divide o período em janelas de até 'anos' anos (sem sobreposição)."""
    resultado, ini = [], inicio
    while ini <= fim:
        prox = date(ini.year + anos, ini.month, ini.day)
        resultado.append((ini, min(fim, date.fromordinal(prox.toordinal() - 1))))
        ini = prox
    return resultado


def converter(dados: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(dados, columns=["data", "valor"])
    df["data"] = pd.to_datetime(df["data"], format="%d/%m/%Y")
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
    return df.dropna().drop_duplicates("data").sort_values("data").reset_index(drop=True)


def baixar_serie(codigo: int, inicio: date, fim: date) -> pd.DataFrame:
    partes = []
    for ini, f in blocos(inicio, fim):
        conteudo = baixar(URL.format(codigo=codigo, ini=ini, fim=f), aceitar_404=True)
        if conteudo:
            partes.extend(json.loads(conteudo))
    return converter(partes)


def atualizar(inicio: date = date(2010, 1, 1), hoje: date | None = None,
              pasta: Path = PASTA_MACRO) -> dict:
    hoje = hoje or date.today()
    pasta.mkdir(parents=True, exist_ok=True)
    resumo = {}
    for nome, s in SERIES.items():
        df = baixar_serie(s["codigo"], inicio, hoje)
        if df.empty:
            raise RuntimeError(f"Banco Central devolveu a série {nome} vazia")
        df.to_parquet(pasta / f"{nome}.parquet", index=False)
        resumo[nome] = {"linhas": len(df), "ultima_data": str(df["data"].max().date())}
        log.info("BCB %s: %d linhas até %s", nome, len(df), resumo[nome]["ultima_data"])
    return resumo


def carregar(nome: str, pasta: Path = PASTA_MACRO) -> pd.DataFrame:
    return pd.read_parquet(pasta / f"{nome}.parquet")
