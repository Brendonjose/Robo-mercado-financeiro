"""CONTRATO usado pela visão geral.

patrimonio(con) -> {"contas": centavos (saldo somado das contas),
                    "dividas": centavos (saldo devedor total, número POSITIVO),
                    "receitas_mes": centavos, "despesas_mes": centavos (POSITIVO)}
Mês corrente no fuso America/Sao_Paulo. Transferências entre contas não contam.
"""
from __future__ import annotations

from cerebro.financas import banco, dividas


def patrimonio(con) -> dict:
    banco.criar_tabelas(con)
    t = banco.totais_mes(con, banco.mes_atual())
    return {"contas": sum(c["saldo"] for c in banco.contas(con)),
            "dividas": dividas.total_restante(con),
            "receitas_mes": t["receitas"], "despesas_mes": t["despesas"]}
