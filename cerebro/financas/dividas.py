"""Dívidas e parcelamentos (o mesmo controle da planilha: parcela, quantidade, vencimento, banco).

- `data_inicio` é o mês da 1ª parcela.
- Parcelas pagas = `pagas_inicio` (as que já estavam pagas ao cadastrar) + lançamentos
  ligados à dívida. Assim, apagar o lançamento de uma parcela ("desfazer") volta a parcela.
"""

from __future__ import annotations

import calendar
from datetime import date

from cerebro.financas import banco

CATEGORIA = "Dívidas e parcelas"


def _vencimento(mes: str, dia: int) -> str:
    a, m = int(mes[:4]), int(mes[5:7])
    return date(a, m, min(max(int(dia), 1), calendar.monthrange(a, m)[1])).isoformat()


def _montar(r: dict, mes_ref: str) -> dict:
    d = dict(r)
    d["pagas"] = min(d["pagas_inicio"] + d.pop("pagas_lanc", 0), d["qtd_parcelas"])
    d["restantes"] = d["qtd_parcelas"] - d["pagas"]
    d["total_restante"] = d["restantes"] * d["valor_parcela"]
    inicio = d["data_inicio"][:7]
    d["mes_final"] = banco.somar_meses(inicio, d["qtd_parcelas"] - 1)
    if d["restantes"] == 0:
        d["status"], d["proxima_mes"], d["proximo_vencimento"] = "QUITADA", None, None
    else:
        d["proxima_mes"] = banco.somar_meses(inicio, d["pagas"])
        d["proximo_vencimento"] = _vencimento(d["proxima_mes"], d["dia_vencimento"])
        if d["proxima_mes"] < mes_ref:
            d["status"] = "ATRASADA"
        elif d["proxima_mes"] == mes_ref:
            d["status"] = "PAGAR"
        else:
            d["status"] = "PAGO"       # a parcela deste mês já foi paga (ou ainda não começou)
    d["ainda_nao_comecou"] = inicio > mes_ref
    return d


def listar(con, mes_ref: str | None = None, incluir_quitadas: bool = True) -> list[dict]:
    mes_ref = mes_ref or banco.mes_atual()
    linhas = con.execute("""
        SELECT d.*, c.nome AS conta,
               (SELECT COUNT(*) FROM fin_lancamentos l WHERE l.divida_id = d.id) AS pagas_lanc
        FROM fin_dividas d LEFT JOIN fin_contas c ON c.id = d.conta_id ORDER BY d.dia_vencimento, d.id""")
    todas = [_montar(dict(r), mes_ref) for r in linhas]
    if not incluir_quitadas:
        todas = [d for d in todas if d["restantes"] > 0]
    ordem = {"ATRASADA": 0, "PAGAR": 1, "PAGO": 2, "QUITADA": 3}
    return sorted(todas, key=lambda d: (ordem[d["status"]], d["dia_vencimento"], d["id"]))


def obter(con, divida_id: int, mes_ref: str | None = None) -> dict | None:
    return next((d for d in listar(con, mes_ref) if d["id"] == int(divida_id)), None)


def total_restante(con) -> int:
    return sum(d["total_restante"] for d in listar(con, incluir_quitadas=False))


def do_mes(con, mes_ref: str | None = None) -> list[dict]:
    """O que ainda falta pagar no mês (inclui atrasadas)."""
    return [d for d in listar(con, mes_ref) if d["status"] in ("PAGAR", "ATRASADA")]


def salvar(con, descricao: str, data_inicio: str, valor_parcela: int, qtd_parcelas: int,
           dia_vencimento: int, conta_id: int | None, pagas_inicio: int = 0,
           divida_id: int | None = None) -> int:
    descricao = (descricao or "").strip()
    if not descricao:
        raise ValueError("Descreva a dívida.")
    if int(valor_parcela) <= 0 or int(qtd_parcelas) <= 0:
        raise ValueError("Valor da parcela e quantidade precisam ser maiores que zero.")
    if not 1 <= int(dia_vencimento) <= 31:
        raise ValueError("Dia de vencimento entre 1 e 31.")
    if not 0 <= int(pagas_inicio) <= int(qtd_parcelas):
        raise ValueError("Parcelas já pagas não pode passar da quantidade de parcelas.")
    valores = (descricao, banco.validar_data(data_inicio), int(valor_parcela), int(qtd_parcelas),
               int(pagas_inicio), int(dia_vencimento), conta_id or None)
    if divida_id:
        con.execute("UPDATE fin_dividas SET descricao=?, data_inicio=?, valor_parcela=?, qtd_parcelas=?, "
                    "pagas_inicio=?, dia_vencimento=?, conta_id=? WHERE id=?", (*valores, divida_id))
    else:
        divida_id = con.execute("INSERT INTO fin_dividas (descricao, data_inicio, valor_parcela, qtd_parcelas, "
                                "pagas_inicio, dia_vencimento, conta_id) VALUES (?,?,?,?,?,?,?)",
                                valores).lastrowid
    con.commit()
    return divida_id


def excluir(con, divida_id: int) -> None:
    """Apaga a dívida. Os lançamentos das parcelas pagas ficam (já saíram da conta)."""
    con.execute("UPDATE fin_lancamentos SET divida_id = NULL WHERE divida_id = ?", (divida_id,))
    con.execute("DELETE FROM fin_dividas WHERE id = ?", (divida_id,))
    con.commit()


def pagar(con, divida_id: int, data: str | None = None, conta_id: int | None = None) -> tuple[int, dict]:
    """Paga a próxima parcela: grava uma despesa na conta da dívida. Devolve (id do lançamento, dívida)."""
    d = obter(con, divida_id)
    if not d:
        raise ValueError(f"Dívida {divida_id} não encontrada.")
    if d["restantes"] == 0:
        raise ValueError(f"A dívida \"{d['descricao']}\" já está quitada.")
    conta_id = conta_id or d["conta_id"] or banco.conta_padrao(con)["id"]
    n = d["pagas"] + 1
    lid = banco.lancar(con, data or banco.hoje().isoformat(),
                       f"{d['descricao']} (parcela {n}/{d['qtd_parcelas']})", d["valor_parcela"],
                       "despesa", conta_id, categoria=CATEGORIA, divida_id=d["id"], origem="divida")
    return lid, obter(con, divida_id)
