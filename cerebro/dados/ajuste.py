"""Ajuste de preços por proventos (dividendos, JCP, desdobramentos, grupamentos).

O preço bruto da B3 cai no dia "ex" de um dividendo ou desdobramento sem que
ninguém tenha perdido dinheiro. O preço ajustado corrige o passado para que a
série fique contínua. A base é sempre o preço OFICIAL da B3; do Yahoo usamos
só os eventos:

1. Desdobramentos/grupamentos: a proporção vem do Yahoo (ex.: 25:1), mas o
   evento só é aceito se o preço da B3 mostrar o salto correspondente perto da
   data (até 3 pregões). Eventos pequenos (bonificação de 5%, 10%...) não dá
   para confirmar pelo preço e são aceitos na data do Yahoo.
2. Dividendos: razão  fechamento_ajustado / fechamento  do Yahoo (essa razão
   não depende da escala dos preços do Yahoo, que às vezes é inconsistente).

3. Sem dados no Yahoo (empresas que saíram da bolsa): o desdobramento é
   detectado pela própria B3 — o preço muda numa proporção "redonda"
   (2, 3, 4, 5, 10, 1/10, 1/25...) e a QUANTIDADE de ações negociadas muda
   na proporção inversa. Dividendos dessas empresas ficam sem ajuste.

Conferência: depois de ajustar, saltos diários de mais de 40% que continuam
sem explicação são listados como "suspeitos" (podem ser quedas reais).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

JANELA_PREGOES = 3
TOLERANCIA_SALTO = np.log(1.35)     # salto da B3 até 35% diferente do esperado
EVENTO_PEQUENO = np.log(1.30)       # abaixo disso não dá para confirmar pelo preço
SALTO_SUSPEITO = np.log(1.40)       # variação diária ajustada acima de 40%


RAZOES_REDONDAS = [2, 3, 4, 5, 6, 8, 10, 15, 20, 25, 30, 40, 50, 100]
TOLERANCIA_REDONDA = np.log(1.10)   # preço até 10% longe da proporção redonda
JANELA_QTD = 10                     # pregões antes/depois para comparar a quantidade


def inferir_desdobramentos_b3(bruto: pd.DataFrame) -> list:
    """Detecta desdobramentos/grupamentos só com dados da B3 (preço + quantidade)."""
    if "quantidade" not in bruto:
        return []
    preco = bruto["fechamento"].to_numpy(float)
    qtd = bruto["quantidade"].to_numpy(float)
    datas = bruto["data"].to_numpy()
    candidatas = [r for k in RAZOES_REDONDAS for r in (float(k), 1.0 / k)]
    eventos = []
    for i in range(1, len(preco)):
        if preco[i - 1] <= 0 or preco[i] <= 0:
            continue
        lr = np.log(preco[i] / preco[i - 1])
        if abs(lr) <= SALTO_SUSPEITO:
            continue
        razao = min(candidatas, key=lambda r: abs(lr + np.log(r)))
        if abs(lr + np.log(razao)) > TOLERANCIA_REDONDA:
            continue
        antes = np.median(qtd[max(0, i - JANELA_QTD):i])
        depois = np.median(qtd[i:i + JANELA_QTD])
        if antes <= 0 or depois <= 0:
            continue
        # a quantidade negociada deve mudar na proporção da razão (dentro de um fator 1,6)
        if abs(np.log(depois / antes) - np.log(razao)) <= np.log(1.6):
            eventos.append((pd.Timestamp(datas[i]), razao))
    return eventos


def confirmar_desdobramentos(bruto: pd.DataFrame, yahoo: pd.DataFrame) -> tuple[list, list]:
    """Alinha os desdobramentos do Yahoo às datas da B3.

    Devolve (confirmados [(data, razao)], nao_confirmados [(data_yahoo, razao)]).
    razao = ações novas por ação antiga (2.0 = desdobramento 2:1; 0.04 = grupamento 25:1).
    """
    datas = bruto["data"].to_numpy()
    log_ret = np.log(bruto["fechamento"].to_numpy()[1:] / bruto["fechamento"].to_numpy()[:-1])
    eventos = yahoo[(yahoo["desdobramento"].fillna(0) != 0) & (yahoo["desdobramento"] != 1)]

    confirmados, nao_confirmados = [], []
    for _, ev in eventos.iterrows():
        razao = float(ev["desdobramento"])
        esperado = -np.log(razao)                   # o preço se divide pela razão
        pos = int(np.searchsorted(datas, ev["data"].to_datetime64()))
        if pos >= len(datas):
            continue
        if abs(esperado) < EVENTO_PEQUENO:
            confirmados.append((pd.Timestamp(datas[pos]), razao))
            continue
        # log_ret[i] é a variação do pregão i para o i+1 (atribuída à data i+1)
        ini, fim = max(1, pos - JANELA_PREGOES), min(len(datas) - 1, pos + JANELA_PREGOES)
        if ini > fim:
            nao_confirmados.append((ev["data"], razao))
            continue
        candidatos = np.arange(ini, fim + 1)
        erros = np.abs(log_ret[candidatos - 1] - esperado)
        melhor = int(np.argmin(erros))
        if erros[melhor] <= TOLERANCIA_SALTO:
            confirmados.append((pd.Timestamp(datas[candidatos[melhor]]), razao))
        else:
            nao_confirmados.append((ev["data"], razao))
    return confirmados, nao_confirmados


def calcular_fatores(bruto: pd.DataFrame, yahoo: pd.DataFrame | None) -> tuple[pd.DataFrame, dict]:
    """bruto: data, fechamento da B3 de UM ativo. Devolve (data/fator, diagnóstico)."""
    base = bruto[["data", "fechamento"]].sort_values("data").reset_index(drop=True)
    diag = {"desdobramentos_confirmados": 0, "desdobramentos_nao_confirmados": 0}

    if yahoo is None or yahoo.empty:
        eventos = inferir_desdobramentos_b3(bruto.sort_values("data").reset_index(drop=True))
        fator = pd.Series(1.0, index=base.index)
        for data, razao in eventos:
            fator[base["data"] < data] /= razao
        diag["desdobramentos_confirmados"] = len(eventos)
        diag["fonte_eventos"] = "b3_sem_yahoo"
    else:
        y = yahoo.sort_values("data")
        confirmados, nao_conf = confirmar_desdobramentos(base, y)
        diag["desdobramentos_confirmados"] = len(confirmados)
        diag["desdobramentos_nao_confirmados"] = len(nao_conf)
        diag["fonte_eventos"] = "yahoo"

        # fator de desdobramento: divide o passado pela razão de cada evento futuro
        fator_desd = pd.Series(1.0, index=base.index)
        for data, razao in confirmados:
            fator_desd[base["data"] < data] /= razao

        # fator de dividendos: Adj/Close do Yahoo, levado para as datas da B3
        div = (y["fechamento_ajustado_yahoo"] / y["fechamento_yahoo"]).where(y["fechamento_yahoo"] > 0)
        div = pd.Series(div.to_numpy(), index=y["data"]).dropna()
        div = div[~div.index.duplicated()]
        fator_div = div.reindex(div.index.union(base["data"])).ffill().bfill().reindex(base["data"])
        fator_div = fator_div.fillna(1.0).clip(lower=0.01, upper=1.0).to_numpy()
        fator = fator_desd * fator_div

    ajustado = base["fechamento"] * fator
    log_ret = np.log(ajustado / ajustado.shift(1))
    suspeitos = base.loc[log_ret.abs() > SALTO_SUSPEITO, "data"]
    diag["saltos_suspeitos"] = [str(d.date()) for d in suspeitos]
    diag["status"] = "ok" if suspeitos.empty else "suspeito"
    return pd.DataFrame({"data": base["data"], "fator": fator.to_numpy() if hasattr(fator, "to_numpy") else fator}), diag


def aplicar(precos: pd.DataFrame, fatores: pd.DataFrame) -> pd.DataFrame:
    """Multiplica OHLC pelo fator. Mantém o fechamento bruto (o que vale na ordem)."""
    df = precos.merge(fatores, on="data", how="left")
    df["fator"] = df["fator"].fillna(1.0)
    df["fechamento_bruto"] = df["fechamento"]
    for c in ["abertura", "maxima", "minima", "media", "fechamento"]:
        df[c] = df[c] * df["fator"]
    return df
