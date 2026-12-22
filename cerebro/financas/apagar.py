"""Contas a pagar do mês: parcelas de dívidas, contas fixas e faturas de cartão.

Cada valor aparece em UM item só. A regra que garante isso:
- parcela ou conta fixa que já tem lançamento vale pelo lançamento. Se ele caiu na fatura de
  um cartão, ela está dentro da fatura; se saiu de outra conta, é um item pago;
- parcela sem lançamento entra na fatura se a dívida é de um cartão com fatura naquele mês;
  senão é um item próprio (cartão não configurado não esconde dívida);
- conta fixa sem lançamento é sempre um item próprio.

As consultas só calculam. Quem grava é `pagar`, `desfazer` e `registrar_transferencia`: tudo numa
transação só, e cada lançamento criado fica anotado para o desfazer tirar só ele. Valores em centavos.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, timedelta

from cerebro.financas import banco, dividas, fixas


# ---------------------------------------------------------------- datas da fatura
def _fechamento(conta: dict, mes: str) -> str:
    """Dia em que fecha a fatura que vence em `mes`."""
    if int(conta["dia_fechamento"]) >= int(conta["dia_vencimento"]):
        mes = banco.somar_meses(mes, -1)
    return banco.dia_no_mes(mes, conta["dia_fechamento"])


def ciclo(conta: dict, mes: str) -> tuple[str, str]:
    """Compras da fatura que vence em `mes`: do início (incluso) ao fim (excluso, dia do fechamento)."""
    return _fechamento(conta, banco.somar_meses(mes, -1)), _fechamento(conta, mes)


def vencimento(conta: dict, mes: str) -> str:
    return banco.dia_no_mes(mes, conta["dia_vencimento"])


def mes_da_fatura(conta: dict, data: str) -> str:
    """Mês de vencimento da fatura em que cai uma compra feita em `data`."""
    mes = data[:7]
    while _fechamento(conta, mes) <= data:
        mes = banco.somar_meses(mes, 1)
    return mes


def _configurado(conta: dict | None) -> bool:
    """Cartão com os dois dias e o mês inicial. Sem o mês, compra antiga viraria fatura atrasada."""
    return bool(conta and conta["tipo"] == "cartao" and conta["dia_fechamento"] and conta["dia_vencimento"]
                and conta["fatura_desde"])


def _tem_fatura(conta: dict | None, mes: str) -> bool:
    return _configurado(conta) and mes >= conta["fatura_desde"]


def _mes_do_lancamento(conta: dict, lanc: dict, mes_da_parcela: dict[int, str]) -> str:
    """Fatura em que entra um lançamento do cartão.

    Parcela: a do mês da parcela. Conta fixa: a da data, porque o `ref_mes` dela só diz qual mês
    da conta foi quitado. O resto: `ref_mes`, se tiver, senão a data.
    """
    if lanc["divida_id"]:
        mes = lanc["ref_mes"] or mes_da_parcela.get(lanc["id"])
    else:
        mes = None if lanc["fixa_id"] else lanc["ref_mes"]
    return mes or mes_da_fatura(conta, lanc["data"])


# ---------------------------------------------------------------- leitura
def _parcelas(divida: dict, lancs: list[dict]) -> list[dict]:
    """Parcelas da dívida depois das `pagas_inicio`, cada uma com o lançamento que a quitou (ou None).

    Primeiro casa pelo `ref_mes`. O que sobra (lançamento antigo, sem `ref_mes`, ou de um mês fora
    do plano) quita as parcelas abertas em ordem: o n-ésimo pagamento, a n-ésima parcela. Assim a
    quantidade de pagas é sempre a mesma de `dividas.listar`.
    """
    inicio = divida["data_inicio"][:7]
    parcelas = [{"divida": divida, "n": n, "mes": banco.somar_meses(inicio, n - 1), "lanc": None}
                for n in range(divida["pagas_inicio"] + 1, divida["qtd_parcelas"] + 1)]
    por_mes = {p["mes"]: p for p in parcelas}
    sobra = []
    for lanc in lancs:
        p = por_mes.get(lanc["ref_mes"])
        if p and p["lanc"] is None:
            p["lanc"] = lanc
        else:
            sobra.append(lanc)
    for p, lanc in zip([p for p in parcelas if p["lanc"] is None], sobra):
        p["lanc"] = lanc
    return parcelas


def _carregar(con) -> dict:
    """Lê tudo uma vez: {'parcelas': fora de fatura, 'fixas', 'faturas': {(cartão, mês): fatura}}."""
    contas = {c["id"]: c for c in banco.contas(con, so_ativas=False)}
    lancs = [dict(r) for r in con.execute("SELECT * FROM fin_lancamentos ORDER BY id")]
    faturas: dict[tuple[int, str], dict] = {}

    def fatura(conta_id: int, mes: str) -> dict:
        return faturas.setdefault((conta_id, mes), {"conta": contas[conta_id], "partes": [], "pago": 0})

    da_divida: dict[int, list[dict]] = {}
    da_fixa: dict[int, dict[str, list[dict]]] = {}
    for lanc in lancs:
        if lanc["divida_id"]:
            da_divida.setdefault(lanc["divida_id"], []).append(lanc)
        elif lanc["fixa_id"] and lanc["tipo"] == "despesa":
            mes = lanc["ref_mes"] or lanc["data"][:7]
            da_fixa.setdefault(lanc["fixa_id"], {}).setdefault(mes, []).append(lanc)

    # primeiro casa as parcelas: o mês da parcela decide a fatura do lançamento antigo, sem `ref_mes`
    parcelas = [p for d in dividas.listar(con) for p in _parcelas(d, da_divida.get(d["id"], []))]
    mes_da_parcela = {p["lanc"]["id"]: p["mes"] for p in parcelas if p["lanc"]}

    na_fatura = {}                                      # id do lançamento -> parte da fatura
    for lanc in lancs:
        conta = contas[lanc["conta_id"]]
        if lanc["tipo"] == "transferencia" or not _configurado(conta):
            continue
        mes = _mes_do_lancamento(conta, lanc, mes_da_parcela)
        if _tem_fatura(conta, mes):
            estorno = lanc["tipo"] == "receita"
            parte = {"tipo": "estorno" if estorno else "compra", "descricao": lanc["descricao"],
                     "data": lanc["data"], "valor": -lanc["valor"] if estorno else lanc["valor"],
                     "lancamento_id": lanc["id"], "divida_id": lanc["divida_id"]}
            fatura(conta["id"], mes)["partes"].append(parte)
            na_fatura[lanc["id"]] = parte

    soltas = []
    for p in parcelas:
        divida, lanc = p["divida"], p["lanc"]
        if lanc and lanc["id"] in na_fatura:
            na_fatura[lanc["id"]]["tipo"] = "parcela"
        elif not lanc and _tem_fatura(contas.get(divida["conta_id"]), p["mes"]):
            fatura(divida["conta_id"], p["mes"])["partes"].append({
                "tipo": "parcela", "descricao": f"{divida['descricao']} ({_numero(p)})",
                "data": None, "valor": divida["valor_parcela"], "lancamento_id": None,
                "divida_id": divida["id"]})
        else:
            soltas.append(p)

    for r in con.execute("SELECT p.ref_id, p.mes, l.valor FROM fin_pagamentos p "
                         "JOIN fin_lancamentos l ON l.id = p.lancamento_id WHERE p.origem = 'fatura'"):
        if _tem_fatura(contas.get(r["ref_id"]), r["mes"]):
            fatura(r["ref_id"], r["mes"])["pago"] += r["valor"]

    valores = {(r["fixa_id"], r["mes"]): r["valor"] for r in con.execute("SELECT * FROM fin_fixas_mes")}
    return {"contas": contas, "parcelas": soltas, "faturas": faturas, "na_fatura": na_fatura,
            "fixas": [{**f, "lancs": da_fixa.get(f["id"], {})} for f in fixas.listar(con)],
            "valores_fixas": valores}


# ---------------------------------------------------------------- itens
def _numero(parcela: dict) -> str:
    return f"parcela {parcela['n']} de {parcela['divida']['qtd_parcelas']}"


def _item(base: dict, hoje: str, origem: str, ref_id: int, mes: str, vence: str, descricao: str,
          detalhe: str, conta_id: int | None, valor: int, pago: int, **extra) -> dict:
    falta = max(valor - pago, 0)
    situacao = "paga" if falta == 0 else "atrasada" if vence < hoje else "a pagar"
    conta = base["contas"].get(conta_id)
    return {"id": f"{origem}:{ref_id}:{mes}", "origem": origem, "ref_id": ref_id, "mes": mes,
            "vencimento": vence, "descricao": descricao, "detalhe": detalhe, "conta_id": conta_id,
            "conta": conta["nome"] if conta else None, "valor": valor, "pago": pago, "falta": falta,
            "situacao": situacao, **extra}


def _itens(base: dict, mes: str, hoje: str) -> list[dict]:
    itens = []
    for p in base["parcelas"]:
        if p["mes"] != mes:
            continue
        d, lanc = p["divida"], p["lanc"]
        valor = lanc["valor"] if lanc else d["valor_parcela"]
        itens.append(_item(base, hoje, "parcela", d["id"], mes, banco.dia_no_mes(mes, d["dia_vencimento"]),
                           d["descricao"], _numero(p), lanc["conta_id"] if lanc else d["conta_id"],
                           valor, valor if lanc else 0))
    for f in base["fixas"]:
        lancs = f["lancs"].get(mes, [])
        fora = [x for x in lancs if x["id"] not in base["na_fatura"]]
        if fora:
            valor = pago = sum(x["valor"] for x in fora)
        elif not lancs and f["mes_inicio"] <= mes <= (f["mes_fim"] or "9999-12"):
            valor, pago = base["valores_fixas"].get((f["id"], mes), f["valor"]), 0
        else:
            continue                                    # fora do período, ou já está na fatura do cartão
        itens.append(_item(base, hoje, "fixa", f["id"], mes, banco.dia_no_mes(mes, f["dia"]), f["descricao"],
                           "conta fixa", fora[0]["conta_id"] if fora else f["conta_id"], valor, pago))
    for (conta_id, mes_fatura), fat in base["faturas"].items():
        if mes_fatura != mes:
            continue
        inicio, fim = ciclo(fat["conta"], mes)
        ultimo = date.fromisoformat(fim) - timedelta(days=1)
        detalhe = f"compras de {date.fromisoformat(inicio):%d/%m} a {ultimo:%d/%m}"
        # crédito maior que as compras não vira valor negativo: não paga as outras contas do mês
        valor = max(sum(x["valor"] for x in fat["partes"]), 0)
        itens.append(_item(base, hoje, "fatura", conta_id, mes, vencimento(fat["conta"], mes),
                           f"Fatura {fat['conta']['nome']}", detalhe, conta_id, valor, fat["pago"],
                           partes=fat["partes"]))
    return sorted(itens, key=lambda i: (i["vencimento"], i["origem"], i["ref_id"]))


def _primeiro_mes(base: dict, padrao: str) -> str:
    meses = [p["mes"] for p in base["parcelas"]] + [m for _, m in base["faturas"]] + \
            [m for f in base["fixas"] for m in (f["mes_inicio"], *f["lancs"])]
    return min(meses, default=padrao)


def _resumir(base: dict, mes: str, hoje: date, conta_id=None, origem=None, situacao=None) -> dict:
    def passa(i: dict) -> bool:
        return ((conta_id is None or i["conta_id"] == int(conta_id))
                and (not origem or i["origem"] == origem) and (not situacao or i["situacao"] == situacao))

    dia = hoje.isoformat()
    itens = [i for i in _itens(base, mes, dia) if passa(i)]
    atrasadas = []
    if mes == dia[:7]:
        m = _primeiro_mes(base, mes)
        while m < mes:
            atrasadas += [i for i in _itens(base, m, dia) if i["falta"] > 0 and passa(i)]
            m = banco.somar_meses(m, 1)
    # da atrasada entra só o que falta: o que já foi pago dela é de outro mês
    atraso = sum(i["falta"] for i in atrasadas)
    return {"itens": itens, "atrasadas": atrasadas,
            "total": sum(i["valor"] for i in itens) + atraso,
            "pago": sum(i["pago"] for i in itens),
            "falta": sum(i["falta"] for i in itens) + atraso}


# ---------------------------------------------------------------- consultas
def do_mes(con, mes: str, hoje: date | None = None, conta_id: int | None = None,
           origem: str | None = None, situacao: str | None = None) -> dict:
    """Itens que vencem no mês. No mês de hoje, traz também as atrasadas de meses anteriores."""
    return _resumir(_carregar(con), banco.validar_mes(mes), hoje or banco.hoje(), conta_id, origem, situacao)


def proximos(con, mes: str, n: int = 12, hoje: date | None = None, **filtros) -> list[dict]:
    """`n` meses a partir de `mes` (incluso), com os mesmos números de `do_mes`."""
    base, mes, hoje = _carregar(con), banco.validar_mes(mes), hoje or banco.hoje()
    saida = []
    for m in (banco.somar_meses(mes, i) for i in range(n)):
        r = _resumir(base, m, hoje, **filtros)
        saida.append({"mes": m, "total": r["total"], "pago": r["pago"], "falta": r["falta"]})
    return saida


def divida_total(con) -> dict:
    """O que falta das parcelas + despesas de cartão ainda não pagas. Conta fixa não é dívida.

    Parcela de cartão ainda sem despesa conta em `parcelas`; depois da despesa, em `cartoes`.
    Cartão não configurado não tem fatura: vale o saldo negativo da conta, que já traz as compras
    e as parcelas lançadas; as que ainda não foram lançadas estão em `parcelas`.
    """
    base = _carregar(con)
    parcelas = sum(p["divida"]["valor_parcela"] for p in base["parcelas"] if not p["lanc"])
    cartoes = sum(max(-c["saldo"], 0) for c in base["contas"].values()
                  if c["tipo"] == "cartao" and not _configurado(c))
    for fat in base["faturas"].values():
        lancado = sum(x["valor"] for x in fat["partes"] if x["lancamento_id"]) - fat["pago"]
        a_lancar = sum(x["valor"] for x in fat["partes"] if not x["lancamento_id"])
        cartoes += max(lancado, 0)
        parcelas += max(a_lancar + min(lancado, 0), 0)   # sobra de pagamento ou estorno abate a parcela
    return {"parcelas": parcelas, "cartoes": cartoes, "total": parcelas + cartoes}


# ---------------------------------------------------------------- pagar e desfazer
@contextmanager
def _transacao(con):
    """Grava tudo ou nada. Trava antes de ler: dois cliques juntos não pagam duas vezes."""
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")
    with con:
        yield


def _mes_br(mes: str) -> str:
    return f"{mes[5:7]}/{mes[:4]}"


def _separar_id(item_id: str) -> tuple[str, int, str]:
    partes = str(item_id or "").split(":")
    if len(partes) != 3 or partes[0] not in ("parcela", "fixa", "fatura") or not partes[1].isdigit():
        raise ValueError("Conta a pagar inválida.")
    return partes[0], int(partes[1]), banco.validar_mes(partes[2])


def _achar_item(base: dict, item_id: str) -> dict:
    """Item que ainda pode ser pago; senão ValueError dizendo por quê."""
    origem, ref_id, mes = _separar_id(item_id)
    chave = f"{origem}:{ref_id}:{mes}"
    item = next((i for i in _itens(base, mes, banco.hoje().isoformat()) if i["id"] == chave), None)
    if not item:
        for (_, m), fat in base["faturas"].items():
            if origem == "parcela" and m == mes and any(x["divida_id"] == ref_id for x in fat["partes"]):
                raise ValueError(f"Essa parcela está na fatura do cartão {fat['conta']['nome']} de "
                                 f"{_mes_br(mes)}. Pague a fatura.")
        if origem == "fixa" and any(f["id"] == ref_id and f["lancs"].get(mes) for f in base["fixas"]):
            raise ValueError("Essa conta já foi lançada no cartão e está na fatura dele.")
        raise ValueError("Conta a pagar não encontrada.")
    if item["valor"] == 0:
        raise ValueError(f"{item['descricao']} de {_mes_br(mes)} não tem valor a pagar.")
    if item["falta"] == 0:
        raise ValueError(f"{item['descricao']} de {_mes_br(mes)} já está paga.")
    if origem == "parcela":
        antes = min((p for p in base["parcelas"]
                     if p["divida"]["id"] == ref_id and not p["lanc"] and p["mes"] < mes),
                    key=lambda p: p["mes"], default=None)
        if antes:
            raise ValueError(f"Pague primeiro a parcela de {_mes_br(antes['mes'])} ({_numero(antes)}).")
    return item


def _conta_do_pagamento(con, base: dict, item: dict, conta_id: int | None) -> int:
    """Conta escolhida, ou a do item, ou a padrão. Só conta fixa pode ser paga com cartão."""
    if conta_id is None and item["origem"] != "fatura":
        do_item = base["contas"].get(item["conta_id"])
        # parcela de cartão sem fatura: pagar é tirar dinheiro da conta, não comprar de novo no cartão
        if do_item and (item["origem"] == "fixa" or do_item["tipo"] != "cartao"):
            conta_id = do_item["id"]
    conta = base["contas"].get(int(conta_id)) if conta_id is not None else banco.conta_padrao(con)
    if not conta:
        raise ValueError("Conta inexistente.")
    if conta["tipo"] == "cartao" and item["origem"] != "fixa":
        raise ValueError("Escolha uma conta corrente ou carteira para fazer este pagamento.")
    return conta["id"]


def _anotar(con, item: dict, lancamento_id: int) -> int:
    return con.execute("INSERT INTO fin_pagamentos (origem, ref_id, mes, lancamento_id) VALUES (?, ?, ?, ?)",
                       (item["origem"], item["ref_id"], item["mes"], lancamento_id)).lastrowid


def _anotar_criado(con, pagamento_id: int, lancamento_id: int) -> None:
    con.execute("INSERT INTO fin_pagamento_criados (pagamento_id, lancamento_id) VALUES (?, ?)",
                (pagamento_id, lancamento_id))


def _lancar_parcelas_da_fatura(con, base: dict, item: dict, pagamento_id: int, data: str) -> None:
    """Cria a despesa de cada parcela da fatura que ainda não tem, com data dentro do período dela."""
    _, fim = ciclo(base["contas"][item["ref_id"]], item["mes"])
    ultimo = (date.fromisoformat(fim) - timedelta(days=1)).isoformat()
    for parte in item["partes"]:
        if parte["lancamento_id"] is None:
            _anotar_criado(con, pagamento_id, banco.lancar(
                con, min(data, ultimo), parte["descricao"], parte["valor"], "despesa", item["ref_id"],
                categoria=dividas.CATEGORIA, divida_id=parte["divida_id"], origem="divida",
                ref_mes=item["mes"], commit=False))


def pagar(con, item_id: str, conta_id: int | None = None, data: str | None = None) -> int:
    """Paga o que falta do item (`id` de `do_mes`) e devolve o id do pagamento.

    Parcela e conta fixa viram despesa. Fatura vira transferência para o cartão, porque as compras
    dela já são despesas; as parcelas que ainda não têm despesa ganham uma.
    """
    data = banco.validar_data(data) if data else banco.hoje().isoformat()
    with _transacao(con):
        base = _carregar(con)
        item = _achar_item(base, item_id)
        origem, ref_id, mes = item["origem"], item["ref_id"], item["mes"]
        conta_id = _conta_do_pagamento(con, base, item, conta_id)
        if origem == "fatura":
            lid = banco.lancar(con, data, f"Pagamento {item['descricao']} {_mes_br(mes)}", item["falta"],
                               "transferencia", conta_id, conta_destino_id=ref_id, origem="fatura",
                               ref_mes=mes, commit=False)
        elif origem == "parcela":
            p = next(p for p in base["parcelas"] if p["divida"]["id"] == ref_id and p["mes"] == mes)
            lid = banco.lancar(con, data, f"{item['descricao']} (parcela {p['n']}/{p['divida']['qtd_parcelas']})",
                               item["falta"], "despesa", conta_id, categoria=dividas.CATEGORIA,
                               divida_id=ref_id, origem="divida", ref_mes=mes, commit=False)
        else:
            fixa = next(f for f in base["fixas"] if f["id"] == ref_id)
            lid = banco.lancar(con, data, item["descricao"], item["falta"], "despesa", conta_id,
                               categoria=fixa["categoria"], fixa_id=ref_id, origem="fixa", ref_mes=mes,
                               commit=False)
        pagamento_id = _anotar(con, item, lid)
        _anotar_criado(con, pagamento_id, lid)
        if origem == "fatura":
            _lancar_parcelas_da_fatura(con, base, item, pagamento_id, data)
    return pagamento_id


def desfazer(con, pagamento_id: int) -> None:
    """Tira o pagamento e só os lançamentos que ele criou. Transferência digitada à mão fica."""
    with _transacao(con):
        if not con.execute("SELECT 1 FROM fin_pagamentos WHERE id = ?", (pagamento_id,)).fetchone():
            raise ValueError("Pagamento não encontrado.")
        remover(con, pagamento_id)


def remover(con, pagamento_id: int) -> None:
    """O miolo do desfazer, sem fechar a transação (usado também por `banco.excluir`)."""
    criados = [r[0] for r in con.execute(
        "SELECT lancamento_id FROM fin_pagamento_criados WHERE pagamento_id = ?", (pagamento_id,))]
    con.execute("DELETE FROM fin_pagamentos WHERE id = ?", (pagamento_id,))
    con.executemany("DELETE FROM fin_lancamentos WHERE id = ?", [(lid,) for lid in criados])


def pagamento_do_lancamento(con, lancamento_id: int) -> dict | None:
    """Pagamento a que o lançamento pertence: o principal ou uma parcela criada junto com a fatura."""
    r = con.execute("SELECT * FROM fin_pagamentos WHERE lancamento_id = ? OR id IN "
                    "(SELECT pagamento_id FROM fin_pagamento_criados WHERE lancamento_id = ?)",
                    (lancamento_id, lancamento_id)).fetchone()
    return dict(r) if r else None


def registrar_transferencia(con, lancamento_id: int) -> int | None:
    """Transferência digitada à mão para um cartão paga a fatura mais antiga que ainda tem falta.

    Só anota: a transferência continua sendo dele. Se ela quita a fatura, as parcelas sem despesa são
    lançadas, como no `pagar`. Devolve o id do pagamento, ou None se é só uma transferência.
    Não fecha a transação: quem chama é `banco.lancar` ou `banco.editar`.
    """
    lanc = banco.lancamento(con, lancamento_id)
    cartao = banco.conta(con, lanc["conta_destino_id"])
    if not _configurado(cartao) or banco.conta(con, lanc["conta_id"])["tipo"] == "cartao":
        return None
    base = _carregar(con)
    for mes in sorted(m for conta_id, m in base["faturas"] if conta_id == cartao["id"]):
        item = next(i for i in _itens(base, mes, banco.hoje().isoformat())
                    if i["id"] == f"fatura:{cartao['id']}:{mes}")
        if item["falta"] > 0:
            pagamento_id = _anotar(con, item, lancamento_id)
            if lanc["valor"] >= item["falta"]:
                _lancar_parcelas_da_fatura(con, base, item, pagamento_id, lanc["data"])
            return pagamento_id
    return None


def proxima_parcela(con, divida_id: int) -> str | None:
    """`id` do item da parcela aberta mais antiga da dívida (fora de fatura de cartão)."""
    meses = [p["mes"] for p in _carregar(con)["parcelas"] if p["divida"]["id"] == divida_id and not p["lanc"]]
    return f"parcela:{divida_id}:{min(meses)}" if meses else None
