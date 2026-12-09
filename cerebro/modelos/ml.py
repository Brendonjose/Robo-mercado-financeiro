"""Estratégias de machine learning com validação walk-forward.

Walk-forward (andar para frente): para operar no ano Y, o modelo é treinado só
com dados ANTERIORES a Y e depois 'congelado' durante Y. No ano seguinte,
treina de novo com um ano a mais de história (janela crescente).

Purga: o rótulo do dia t depende dos `horizonte` pregões seguintes. Por isso os
últimos pregões antes de Y saem do treino (o resultado deles cai dentro de Y).

O modelo prevê a probabilidade de o alvo (3 x ATR) vir antes do stop (2 x ATR)
em até 10 pregões. Regra de entrada, fixada ANTES de ver o teste: comprar
quando a probabilidade prevista for pelo menos `lift` vezes a taxa de acerto
média do treino; as maiores probabilidades têm prioridade.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from cerebro.dados.variaveis import COLUNAS_MODELO
from cerebro.modelos.backtest import Parametros

log = logging.getLogger(__name__)

STOP_ATR, ALVO_ATR, HORIZONTE = 2.0, 3.0, 10


def regressao_logistica():
    return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                         LogisticRegression(C=0.1, max_iter=1000))


def lightgbm():
    return LGBMClassifier(n_estimators=300, learning_rate=0.03, num_leaves=15,
                          min_child_samples=500, subsample=0.8, subsample_freq=1,
                          colsample_bytree=0.8, reg_lambda=1.0, verbose=-1, random_state=42)


QUANTIS = (0.90, 0.95, 0.97, 0.98, 0.99)


def walk_forward(v: pd.DataFrame, rotulo: pd.Series, fabrica, anos: range,
                 horizonte: int = HORIZONTE, colunas: list[str] | None = None,
                 meses: int = 12) -> tuple[pd.Series, pd.DataFrame]:
    """Devolve (probabilidade prevista fora da amostra, resumo por ano).
    O resumo guarda também os quantis das probabilidades no próprio treino
    (ex.: q95 = valor que só 5% dos dias de treino ultrapassaram), usados como régua."""
    colunas = colunas or COLUNAS_MODELO
    assert 12 % meses == 0, "meses deve dividir 12 (1, 2, 3, 4, 6 ou 12)"
    janelas = [pd.Timestamp(f"{ano}-{m:02d}-01") for ano in anos for m in range(1, 13, meses)]
    prob = pd.Series(np.nan, index=v.index)
    datas = np.sort(v["data"].unique())
    resumo = []
    apto = v["no_universo"] & rotulo.notna()
    for inicio in janelas:
        fim = inicio + pd.DateOffset(months=meses)
        anteriores = datas[datas < np.datetime64(inicio)]
        if len(anteriores) <= horizonte + 1:
            continue
        limite_treino = anteriores[-(horizonte + 2)]          # purga do horizonte
        treino = apto & (v["data"] <= limite_treino)
        teste = (v["data"] >= inicio) & (v["data"] < fim)
        if not teste.any():
            continue
        modelo = fabrica()
        x, y = v.loc[treino, colunas], rotulo[treino].astype(int)
        modelo.fit(x, y)
        prob[teste] = modelo.predict_proba(v.loc[teste, colunas])[:, 1]
        no_treino = modelo.predict_proba(x)[:, 1]
        resumo.append({"ano": inicio.year, "inicio": inicio, "linhas_treino": int(treino.sum()), "taxa_base": float(y.mean()),
                       "fim_treino": pd.Timestamp(limite_treino).date(),
                       **{f"q{round(q * 100)}": float(np.quantile(no_treino, q)) for q in QUANTIS}})
        log.info("walk-forward %s: treino %s linhas até %s", inicio.date(), treino.sum(), pd.Timestamp(limite_treino).date())
    return prob, pd.DataFrame(resumo)


def sinais_ml(v: pd.DataFrame, prob: pd.Series, resumo: pd.DataFrame, lift: float = 1.5,
              quantil: float | None = None):
    """Transforma probabilidades em sinais de compra (saída por stop, alvo ou prazo).
    Régua: `lift` x taxa média do treino, ou (se `quantil` for dado) o quantil das
    probabilidades no treino, ex.: 0.95 = só os 5% mais confiantes."""
    coluna = "taxa_base" if quantil is None else f"q{round(quantil * 100)}"
    fator = lift if quantil is None else 1.0
    if "inicio" in resumo:
        # cada dia usa a régua do modelo em vigor (o último treinado antes dele)
        r = resumo[["inicio", coluna]].sort_values("inicio")
        d = pd.DataFrame({"data": v["data"].to_numpy(), "ordem": np.arange(len(v))}).sort_values("data")
        d = pd.merge_asof(d, r, left_on="data", right_on="inicio").sort_values("ordem")
        regua = pd.Series(fator * d[coluna].to_numpy(), index=v.index)
    else:
        regua = fator * v["data"].dt.year.map(resumo.set_index("ano")[coluna])
    entrar = (prob >= regua) & v["no_universo"] & prob.notna()
    s = pd.DataFrame({"data": v["data"], "ativo": v["ativo"], "entrar": entrar,
                      "sair": False, "pontuacao": prob})
    p = Parametros(stop_atr=STOP_ATR, alvo_atr=ALVO_ATR, max_dias=HORIZONTE)
    return s[s["entrar"]].reset_index(drop=True), p
