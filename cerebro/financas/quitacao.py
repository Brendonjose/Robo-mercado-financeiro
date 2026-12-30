"""Quitar uma dívida antes do fim: quanto custaria hoje (simulação) e o registro de quem já quitou no banco.

A conta é sempre feita pela taxa de juros ao mês. Ela vem de um destes três: a própria taxa, quanto foi emprestado
ou o valor de quitação que o banco mostrou num dia. Parcela que vence daqui a `n` dias vale hoje
parcela / (1 + taxa) ** (n / 30); a vencida vale o valor cheio (sem multa).

Quitar tudo ou antecipar as últimas parcelas grava UM gasto e uma linha em `fin_quitacoes` presa a ele. Apagar o
gasto, por qualquer caminho, apaga a linha, e as parcelas voltam sozinhas. O gasto não tem `divida_id`: lançamento
ligado à dívida vale uma parcela paga. Valores em centavos.
"""

from __future__ import annotations

from datetime import date, timedelta

from cerebro.financas import apagar, banco, dividas
from comum.dinheiro import brl, limitar

TAXA_MAXIMA = 0.30
DIAS_IGUAL = 5                      # como na conferência do extrato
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


def _abertas_em(con, d: dict, data: str) -> list[str]:
    """Vencimentos das parcelas que estavam em aberto no fim do dia `data`: as de hoje e as pagas depois dele."""
    return _vencimentos(d, [p for p in apagar.parcelas(con, d)
                            if (p["lanc"] or p["quitacao"] or {"data": "9999"})["data"] > data])


# ---------------------------------------------------------------- juros informados
def _taxa(con, d: dict, origem: str, valor, data: str | None) -> float:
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
    abertas = _abertas_em(con, d, data)
    if not abertas:
        raise ValueError("Não havia parcela em aberto no dia em que você viu o valor no banco. Confira a data.")
    soma = len(abertas) * d["valor_parcela"]
    if valor > soma:
        raise ValueError(f"O valor de quitação do banco ({brl(valor)}) é maior que o que falta pagar ({brl(soma)}).")
    return taxa_para(valor, d["valor_parcela"], [_dias(data, v) / 30 for v in abertas])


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
            igual = origem == "banco" and antes and [antes[k] for k in ("juros_origem", "juros_informado", "juros_data")] == [
                origem, valor, data] and all(antes[k] == d[k] for k in CONTRATO)
            taxa = antes["juros_mes"] if igual else _taxa(con, d, origem, valor, data)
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


def gastos_iguais(con, conta_id: int, valor: int, data: str) -> list[dict]:
    """Gastos soltos da mesma conta e valor, a até 5 dias: podem ser a própria quitação, vinda do extrato."""
    dia = date.fromisoformat(data)
    return [dict(r) for r in con.execute("""
        SELECT * FROM fin_lancamentos l WHERE tipo = 'despesa' AND conta_id = ? AND valor = ? AND data BETWEEN ? AND ?
           AND divida_id IS NULL AND fixa_id IS NULL AND origem <> 'investimento'
           AND NOT EXISTS (SELECT 1 FROM fin_quitacoes q WHERE q.lancamento_id = l.id) ORDER BY data, id""",
        (conta_id, valor, *((dia + timedelta(days=n)).isoformat() for n in (-DIAS_IGUAL, DIAS_IGUAL))))]


def quitar(con, divida_id: int, parcelas: int, data: str, conta_id: int, valor: int,
           faltavam: int | None = None, mesmo: int | None = None) -> int:
    """Registra que as últimas `parcelas` em aberto foram pagas de uma vez por `valor`. Devolve o número da quitação.

    `faltavam`: quantas parcelas a tela mostrava em aberto; se já é outro número, nada é gravado. `mesmo`: número do
    gasto que já está no site e é este pagamento, ou 0 se é outro; sem resposta e com um gasto igual, ValueError.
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
            raise ValueError(f"As parcelas desta dívida entram na fatura do {banco.cartao_por_extenso(d['conta'])}.")
        if not 1 <= parcelas <= d["restantes"]:
            raise ValueError(f"A quantidade de parcelas precisa ser de 1 a {d['restantes']}.")
        data = banco.validar_data(data)
        if data > banco.hoje().isoformat():
            raise ValueError("O dia do pagamento ainda não chegou.")
        conta = banco.conta(con, conta_id)
        if not conta or not conta["ativa"] or conta["tipo"] == "cartao":
            raise ValueError("Escolha uma conta corrente ou carteira em uso.")
        if limitar(valor) <= 0:
            raise ValueError("O valor pago precisa ser maior que zero.")
        iguais = [x["id"] for x in gastos_iguais(con, conta_id, valor, data)]
        criou = not iguais or mesmo == 0
        if not criou and mesmo not in iguais:
            raise ValueError(f"Já existe um gasto de {brl(valor)} nessa conta, perto desse dia. Diga se é o mesmo pagamento.")
        lid = mesmo
        if criou:
            feito = "quitação" if parcelas == d["restantes"] else \
                "última parcela antecipada" if parcelas == 1 else f"últimas {parcelas} parcelas antecipadas"
            lid = banco.lancar(con, data, f"{d['descricao']} ({feito})", valor, "despesa", conta_id,
                               categoria=dividas.CATEGORIA, origem="quitacao", commit=False)
        return con.execute("INSERT INTO fin_quitacoes (divida_id, lancamento_id, parcelas, faltava, criou) VALUES (?, ?, ?, ?, ?)",
                           (divida_id, lid, parcelas, parcelas * d["valor_parcela"], int(criou))).lastrowid


def desfazer(con, divida_id: int, quitacao_id: int) -> dict:
    """As parcelas voltam. O gasto sai junto, a não ser que já estivesse no site antes da quitação."""
    with banco.transacao(con):
        q = con.execute("SELECT * FROM fin_quitacoes WHERE id = ? AND divida_id = ?", (quitacao_id, divida_id)).fetchone()
        if not q:
            raise ValueError("Essa quitação já foi desfeita.")
        con.execute("DELETE FROM fin_quitacoes WHERE id = ?", (quitacao_id,))
        if q["criou"]:
            con.execute("DELETE FROM fin_lancamentos WHERE id = ?", (q["lancamento_id"],))
    return dict(q)
