"""Receitas, despesas e lançamentos de um período qualquer (valores em centavos).

Mesma regra de `banco.totais_mes`: transferência entre contas e dinheiro de investimento aparecem na lista,
mas não entram em soma nenhuma.
"""

from __future__ import annotations

from cerebro.financas import banco


def _filtro(con, de: str | None, ate: str, categoria: str | None, conta: tuple[str, int | None],
            busca: str | None) -> tuple[str, list]:
    """Trecho do WHERE e os valores. A busca olha descrição e categoria, sem diferenciar acento."""
    filtro, args = "l.data BETWEEN ? AND ?", [de or "", ate]
    if categoria:
        filtro += " AND l.categoria = ?"
        args.append(categoria)
    trecho, conta_id = conta
    if conta_id:
        filtro += f" AND ({trecho})"
        args += [conta_id] * trecho.count("?")
    texto = banco.normalizar(busca or "")
    if texto:
        con.create_function("normalizar", 1, banco.normalizar, deterministic=True)
        filtro += " AND instr(normalizar(l.descricao || ' ' || l.categoria), ?) > 0"
        args.append(texto)
    return filtro, args


def resumo(con, de: str | None, ate: str, categoria: str | None = None, conta_id: int | None = None,
           busca: str | None = None) -> dict:
    """Os lançamentos entram pela data deles, passada ou futura: quem decide até onde vai é `ate`.

    {"meses": [{mes, receitas, despesas}], "categorias": [{categoria, valor}], "receitas", "despesas", "sobra"}.

    Os meses vão do primeiro ao último com lançamento dentro do filtro, sem pular os vazios."""
    filtro, args = _filtro(con, de, ate, categoria, ("l.conta_id = ?", conta_id), busca)
    filtro += " AND l.tipo <> 'transferencia' AND l.origem <> 'investimento'"
    por_mes = {r["mes"]: r for r in con.execute(
        "SELECT substr(l.data, 1, 7) AS mes, " + banco.soma("CASE WHEN l.tipo = 'receita' THEN l.valor END") + " AS receitas, "
        + banco.soma("CASE WHEN l.tipo = 'despesa' THEN l.valor END") + " AS despesas FROM fin_lancamentos l "
        f"WHERE {filtro} GROUP BY 1", args)}
    todos, mes = set(por_mes), banco.no_limite(min(por_mes, default=""))
    while por_mes and mes <= banco.no_limite(max(por_mes)):
        todos.add(mes)
        mes = banco.somar_meses(mes, 1)
    meses = [{"mes": m, "receitas": por_mes[m]["receitas"] if m in por_mes else 0,
              "despesas": por_mes[m]["despesas"] if m in por_mes else 0} for m in sorted(todos)]
    categorias = [dict(r) for r in con.execute(
        f"SELECT l.categoria, {banco.soma('l.valor')} AS valor FROM fin_lancamentos l WHERE {filtro} AND l.tipo = 'despesa' "
        "GROUP BY 1 ORDER BY 2 DESC, 1", args)]
    receitas, despesas = sum(m["receitas"] for m in meses), sum(m["despesas"] for m in meses)
    return {"meses": meses, "categorias": categorias, "receitas": receitas, "despesas": despesas,
            "sobra": receitas - despesas}


def lancamentos(con, de: str | None, ate: str, categoria: str | None = None, conta_id: int | None = None,
                busca: str | None = None, limite: int = 50, mais_novos: bool = True) -> dict:
    """{"lancamentos": os `limite` mais novos (ou os mais antigos primeiro), "total": quantos há}. Com conta, traz as transferências que
    entram e as que saem dela."""
    filtro, args = _filtro(con, de, ate, categoria, ("l.conta_id = ? OR l.conta_destino_id = ?", conta_id), busca)
    total = con.execute(f"SELECT COUNT(*) FROM fin_lancamentos l WHERE {filtro}", args).fetchone()[0]
    ordem = "DESC" if mais_novos else "ASC"
    linhas = con.execute(f"""SELECT l.*, c.nome AS conta, d.nome AS conta_destino FROM fin_lancamentos l
                             JOIN fin_contas c ON c.id = l.conta_id
                             LEFT JOIN fin_contas d ON d.id = l.conta_destino_id
                             WHERE {filtro} ORDER BY l.data {ordem}, l.id {ordem} LIMIT ?""", [*args, limite])
    return {"lancamentos": [dict(r) for r in linhas], "total": total}
