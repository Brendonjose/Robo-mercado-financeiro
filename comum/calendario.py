"""Feriados nacionais e dias de pregão da B3."""

from __future__ import annotations

from datetime import date, timedelta


def feriados(ano: int) -> set[date]:
    """Feriados nacionais (bancários): fixos + Carnaval, Sexta Santa e Corpus Christi (calculados a partir da Páscoa)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    pascoa = date(ano, (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1)
    fixos = [(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25)]
    return {date(ano, mes, dia) for mes, dia in fixos} | {pascoa + timedelta(days=n) for n in (-48, -47, -2, 60)}


def tem_pregao(dia: date) -> bool:
    """Dia útil fora dos feriados nacionais; a B3 também não abre em 24 e 31 de dezembro."""
    return dia.weekday() < 5 and dia not in feriados(dia.year) and (dia.month, dia.day) not in ((12, 24), (12, 31))
