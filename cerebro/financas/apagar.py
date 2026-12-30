"""Contas a pagar do mês: parcelas de dívidas, contas fixas e faturas de cartão.

Cada valor aparece em UM item só. A regra que garante isso:
- parcela ou conta fixa que já tem lançamento vale pelo lançamento. Se ele caiu na fatura de
  um cartão, ela está dentro da fatura; se saiu de outra conta, é um item pago;
- parcela sem lançamento entra na fatura se a dívida é de um cartão com fatura naquele mês;
  senão é um item próprio (cartão não configurado não esconde dívida);
- conta fixa sem lançamento é sempre um item próprio.

A fatura é paga por uma conta corrida em cada cartão (`_quitar`): todo dinheiro que entrou no cartão
paga as faturas da mais antiga para a mais nova, e a sobra passa para as próximas. `fin_pagamentos`
não decide o que está pago: só guarda o que o desfazer precisa remover.

As consultas só calculam. Quem grava é `pagar`, `desfazer` e `registrar_transferencia`: tudo numa
transação só, e cada lançamento criado fica anotado para o desfazer tirar só ele. Valores em centavos.
"""

from __future__ import annotations

import re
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
    data = banco.no_limite(data)
    mes = data[:7]
    while _fechamento(conta, mes) <= data:
        mes = banco.somar_meses(mes, 1)
    return mes


def _configurado(conta: dict | None) -> bool:
    """Cartão com os dois dias e o mês inicial. Sem o mês, compra antiga viraria fatura atrasada."""
    return bool(conta and conta["tipo"] == "cartao" and conta["dia_fechamento"] and conta["dia_vencimento"]
                and conta["fatura_desde"])


def tem_fatura(conta: dict | None, mes: str) -> bool:
    return _configurado(conta) and mes >= conta["fatura_desde"]


def _conta_como_pagamento(conta: dict, lanc: dict) -> bool:
    """Transferência até o vencimento da fatura anterior a `fatura_desde` pagou aquela, que não é controlada."""
    return lanc["data"] > vencimento(conta, banco.somar_meses(conta["fatura_desde"], -1))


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
    """Parcelas da dívida depois das `pagas_inicio`, cada uma com o lançamento que a pagou (ou None) e a
    `quitacao` que a tirou da lista antes da hora (ou None): sempre as últimas entre as que estão em aberto.

    Primeiro casa pelo `ref_mes`. O que sobra (lançamento antigo, sem `ref_mes`, ou de um mês fora
    do plano) quita as parcelas abertas em ordem: o n-ésimo pagamento, a n-ésima parcela. Assim a
    quantidade de pagas é sempre a mesma de `dividas.listar`.
    """
    inicio = divida["data_inicio"][:7]
    parcelas = [{"divida": divida, "n": n, "mes": banco.somar_meses(inicio, n - 1), "lanc": None, "quitacao": None}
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
    abertas = [p for p in parcelas if p["lanc"] is None]
    for q in divida["quitacoes"]:
        for _ in range(min(q["parcelas"], len(abertas))):
            abertas.pop()["quitacao"] = q
    return parcelas


def parcelas(con, divida: dict) -> list[dict]:
    """`_parcelas` de uma dívida de `dividas.obter`: {'mes', 'lanc', 'quitacao', ...} em ordem de mês."""
    return _parcelas(divida, [dict(r) for r in con.execute(
        "SELECT * FROM fin_lancamentos WHERE divida_id = ? ORDER BY id", (divida["id"],))])


def _sem_despesa(parte: dict) -> bool:
    """Parcela prevista na fatura que ainda não virou lançamento."""
    return parte["tipo"] == "parcela" and parte["lancamento_id"] is None


def _quitar(contas: dict, fatura, faturas: dict, lancs: list[dict], na_fatura: dict,
            mes_do_paguei: dict[int, str]) -> None:
    """Preenche `valor`, `pago` e `pago_por` de cada fatura pela conta corrida do cartão.

    `pago_por`: transferências que quitaram a fatura, na ordem em que o dinheiro entrou.

    Crédito: transferências para o cartão e o que os estornos passam das compras. A do "Paguei" vale se
    a fatura que ela pagou ainda é controlada; as outras, pela data. O que ficou de fora (compras e
    pagamentos de antes da primeira fatura) só serve para saber quanto do saldo inicial ainda existe.
    """
    cartoes = {c["id"]: c for c in contas.values() if _configurado(c)}
    credito: dict[int, list] = {i: [] for i in cartoes}        # (data, valor, transferência ou None)
    antes = {i: c["saldo_inicial"] for i, c in cartoes.items()}
    for lanc in lancs:
        origem, destino = lanc["conta_id"], lanc["conta_destino_id"]
        if origem in cartoes and lanc["id"] not in na_fatura:
            antes[origem] += lanc["valor"] if lanc["tipo"] == "receita" else -lanc["valor"]
        if destino in cartoes:
            mes = mes_do_paguei.get(lanc["id"])
            conta = tem_fatura(cartoes[destino], mes) if mes else _conta_como_pagamento(cartoes[destino], lanc)
            if conta:
                credito[destino].append((lanc["data"], lanc["valor"], lanc))
            else:
                antes[destino] += lanc["valor"]
    for i, c in cartoes.items():
        if c["saldo_inicial"] >= 0:
            credito[i].append(("", min(max(antes[i], 0), c["saldo_inicial"]), None))
        elif antes[i] < 0:
            fatura(i, c["fatura_desde"])["partes"].insert(0, {
                "tipo": "saldo anterior", "descricao": "Saldo anterior", "data": None,
                "valor": min(-antes[i], -c["saldo_inicial"]), "lancamento_id": None, "divida_id": None})
    for (conta_id, _), fat in faturas.items():
        soma = sum(x["valor"] for x in fat["partes"])
        fat["valor"] = max(soma, 0)
        credito[conta_id].append(("9999", max(-soma, 0), None))
    filas = {i: [(valor, lanc) for _, valor, lanc in sorted(c, key=lambda x: x[0])] for i, c in credito.items()}
    for (conta_id, _), fat in sorted(faturas.items(), key=lambda x: x[0]):
        fila, falta, fat["pago_por"] = filas[conta_id], fat["valor"], []
        while falta and fila:
            valor, lanc = fila.pop(0)
            usado = min(falta, valor)
            falta -= usado
            if usado and lanc:
                fat["pago_por"].append({"id": lanc["id"], "data": lanc["data"]})
            if valor > usado:
                fila.insert(0, (valor - usado, lanc))
        fat["pago"] = fat["valor"] - falta


def _carregar(con) -> dict:
    """Lê tudo uma vez: {'parcelas': fora de fatura, 'fixas', 'faturas': {(cartão, mês): fatura}}."""
    contas = {c["id"]: c for c in banco.contas(con, so_ativas=False)}
    lancs = [dict(r) for r in con.execute("SELECT * FROM fin_lancamentos ORDER BY id")]
    faturas: dict[tuple[int, str], dict] = {}

    def fatura(conta_id: int, mes: str) -> dict:
        return faturas.setdefault((conta_id, mes), {"conta": contas[conta_id], "partes": []})

    da_divida: dict[int, list[dict]] = {}
    da_fixa: dict[int, dict[str, list[dict]]] = {}
    for lanc in lancs:
        if lanc["divida_id"]:
            da_divida.setdefault(lanc["divida_id"], []).append(lanc)
        elif lanc["fixa_id"] and lanc["tipo"] == "despesa":
            mes = lanc["ref_mes"] or lanc["data"][:7]
            da_fixa.setdefault(lanc["fixa_id"], {}).setdefault(mes, []).append(lanc)

    # primeiro casa as parcelas: o mês da parcela decide a fatura do lançamento antigo, sem `ref_mes`
    parcelas = [p for d in dividas.listar(con) for p in _parcelas(d, da_divida.get(d["id"], []))
                if not p["quitacao"]]
    mes_da_parcela = {p["lanc"]["id"]: p["mes"] for p in parcelas if p["lanc"]}

    na_fatura = {}                                      # id do lançamento -> parte da fatura
    for lanc in lancs:
        conta = contas[lanc["conta_id"]]
        if not _configurado(conta):
            continue
        mes = _mes_do_lancamento(conta, lanc, mes_da_parcela)
        if tem_fatura(conta, mes):
            # transferência que sai do cartão (Pix no crédito) é dívida como uma compra, mas não é gasto
            estorno, saida = lanc["tipo"] == "receita", lanc["tipo"] == "transferencia"
            descricao = lanc["descricao"] or (
                f"Transferência para {contas[lanc['conta_destino_id']]['nome']}" if saida else "")
            parte = {"tipo": "estorno" if estorno else "transferencia" if saida else "compra",
                     "descricao": descricao,
                     "data": lanc["data"], "valor": -lanc["valor"] if estorno else lanc["valor"],
                     "lancamento_id": lanc["id"], "divida_id": lanc["divida_id"]}
            fatura(conta["id"], mes)["partes"].append(parte)
            na_fatura[lanc["id"]] = parte

    soltas = []
    for p in parcelas:
        divida, lanc = p["divida"], p["lanc"]
        if lanc and lanc["id"] in na_fatura:
            na_fatura[lanc["id"]]["tipo"] = "parcela"
        elif not lanc and tem_fatura(contas.get(divida["conta_id"]), p["mes"]):
            fatura(divida["conta_id"], p["mes"])["partes"].append({
                "tipo": "parcela", "descricao": f"{divida['descricao']} ({_numero(p)})",
                "data": None, "valor": divida["valor_parcela"], "lancamento_id": None,
                "divida_id": divida["id"]})
        else:
            soltas.append(p)

    pagamentos = [dict(r) for r in con.execute(
        "SELECT p.*, EXISTS (SELECT 1 FROM fin_pagamento_criados c WHERE c.pagamento_id = p.id "
        "AND c.lancamento_id = p.lancamento_id) AS do_paguei FROM fin_pagamentos p ORDER BY p.id")]
    _quitar(contas, fatura, faturas, lancs, na_fatura,
            {p["lancamento_id"]: p["mes"] for p in pagamentos if p["origem"] == "fatura" and p["do_paguei"]})
    for p in pagamentos:
        # o de transferência digitada fica de fora: desfazer não reabre a fatura, só apagar a transferência
        if p["origem"] == "fatura" and p["do_paguei"] and (p["ref_id"], p["mes"]) in faturas:
            faturas[p["ref_id"], p["mes"]]["pagamento_id"] = p["id"]

    transferencia = {p["id"]: p["lancamento_id"] for p in pagamentos}
    for (conta_id, mes), fat in faturas.items():
        if "pagamento_id" in fat:
            # o dinheiro paga da mais antiga para a mais nova: tirar este com outro depois dele reabriria a errada
            meu = transferencia[fat["pagamento_id"]]
            depois = [m for (c, m), f in faturas.items() if c == conta_id and m > mes
                      and any(t["id"] != meu for t in f["pago_por"])]
            if depois:
                fat["desfazer_antes"] = _desfazer_antes(faturas[conta_id, max(depois)], max(depois), meu)

    # o que tem de ser pago primeiro: parcela e fatura só se pagam em ordem
    primeira: dict[tuple[str, int], dict] = {}
    for p in soltas:
        if not p["lanc"]:
            _guardar_menor(primeira, ("parcela", p["divida"]["id"]), p["mes"], f" ({_numero(p)})")
    for (conta_id, mes), fat in faturas.items():
        if fat["pago"] < fat["valor"]:
            _guardar_menor(primeira, ("fatura", conta_id), mes)
    valores = {(r["fixa_id"], r["mes"]): r["valor"] for r in con.execute("SELECT * FROM fin_fixas_mes")}
    return {"contas": contas, "parcelas": soltas, "faturas": faturas, "na_fatura": na_fatura,
            "fixas": [{**f, "lancs": da_fixa.get(f["id"], {})} for f in fixas.listar(con)],
            "valores_fixas": valores, "primeira": primeira,
            "pagamentos": {(p["origem"], p["ref_id"], p["lancamento_id"]): p["id"] for p in pagamentos}}


# ---------------------------------------------------------------- itens
def _guardar_menor(primeira: dict, chave: tuple[str, int], mes: str, numero: str = "") -> None:
    if chave not in primeira or mes < primeira[chave]["mes"]:
        primeira[chave] = {"mes": mes, "numero": numero}


def _pagar_antes(base: dict, origem: str, ref_id: int, mes: str) -> str | None:
    """Por que este item ainda não pode ser pago; None se pode."""
    antes = base["primeira"].get((origem, ref_id))
    if not antes or antes["mes"] >= mes:
        return None
    if origem == "fatura":
        return f"Pague primeiro a fatura de {_mes_br(antes['mes'])} deste cartão."
    return f"Pague primeiro a parcela de {_mes_br(antes['mes'])}{antes['numero']}."


def _numero(parcela: dict) -> str:
    return f"parcela {parcela['n']} de {parcela['divida']['qtd_parcelas']}"


def _item(base: dict, hoje: str, origem: str, ref_id: int, mes: str, vence: str, descricao: str,
          detalhe: str, conta_id: int | None, valor: int, pago: int, pagamento_id: int | None, **extra) -> dict:
    """`pagamento_id`: último "Paguei" deste item, para o desfazer (None se não houve).
    `pagar_antes`: o que precisa ser pago primeiro, em texto (None se este já pode ser pago).
    `desfazer_antes`: o que precisa ser desfeito primeiro (None se dá para desfazer); só existe em fatura."""
    falta = max(valor - pago, 0)
    situacao = "paga" if falta == 0 else "atrasada" if vence < hoje else "a pagar"
    conta = base["contas"].get(conta_id)
    return {"id": f"{origem}:{ref_id}:{mes}", "origem": origem, "ref_id": ref_id, "mes": mes,
            "vencimento": vence, "descricao": descricao, "detalhe": detalhe, "conta_id": conta_id,
            "conta": conta["nome"] if conta else None, "valor": valor, "pago": pago, "falta": falta,
            "situacao": situacao, "pagamento_id": pagamento_id,
            "pagar_antes": _pagar_antes(base, origem, ref_id, mes) if falta else None, "desfazer_antes": None, **extra}


def _itens(base: dict, mes: str, hoje: str) -> list[dict]:
    def pagamento(origem: str, ref_id: int, lancs: list[dict]) -> int | None:
        # pelo lançamento que quitou o item, e não só pelo número: o de uma dívida apagada é reaproveitado
        return max((base["pagamentos"].get((origem, ref_id, x["id"]), 0) for x in lancs), default=0) or None

    itens = []
    for p in base["parcelas"]:
        if p["mes"] != mes:
            continue
        d, lanc = p["divida"], p["lanc"]
        valor = lanc["valor"] if lanc else d["valor_parcela"]
        itens.append(_item(base, hoje, "parcela", d["id"], mes, banco.dia_no_mes(mes, d["dia_vencimento"]),
                           d["descricao"], _numero(p), lanc["conta_id"] if lanc else d["conta_id"],
                           valor, valor if lanc else 0, pagamento("parcela", d["id"], [lanc] if lanc else []),
                           lancamento_id=lanc["id"] if lanc else None))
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
                           "conta fixa", fora[0]["conta_id"] if fora else f["conta_id"], valor, pago,
                           pagamento("fixa", f["id"], fora), lancamento_id=fora[-1]["id"] if fora else None))
    for (conta_id, mes_fatura), fat in base["faturas"].items():
        if mes_fatura != mes:
            continue
        inicio, fim = ciclo(fat["conta"], mes)
        ultimo = date.fromisoformat(fim) - timedelta(days=1)
        detalhe = f"compras de {date.fromisoformat(inicio):%d/%m} a {ultimo:%d/%m}"
        itens.append(_item(base, hoje, "fatura", conta_id, mes, vencimento(fat["conta"], mes),
                           f"Fatura {fat['conta']['nome']}", detalhe, conta_id, fat["valor"], fat["pago"],
                           fat.get("pagamento_id"),
                           partes=fat["partes"], pago_por=fat["pago_por"],
                           desfazer_antes=fat.get("desfazer_antes")))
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
        m = banco.no_limite(_primeiro_mes(base, mes))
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
    return _divida_total(_carregar(con))


def mes_e_divida(con, mes: str) -> tuple[dict, dict]:
    """(`do_mes`, `divida_total`) lendo o banco uma vez só."""
    base = _carregar(con)
    return _resumir(base, banco.validar_mes(mes), banco.hoje()), _divida_total(base)


def divida_dos_cartoes(con) -> dict[int, int]:
    """{cartão: o que falta pagar do que já foi lançado nele}. A soma é `divida_total(con)["cartoes"]`."""
    return _dividas(_carregar(con))[1]


def _divida_total(base: dict) -> dict:
    return _dividas(base)[0]


def _dividas(base: dict) -> tuple[dict, dict[int, int]]:
    parcelas = sum(p["divida"]["valor_parcela"] for p in base["parcelas"] if not p["lanc"])
    por_cartao = {c["id"]: 0 if _configurado(c) else max(-c["saldo"], 0)
                  for c in base["contas"].values() if c["tipo"] == "cartao"}
    for (conta_id, _), fat in base["faturas"].items():
        a_lancar = sum(x["valor"] for x in fat["partes"] if _sem_despesa(x))
        lancado = sum(x["valor"] for x in fat["partes"]) - a_lancar - fat["pago"]
        por_cartao[conta_id] += max(lancado, 0)
        parcelas += max(a_lancar + min(lancado, 0), 0)   # sobra de pagamento ou estorno abate a parcela
    cartoes = sum(por_cartao.values())
    return {"parcelas": parcelas, "cartoes": cartoes, "total": parcelas + cartoes}, por_cartao


# ---------------------------------------------------------------- pagar e desfazer
def _desfazer_antes(seguinte: dict, mes: str, meu: int) -> str:
    """O que tirar primeiro: a fatura seguinte paga pelo "Paguei" ou, sem ele, a transferência digitada."""
    if "pagamento_id" in seguinte:
        return f"Para desfazer, desfaça antes a fatura de {_mes_br(mes)} deste cartão."
    dias = [f"{d[8:10]}/{d[5:7]}" for d in sorted(t["data"] for t in seguinte["pago_por"] if t["id"] != meu)]
    quais = f"a transferência de {dias[0]}" if len(dias) == 1 else f"as transferências de {', '.join(dias[:-1])} e {dias[-1]}"
    return (f"Para desfazer, apague antes {quais} que {'pagou' if len(dias) == 1 else 'pagaram'} "
            f"a fatura de {_mes_br(mes)} deste cartão.")


def _mes_br(mes: str) -> str:
    return f"{mes[5:7]}/{mes[:4]}"


def _separar_id(item_id: str) -> tuple[str, int, str]:
    partes = str(item_id or "").split(":")
    if len(partes) != 3 or partes[0] not in ("parcela", "fixa", "fatura") or not re.fullmatch(r"[0-9]{1,18}", partes[1]):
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
                raise ValueError(f"Essa parcela está na fatura do {banco.cartao_por_extenso(fat['conta']['nome'])} "
                                 f"de {_mes_br(mes)}. Pague a fatura.")
        if origem == "fixa" and any(f["id"] == ref_id and f["lancs"].get(mes) for f in base["fixas"]):
            raise ValueError("Essa conta já foi lançada no cartão e está na fatura dele.")
        raise ValueError("Conta a pagar não encontrada.")
    if item["valor"] == 0:
        raise ValueError(f"{item['descricao']} de {_mes_br(mes)} não tem valor a pagar.")
    if item["falta"] == 0:
        raise ValueError(f"{item['descricao']} de {_mes_br(mes)} já está paga.")
    if item["pagar_antes"]:
        raise ValueError(item["pagar_antes"])
    return item


def _conta_do_pagamento(con, base: dict, item: dict, conta_id: int | None) -> int:
    """Conta escolhida, ou a do item, ou a padrão; nunca uma inativa. Só conta fixa pode ser paga com cartão."""
    if conta_id is None and item["origem"] != "fatura":
        do_item = base["contas"].get(item["conta_id"])
        # parcela de cartão sem fatura: pagar é tirar dinheiro da conta, não comprar de novo no cartão
        if do_item and do_item["ativa"] and (item["origem"] == "fixa" or do_item["tipo"] != "cartao"):
            conta_id = do_item["id"]
    conta = base["contas"].get(int(conta_id)) if conta_id is not None else banco.conta_padrao(con)
    if not conta:
        raise ValueError("Conta inexistente.")
    if not conta["ativa"]:
        raise ValueError(f"A conta {conta['nome']} está inativa. Escolha outra.")
    if conta["tipo"] == "cartao" and item["origem"] != "fixa":
        raise ValueError("Escolha uma conta corrente ou carteira para fazer este pagamento.")
    return conta["id"]


def _anotar(con, origem: str, ref_id: int, mes: str, lancamento_id: int) -> int:
    return con.execute("INSERT INTO fin_pagamentos (origem, ref_id, mes, lancamento_id) VALUES (?, ?, ?, ?)",
                       (origem, ref_id, mes, lancamento_id)).lastrowid


def _anotar_criado(con, pagamento_id: int, lancamento_id: int) -> None:
    con.execute("INSERT INTO fin_pagamento_criados (pagamento_id, lancamento_id) VALUES (?, ?)",
                (pagamento_id, lancamento_id))


def _lancar_parcelas_da_fatura(con, cartao: dict, mes: str, partes: list[dict], pagamento_id: int,
                               data: str) -> None:
    """Cria a despesa de cada parcela da fatura que ainda não tem, com data dentro do período dela."""
    inicio, fim = ciclo(cartao, mes)
    ultimo = (date.fromisoformat(fim) - timedelta(days=1)).isoformat()
    for parte in partes:
        if _sem_despesa(parte):
            _anotar_criado(con, pagamento_id, banco.lancar(
                con, max(inicio, min(data, ultimo)), parte["descricao"], parte["valor"], "despesa", cartao["id"],
                categoria=dividas.CATEGORIA, divida_id=parte["divida_id"], origem="divida",
                ref_mes=mes, commit=False))


def pagar(con, item_id: str, conta_id: int | None = None, data: str | None = None) -> int:
    """Paga o que falta do item (`id` de `do_mes`) e devolve o id do pagamento.

    Parcela e conta fixa viram despesa. Fatura vira transferência para o cartão, porque as compras
    dela já são despesas; as parcelas que ainda não têm despesa ganham uma.
    """
    with banco.transacao(con):
        return pagar_sem_fechar(con, item_id, conta_id, data)


def pagar_sem_fechar(con, item_id: str, conta_id: int | None = None, data: str | None = None) -> int:
    """O miolo do pagar, sem fechar a transação (usado também pela importação de extrato)."""
    data = banco.validar_data(data) if data else banco.hoje().isoformat()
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
    pagamento_id = _anotar(con, origem, ref_id, mes, lid)
    _anotar_criado(con, pagamento_id, lid)
    if origem == "fatura":
        _lancar_parcelas_da_fatura(con, base["contas"][ref_id], mes, item["partes"], pagamento_id, data)
    return pagamento_id


def desfazer(con, pagamento_id: int) -> None:
    """Tira o pagamento e só os lançamentos que ele criou.

    Transferência digitada à mão fica, e o dinheiro dela continua pagando a fatura: para reabrir, apague
    a transferência (`banco.excluir`).
    """
    with banco.transacao(con):
        if not con.execute("SELECT 1 FROM fin_pagamentos WHERE id = ?", (pagamento_id,)).fetchone():
            raise ValueError("Pagamento não encontrado.")
        remover(con, pagamento_id)


def desfazer_item(con, item_id: str) -> dict:
    """Desfaz o pagamento de um item de `do_mes` e devolve o item. Serve também para a parcela paga antes de
    existir o registro de pagamentos: aí apaga o lançamento dela."""
    with banco.transacao(con):
        origem, ref_id, mes = _separar_id(item_id)
        chave = f"{origem}:{ref_id}:{mes}"
        item = next((i for i in _itens(_carregar(con), mes, banco.hoje().isoformat()) if i["id"] == chave), None)
        if not item or not item["pago"]:
            raise ValueError("Esta conta não está paga. Atualize a página para ver como ela está agora.")
        if item["desfazer_antes"]:
            raise ValueError(item["desfazer_antes"])
        if item["pagamento_id"]:
            remover(con, item["pagamento_id"])
        elif item.get("lancamento_id"):
            con.execute("DELETE FROM fin_lancamentos WHERE id = ?", (item["lancamento_id"],))
        else:
            raise ValueError("Esta fatura foi paga por uma transferência. Para desfazer, apague a transferência.")
        return item


def remover(con, pagamento_id: int) -> None:
    """O miolo do desfazer, sem fechar a transação (usado também por `banco.excluir`)."""
    criados = [r[0] for r in con.execute(
        "SELECT lancamento_id FROM fin_pagamento_criados WHERE pagamento_id = ?", (pagamento_id,))]
    con.execute("DELETE FROM fin_pagamentos WHERE id = ?", (pagamento_id,))
    con.executemany("DELETE FROM fin_lancamentos WHERE id = ?", [(lid,) for lid in criados])


def pagamentos_do_lancamento(con, lancamento_id: int) -> list[dict]:
    """Pagamentos a que o lançamento pertence: como principal ou como parcela criada junto."""
    return [dict(r) for r in con.execute(
        "SELECT * FROM fin_pagamentos WHERE lancamento_id = ? OR id IN "
        "(SELECT pagamento_id FROM fin_pagamento_criados WHERE lancamento_id = ?) ORDER BY id",
        (lancamento_id, lancamento_id))]


def registrar_transferencia(con, lancamento_id: int) -> None:
    """Depois de uma transferência para um cartão, lança as parcelas das faturas que ficaram quitadas.

    O pagamento em si não precisa de registro: `_quitar` já conta a transferência. Aqui só se cria a
    despesa das parcelas que ainda não têm, presas a ela: apagar a transferência apaga as parcelas.
    Fatura cujo período ainda não começou na data dela fica de fora: a sobra não lança parcela futura.
    Chamar depois de gravar a transferência e na mesma transação.
    """
    lanc = banco.lancamento(con, lancamento_id)
    cartao = banco.conta(con, lanc["conta_destino_id"])
    if not _configurado(cartao) or not _conta_como_pagamento(cartao, lanc):
        return
    base = _carregar(con)
    for (conta_id, mes), fat in sorted(base["faturas"].items(), key=lambda x: x[0]):
        if (conta_id == cartao["id"] and fat["pago"] == fat["valor"] and ciclo(cartao, mes)[0] <= lanc["data"]
                and any(map(_sem_despesa, fat["partes"]))):
            pagamento_id = _anotar(con, "fatura", conta_id, mes, lancamento_id)
            _lancar_parcelas_da_fatura(con, cartao, mes, fat["partes"], pagamento_id, lanc["data"])


def proxima_parcela(con, divida_id: int) -> str | None:
    """`id` do item da parcela aberta mais antiga da dívida (fora de fatura de cartão)."""
    meses = [p["mes"] for p in _carregar(con)["parcelas"] if p["divida"]["id"] == divida_id and not p["lanc"]]
    return f"parcela:{divida_id}:{min(meses)}" if meses else None
