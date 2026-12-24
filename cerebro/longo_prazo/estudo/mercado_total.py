"""Preço e dinheiro recebido por papel, dia a dia, na quantidade do primeiro dia (sem desdobramentos no caminho).

Uma coluna por ação, seguindo as trocas de código. Quem compra N papéis de hoje compra N ÷ fator "unidades"; daí em
diante a quantidade não muda, e o valor é unidades x preço da tabela. Dividendo entra no dia em que o papel fica sem
direito. Ações de outro código recebidas (cisão, bonificação em outra classe) entram em dinheiro, pelo primeiro
fechamento delas; se não têm preço nos arquivos, entra o tamanho da queda do papel no dia.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from cerebro.longo_prazo.estudo import cofre

PREGOES_DO_RECEBIDO = 10        # a ação recebida às vezes demora a estrear
DIAS_SEM_NEGOCIO = 30           # corridos, no fim dos dados: parado há mais que isso, saiu da bolsa


@dataclass(frozen=True)
class Tabelas:
    dias: list[date]
    ativos: dict[str, int]      # ativo -> coluna
    preco: np.ndarray           # dias x ativos, por unidade; o último negócio vale até o próximo; NaN antes do primeiro
    medio: np.ndarray           # preço médio do dia, por unidade; NaN sem negócio
    pago: np.ndarray            # dinheiro por unidade no dia (dividendo, devolução de capital, ações recebidas)
    dividendo: np.ndarray       # só o que o selo conta como dividendo
    fator: np.ndarray           # papéis do dia por unidade
    saida: np.ndarray           # linha do último negócio de quem saiu da bolsa; -1 = continua

    def linha(self, dia: date) -> int:
        """O primeiro pregão no dia ou depois dele."""
        return int(np.searchsorted(np.array(self.dias), dia))


def montar(banco: Path, precos: pd.DataFrame, ate: date, abrir_cofre: bool = False,
           valor_da_b3: bool = False) -> Tabelas:
    cofre.conferir(ate, abrir_cofre)
    con = sqlite3.connect(f"file:{banco}?mode=ro", uri=True)
    mapa = dict(con.execute("SELECT ticker, ativo FROM ativos"))
    precos = precos[precos["data"] <= pd.Timestamp(ate)]
    em_acoes = con.execute("SELECT * FROM em_acoes").fetchall()
    recebidas = precos[precos["isin"].isin({r[2] for r in em_acoes})]
    precos = precos[precos["ticker"].isin(mapa)]
    precos = precos.assign(ativo=precos["ticker"].map(mapa)).drop_duplicates(["data", "ativo"], keep="last")
    preco = precos.pivot(index="data", columns="ativo", values="fechamento").sort_index()
    medio = precos.pivot(index="data", columns="ativo", values="media").reindex_like(preco)
    dias, colunas = preco.index, {a: i for i, a in enumerate(preco.columns)}
    fator, pago, dividendo = np.ones(preco.shape), np.zeros(preco.shape), np.zeros(preco.shape)
    for ativo, dia, f in con.execute("SELECT ativo, data, fator FROM desdobramentos"):
        if ativo in colunas:
            fator[dias.searchsorted(pd.Timestamp(dia)):, colunas[ativo]] *= f

    def receber(ativo: str, dia: str, valor: float, onde: np.ndarray = pago) -> None:
        n = dias.searchsorted(pd.Timestamp(dia))
        if ativo in colunas and n < len(dias):
            onde[n, colunas[ativo]] += valor * fator[n - 1 if n else 0, colunas[ativo]]

    primeiro = preco.notna().to_numpy().argmax(axis=0)
    for ativo, dia, valor, capital in con.execute(
            f"SELECT ativo, data, {'valor_b3' if valor_da_b3 else 'valor'}, capital FROM pagamentos"):
        if ativo in colunas and dias.searchsorted(pd.Timestamp(dia)) > primeiro[colunas[ativo]]:
            receber(ativo, dia, valor + capital)
            receber(ativo, dia, valor, dividendo)
    sem_preco = set()
    for ativo, dia, recebe, por_papel, tipo in em_acoes:
        if tipo == "a mão":
            receber(ativo, dia, por_papel)
        elif valor := _primeiro_fechamento(recebidas[recebidas["isin"] == recebe], dias, dia):
            receber(ativo, dia, por_papel * valor)
        else:
            sem_preco.add((ativo, dia))
    unidade = (preco * fator).ffill().to_numpy()        # sem negócio, vale a última unidade, não o último preço
    for ativo, dia in sem_preco:            # por último: a queda já sem o que foi pago no mesmo dia
        n, j = dias.searchsorted(pd.Timestamp(dia)), colunas.get(ativo)
        if j is None or not primeiro[j] < n < len(dias):
            continue
        negocios = np.flatnonzero(preco.iloc[n:n + PREGOES_DO_RECEBIDO, j].notna())
        if len(negocios):
            pago[n, j] += max(0.0, unidade[n - 1, j] - unidade[n + negocios[0], j] - pago[n, j])
    con.close()
    ultimo = np.array([np.flatnonzero(c)[-1] for c in preco.notna().to_numpy().T])
    limite = dias.searchsorted(dias[-1] - timedelta(days=DIAS_SEM_NEGOCIO))
    return Tabelas([d.date() for d in dias], colunas, unidade, medio.to_numpy() * fator, pago, dividendo, fator,
                   np.where(ultimo < limite, ultimo, -1))


def _primeiro_fechamento(precos: pd.DataFrame, dias: pd.DatetimeIndex, dia: str) -> float | None:
    """Da ação recebida, nos primeiros pregões a partir do dia."""
    n = dias.searchsorted(pd.Timestamp(dia))
    janela = precos[precos["data"].isin(dias[n:n + PREGOES_DO_RECEBIDO])].sort_values("data")
    return float(janela["fechamento"].iloc[0]) if len(janela) else None
