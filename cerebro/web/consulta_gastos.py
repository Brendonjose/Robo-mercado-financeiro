"""Receitas e despesas de um período qualquer, por mês e por categoria (valores em centavos).

Mesma regra de `banco.totais_mes`: transferência entre contas e dinheiro de investimento não contam.
"""

from __future__ import annotations

from cerebro.financas import banco


def resumo(con, de: str | None, ate: str, categoria: str | None = None, conta_id: int | None = None) -> dict:
    """{"meses": [{mes, receitas, despesas}], "categorias": [{categoria, valor}], "receitas", "despesas", "sobra"}.

    Os meses vão do primeiro ao último com lançamento dentro do filtro, sem pular os vazios."""
    filtro = "tipo <> 'transferencia' AND origem <> 'investimento' AND data BETWEEN ? AND ?"
    args: list = [de or "", ate]
    for coluna, valor in (("categoria", categoria), ("conta_id", conta_id)):
        if valor:
            filtro += f" AND {coluna} = ?"
            args.append(valor)
    por_mes = {r["mes"]: r for r in con.execute(
        "SELECT substr(data, 1, 7) AS mes, SUM(CASE WHEN tipo = 'receita' THEN valor ELSE 0 END) AS receitas, "
        f"SUM(CASE WHEN tipo = 'despesa' THEN valor ELSE 0 END) AS despesas FROM fin_lancamentos "
        f"WHERE {filtro} GROUP BY 1", args)}
    meses, mes = [], min(por_mes, default="")
    while mes and mes <= max(por_mes):
        r = por_mes.get(mes)
        meses.append({"mes": mes, "receitas": r["receitas"] if r else 0, "despesas": r["despesas"] if r else 0})
        mes = banco.somar_meses(mes, 1)
    categorias = [dict(r) for r in con.execute(
        f"SELECT categoria, SUM(valor) AS valor FROM fin_lancamentos WHERE {filtro} AND tipo = 'despesa' "
        "GROUP BY 1 ORDER BY 2 DESC, 1", args)]
    receitas, despesas = sum(m["receitas"] for m in meses), sum(m["despesas"] for m in meses)
    return {"meses": meses, "categorias": categorias, "receitas": receitas, "despesas": despesas,
            "sobra": receitas - despesas}
