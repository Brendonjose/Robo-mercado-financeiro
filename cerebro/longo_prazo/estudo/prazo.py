"""Segundo teste: quanto cada papel rendeu depois do selo, e se quem estava aprovado continuou pagando dividendo."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from cerebro.longo_prazo.estudo import estatistica
from cerebro.longo_prazo.estudo.mercado_total import Tabelas
from cerebro.longo_prazo.estudo.simular import Mes
from cerebro.longo_prazo.selo import NIVEIS

PRAZOS = (12, 24, 36)
MANTEVE = 0.80                  # pagou nos 12 meses seguintes pelo menos esta parte do que tinha pago


def rendimento_total(tab: Tabelas, cdi: np.ndarray, perda_na_saida: float = 0.0) -> np.ndarray:
    """Índice por papel com dividendo reinvestido. Quem sai da bolsa vira dinheiro a CDI, pelo último preço."""
    anterior = np.vstack([np.full(tab.preco.shape[1], np.nan), tab.preco[:-1]])
    with np.errstate(invalid="ignore", divide="ignore"):
        r = (tab.preco + tab.pago) / anterior - 1
    r = np.nan_to_num(r, nan=0.0, posinf=0.0)
    for j in np.flatnonzero(tab.saida >= 0):
        r[tab.saida[j] + 1:, j] = cdi[tab.saida[j] + 1:]
        if tab.saida[j] + 1 < len(r):
            r[tab.saida[j] + 1, j] = -perda_na_saida
    return np.cumprod(1 + r, axis=0)


def mais_meses(dia: date, n: int) -> date:
    total = dia.year * 12 + dia.month - 1 + n
    return date(total // 12, total % 12 + 1, min(dia.day, 28))


def linha_depois(tab: Tabelas, linha: int, n: int) -> int | None:
    """O pregão de n meses depois; None se passa do fim dos dados."""
    alvo = mais_meses(tab.dias[linha], n)
    return tab.linha(alvo) if alvo <= tab.dias[-1] else None


def painel(tab: Tabelas, indice: np.ndarray, calendario: list[Mes], selos: list[list[dict]]) -> pd.DataFrame:
    """Uma linha por papel e mês, só dos que tinham negociação suficiente."""
    acumulado = np.vstack([np.zeros(tab.pago.shape[1]), np.cumsum(tab.dividendo, axis=0)])
    linhas = []
    for m, lista in zip(calendario, selos):
        fins = {n: linha_depois(tab, m.compra, n) for n in PRAZOS}
        um_ano = linha_depois(tab, m.dados, 12)
        ano_antes = tab.linha(mais_meses(tab.dias[m.dados], -12))
        for s in lista:
            j = tab.ativos.get(s["ativo"])
            if j is None or not s["liquido"] or not tab.preco[m.dados, j] > 0:
                continue
            linha = {"mes": m.mes, "ativo": s["ativo"], "nivel": s["nivel"], "nota": s["nota"], "setor": s["setor"],
                     "dy": s["indicadores"]["dy_12m"]}
            for n, fim in fins.items():
                linha[f"r{n}"] = indice[fim, j] / indice[m.compra, j] - 1 if fim else np.nan
            if um_ano:
                pago = acumulado[um_ano + 1, j] - acumulado[m.dados + 1, j]
                antes = acumulado[m.dados + 1, j] - acumulado[ano_antes, j]
                linha |= {"dy_seguinte": pago / tab.preco[m.dados, j],
                          "manteve": float(pago >= MANTEVE * antes) if antes > 0 else np.nan}
            linhas.append(linha)
    return pd.DataFrame(linhas)


def por_nivel(p: pd.DataFrame, n: int) -> pd.DataFrame:
    """Rendimento a mais que a média de todos os papéis daquele mês, por nível do selo, com a faixa de 90%."""
    p = p.dropna(subset=[f"r{n}"])
    todos = sorted(p["mes"].unique())
    excesso = p[f"r{n}"] - p.groupby("mes")[f"r{n}"].transform("mean")
    saida = []
    for nivel in NIVEIS:
        parte = p["nivel"] == nivel
        if not parte.any():
            continue
        por_mes = excesso[parte].groupby(p.loc[parte, "mes"]).mean().reindex(todos)
        de, ate = estatistica.intervalo_da_media(por_mes.to_numpy(), n)
        saida.append({"nivel": nivel, "casos": int(parte.sum()), "papeis": p.loc[parte, "ativo"].nunique(),
                      "meses": int(por_mes.notna().sum()), "retorno_medio": p.loc[parte, f"r{n}"].mean(),
                      "retorno_mediano": p.loc[parte, f"r{n}"].median(), "a_mais": por_mes.mean(), "de": de, "ate": ate})
    return pd.DataFrame(saida)


def dividendos_depois(p: pd.DataFrame, dy_min: float) -> dict:
    """Aprovados frente aos que também pagavam o mínimo e não foram aprovados."""
    p = p.dropna(subset=["dy_seguinte"])
    todos, saida = sorted(p["mes"].unique()), {}
    grupos = {"aprovada": p["nivel"] == "aprovada", "pagava_e_nao_aprovada": (p["nivel"] != "aprovada") & (p["dy"] >= dy_min)}
    for medida in ("dy_seguinte", "manteve"):
        medias = {g: p.loc[filtro].groupby("mes")[medida].mean().reindex(todos) for g, filtro in grupos.items()}
        dif = (medias["aprovada"] - medias["pagava_e_nao_aprovada"]).to_numpy()
        saida[medida] = {g: float(m.mean()) for g, m in medias.items()} | {
            "diferenca": float(np.nanmean(dif)), "faixa": estatistica.intervalo_da_media(dif, 12)}
    return saida
