"""Estratégias de regra (referência) e utilidades comuns às estratégias.

Cada estratégia recebe a tabela de variáveis (cerebro.dados.variaveis) e devolve
os sinais (data, ativo, entrar, sair, pontuacao) mais os parâmetros de
operação (stop, alvo, prazo) que o motor de backtest usa.
"""

from __future__ import annotations

import pandas as pd

from cerebro.dados import variaveis as V
from cerebro.modelos.backtest import Parametros

COLUNAS_MERCADO = ["data", "ativo", "abertura", "maxima", "minima", "fechamento", "fator", "atr"]


def mercado(variaveis: pd.DataFrame) -> pd.DataFrame:
    return variaveis[COLUNAS_MERCADO]


def com_lista_separada(m: pd.DataFrame, lista: pd.DataFrame) -> pd.DataFrame:
    """Acrescenta ao mercado os pregões em que um papel esteve na lista separada da B3
    (recuperação judicial etc.), para o preço de uma posição aberta não sumir.
    A coluna 'especial' impede o motor de comprar nesses pregões."""
    m, dias = m.assign(especial=False), set(m["data"])
    na_lista = lista[lista["especial"].astype(bool) & lista["data"].isin(dias) & lista["ativo"].isin(set(m["ativo"]))]
    if na_lista.empty:
        return m
    # o papel inteiro vem da série completa: os dois pedaços precisam do mesmo ajuste de proventos
    completos = V.calcular(lista[lista["ativo"].isin(set(na_lista["ativo"]))])
    completos = completos[completos["data"].isin(dias)]
    # se a lista guardada estiver atrasada, os pregões que só o mercado tem continuam lá
    junto = pd.concat([completos[list(m.columns)], m], ignore_index=True)
    return junto.drop_duplicates(["data", "ativo"], keep="first").reset_index(drop=True)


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
