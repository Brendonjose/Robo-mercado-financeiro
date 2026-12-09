"""Estratégias de regra (referência) e utilidades comuns às estratégias.

Cada estratégia recebe a tabela de variáveis (cerebro.dados.variaveis) e devolve
os sinais (data, ativo, entrar, sair, pontuacao) mais os parâmetros de
operação (stop, alvo, prazo) que o motor de backtest usa.
"""

from __future__ import annotations

import pandas as pd

from cerebro.modelos.backtest import Parametros

COLUNAS_MERCADO = ["data", "ativo", "abertura", "maxima", "minima", "fechamento", "fator", "atr"]


def mercado(variaveis: pd.DataFrame) -> pd.DataFrame:
    return variaveis[COLUNAS_MERCADO]


def _sinais(v: pd.DataFrame, entrar: pd.Series, sair: pd.Series, pontuacao: pd.Series) -> pd.DataFrame:
    entrar = (entrar & v["no_universo"]).fillna(False)
    s = pd.DataFrame({"data": v["data"], "ativo": v["ativo"], "entrar": entrar.astype(bool),
                      "sair": sair.fillna(False).astype(bool), "pontuacao": pontuacao.fillna(0)})
    return s[s["entrar"] | s["sair"]].reset_index(drop=True)


def cruzamento_medias(v: pd.DataFrame, curta: str = "mm20", longa: str = "mm50"):
    """Compra quando a média curta cruza para cima da longa; vende quando cruza para baixo.
    Prioriza as ações que mais subiram em 20 dias."""
    acima = v[curta] > v[longa]
    antes = acima.groupby(v["ativo"]).shift(1).fillna(False).astype(bool)
    entrar = acima & ~antes
    sair = ~acima & v[longa].notna()
    p = Parametros(stop_atr=2.0, alvo_atr=None, max_dias=60)
    return _sinais(v, entrar, sair, v["ret_20"]), p


def ifr2(v: pd.DataFrame, limite: float = 10.0, saida: float = 70.0):
    """Compra a queda forte de curto prazo (IFR de 2 dias abaixo de 10) em ação
    com tendência de alta (acima da média de 200 dias); vende no repique
    (IFR2 acima de 70) ou no prazo de 7 pregões. Prioriza a queda mais forte."""
    entrar = (v["ifr2"] < limite) & (v["fechamento"] > v["mm200"])
    sair = v["ifr2"] > saida
    p = Parametros(stop_atr=2.0, alvo_atr=None, max_dias=7)
    return _sinais(v, entrar, sair, -v["ifr2"]), p
