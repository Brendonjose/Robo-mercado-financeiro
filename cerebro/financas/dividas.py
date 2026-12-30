"""Dívidas e parcelamentos (o mesmo controle da planilha: parcela, quantidade, vencimento, banco).

- `data_inicio` é o mês da 1ª parcela.
- Parcelas pagas = `pagas_inicio` (as que já estavam pagas ao cadastrar) + lançamentos
  ligados à dívida. Assim, apagar o lançamento de uma parcela ("desfazer") volta a parcela.
- As quitadas antes da hora (`fin_quitacoes`, ver quitacao.py) saem do fim: a dívida fica mais curta.
"""

from __future__ import annotations

from cerebro.financas import banco
from comum.dinheiro import brl, limitar

CATEGORIA = "Dívidas e parcelas"
MAX_PARCELAS = 600                  # 50 anos


class PrecisaConfirmar(ValueError):
    """Dá para salvar, mas a pessoa precisa dizer que é isso mesmo."""


def _montar(r: dict, mes_ref: str) -> dict:
    d = dict(r)
    # linha gravada antes de existir limite: sem isto, a conta de cada parcela travaria o site
    d["qtd_parcelas"], d["data_inicio"] = min(d["qtd_parcelas"], MAX_PARCELAS), banco.no_limite(d["data_inicio"])
    d["pagas_inicio"] = min(d["pagas_inicio"], d["qtd_parcelas"])
    d["pagas"] = min(d["pagas_inicio"] + d.pop("pagas_lanc", 0), d["qtd_parcelas"])
    d["antecipadas"] = min(sum(q["parcelas"] for q in d["quitacoes"]), d["qtd_parcelas"] - d["pagas"])
    d["restantes"] = d["qtd_parcelas"] - d["pagas"] - d["antecipadas"]
    d["total_restante"] = d["restantes"] * d["valor_parcela"]
    inicio = d["data_inicio"][:7]
    d["mes_final"] = banco.somar_meses(inicio, d["qtd_parcelas"] - d["antecipadas"] - 1)
    if d["antecipadas"] and not d["restantes"]:         # terminou no dia em que quitou, ou na última parcela paga
        d["mes_final"] = max([q["data"][:7] for q in d["quitacoes"]] + [d["mes_final"]] * bool(d["pagas"]))
    if d["restantes"] == 0:
        d["status"], d["proxima_mes"], d["proximo_vencimento"] = "QUITADA", None, None
    else:
        d["proxima_mes"] = banco.somar_meses(inicio, d["pagas"])
        d["proximo_vencimento"] = banco.dia_no_mes(d["proxima_mes"], d["dia_vencimento"])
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
    quitacoes = {}
    for q in con.execute("SELECT q.*, l.data, l.valor, c.nome AS conta FROM fin_quitacoes q "
                         "JOIN fin_lancamentos l ON l.id = q.lancamento_id JOIN fin_contas c ON c.id = l.conta_id ORDER BY q.id"):
        quitacoes.setdefault(q["divida_id"], []).append(dict(q))
    todas = [_montar({**dict(r), "quitacoes": quitacoes.get(r["id"], [])}, mes_ref) for r in linhas]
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
           divida_id: int | None = None, chave_importacao: str | None = None, commit: bool = True,
           confirmado: bool = False) -> int:
    """`chave_importacao` só vale na criação. Com `commit=False`, quem chama fecha a transação.

    `confirmado`: a pessoa sabe que diminuir a quantidade tira mais parcelas, além das que ela já quitou antes."""
    descricao = (descricao or "").strip()
    if not descricao:
        raise ValueError("Descreva a dívida.")
    if limitar(int(valor_parcela)) <= 0 or int(qtd_parcelas) <= 0:
        raise ValueError("Valor da parcela e quantidade precisam ser maiores que zero.")
    if int(qtd_parcelas) > MAX_PARCELAS:
        raise ValueError(f"A quantidade de parcelas precisa ser de 1 a {MAX_PARCELAS}.")
    if not 1 <= int(dia_vencimento) <= 31:
        raise ValueError("Dia de vencimento entre 1 e 31.")
    if not 0 <= int(pagas_inicio) <= int(qtd_parcelas):
        raise ValueError("Parcelas já pagas não pode passar da quantidade de parcelas.")
    valores = (descricao, banco.validar_data(data_inicio), int(valor_parcela), int(qtd_parcelas),
               int(pagas_inicio), int(dia_vencimento), conta_id or None)
    if divida_id:
        antes = obter(con, divida_id)
        fora = antes["antecipadas"] if antes else 0
        faltariam = int(qtd_parcelas) - int(pagas_inicio) - (antes["pagas"] - antes["pagas_inicio"]) - fora if fora else 0
        if faltariam < 0:
            raise ValueError(f"Parcelas que você já quitou antes da hora: {fora}. Essa mudança não deixa lugar para "
                             "elas. Desfaça a quitação primeiro.")
        if fora and int(qtd_parcelas) < antes["qtd_parcelas"] and not confirmado:
            raise PrecisaConfirmar(
                f"Parcelas que você já quitou antes da hora: {fora}. Elas já estão descontadas do que falta, não precisa "
                f"diminuir a quantidade. Com {int(qtd_parcelas)} parcelas ao todo, faltariam {faltariam} "
                f"({brl(faltariam * int(valor_parcela))}). Se é isso mesmo, marque a confirmação e salve de novo.")
        con.execute("UPDATE fin_dividas SET descricao=?, data_inicio=?, valor_parcela=?, qtd_parcelas=?, "
                    "pagas_inicio=?, dia_vencimento=?, conta_id=? WHERE id=?", (*valores, divida_id))
    else:
        divida_id = con.execute("INSERT INTO fin_dividas (descricao, data_inicio, valor_parcela, qtd_parcelas, "
                                "pagas_inicio, dia_vencimento, conta_id, chave_importacao) VALUES (?,?,?,?,?,?,?,?)",
                                (*valores, chave_importacao)).lastrowid
    if commit:
        con.commit()
    return divida_id


def excluir(con, divida_id: int) -> None:
    """Apaga a dívida. Os lançamentos das parcelas pagas ficam (já saíram da conta)."""
    with banco.transacao(con):
        # o número da dívida pode ser reaproveitado: o registro de pagamento não pode ficar para outra
        con.execute("DELETE FROM fin_pagamentos WHERE origem = 'parcela' AND ref_id = ?", (divida_id,))
        con.execute("UPDATE fin_lancamentos SET divida_id = NULL WHERE divida_id = ?", (divida_id,))
        con.execute("DELETE FROM fin_dividas WHERE id = ?", (divida_id,))


def pagar(con, divida_id: int, data: str | None = None, conta_id: int | None = None) -> tuple[int, dict]:
    """Paga a parcela aberta mais antiga (por `apagar.pagar`). Devolve (id do lançamento, dívida)."""
    from cerebro.financas import apagar              # aqui dentro: apagar também importa este módulo
    d = obter(con, divida_id)
    if not d:
        raise ValueError(f"Dívida {divida_id} não encontrada.")
    if d["restantes"] == 0:
        raise ValueError(f"A dívida \"{d['descricao']}\" já está quitada.")
    item_id = apagar.proxima_parcela(con, d["id"])
    if not item_id:
        raise ValueError(f"A parcela de \"{d['descricao']}\" entra na fatura do {banco.cartao_por_extenso(d['conta'])}. "
                         "Pague a fatura.")
    pagamento_id = apagar.pagar(con, item_id, conta_id, data)
    lid = con.execute("SELECT lancamento_id FROM fin_pagamentos WHERE id = ?", (pagamento_id,)).fetchone()[0]
    return lid, obter(con, divida_id)
