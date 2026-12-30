"""Quitar uma dívida antes do fim: quanto custaria hoje (simulação) e o registro de quem já quitou no banco.

A conta é sempre feita pela taxa de juros ao mês. Ela vem de um destes três: a própria taxa, quanto foi emprestado
ou o valor de quitação que o banco mostrou num dia. Parcela que vence daqui a `n` dias vale hoje
parcela / (1 + taxa) ** (n / 30); a vencida vale o valor cheio (sem multa).

Quitar tudo ou antecipar as últimas parcelas grava UM gasto e uma linha em `fin_quitacoes` presa a ele. Apagar o
gasto, por qualquer caminho, apaga a linha, e as parcelas voltam sozinhas. O gasto não tem `divida_id`: lançamento
ligado à dívida vale uma parcela paga. Valores em centavos.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from cerebro.financas import apagar, banco, dividas
from comum.datas import data_br
from comum.dinheiro import brl, limitar

TAXA_MAXIMA = 0.30
# o que o banco debita difere um pouco da estimativa: até 5 dias e 3% (do maior valor), a pessoa diz se é o mesmo
DIAS_PARECIDO = 5
PARECIDO = "l.conta_id = :conta AND l.tipo = 'despesa' AND l.data BETWEEN :de AND :ate " \
           "AND ABS(l.valor - :valor) * 100 <= 3 * MAX(l.valor, :valor)"
# mudou um destes, o valor visto no banco é de outro contrato: a taxa é refeita
CONTRATO = ("valor_parcela", "qtd_parcelas", "data_inicio", "dia_vencimento")


# ---------------------------------------------------------------- a conta
def _dias(de: str, ate: str) -> int:
    return (date.fromisoformat(ate) - date.fromisoformat(de)).days


def _valor_hoje(valor_parcela: int, taxa: float, prazos) -> float:
    """O que valem agora parcelas iguais que vencem daqui a `prazos` meses de 30 dias (vencida: valor cheio)."""
    return sum(valor_parcela / (1 + taxa) ** max(n, 0) for n in prazos)


def taxa_para(valor: int, valor_parcela: int, prazos) -> float:
    """Taxa ao mês em que as parcelas valem `valor` agora. Quem chama já conferiu que ele não passa da soma."""
    prazos = list(prazos)
    if valor == valor_parcela * len(prazos):
        return 0.0
    if _valor_hoje(valor_parcela, TAXA_MAXIMA, prazos) > valor:
        raise ValueError("Com esses números, os juros passariam de 30% ao mês. Confira o valor e as parcelas.")
    menor, maior = 0.0, TAXA_MAXIMA
    for _ in range(60):
        meio = (menor + maior) / 2
        if _valor_hoje(valor_parcela, meio, prazos) > valor:
            menor = meio
        else:
            maior = meio
    return maior


def _vencimentos(d: dict, parcelas: list[dict]) -> list[str]:
    return [banco.dia_no_mes(p["mes"], d["dia_vencimento"]) for p in parcelas]


def _abertas_em(con, d: dict, data: str, com_o_dia: bool) -> list[str]:
    """Vencimentos das parcelas que estavam em aberto em `data`: as de hoje e as pagas depois. `com_o_dia`: também
    as quitadas nesse mesmo dia (a pessoa viu o valor e em seguida quitou)."""
    def aberta(p: dict) -> bool:
        pago = (p["lanc"] or p["quitacao"] or {"data": "9999"})["data"]
        return pago > data or (com_o_dia and bool(p["quitacao"]) and pago == data)
    return _vencimentos(d, [p for p in apagar.parcelas(con, d) if aberta(p)])


# ---------------------------------------------------------------- juros informados
def _taxa_do_banco(d: dict, valor: int, data: str, abertas: list[str]) -> float:
    soma, vencidas = len(abertas) * d["valor_parcela"], sum(v <= data for v in abertas) * d["valor_parcela"]
    if valor > soma:
        raise ValueError(f"O valor de quitação do banco ({brl(valor)}) é maior que o que falta pagar ({brl(soma)}).")
    if valor < soma and valor <= vencidas:
        raise ValueError(f"As parcelas já vencidas nesse dia somam {brl(vencidas)}, e o valor do banco não passa disso. Por ele "
                         "não dá para calcular os juros: informe a taxa por mês ou quanto pegou emprestado.")
    return taxa_para(valor, d["valor_parcela"], [_dias(data, v) / 30 for v in abertas])


def _taxa_pelo_banco(con, d: dict, valor: int, data: str, antes: dict | None) -> float:
    """`antes`: a dívida como estava, se este mesmo valor já tinha sido informado e só o contrato mudou. Quem quitou uma
    parte no dia em que viu o valor pode ter visto antes ou depois: vale a leitura que dá a taxa gravada."""
    sem_o_dia, com_o_dia = (_abertas_em(con, d, data, x) for x in (False, True))
    abertas = sem_o_dia or com_o_dia
    if antes:
        if not abertas:
            return antes["juros_mes"]
        try:
            gravada = _taxa_do_banco(antes, valor, data, _abertas_em(con, antes, data, True)) == antes["juros_mes"]
        except ValueError:
            gravada = False
        abertas = com_o_dia if gravada else abertas
    if not abertas:
        raise ValueError("Não havia parcela em aberto no dia em que você viu o valor no banco. Confira a data.")
    return _taxa_do_banco(d, valor, data, abertas)


def _taxa(con, d: dict, origem: str, valor, data: str | None, antes: dict | None) -> float:
    if origem == "taxa":
        if valor < 0:
            raise ValueError("A taxa de juros não pode ser negativa.")
        if not valor <= 100 * TAXA_MAXIMA:              # também recusa o que não é número
            raise ValueError("A taxa de juros precisa ser de no máximo 30% ao mês. Confira se não é a taxa do ano.")
        return valor / 100
    if limitar(valor) <= 0:
        raise ValueError("O valor informado para os juros precisa ser maior que zero.")
    if origem == "emprestado":
        soma = d["qtd_parcelas"] * d["valor_parcela"]
        if valor > soma:
            raise ValueError(f"O valor que você pegou emprestado ({brl(valor)}) é maior que a soma das parcelas ({brl(soma)}).")
        return taxa_para(valor, d["valor_parcela"], range(1, d["qtd_parcelas"] + 1))
    if data > banco.hoje().isoformat():
        raise ValueError("O dia em que você viu o valor no banco ainda não chegou.")
    return _taxa_pelo_banco(con, d, valor, data, antes)


def salvar_divida(con, juros: tuple | None, divida_id: int | None = None, **dados) -> int:
    """`dividas.salvar` junto com os juros, tudo ou nada.

    `juros`: None (não informou), ("taxa", % ao mês, None), ("emprestado", centavos, None) ou
    ("banco", centavos, dia em que viu).
    """
    with banco.transacao(con):
        antes = dividas.obter(con, divida_id) if divida_id else None
        divida_id = dividas.salvar(con, divida_id=divida_id, commit=False, **dados)
        d = dividas.obter(con, divida_id)
        if not juros:
            origem = valor = data = taxa = None
        else:
            origem, valor, data = juros
            if origem not in ("taxa", "emprestado", "banco"):
                raise ValueError("Escolha como informar os juros.")
            data = banco.validar_data(data) if origem == "banco" else None
            # o valor do banco é de um dia: sem mudança nele nem no contrato, a taxa daquele dia continua valendo
            mesmo_valor = origem == "banco" and antes and [antes[k] for k in ("juros_origem", "juros_informado", "juros_data")] == [
                origem, valor, data]
            igual = mesmo_valor and all(antes[k] == d[k] for k in CONTRATO)
            taxa = antes["juros_mes"] if igual else _taxa(con, d, origem, valor, data, antes if mesmo_valor else None)
        con.execute("UPDATE fin_dividas SET juros_origem = ?, juros_informado = ?, juros_data = ?, juros_mes = ? WHERE id = ?",
                    (origem, None if origem == "taxa" else valor, data, taxa, divida_id))
    return divida_id


# ---------------------------------------------------------------- simulação
def simular(con, d: dict, em: str | None = None, quantas: int | None = None) -> dict | None:
    """Quanto custaria quitar as `quantas` últimas parcelas (padrão: todas) no dia `em` (padrão: hoje).

    None sem juros informados ou sem parcela em aberto. Dia ou quantidade fora do possível vale o mais próximo.
    Numa data futura, conta que as parcelas que vencem até lá foram pagas no dia (`pagas_ate_la`).
    """
    hoje = banco.hoje().isoformat()
    abertas = _vencimentos(d, [p for p in apagar.parcelas(con, d) if not p["lanc"] and not p["quitacao"]])
    if d["juros_mes"] is None or not abertas:
        return None
    ultimo_dia = max(hoje, abertas[-1])
    em = min(max(em or hoje, hoje), ultimo_dia)
    restam = [v for v in abertas if v < hoje or v >= em]
    escolhidas = restam[-max(quantas or len(restam), 1):]
    faltava = len(escolhidas) * d["valor_parcela"]
    valor = round(_valor_hoje(d["valor_parcela"], d["juros_mes"], [_dias(em, v) / 30 for v in escolhidas]))
    return {"em": em, "ultimo_dia": ultimo_dia, "parcelas": len(escolhidas), "maximo": len(restam),
            "vencidas": sum(v < hoje for v in escolhidas), "pagas_ate_la": len(abertas) - len(restam),
            "faltava": faltava, "valor": valor, "economia": faltava - valor}


def simular_todas(con) -> list[tuple[dict, dict | None]]:
    """(dívida em aberto, simulação de quitar tudo hoje ou None), na ordem de `dividas.listar`."""
    return [(d, simular(con, d)) for d in dividas.listar(con, incluir_quitadas=False)]


# ---------------------------------------------------------------- já quitei no banco
def paga_por_cartao(con, d: dict) -> bool:
    """A parcela vai na fatura do cartão: não há o que tirar de A pagar por aqui."""
    return bool(d["conta_id"]) and banco.conta(con, d["conta_id"])["tipo"] == "cartao"


def _motivo_do_cartao(con, d: dict) -> str:
    cartao = banco.cartao_por_extenso(d["conta"])
    if apagar.tem_fatura(banco.conta(con, d["conta_id"]), d["mes_final"]):
        return f"as parcelas entram na fatura do {cartao}, e o que você paga é a fatura."
    return (f"ela está ligada ao {cartao}, que ainda não tem os dias da fatura. Se você paga esta dívida direto no banco, "
            "troque a conta em Dados da dívida.")


def por_que_nao_quita(con, d: dict) -> str:
    """Por que esta dívida não pode ser marcada como quitada aqui; vazio se pode."""
    return "Não dá para marcar esta dívida como quitada aqui: " + _motivo_do_cartao(con, d) if paga_por_cartao(con, d) else ""


def conferir_dia(d: dict, data: str) -> None:
    """ValueError se a dívida ainda não existia no dia, ou se ele não chegou. Dá para quitar antes da primeira parcela:
    a dívida vale desde um mês antes dela ou, com carência maior, desde o dia em que foi cadastrada."""
    if data > banco.hoje().isoformat():
        raise ValueError("O dia do pagamento ainda não chegou.")
    inicio = d["data_inicio"][:7]
    cadastro = datetime.fromisoformat(d["criado_em"]).replace(tzinfo=timezone.utc).astimezone(banco.FUSO).date().isoformat()
    if data < min(banco.dia_no_mes(banco.somar_meses(inicio, -1), d["dia_vencimento"]), cadastro):
        primeira = data_br(banco.dia_no_mes(inicio, d["dia_vencimento"]))
        raise ValueError(f"Nesse dia a dívida ainda não existia: a primeira parcela é de {primeira}. Confira a data.")


def _parecidos(con, conta_id: int, valor: int, data: str, filtro: str) -> list[dict]:
    dia = date.fromisoformat(data)
    return [dict(r) for r in con.execute(f"SELECT l.* FROM fin_lancamentos l WHERE {PARECIDO} AND {filtro} ORDER BY l.data, l.id", {
        "conta": conta_id, "valor": valor, "de": (dia - timedelta(days=DIAS_PARECIDO)).isoformat(),
        "ate": (dia + timedelta(days=DIAS_PARECIDO)).isoformat()})]


def gastos_parecidos(con, conta_id: int, valor: int, data: str) -> list[dict]:
    """Gastos soltos que podem ser a própria quitação, vinda do extrato ou já digitada."""
    return _parecidos(con, conta_id, valor, data, "l.divida_id IS NULL AND l.fixa_id IS NULL AND l.origem <> 'investimento' "
                      "AND l.id NOT IN (SELECT lancamento_id FROM fin_quitacoes)")


def de_valor_parecido(con, conta_id: int, valor: int, data: str) -> list[dict]:
    """Gastos de quitações que podem ser uma linha do extrato com outro valor."""
    return _parecidos(con, conta_id, valor, data, "l.valor <> :valor AND l.id IN (SELECT lancamento_id FROM fin_quitacoes)")


def quitar(con, divida_id: int, parcelas: int, data: str, conta_id: int, valor: int,
           faltavam: int | None = None, mesmo: int | None = None) -> int:
    """Registra que as últimas `parcelas` em aberto foram pagas de uma vez por `valor`. Devolve o número da quitação.

    `faltavam`: quantas parcelas a tela mostrava em aberto; se já é outro número, nada é gravado. `mesmo`: número do
    gasto que já está no site e é este pagamento (vale o valor dele), ou 0 se é outro; sem resposta e com um gasto
    parecido, ValueError.
    """
    with banco.transacao(con):
        d = dividas.obter(con, divida_id)
        if not d:
            raise ValueError("Essa dívida não existe mais.")
        if not d["restantes"]:
            raise ValueError(f"A dívida {d['descricao']} já está quitada.")
        if faltavam is not None and faltavam != d["restantes"]:
            raise ValueError("A dívida mudou depois que você abriu esta página. Confira os números e salve de novo.")
        if paga_por_cartao(con, d):
            raise ValueError(por_que_nao_quita(con, d))
        if not 1 <= parcelas <= d["restantes"]:
            raise ValueError(f"A quantidade de parcelas precisa ser de 1 a {d['restantes']}.")
        data = banco.validar_data(data)
        conferir_dia(d, data)
        conta = banco.conta(con, conta_id)
        if not conta or not conta["ativa"] or conta["tipo"] == "cartao":
            raise ValueError("Escolha uma conta corrente ou carteira em uso.")
        if limitar(valor) <= 0:
            raise ValueError("O valor pago precisa ser maior que zero.")
        parecidos = {x["id"]: x for x in gastos_parecidos(con, conta_id, valor, data)}
        criou = not parecidos or mesmo == 0
        if not criou and mesmo not in parecidos:
            raise ValueError("Já existe um gasto de valor igual ou parecido nessa conta, perto desse dia. Diga se é o mesmo "
                             "pagamento.")
        lid = mesmo
        if not criou:
            conferir_dia(d, parecidos[mesmo]["data"])
        else:
            feito = "quitação" if parcelas == d["restantes"] else \
                "última parcela antecipada" if parcelas == 1 else f"últimas {parcelas} parcelas antecipadas"
            lid = banco.lancar(con, data, f"{d['descricao']} ({feito})", valor, "despesa", conta_id,
                               categoria=dividas.CATEGORIA, origem="quitacao", commit=False)
        return con.execute("INSERT INTO fin_quitacoes (divida_id, lancamento_id, parcelas, faltava, criou) VALUES (?, ?, ?, ?, ?)",
                           (divida_id, lid, parcelas, parcelas * d["valor_parcela"], int(criou))).lastrowid


def desfazer(con, divida_id: int, quitacao_id: int) -> dict:
    """As parcelas voltam. O gasto sai junto, a não ser que já estivesse no site antes ou que o extrato tenha mostrado
    que o dinheiro saiu mesmo (`gasto_ficou`)."""
    with banco.transacao(con):
        q = con.execute("SELECT * FROM fin_quitacoes WHERE id = ? AND divida_id = ?", (quitacao_id, divida_id)).fetchone()
        if not q:
            raise ValueError("Essa quitação já foi desfeita.")
        con.execute("DELETE FROM fin_quitacoes WHERE id = ?", (quitacao_id,))
        no_extrato = con.execute("SELECT 1 FROM fin_lancamentos WHERE id = :id AND chave_importacao IS NOT NULL "
                                 "UNION ALL SELECT 1 FROM fin_extrato_visto WHERE lancamento_id = :id",
                                 {"id": q["lancamento_id"]}).fetchone()
        ficou = not q["criou"] or bool(no_extrato)
        if not ficou:
            con.execute("DELETE FROM fin_lancamentos WHERE id = ?", (q["lancamento_id"],))
    return {**dict(q), "gasto_ficou": ficou}
