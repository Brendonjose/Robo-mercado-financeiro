"""Visão geral: patrimônio = contas + investimentos + robô − dívidas."""

from __future__ import annotations

from fastapi import APIRouter, Request

from cerebro.financas import resumo as fin
from cerebro.investimentos import resumo as inv
from cerebro.web.base import templates
from comum import pessoal_db
from comum.estado import EstadoRobo

router = APIRouter()


def montar(con, carteira_robo: dict | None) -> dict:
    f = fin.patrimonio(con)
    i = inv.patrimonio(con)
    robo = round((carteira_robo or {}).get("capital", 0) * 100)
    partes = [("contas", "Contas e saldos", max(f["contas"], 0)),
              ("investimentos", "Investimentos", i["valor_atual"]),
              ("robo", "Robô trader", robo)]
    ativos = sum(v for _, _, v in partes)
    dividas = f["dividas"]
    base = max(ativos, dividas, 1)
    return {
        "liquido": ativos - dividas + min(f["contas"], 0),
        "ativos": ativos, "dividas": dividas,
        "partes": [{"chave": k, "nome": n, "valor": v, "pct": 100 * v / base} for k, n, v in partes if v > 0],
        "dividas_pct": 100 * dividas / base,
        "fin": f, "inv": i, "robo": robo, "robo_demo": carteira_robo is not None,
        "sobra_mes": f["receitas_mes"] - f["despesas_mes"],
        "rent_inv": (100 * (i["valor_atual"] / i["investido"] - 1)) if i["investido"] else None,
    }


@router.get("/")
def pagina(request: Request):
    with pessoal_db.conectar() as con:
        ctx = montar(con, EstadoRobo().carteira_real())
    return templates.TemplateResponse(request, "geral.html", {"ativo": "geral", **ctx})
