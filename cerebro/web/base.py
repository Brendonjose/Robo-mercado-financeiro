"""Peças comuns do site: templates (Jinja2) com os filtros de dinheiro e data."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from fastapi.templating import Jinja2Templates

from comum.dinheiro import brl

PASTA = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(PASTA / "templates"))


def _data(v) -> str:
    """'2026-12-21' -> '21/12/2026'."""
    if not v:
        return "—"
    if isinstance(v, (date, datetime)):
        return v.strftime("%d/%m/%Y")
    s = str(v)[:10]
    return f"{s[8:10]}/{s[5:7]}/{s[0:4]}" if len(s) == 10 and s[4] == "-" else s


def _pct(v, sinal: bool = True) -> str:
    if v is None:
        return "—"
    t = f"{abs(v):.1f}".replace(".", ",") + "%"
    return ("−" if v < 0 else ("+" if sinal and v > 0 else "")) + t


templates.env.filters["brl"] = brl
templates.env.filters["brl_s"] = lambda c: brl(c, sinal=True)
templates.env.filters["data"] = _data
templates.env.filters["pct"] = _pct
templates.env.filters["reais"] = lambda r: brl(round((r or 0) * 100))   # valores em reais (float) do robô


def curva_svg(valores: list[float], largura: int = 640, altura: int = 140) -> str:
    """Linha simples em SVG (gerada no servidor, sem JavaScript). Linha tracejada = valor inicial."""
    if len(valores) < 2:
        return ""
    lo, hi = min(valores), max(valores)
    hi = hi if hi > lo else lo + 1
    def y(v): return altura - 6 - (v - lo) / (hi - lo) * (altura - 12)
    passo = largura / (len(valores) - 1)
    pts = " ".join(f"{i * passo:.1f},{y(v):.1f}" for i, v in enumerate(valores))
    cor = "var(--positivo)" if valores[-1] >= valores[0] else "var(--negativo)"
    return (f'<svg viewBox="0 0 {largura} {altura}" width="100%" height="{altura}" preserveAspectRatio="none" '
            f'role="img" aria-label="Curva de capital"><line x1="0" x2="{largura}" y1="{y(valores[0]):.1f}" '
            f'y2="{y(valores[0]):.1f}" stroke="var(--linha)" stroke-dasharray="4 4"/><polyline points="{pts}" '
            f'fill="none" stroke="{cor}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>')
