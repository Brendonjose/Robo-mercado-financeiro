"""CONTRATO usado pela visão geral e pelo Telegram.

patrimonio(con) -> {"contas": centavos (saldo das contas correntes e carteiras ativas; cartão é dívida),
                    "dividas": centavos (parcelas que faltam + cartão não pago, número POSITIVO),
                    "falta_mes": centavos (o que falta pagar no mês, com as atrasadas),
                    "receitas_mes": centavos, "despesas_mes": centavos (POSITIVO)}
Mês corrente no fuso America/Sao_Paulo. Transferências entre contas não contam.
"""
from __future__ import annotations

from cerebro.financas import apagar, banco


def saldo_contas(con) -> int:
    return sum(c["saldo"] for c in banco.contas(con) if c["tipo"] != "cartao")


def patrimonio(con) -> dict:
    banco.criar_tabelas(con)
    mes = banco.mes_atual()
    t = banco.totais_mes(con, mes)
    a_pagar, divida = apagar.mes_e_divida(con, mes)
    return {"contas": saldo_contas(con), "dividas": divida["total"], "falta_mes": a_pagar["falta"],
            "receitas_mes": t["receitas"], "despesas_mes": t["despesas"]}
