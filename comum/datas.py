"""Datas em português para a tela e para os relatórios."""

from __future__ import annotations

from datetime import date, datetime

MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro")


def data_br(v) -> str:
    """'2026-12-21' -> '21/12/2026'."""
    if not v:
        return "—"
    if isinstance(v, (date, datetime)):
        return v.strftime("%d/%m/%Y")
    s = str(v)[:10]
    return f"{s[8:10]}/{s[5:7]}/{s[0:4]}" if len(s) == 10 and s[4] == "-" else s


def mes_e_ano(mes: str) -> str:
    """'2026-12' -> 'dezembro de 2026'."""
    return f"{MESES[int(mes[5:7]) - 1]} de {mes[:4]}"
