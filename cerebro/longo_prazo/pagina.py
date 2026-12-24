"""Contas que só as telas do robô de longo prazo usam. A arrumação em texto fica em cerebro/web/longo_prazo.py.

None = sem dado, como em indicadores.py.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Collection
from datetime import date, timedelta
from typing import TYPE_CHECKING

from cerebro.longo_prazo import busca, indicadores, precos

if TYPE_CHECKING:
    from cerebro.longo_prazo.universo import Papel


# ---------- metas ----------

def andamento(atual: float | None, meta: float) -> int | None:
    """Quanto da meta já foi, de 0 a 100. Só dá 100 quando ela foi batida: 99,9% continua 99."""
    if atual is None:
        return None
    return 100 if atual >= meta else min(99, max(0, math.floor(100 * atual / meta)))


def lugar_na_faixa(v: float | None, minimo: float, maximo: float) -> str | None:
    """abaixo | dentro | acima."""
    if v is None:
        return None
    return "abaixo" if v < minimo else "acima" if v > maximo else "dentro"


# ---------- papel ----------

def valor_patrimonial_da_cota(preco: float | None, pvp: float | None) -> float | None:
    return preco / pvp if preco and pvp else None


def crescimento_do_lucro(lucros: Collection[float]) -> float | None:
    """Do primeiro ao último dos 5 anos. Lucro inicial zero ou negativo não dá porcentagem que faça sentido."""
    lucros = list(lucros)
    return lucros[-1] / lucros[0] - 1 if len(lucros) == indicadores.ANOS and lucros[0] > 0 else None


def distancia_do_justo(preco: float | None, justo: float | None) -> float | None:
    """-0,2 = o preço está 20% abaixo."""
    return preco / justo - 1 if preco and justo else None


def dividendo_segura_a_sugestao(s: dict, limites: dict) -> bool:
    """Tem selo Aprovada, mas a sugestão de compra a deixa de fora porque o dividendo está saindo dos 12 meses."""
    return s["nivel"] == "aprovada" and busca._cai_do_minimo(s, limites)


def ha_como_comparar(con: sqlite3.Connection, tickers: Collection[str], hoje: date, dias: int) -> bool:
    """Algum destes papéis tinha selo, com dados, há pelo menos `dias` dias?"""
    limite = (hoje - timedelta(days=dias)).isoformat()
    return any(con.execute("SELECT 1 FROM lp_selos WHERE ticker = ? AND data <= ? AND nivel <> 'sem_dados' LIMIT 1",
                           (t, limite)).fetchone() for t in tickers)


# ---------- preço no fim de cada ano ----------

def _por_acao(con: sqlite3.Connection, papel: Papel, balanco: dict | None, desdobramentos: list) -> float | None:
    """Por quanto multiplicar o lucro e o patrimônio do ano para ter o valor por papel, na quantidade de hoje."""
    acoes = indicadores._acoes(con, papel.cnpj, balanco["fim"], desdobramentos) if balanco else None
    return papel.acoes_por_papel / acoes if papel.acoes_por_papel and acoes else None


def precos_por_ano(con: sqlite3.Connection, papel: Papel, hoje: date, limites: dict | None = None) -> list[dict]:
    """Os 5 últimos anos fechados: [{"ano", "preco", "pl", "pvp", "prejuizo"}], do mais antigo ao mais novo.

    Preço do último pregão do ano, lucro e patrimônio do balanço anual. Tudo na quantidade de ações de hoje, para um
    desdobramento não parecer queda. Sem a busca de desdobramentos não dá para saber: tudo None. Se a quantidade
    informada não acompanhou um desdobramento, o ano fica só com o preço."""
    limites = limites or indicadores.carregar_limites()
    pagamentos = indicadores._Dividendos(con, papel.ticker, hoje, limites["busca_dias_max"])
    fechamentos = precos.no_fim_do_ano(con, papel.ticker, pagamentos.anos, hoje) if pagamentos.buscou else {}
    balancos = indicadores._Balancos(con, papel.cnpj, hoje, limites["balanco_meses_max"])
    anuais = {(mes - 1) // 12: b for (mes, meses), b in balancos.linhas.items() if meses == 12}
    linhas = []
    for ano in pagamentos.anos:
        preco, balanco, pl, pvp = fechamentos.get(ano), anuais.get(ano), None, None
        por_acao = _por_acao(con, papel, balanco, pagamentos.desdobramentos) if preco else None
        if por_acao:
            lucro, patrimonio = balanco["lucro"], balanco["patrimonio"]
            pl = indicadores._dividir(preco, None if lucro is None else lucro * por_acao)
            pvp = indicadores._dividir(preco, None if patrimonio is None else patrimonio * por_acao)
            if pvp is not None and not limites["pvp_acao_min"] <= pvp <= limites["pvp_acao_max"]:
                pl = pvp = None         # quantidade de ações mil vezes errada
        linhas.append({"ano": ano, "preco": preco, "pl": pl, "pvp": pvp,
                       "prejuizo": bool(preco and balanco and balanco["lucro"] is not None and balanco["lucro"] < 0)})
    return linhas
