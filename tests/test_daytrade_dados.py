"""Dados intradiários do day trade: fim do pregão e preço negociado."""

import pandas as pd

from cerebro.daytrade.dados import fator_bruto, fim_do_pregao


def _barras(dia, ativo, minutos):
    return pd.DataFrame({"dia": pd.Timestamp(dia), "ativo": ativo, "minuto": minutos})


def test_fim_do_pregao_pelo_mercado_e_sem_leilao():
    inverno = list(range(600, 1071, 5)) + [1085]             # até 17h50 + barra do leilão às 18h05
    verao = list(range(600, 1011, 5))                        # até 16h50
    b = pd.concat([_barras("2026-12-09", "A", inverno), _barras("2026-12-09", "B", inverno),
                   _barras("2026-12-09", "C", list(range(600, 700, 5))),   # ativo com buraco no fim
                   _barras("2026-06-10", "A", verao), _barras("2026-06-10", "B", verao)])
    f = fim_do_pregao(b)
    assert f[pd.Timestamp("2026-12-09")] == 1070 and f[pd.Timestamp("2026-06-10")] == 1010


def test_fator_converte_preco_ajustado_em_negociado():
    dias = pd.bdate_range("2026-01-05", periods=30)
    mt5 = pd.Series(10.0, index=dias)
    b3 = pd.DataFrame({"data": dias, "ativo": "PETR4", "fechamento_bruto": 30.0})
    f = fator_bruto("PETR4", mt5, b3)
    assert (f == 3.0).all()
    assert (fator_bruto("XXXX3", mt5, b3) == 1.0).all()      # sem dado da B3: preço do MT5
