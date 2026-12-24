"""Dividendos: o que já entrou e o que deve entrar, por mês, por ano, por ativo e por tipo.

Toda conta vem de cerebro/investimentos/dividendos.py. Previsão aparece sempre listrada e com a palavra
"Previsto".
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from cerebro.financas import banco as fin
from cerebro.investimentos import banco, carteira, desdobramentos, dividendos
from cerebro.investimentos.dividendos import provento_antigo
from cerebro.web import filtros
from cerebro.web.base import templates
from cerebro.web.rotas import dados
from cerebro.web.rotas.investimentos import CAMPO_ARQUIVO

router = APIRouter()

ITENS_A_VISTA = 8               # pagamentos do mês mostrados antes do "ver os outros"


def _mes(texto: str, ano: int | None, atual: str) -> str:
    """Mês da lista, em AAAA-MM. Aceita AAAA-MM ou 1 a 12 (do ano escolhido). Sem escolha: o mês de hoje;
    em ano que passou, dezembro; em ano que vem, janeiro."""
    n = filtros.inteiro(texto, 1, 12)
    if n:
        return f"{ano or atual[:4]}-{n:02d}"
    if texto and filtros.mes(texto) == texto:
        return texto
    if ano in (None, int(atual[:4])):
        return atual
    return f"{ano}-12" if ano < int(atual[:4]) else f"{ano}-01"


@router.get("/dividendos")
def pagina(request: Request, ano: str = "", mes: str = "", tipo: str = "", ativo: str = ""):
    hoje = fin.hoje()
    atual = fin.mes_atual()
    n_ano = None if ano == "tudo" else filtros.inteiro(ano, 2000, 2100) or filtros.inteiro(mes[:4], 2000, 2100) or hoje.year
    escolhido = _mes(mes.strip(), n_ano, atual)
    if n_ano and escolhido[:4] != str(n_ano):       # mês de outro ano: vale o ano pedido
        mes, escolhido = "", _mes("", n_ano, atual)
    tipo = filtros.escolha(tipo, banco.TIPOS_ATIVO, "")
    with dados.abrir() as con:
        posicoes = carteira.calcular(con, incluir_zeradas=True)
        lancados = {r["ticker"]: r["tipo_ativo"] for r in dividendos.recebidos(con) if r["ticker"]}
        ativos = sorted({*lancados, *(x.ticker for x in posicoes)})
        ativo = filtros.escolha(ativo.strip().upper(), ativos, "")
        filtro = {"tipos_ativo": [tipo] if tipo else None, "tickers": [ativo] if ativo else None}
        r = dividendos.do_ano(con, n_ano, hoje, **filtro)
        por_ativo = dividendos.por_ativo(r["recebidos"], r["previstos"])
        do_mes = next(m for m in dividendos.por_mes(con, int(escolhido[:4]), hoje, **filtro) if m["mes"] == escolhido)
        itens = dados.itens_do_mes(con, escolhido, hoje, filtro)
        anos = [int(a["ano"]) for a in dividendos.por_ano(con, hoje)]
        ctx = {"este_ano": dividendos.ano(con, hoje.year, hoje), "proximo_ano": dividendos.ano(con, hoje.year + 1, hoje),
               "em_12m": carteira.proventos_12m(con, hoje), "provento_antigo": provento_antigo(con, hoje),
               "em_aberto": desdobramentos.em_aberto(con)}
    tipos_presentes = {*lancados.values(), *(x.tipo for x in posicoes)}
    antes, depois = fin.somar_meses(escolhido, -1), fin.somar_meses(escolhido, 1)
    return templates.TemplateResponse(request, "dividendos.html", {
        "campo_arquivo": CAMPO_ARQUIVO,
        **ctx, "hoje": hoje.isoformat(), "ano_atual": hoje.year, "tem_dividendo": bool(anos),
        "anos": [(str(a), str(a)) for a in sorted({*anos, n_ano or hoje.year})] + [("tudo", "Tudo")],
        "ano": str(n_ano) if n_ano else "tudo", "mes": escolhido, "mes_pedido": escolhido if mes else "",
        "mes_antes": antes if n_ano is None or antes[:4] == str(n_ano) else None,
        "mes_depois": depois if n_ano is None or depois[:4] == str(n_ano) else None,
        "tipo": tipo, "tipos": [t for t in banco.TIPOS_ATIVO if t in tipos_presentes], "nomes_tipo": dados.NOMES_TIPO,
        "ativo": ativo, "ativos": ativos, "do_mes": do_mes,
        "itens": sorted(itens, key=lambda i: (i["situacao"] == "previsto", i.get("data", ""), -i["valor"])),
        "a_vista": ITENS_A_VISTA, "por_ativo": por_ativo, "total": dividendos.somar(por_ativo),
        "por_tipo": dividendos.por_tipo(r["recebidos"]), "nota_previsto": dados.NOTA_PREVISTO})
