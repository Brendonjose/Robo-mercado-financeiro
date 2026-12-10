"""Apuração mensal de IR (apoio ao contador)."""

import pandas as pd
import pytest

from cerebro.relatorios.ir import RegrasIR, apurar, texto_mes, vencimento_darf

SEM_CUSTO = RegrasIR(custos_estimados_pct=0.0)


def neg(*linhas):
    """(data_hora, ativo, lado, qtd, preco[, custos])"""
    return pd.DataFrame([{"data_hora": l[0], "ativo": l[1], "lado": l[2], "qtd": l[3], "preco": l[4],
                          "custos": l[5] if len(l) > 5 else 0.0} for l in linhas])


def mes(ap, m):
    return ap.meses.set_index("mes").loc[m]


def test_sem_negocios():
    ap = apurar(pd.DataFrame(columns=["data_hora", "ativo", "lado", "qtd", "preco", "custos"]))
    assert ap.meses.empty
    assert "nada a declarar" in texto_mes(ap, "2026-12")


def test_swing_com_vendas_ate_20_mil_e_isento():
    ap = apurar(neg(("2026-12-01T10:05", "ITUB4", "C", 10, 10.0),
                    ("2026-12-08T11:00", "ITUB4", "V", 10, 12.0)), SEM_CUSTO)
    r = mes(ap, "2026-12")
    assert r.lucro_comum == pytest.approx(20.0) and r.isento
    assert r.ir_comum == 0 and r.darf_a_pagar == 0
    assert ap.vendas.iloc[0]["modalidade"] == "comum"


def test_stop_no_mesmo_dia_e_day_trade_sem_isencao():
    ap = apurar(neg(("2026-12-01T10:05", "PETR4", "C", 100, 10.0),
                    ("2026-12-01T15:00", "PETR4", "V", 100, 11.0)), SEM_CUSTO)
    r = mes(ap, "2026-12")
    assert ap.vendas.iloc[0]["modalidade"] == "day trade"
    assert r.lucro_daytrade == pytest.approx(100.0) and r.lucro_comum == 0
    assert r.ir_daytrade == pytest.approx(20.0)
    assert r.irrf_daytrade == pytest.approx(1.0)          # 1% do lucro do dia
    assert r.darf_a_pagar == pytest.approx(19.0)           # 20 - 1 retido
    assert r.darf_vencimento == "2027-01-29"               # último dia útil de janeiro


def test_prejuizo_compensa_em_mes_tributavel_e_irrf_desconta():
    ap = apurar(neg(("2026-10-01T10:05", "VALE3", "C", 100, 60.0),
                    ("2026-10-10T10:05", "VALE3", "V", 100, 55.0),            # -500, mês isento
                    ("2026-11-02T10:05", "BBAS3", "C", 1000, 24.0),
                    ("2026-11-20T10:05", "BBAS3", "V", 1000, 25.0)), SEM_CUSTO)  # +1000, vendas 25 mil
    out, nov = mes(ap, "2026-10"), mes(ap, "2026-11")
    assert out.prejuizo_comum_acumulado == pytest.approx(500.0)
    assert not nov.isento and nov.prejuizo_comum_usado == pytest.approx(500.0)
    assert nov.ir_comum == pytest.approx(75.0)
    assert nov.irrf_comum == pytest.approx(1.25)           # 0,005% de R$ 25 mil
    assert nov.darf_a_pagar == pytest.approx(73.75)
    assert nov.prejuizo_comum_acumulado == 0


def test_lucro_em_mes_isento_nao_consome_prejuizo():
    ap = apurar(neg(("2026-10-01T10:05", "VALE3", "C", 10, 60.0),
                    ("2026-10-10T10:05", "VALE3", "V", 10, 50.0),             # -100
                    ("2026-11-02T10:05", "BBAS3", "C", 10, 20.0),
                    ("2026-11-20T10:05", "BBAS3", "V", 10, 30.0)), SEM_CUSTO)  # +100 isento
    assert mes(ap, "2026-11").prejuizo_comum_acumulado == pytest.approx(100.0)


def test_prejuizo_de_day_trade_nao_abate_swing():
    ap = apurar(neg(("2026-11-03T10:05", "PETR4", "C", 100, 10.0),
                    ("2026-11-03T15:00", "PETR4", "V", 100, 9.0),             # day trade -100
                    ("2026-11-04T10:05", "BBAS3", "C", 1000, 24.0),
                    ("2026-11-25T10:05", "BBAS3", "V", 1000, 25.0)), SEM_CUSTO)  # comum +1000
    r = mes(ap, "2026-11")
    assert r.prejuizo_comum_usado == 0 and r.ir_comum == pytest.approx(150.0)
    assert r.prejuizo_dt_acumulado == pytest.approx(100.0)


def test_darf_abaixo_de_10_passa_para_o_mes_seguinte():
    ap = apurar(neg(("2026-10-01T10:05", "PETR4", "C", 10, 10.0),
                    ("2026-10-01T15:00", "PETR4", "V", 10, 13.0),             # dt +30 -> IR 6
                    ("2026-11-03T10:05", "PETR4", "C", 10, 10.0),
                    ("2026-11-03T15:00", "PETR4", "V", 10, 13.0)), SEM_CUSTO)
    out, nov = mes(ap, "2026-10"), mes(ap, "2026-11")
    assert out.darf_a_pagar == 0 and out.imposto_mes == pytest.approx(5.70)
    assert nov.darf_acumulado_anterior == pytest.approx(5.70)
    assert nov.darf_a_pagar == pytest.approx(11.40)


def test_preco_medio_e_day_trade_parcial():
    ap = apurar(neg(("2026-12-01T10:05", "ITUB4", "C", 100, 10.0),
                    ("2026-12-02T10:05", "ITUB4", "C", 100, 12.0),            # médio 11
                    ("2026-12-03T10:05", "ITUB4", "C", 50, 13.0),
                    ("2026-12-03T15:00", "ITUB4", "V", 80, 14.0)), SEM_CUSTO)
    v = ap.vendas.set_index("modalidade")
    assert v.loc["day trade", "qtd"] == 50 and v.loc["day trade", "resultado"] == pytest.approx(50.0)
    assert v.loc["comum", "qtd"] == 30 and v.loc["comum", "resultado"] == pytest.approx(90.0)
    assert ap.posicoes["ITUB4"]["qtd"] == 170
    assert ap.posicoes["ITUB4"]["custo_total"] / 170 == pytest.approx(11.0)


def test_custos_entram_no_resultado_e_sao_estimados_se_faltarem():
    ap = apurar(neg(("2026-12-01T10:05", "ITUB4", "C", 100, 10.0, 2.0),
                    ("2026-12-08T10:05", "ITUB4", "V", 100, 11.0, 0.0)), RegrasIR(custos_estimados_pct=0.03))
    # 100 de lucro - 2 (compra) - 0,33 (venda estimada: 0,03% de 1.100)
    assert ap.vendas.iloc[0]["resultado"] == pytest.approx(97.67)
    assert any("estimados" in a for a in ap.avisos)


def test_venda_sem_compra_gera_aviso():
    ap = apurar(neg(("2026-12-08T10:05", "ITUB4", "V", 100, 11.0)), SEM_CUSTO)
    assert any("sem compra" in a for a in ap.avisos)


def test_texto_do_mes_mostra_darf():
    ap = apurar(neg(("2026-12-01T10:05", "PETR4", "C", 100, 10.0),
                    ("2026-12-01T15:00", "PETR4", "V", 100, 11.0)), SEM_CUSTO)
    t = texto_mes(ap, "2026-12", SEM_CUSTO, demo=True)
    assert "DEMO" in t and "DARF a pagar" in t and "6015" in t and "29/01/2027" in t


def test_regras_do_arquivo():
    r = RegrasIR.do_arquivo()
    assert r.ir_comum_pct == 15.0 and r.ir_daytrade_pct == 20.0 and r.isencao_vendas_mes == 20000.0


def test_darf_pendente_nao_some_em_mes_sem_vendas():
    ap = apurar(neg(("2026-10-01T10:05", "PETR4", "C", 10, 10.0),
                    ("2026-10-01T15:00", "PETR4", "V", 10, 13.0)), SEM_CUSTO, ate_mes="2026-11")
    nov = mes(ap, "2026-11")
    assert nov.darf_acumulado_anterior == pytest.approx(5.70)
    assert "R$ 5,70" in texto_mes(ap, "2026-11", SEM_CUSTO)


def test_vencimento_pula_feriados():
    assert vencimento_darf(pd.Period("2027-02", freq="M")).date().isoformat() == "2027-03-31"
    # março de 2024: dia 29 foi Sexta-feira Santa -> vence na quinta, 28
    assert vencimento_darf(pd.Period("2024-02", freq="M")).date().isoformat() == "2024-03-28"


def test_sobra_de_irrf_nao_passa_de_ano():
    ap = apurar(neg(("2026-12-01T10:05", "PETR4", "C", 100, 10.0),
                    ("2026-12-01T15:00", "PETR4", "V", 100, 9.0),             # dt -100
                    ("2026-12-02T10:05", "BBAS3", "C", 1000, 25.0),
                    ("2026-12-21T10:05", "BBAS3", "V", 1000, 24.9),           # comum -100, IRRF 1,25 sobra
                    ("2027-01-04T10:05", "ITUB4", "C", 1000, 30.0),
                    ("2027-01-20T10:05", "ITUB4", "V", 1000, 31.0)), SEM_CUSTO)
    jan = mes(ap, "2027-01")
    # lucro 1000 - prejuízo 100 = 900 -> 135; só o IRRF de janeiro (1,55) desconta
    assert jan.ir_comum == pytest.approx(135.0) and jan.darf_a_pagar == pytest.approx(133.45)


def test_venda_maior_que_a_carteira_conta_no_total_de_vendas():
    ap = apurar(neg(("2026-12-01T10:05", "ITUB4", "C", 100, 100.0),
                    ("2026-12-08T10:05", "ITUB4", "V", 300, 100.0)), SEM_CUSTO)
    assert mes(ap, "2026-12").vendas_comum == pytest.approx(30000.0)
    assert not mes(ap, "2026-12").isento
