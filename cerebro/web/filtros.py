"""Filtros que vêm no endereço da página. Valor inválido nunca dá erro: vira o padrão."""

from __future__ import annotations

import calendar
from datetime import date, timedelta

from cerebro.financas import banco

PERIODOS = [("7d", "7 dias"), ("30d", "30 dias"), ("6m", "6 meses"), ("1a", "1 ano"), ("tudo", "Tudo"),
            ("datas", "Escolher datas")]


def _data(texto: str | None) -> str | None:
    try:
        return date.fromisoformat(texto or "").isoformat()
    except ValueError:
        return None


def _meses_antes(dia: date, meses: int) -> str:
    """Mesmo dia `meses` atrás; dia que não existe vira o último do mês."""
    total = dia.year * 12 + dia.month - 1 - meses
    ano, mes = total // 12, total % 12 + 1
    return date(ano, mes, min(dia.day, calendar.monthrange(ano, mes)[1])).isoformat()


def periodo(p: str | None, de: str | None, ate: str | None, hoje: date | None = None) -> tuple[str | None, str]:
    """(primeiro dia ou None = desde o começo, último dia), os dois inclusos.

    `p`: 7d, 30d, 6m, 1a, tudo ou datas (usa `de` e `ate`; basta um deles). Inválido cai em 1a."""
    hoje = hoje or banco.hoje()
    fim = hoje.isoformat()
    if p in ("7d", "30d"):
        return (hoje - timedelta(days=int(p[:-1]) - 1)).isoformat(), fim
    if p == "6m":
        return _meses_antes(hoje, 6), fim
    if p == "tudo":
        return None, fim
    if p == "datas":
        inicio, final = _data(de), _data(ate)
        if inicio and final:
            return min(inicio, final), max(inicio, final)
        if inicio or final:
            return inicio, final or max(fim, inicio)
    return _meses_antes(hoje, 12), fim


def periodo_gastos(p: str | None, de: str | None, ate: str | None) -> tuple[str | None, str, bool]:
    """(início, fim, para em hoje). Em Gastos, "Tudo" inclui o que tem data futura; nos períodos que param em hoje,
    a tela mostra o futuro à parte."""
    inicio, fim = periodo(p, de, ate)
    if p == "tudo":
        return None, "9999-12-31", False
    escolheu_o_fim = p == "datas" and _data(ate)
    return inicio, fim, fim == banco.hoje().isoformat() and not escolheu_o_fim


def mes(texto: str | None, hoje: date | None = None) -> str:
    """'AAAA-MM' entre 2000 e 2100; senão, o mês de hoje."""
    try:
        m = banco.validar_mes(texto or "")
    except ValueError:
        m = ""
    return m if "2000-01" <= m <= "2100-12" else (hoje or banco.hoje()).strftime("%Y-%m")


def inteiro(texto: str | None, minimo: int = 1, maximo: int = 2**53) -> int | None:
    try:
        n = int(texto or "")
    except ValueError:
        return None
    return n if minimo <= n <= maximo else None


def escolha(texto: str | None, opcoes, padrao: str | None = None) -> str | None:
    return texto if texto in opcoes else padrao
