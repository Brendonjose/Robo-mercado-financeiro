"""Início: o que falta pagar no mês, os próximos meses, a evolução, os dividendos e a carteira.

O robô não entra em número nenhum daqui: é conta demo.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Request

from cerebro.financas import apagar, banco as fin
from cerebro.financas import resumo as res_fin
from cerebro.investimentos import carteira, dividendos, evolucao
from cerebro.web import filtros
from cerebro.web.base import templates
from cerebro.web.rotas import dados

router = APIRouter()

DIAS_PROVENTO_ANTIGO = 45
DIAS_PRECO_PARADO = 5           # fim de semana mais feriado não é preço parado
ITENS_A_VISTA = 6               # contas mostradas antes do "ver as outras"


def provento_antigo(con, hoje: date) -> str | None:
    """Data do último provento lançado, só quando ela está velha."""
    ultimo = dividendos.ultimo_lancado(con)
    return ultimo if ultimo and (hoje - date.fromisoformat(ultimo[:10])).days > DIAS_PROVENTO_ANTIGO else None


def precos_parados(posicoes, hoje: date) -> dict | None:
    """Ativos de bolsa sem preço novo há dias (Yahoo fora do ar): {"desde", "tickers"}."""
    velhos = [p for p in posicoes if p.tipo != "Renda fixa" and p.data_cotacao
              and (hoje - date.fromisoformat(p.data_cotacao)).days > DIAS_PRECO_PARADO]
    return {"desde": min(p.data_cotacao for p in velhos), "tickers": sorted(p.ticker for p in velhos)} if velhos else None


def _lista(r: dict) -> dict:
    """Primeiro o que falta (atrasadas antes), depois o que já foi pago."""
    falta = r["atrasadas"] + [i for i in r["itens"] if i["falta"]]
    return {"a_vista": falta[:ITENS_A_VISTA], "restante": falta[ITENS_A_VISTA:],
            "pagas": [i for i in r["itens"] if not i["falta"]]}


@router.get("/")
def pagina(request: Request, mes: str = "", p: str = "", de: str = "", ate: str = "", passo: str = "", serie: str = ""):
    hoje = fin.hoje()
    atual, escolhido = fin.mes_atual(), filtros.mes(mes)
    with dados.abrir() as con:
        r_hoje = apagar.do_mes(con, atual)
        r = r_hoje if escolhido == atual else apagar.do_mes(con, escolhido)
        contas = [c for c in fin.contas(con) if c["tipo"] != "cartao"]
        posicoes = carteira.calcular(con)
        do_mes = next(m for m in dividendos.por_mes(con, hoje.year, hoje) if m["mes"] == atual)
        ctx = {
            "do_mes": r_hoje, "atrasadas_hoje": len(r_hoje["atrasadas"]) + sum(i["situacao"] == "atrasada" for i in r_hoje["itens"]),
            "lista": _lista(r), "lista_total": r,
            "divida": apagar.divida_total(con), "saldo": res_fin.saldo_contas(con),
            "tem_futuro": fin.tem_lancamento_futuro(con),
            "contas_com_saldo": sum(1 for c in contas if c["saldo"]),
            "investido": carteira.totais(posicoes), "tem_carteira": bool(posicoes),
            "rendimento_ano": evolucao.rendimento(con, f"{hoje.year}-01-01", hoje.isoformat()),
            "dividendos_mes": do_mes, "dividendos_12m": carteira.proventos_12m(con, hoje),
            "dividendos_proximo": dividendos.ano(con, hoje.year + 1, hoje),
            "provento_antigo": provento_antigo(con, hoje), "precos_parados": precos_parados(posicoes, hoje),
        }
    return templates.TemplateResponse(request, "inicio.html", {
        **ctx, "hoje": hoje.isoformat(), "ano": hoje.year, "mes_atual": atual, "mes": escolhido,
        "mes_antes": fin.somar_meses(escolhido, -1), "mes_depois": fin.somar_meses(escolhido, 1),
        "periodos": filtros.PERIODOS, "p_atual": filtros.escolha(p, dict(filtros.PERIODOS), "1a"), "de": de, "ate": ate,
        "passos": dados.PASSOS, "passo": filtros.escolha(passo, dados.PASSOS, "dia"),
        "series": dados.SERIES, "serie": filtros.escolha(serie, dados.SERIES, "investido"),
        "nota_previsto": dados.NOTA_PREVISTO})
