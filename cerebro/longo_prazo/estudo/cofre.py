"""O cofre: de 01/01/2023 em diante, nada é lido nem medido sem pedir de propósito."""

from __future__ import annotations

from datetime import date

ABERTO_ATE = date(2022, 12, 31)
INICIO_DO_COFRE = date(2023, 1, 1)


class CofreFechado(Exception):
    """Alguém pediu dados de depois do período aberto."""


def conferir(dia: date, abrir_cofre: bool = False) -> date:
    """Devolve o dia, ou CofreFechado se ele cai no cofre e o cofre não foi aberto de propósito."""
    if dia > ABERTO_ATE and not abrir_cofre:
        raise CofreFechado(f"{dia:%d/%m/%Y} é do cofre (depois de {ABERTO_ATE:%d/%m/%Y}). "
                           "Só abra com o Brendon, uma vez, com --abrir-cofre.")
    return dia
