"""CONTRATO usado pela visão geral.

patrimonio(con) -> {"investido": centavos (custo da carteira de longo prazo),
                    "valor_atual": centavos (posição a preço de mercado),
                    "proventos_12m": centavos (recebidos nos últimos 12 meses)}
"""
from __future__ import annotations

from cerebro.investimentos import carteira


def patrimonio(con) -> dict:
    t = carteira.totais(carteira.calcular(con))
    return {"investido": t["investido"], "valor_atual": t["valor_atual"],
            "proventos_12m": carteira.proventos_12m(con)}
