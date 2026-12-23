"""Indicadores de um papel (ação ou FII) usados pelo selo."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Indicadores:
    """None = sem dado. Percentuais em fração (0.06 = 6%); dinheiro em reais."""

    ticker: str
    tipo: str   # comum | financeira | fii
    preco: float | None = None
    dy_12m: float | None = None
    anos_com_dividendo: int | None = None   # dos 5 últimos anos fechados
    meses_pagos_12: int | None = None
    rendimento_6m: float | None = None
    rendimento_6m_anterior: float | None = None
    payout: float | None = None
    roe: float | None = None
    lucro_12m: float | None = None
    lucros_anuais: tuple[float, ...] = ()   # do mais antigo ao mais novo, até 5
    patrimonio: float | None = None
    ebitda: float | None = None
    divida_liquida: float | None = None
    divida_ebitda: float | None = None
    pl: float | None = None
    pvp: float | None = None
    bazin: float | None = None
    graham: float | None = None
    preco_justo: float | None = None
    volume_medio: float | None = None
    recuperacao_judicial: bool = False
    data_balanco: str | None = None
