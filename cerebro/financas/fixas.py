"""Contas fixas: luz, internet, aluguel. Repetem todo mês, do mês inicial até o final (opcional)."""

from __future__ import annotations

from cerebro.financas import banco


def _validar_valor(valor: int) -> int:
    if int(valor) <= 0:
        raise ValueError("O valor precisa ser maior que zero.")
    return int(valor)


def _exigir(con, fixa_id: int) -> None:
    if not con.execute("SELECT 1 FROM fin_fixas WHERE id = ?", (fixa_id,)).fetchone():
        raise ValueError("Conta fixa não encontrada.")


def salvar(con, descricao: str, valor: int, dia: int, conta_id: int | None, categoria: str,
           mes_inicio: str, mes_fim: str | None = None, fixa_id: int | None = None) -> int:
    descricao = (descricao or "").strip()
    if not descricao:
        raise ValueError("Descreva a conta fixa.")
    if not 1 <= int(dia) <= 31:
        raise ValueError("Dia de vencimento entre 1 e 31.")
    if conta_id and not banco.conta(con, conta_id):
        raise ValueError("Conta inexistente.")
    mes_inicio = banco.validar_mes(mes_inicio)
    mes_fim = banco.validar_mes(mes_fim) if mes_fim else None
    if mes_fim and mes_fim < mes_inicio:
        raise ValueError("O mês final não pode ser antes do inicial.")
    valores = (descricao, _validar_valor(valor), int(dia), conta_id or None, categoria or "Outros",
               mes_inicio, mes_fim)
    if fixa_id:
        _exigir(con, fixa_id)
        con.execute("UPDATE fin_fixas SET descricao=?, valor=?, dia=?, conta_id=?, categoria=?, "
                    "mes_inicio=?, mes_fim=? WHERE id=?", (*valores, fixa_id))
    else:
        fixa_id = con.execute("INSERT INTO fin_fixas (descricao, valor, dia, conta_id, categoria, "
                              "mes_inicio, mes_fim) VALUES (?,?,?,?,?,?,?)", valores).lastrowid
    con.commit()
    return fixa_id


def valor_do_mes(con, fixa_id: int, mes: str, valor: int) -> None:
    """Troca o valor só naquele mês (a conta de luz que veio mais cara)."""
    _exigir(con, fixa_id)
    con.execute("INSERT INTO fin_fixas_mes (fixa_id, mes, valor) VALUES (?, ?, ?) "
                "ON CONFLICT(fixa_id, mes) DO UPDATE SET valor = excluded.valor",
                (fixa_id, banco.validar_mes(mes), _validar_valor(valor)))
    con.commit()


def listar(con) -> list[dict]:
    return [dict(r) for r in con.execute(
        "SELECT f.*, c.nome AS conta FROM fin_fixas f LEFT JOIN fin_contas c ON c.id = f.conta_id "
        "ORDER BY f.dia, f.id")]


def encerrar(con, fixa_id: int, mes_fim: str) -> None:
    """`mes_fim` é o último mês cobrado. Antes do mês inicial = a conta não chega a existir."""
    _exigir(con, fixa_id)
    con.execute("UPDATE fin_fixas SET mes_fim = ? WHERE id = ?", (banco.validar_mes(mes_fim), fixa_id))
    con.commit()
