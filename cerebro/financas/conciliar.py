"""Conferência do extrato com o que já está no sistema, para nada contar duas vezes.

`propor` só sugere pares; quem grava é `importar.importar`, com os que a pessoa confirmou. Ações:
- "lancamento": a linha é um lançamento que já existe (alvo: número dele);
- "item": paga uma parcela ou conta fixa em aberto (alvo: `id` do item de `apagar.do_mes`);
- "parcela": compra do extrato do cartão que é a parcela de uma dívida (alvo: "parcela:dívida:mês");
- "fatura": saída da conta que paga um cartão e vira transferência para ele (alvo: número do cartão).

Vale mesma conta, mesmo valor e até 5 dias de diferença. Parcela de cartão não tem dia certo: vale a
descrição parecida e a mesma fatura. Cada linha e cada alvo entram num par só; ganha a data mais próxima.

A chave da linha fica no lançamento. Uma transferência aparece em dois extratos: a segunda chave vai para
`fin_extrato_visto`. O começo da chave é o número da conta, e diz qual das pontas já foi vista.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from cerebro.financas import apagar, banco, dividas, importar
from comum.dinheiro import brl

DIAS = 5
SEM_DATA = DIAS + 1                       # par só pela descrição: perde para qualquer um com data
PARECIDA = 0.5

_PAGAMENTO = re.compile(r"\b(pagamentos?|pagto|pgto|pag)\b")
# "Estorno de pagamento", "Desconto por pagamento antecipado": dinheiro devolvido, e não a fatura paga
_DEVOLUCAO = re.compile(r"\b(estorn\w*|reembolso|devolucao|desconto|cashback)\b.*\b(pagamentos?|pagto|pgto|pag)\b")
_CARTAO = re.compile(r"\bcartao\b(?! de debito)")
# palavras que não dizem de quem é a compra
_COMUNS = {"parcela", "compra", "cartao", "credito", "pagamento", "das", "dos", "para", "com"}


# ---------------------------------------------------------------- descrição
def credito_de_pagamento(conta: dict, t: dict) -> bool:
    """Entrada no extrato do cartão que é o pagamento da fatura, e não um estorno."""
    texto = banco.normalizar(t["descricao"])
    return (conta["tipo"] == "cartao" and t["valor"] > 0 and bool(_PAGAMENTO.search(texto))
            and not _DEVOLUCAO.search(texto))


def _fala_de_fatura(descricao: str) -> bool:
    texto = banco.normalizar(descricao)
    return bool(re.search(r"\bfatura\b", texto) or (_PAGAMENTO.search(texto) and _CARTAO.search(texto)))


def _palavras(texto: str) -> set[str]:
    return {p for p in re.findall(r"[a-z]{3,}", banco.normalizar(texto)) if p not in _COMUNS}


def _semelhanca(a: str, b: str) -> float:
    """0 a 1: parte das palavras da descrição mais curta que também está na outra."""
    pa, pb = _palavras(a), _palavras(b)
    if not pa or not pb:
        return 0.0
    menor, maior = sorted((pa, pb), key=len)
    iguais = sum(any(p.startswith(q) or q.startswith(p) for q in maior) for p in menor)
    return iguais / len(menor)


def _distancia(a: str, b: str) -> int:
    return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)


def _dia(data: str) -> str:
    return f"{data[8:10]}/{data[5:7]}"


# ---------------------------------------------------------------- chaves já vistas
def ja_vista(con, chave: str) -> bool:
    return bool(con.execute("SELECT 1 FROM fin_lancamentos WHERE chave_importacao = ? "
                            "UNION ALL SELECT 1 FROM fin_extrato_visto WHERE chave = ?", (chave, chave)).fetchone())


def _pontas_vistas(con) -> set[tuple[int, int]]:
    """(lançamento, conta) dos que já têm uma linha do extrato daquela conta."""
    return {(r[0], int(r[1].split("|")[0])) for r in con.execute(
        "SELECT id, chave_importacao FROM fin_lancamentos WHERE chave_importacao IS NOT NULL "
        "UNION ALL SELECT lancamento_id, chave FROM fin_extrato_visto WHERE lancamento_id IS NOT NULL")}


def _guardar_vista(con, chave: str, conta_id: int, t: dict, lid: int | None) -> None:
    con.execute("INSERT INTO fin_extrato_visto (chave, lancamento_id, conta_id, data, valor) VALUES (?, ?, ?, ?, ?)",
                (chave, lid, conta_id, t["data"], t["valor"]))


def _ligar(con, lanc: dict, conta_id: int, t: dict, chave: str) -> None:
    """Guarda a chave da linha no lançamento; se ele já tem a do outro extrato, guarda as duas."""
    if lanc["chave_importacao"]:
        _guardar_vista(con, chave, conta_id, t, lanc["id"])
    else:
        con.execute("UPDATE fin_lancamentos SET chave_importacao = ? WHERE id = ?", (chave, lanc["id"]))


def _creditos_sem_saida(con, valor: int, data: str) -> dict[int, dict]:
    """Créditos de pagamento já vistos em cartões e ainda sem transferência: o mais próximo de cada cartão."""
    achados: dict[int, dict] = {}
    for r in con.execute("SELECT * FROM fin_extrato_visto WHERE lancamento_id IS NULL AND valor = ?", (valor,)):
        dias = _distancia(r["data"], data)
        if dias <= DIAS and dias < achados.get(r["conta_id"], {"dias": DIAS + 1})["dias"]:
            achados[r["conta_id"]] = {**dict(r), "dias": dias}
    return achados


def _ligar_credito(con, lanc: dict) -> None:
    """A transferência apareceu depois do crédito no cartão: ele deixa de estar sem saída."""
    cartao = lanc["conta_destino_id"]
    credito = _creditos_sem_saida(con, lanc["valor"], lanc["data"]).get(cartao)
    if credito and (lanc["id"], cartao) not in _pontas_vistas(con):
        con.execute("UPDATE fin_extrato_visto SET lancamento_id = ? WHERE chave = ?", (lanc["id"], credito["chave"]))


# ---------------------------------------------------------------- o que serve para cada linha
class _APagar:
    """Itens de `apagar.do_mes`, lendo cada mês uma vez só."""

    def __init__(self, con):
        self.con, self.meses = con, {}

    def do_mes(self, mes: str) -> list[dict]:
        if mes not in self.meses:
            self.meses[mes] = apagar.do_mes(self.con, mes)["itens"]
        return self.meses[mes]

    def perto(self, data: str) -> list[dict]:
        """Em aberto, com vencimento a até 5 dias da data."""
        dia = date.fromisoformat(data)
        meses = sorted({(dia + timedelta(days=n)).isoformat()[:7] for n in (-DIAS, 0, DIAS)})
        return [i for m in meses for i in self.do_mes(m)
                if i["falta"] > 0 and _distancia(i["vencimento"], data) <= DIAS]

    def parcelas_do_cartao(self, conta: dict, data: str) -> list[dict]:
        """Parcelas do cartão ainda sem despesa: as da fatura em que a data cai e as que estão fora de fatura."""
        saida = [{"id": i["id"], "valor": i["falta"], "descricao": i["descricao"], "mes": i["mes"],
                  "divida_id": i["ref_id"]}
                 for i in self.perto(data) if i["origem"] == "parcela" and i["conta_id"] == conta["id"]]
        mes = _mes_da_fatura(conta, data)
        for i in self.do_mes(mes) if mes else []:
            if i["origem"] == "fatura" and i["conta_id"] == conta["id"]:
                saida += [{"id": f"parcela:{x['divida_id']}:{mes}", "valor": x["valor"], "descricao": x["descricao"],
                           "mes": mes, "divida_id": x["divida_id"]}
                          for x in i["partes"] if x["tipo"] == "parcela" and x["lancamento_id"] is None]
        return saida


def _mes_da_fatura(conta: dict, data: str) -> str | None:
    """None quando o cartão não tem fatura controlada nessa data."""
    if not (conta["dia_fechamento"] and conta["dia_vencimento"]):
        return None
    mes = apagar.mes_da_fatura(conta, data)
    return mes if apagar.tem_fatura(conta, mes) else None


def _vira_pagamento(contas: dict, conta: dict, lanc: dict, t: dict) -> bool:
    """Pagamento de fatura que entrou como despesa num extrato importado sem conferir."""
    return (credito_de_pagamento(conta, t) and lanc["tipo"] == "despesa"
            and contas[lanc["conta_id"]]["tipo"] != "cartao" and not lanc["divida_id"] and not lanc["fixa_id"]
            and lanc["origem"] != "investimento" and _fala_de_fatura(lanc["descricao"]))


def _mesma_ponta(contas: dict, conta: dict, lanc: dict, t: dict) -> bool:
    """O lançamento mexe nesta conta, no mesmo sentido e com o mesmo valor da linha."""
    if lanc["valor"] != abs(t["valor"]):
        return False
    if t["valor"] < 0:
        return lanc["conta_id"] == conta["id"] and lanc["tipo"] in ("despesa", "transferencia")
    if lanc["tipo"] == "transferencia":
        return lanc["conta_destino_id"] == conta["id"]
    if credito_de_pagamento(conta, t):
        return _vira_pagamento(contas, conta, lanc, t)
    return lanc["tipo"] == "receita" and lanc["conta_id"] == conta["id"]


def _dias_do_lancamento(conta: dict, lanc: dict, t: dict, parecida: float) -> int | None:
    """Diferença de dias, ou None se não serve. Parcela no cartão: 0 se é parecida e da mesma fatura."""
    dias = _distancia(lanc["data"], t["data"])
    if lanc["divida_id"] and conta["tipo"] == "cartao":
        if parecida < PARECIDA:
            return None
        mes = _mes_da_fatura(conta, t["data"])
        if mes:
            return 0 if (lanc["ref_mes"] or apagar.mes_da_fatura(conta, lanc["data"])) == mes else None
    return dias if dias <= DIAS else None


def _cartao_da_descricao(contas: dict, descricao: str) -> dict | None:
    """Cartão citado na descrição; sem citação, o único que existe."""
    if not _fala_de_fatura(descricao):
        return None
    cartoes = [c for c in contas.values() if c["tipo"] == "cartao" and c["ativa"]]
    citados = [c for c in cartoes if _palavras(c["nome"]) & _palavras(descricao)]
    escolha = citados or cartoes
    return escolha[0] if len(escolha) == 1 else None


def _pares(con, conta: dict, linhas: list[tuple[int, dict]]) -> list[dict]:
    """Melhores pares para as linhas (posição, transação) que ainda não estão no sistema."""
    contas = {c["id"]: c for c in banco.contas(con, so_ativas=False)}
    vistas, a_pagar = _pontas_vistas(con), _APagar(con)
    candidatos = []

    def candidato(i, t, dias, parecida, acao, alvo, texto, unico=None):
        """`unico`: o que não pode ser usado por duas linhas (padrão: a própria ação e o alvo)."""
        candidatos.append({"ordem": (dias, -parecida, len(candidatos)), "unico": unico or (acao, alvo),
                           "par": {"i": i, "transacao": t, "acao": acao, "alvo": alvo, "texto": texto}})

    for i, t in linhas:
        valor = abs(t["valor"])
        ja_pagos = set()                                # cartões com transferência já lançada para esta linha
        for r in con.execute("SELECT * FROM fin_lancamentos WHERE valor = ? ORDER BY id", (valor,)):
            lanc = dict(r)
            if (lanc["id"], conta["id"]) in vistas or not _mesma_ponta(contas, conta, lanc, t):
                continue
            parecida = _semelhanca(lanc["descricao"], t["descricao"])
            dias = _dias_do_lancamento(conta, lanc, t, parecida)
            if dias is None:
                continue
            nome = lanc["descricao"] or banco.TIPOS_LANC[lanc["tipo"]]
            texto = f"Já lançado: {nome}, {_dia(lanc['data'])}, {brl(valor)}."
            if lanc["tipo"] == "despesa" and t["valor"] > 0:
                texto = (f"{nome}, {_dia(lanc['data'])}, {brl(valor)}, está como despesa em "
                         f"{contas[lanc['conta_id']]['nome']}. Vira pagamento do cartão {conta['nome']}.")
                dias += SEM_DATA                        # só se não houver uma transferência de verdade
            elif lanc["tipo"] == "transferencia" and t["valor"] < 0:
                ja_pagos.add(lanc["conta_destino_id"])
            candidato(i, t, dias, parecida, "lancamento", str(lanc["id"]), texto)
        if t["valor"] > 0:
            continue
        perto = [x for x in a_pagar.perto(t["data"]) if x["falta"] == valor]
        if conta["tipo"] == "cartao":
            for p in a_pagar.parcelas_do_cartao(conta, t["data"]):
                parecida = _semelhanca(p["descricao"], t["descricao"])
                if p["valor"] == valor and parecida >= PARECIDA:
                    candidato(i, t, 0, parecida, "parcela", p["id"],
                              f"Parcela de dívida neste cartão: {p['descricao']}, {brl(valor)}.")
            perto = [x for x in perto if x["origem"] == "fixa"]
        for x in perto:
            if x["origem"] != "fatura" and x["conta_id"] in (conta["id"], None):
                candidato(i, t, _distancia(x["vencimento"], t["data"]), _semelhanca(x["descricao"], t["descricao"]),
                          "item", x["id"], f"Paga {x['descricao']} ({x['detalhe']}), vencimento "
                                           f"{_dia(x['vencimento'])}, {brl(valor)}.")
        if conta["tipo"] == "cartao":
            continue

        def fatura(cartao, dias, parecida, unico, porque):
            candidato(i, t, dias, parecida, "fatura", str(cartao["id"]),
                      f"Pagamento do cartão {cartao['nome']}, {brl(valor)}: {porque}.", unico)

        creditos = _creditos_sem_saida(con, valor, t["data"])
        for cartao_id, c in creditos.items():
            if cartao_id in ja_pagos:                   # o crédito é a outra ponta dela
                continue
            fatura(contas[cartao_id], c["dias"], 1, ("credito", c["chave"]),
                   f"o extrato do cartão mostra a entrada em {_dia(c['data'])}")
        for x in perto:
            # com o crédito à vista, é ele que diz qual linha pagou a fatura
            if x["origem"] == "fatura" and x["conta_id"] not in creditos:
                fatura(contas[x["conta_id"]], _distancia(x["vencimento"], t["data"]),
                       float(_fala_de_fatura(t["descricao"])), ("fatura", x["id"]),
                       f"é o que falta da fatura que vence em {_dia(x['vencimento'])}")
        cartao = _cartao_da_descricao(contas, t["descricao"])
        if cartao:
            fatura(cartao, SEM_DATA, 0, ("linha", i), "pela descrição")

    linhas_usadas, alvos_usados, pares = set(), set(), []
    for c in sorted(candidatos, key=lambda c: c["ordem"]):
        if c["par"]["i"] not in linhas_usadas and c["unico"] not in alvos_usados:
            linhas_usadas.add(c["par"]["i"])
            alvos_usados.add(c["unico"])
            pares.append(c["par"])
    return sorted(pares, key=lambda p: p["i"])


def propor(con, conta_id: int, transacoes: list[dict]) -> list[dict]:
    """Pares para a pessoa conferir: [{'i', 'transacao', 'acao', 'alvo', 'texto'}]. Não grava nada."""
    conta = banco.conta(con, conta_id)
    if not conta:
        raise importar.ErroImportacao("Conta inexistente.")
    linhas, vistas = [], set()
    for i, (t, chave) in enumerate(zip(transacoes, importar.chaves(conta_id, transacoes))):
        if t["valor"] and chave not in vistas and not ja_vista(con, chave):
            vistas.add(chave)
            linhas.append((i, t))
    pares = _pares(con, conta, linhas)
    alvos = {p["alvo"] for p in pares}
    for p in pares:
        if p["acao"] == "item" and p["alvo"].startswith("parcela:"):
            primeira = apagar.proxima_parcela(con, int(p["alvo"].split(":")[1]))
            if primeira not in alvos:
                mes = primeira[-7:]
                p["texto"] += f" Antes, marque como paga a parcela de {mes[5:]}/{mes[:4]}."
    return pares


# ---------------------------------------------------------------- gravar um par confirmado
def _numero(alvo: str) -> int:
    if not re.fullmatch(r"\d{1,15}", str(alvo), flags=re.ASCII):
        raise ValueError("par inválido.")
    return int(alvo)


def _lancamento(con, lid: int) -> dict:
    return dict(con.execute("SELECT * FROM fin_lancamentos WHERE id = ?", (lid,)).fetchone())


def aplicar(con, conta: dict, t: dict, chave: str, acao: str, alvo: str) -> int | None:
    """Liga a linha ao alvo, sem fechar a transação. ValueError se o alvo mudou desde a proposta.

    Devolve o número da transferência nova para um cartão: quem chama passa para
    `apagar.registrar_transferencia` depois de gravar as compras do arquivo.
    """
    valor = abs(t["valor"])
    if acao == "lancamento":
        return _aplicar_lancamento(con, conta, t, chave, _numero(alvo))
    if t["valor"] > 0:
        raise ValueError("entrada de dinheiro não paga uma conta.")
    if acao == "item":
        partes = str(alvo).split(":")
        if len(partes) != 3 or partes[0] not in ("parcela", "fixa"):
            raise ValueError("par inválido.")
        item = next((i for i in apagar.do_mes(con, partes[2])["itens"] if i["id"] == alvo), None)
        if item and item["falta"] and item["falta"] != valor:
            raise ValueError(f"{item['descricao']} agora é de {brl(item['falta'])}. Envie o extrato de novo.")
        pagamento_id = apagar.pagar_sem_fechar(con, alvo, conta["id"], t["data"])
        con.execute("UPDATE fin_lancamentos SET chave_importacao = ? WHERE id = "
                    "(SELECT lancamento_id FROM fin_pagamentos WHERE id = ?)", (chave, pagamento_id))
        return None
    if acao == "parcela":
        parcelas = _APagar(con).parcelas_do_cartao(conta, t["data"]) if conta["tipo"] == "cartao" else []
        p = next((p for p in parcelas if p["id"] == alvo and p["valor"] == valor), None)
        if not p:
            raise ValueError("a parcela já foi lançada ou mudou. Envie o extrato de novo.")
        banco.lancar(con, t["data"], t["descricao"] or p["descricao"], valor, "despesa", conta["id"],
                     categoria=dividas.CATEGORIA, divida_id=p["divida_id"], origem="importacao",
                     chave_importacao=chave, ref_mes=p["mes"], commit=False)
        return None
    if acao == "fatura":
        cartao = banco.conta(con, _numero(alvo))
        if not cartao or cartao["tipo"] != "cartao" or conta["tipo"] == "cartao":
            raise ValueError("escolha um cartão para este pagamento.")
        lid = banco.lancar(con, t["data"], t["descricao"], valor, "transferencia", conta["id"],
                           conta_destino_id=cartao["id"], origem="importacao", chave_importacao=chave, commit=False)
        _ligar_credito(con, _lancamento(con, lid))
        return lid
    raise ValueError("par inválido.")


def _aplicar_lancamento(con, conta: dict, t: dict, chave: str, lid: int) -> int | None:
    contas = {c["id"]: c for c in banco.contas(con, so_ativas=False)}
    linha = con.execute("SELECT * FROM fin_lancamentos WHERE id = ?", (lid,)).fetchone()
    if not linha or not _mesma_ponta(contas, conta, dict(linha), t):
        raise ValueError("o lançamento mudou ou foi apagado. Envie o extrato de novo.")
    if (lid, conta["id"]) in _pontas_vistas(con):
        raise ValueError("este lançamento já está ligado a outra linha do extrato.")
    lanc = dict(linha)
    _ligar(con, lanc, conta["id"], t, chave)
    if lanc["tipo"] == "transferencia":
        if lanc["conta_destino_id"] != conta["id"]:
            _ligar_credito(con, _lancamento(con, lid))
        return None
    if t["valor"] > 0 and lanc["tipo"] == "despesa":
        con.execute("UPDATE fin_lancamentos SET tipo = 'transferencia', categoria = 'Transferência', "
                    "conta_destino_id = ? WHERE id = ?", (conta["id"], lid))
        return lid
    return None


def guardar_creditos(con, conta: dict, creditos: list[tuple[int, dict, str]]) -> int:
    """Pagamentos do extrato do cartão que ninguém conferiu: nunca viram receita.

    Liga à transferência que já existe (não mexe em dinheiro) ou guarda como já visto. Devolve quantos ligou.
    """
    pares = {p["i"]: int(p["alvo"]) for p in _pares(con, conta, [(i, t) for i, t, _ in creditos])}
    ligados = 0
    for i, t, chave in creditos:
        lanc = _lancamento(con, pares[i]) if i in pares else None
        if lanc and lanc["tipo"] == "transferencia":
            _ligar(con, lanc, conta["id"], t, chave)
            ligados += 1
        else:                                           # virar despesa em transferência só com confirmação
            _guardar_vista(con, chave, conta["id"], t, None)
    return ligados
