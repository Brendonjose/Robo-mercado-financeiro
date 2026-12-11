"""Simulador do day trade: saídas (stop, alvo, gap, zeragem), custos, limites e imposto."""

import numpy as np
import pandas as pd
import pytest

from cerebro.daytrade.simulador import ParametrosDT, metricas, resolver_saidas, simular

SEM_CUSTO = dict(emolumentos_pct=0.0, spread_pct=0.0, extra_fracionario_pct=0.0, slippage_pct=0.0, tick=0.0)


def barras(precos, dia="2025-06-02", fim=1010, inicio=600):
    """precos: lista de (abertura, maxima, minima, fechamento), uma barra de 5 min cada."""
    n = len(precos)
    minutos = [inicio + 5 * i for i in range(n)]
    ab, mx, mn, fe = zip(*precos)
    return pd.DataFrame({"time": [pd.Timestamp(dia) + pd.Timedelta(minutes=m) for m in minutos],
                         "dia": pd.Timestamp(dia), "minuto": minutos, "abertura": ab, "maxima": mx,
                         "minima": mn, "fechamento": fe, "fim_pregao": fim, "fator_bruto": 1.0})


def cand(i, stop, alvo=np.nan, lado=1, ativo="AAAA3", dia="2025-06-02", pont=1.0, est="teste"):
    return pd.DataFrame([{"ativo": ativo, "dia": pd.Timestamp(dia), "estrategia": est, "lado": lado,
                          "i_entrada": i, "stop": stop, "alvo": alvo, "pontuacao": pont}])


def test_sai_no_stop():
    b = barras([(10, 10, 10, 10), (10, 10.2, 9.9, 10.1), (10.1, 10.1, 9.4, 9.6)])
    t = resolver_saidas(b, cand(1, stop=9.5, alvo=11))
    assert t.iloc[0]["motivo"] == "stop" and t.iloc[0]["preco_saida"] == 9.5 and t.iloc[0]["preco_entrada"] == 10


def test_gap_abaixo_do_stop_sai_na_abertura():
    b = barras([(10, 10, 10, 10), (10, 10.1, 9.9, 10), (9.0, 9.2, 8.9, 9.1)])
    t = resolver_saidas(b, cand(1, stop=9.5))
    assert t.iloc[0]["motivo"] == "stop" and t.iloc[0]["preco_saida"] == 9.0


def test_stop_e_alvo_na_mesma_barra_conta_o_stop():
    b = barras([(10, 10, 10, 10), (10, 11.5, 9.0, 10)])
    t = resolver_saidas(b, cand(1, stop=9.5, alvo=11))
    assert t.iloc[0]["motivo"] == "stop"


def test_alvo():
    b = barras([(10, 10, 10, 10), (10, 10.2, 9.9, 10.1), (10.1, 11.2, 10.0, 11)])
    t = resolver_saidas(b, cand(1, stop=9.5, alvo=11))
    assert t.iloc[0]["motivo"] == "alvo" and t.iloc[0]["preco_saida"] == 11


def test_zera_10_minutos_antes_do_fim_e_nunca_dorme_posicionado():
    # fim do pregão 610 (barra das 10:10): limite 600 -> zera no fechamento da barra das 10:00
    b = barras([(10, 10.1, 9.9, 10.05), (10.05, 10.1, 10, 10.08), (10.1, 10.2, 10, 10.1)], fim=610)
    t = resolver_saidas(b, cand(0, stop=9.0))
    assert t.iloc[0]["motivo"] == "zeragem" and t.iloc[0]["i_saida"] == 0
    # dia seguinte não é usado
    d2 = barras([(10, 10, 10, 10)], dia="2025-06-03", fim=610)
    b2 = pd.concat([b.iloc[:1], d2], ignore_index=True)
    t2 = resolver_saidas(b2, cand(0, stop=5.0))
    assert t2.iloc[0]["i_saida"] == 0


def test_vendido():
    b = barras([(10, 10, 10, 10), (10, 10.1, 9.4, 9.5)])
    t = resolver_saidas(b, cand(1, stop=10.5, alvo=9.5, lado=-1))
    assert t.iloc[0]["motivo"] == "alvo" and t.iloc[0]["preco_saida"] == 9.5


def _trades(lista):
    """lista de dicts com campos mínimos de um trade resolvido."""
    base = {"estrategia": "teste", "lado": 1, "pontuacao": 1.0, "fator_bruto": 1.0, "motivo": "zeragem"}
    return pd.DataFrame([{**base, **x} for x in lista])


def _t(ativo, dia, h_ent, h_sai, entrada, stop, saida, **kw):
    d = pd.Timestamp(dia)
    return {"ativo": ativo, "dia": d, "hora_entrada": d + pd.Timedelta(hours=h_ent),
            "hora_saida": d + pd.Timedelta(hours=h_sai), "preco_entrada": entrada, "stop": stop,
            "preco_saida": saida, **kw}


def test_tamanho_pelo_risco_e_resultado_sem_custos():
    p = ParametrosDT(pote=500, risco_pct=2, **SEM_CUSTO)
    r = simular(_trades([_t("A", "2025-06-02", 10.5, 11, 10.0, 9.0, 10.5)]), p)
    op = r.operacoes.iloc[0]
    assert op.qtd == 10                       # 2% de 500 = 10 / R$ 1 de distância
    assert op.resultado == pytest.approx(5.0)
    assert r.patrimonio.iloc[-1] == pytest.approx(505.0 - 1.0)   # 20% de IR sobre R$ 5 no fim do mês


def test_nao_compra_mais_do_que_o_pote():
    p = ParametrosDT(pote=500, risco_pct=2, **SEM_CUSTO)
    r = simular(_trades([_t("A", "2025-06-02", 10.5, 11, 100.0, 99.9, 100.0)]), p)
    assert r.operacoes.iloc[0].qtd == 5       # risco daria 100 ações, mas só cabem 5 de R$ 100


def test_custos_e_fracionario():
    p = ParametrosDT(pote=500, risco_pct=2, emolumentos_pct=0.023, spread_pct=0.05, slippage_pct=0.02,
                     extra_fracionario_pct=0.05, tick=0.01)
    r = simular(_trades([_t("A", "2025-06-02", 10.5, 11, 10.0, 9.0, 10.0)]), p)
    op = r.operacoes.iloc[0]
    # por ordem: 100 x (0,023% + 0,02% + 0,05% fracionário) + spread: max(0,025% x 10, meio tick) x 10 = 0,05
    por_ordem = 100 * (0.023 + 0.02 + 0.05) / 100 + 0.05
    assert op.custos == pytest.approx(2 * por_ordem, abs=0.01) and op.resultado < 0


def test_limite_de_posicoes_e_mesmo_ativo():
    p = ParametrosDT(pote=500, risco_pct=1, max_posicoes=2, **SEM_CUSTO)
    t = _trades([_t("A", "2025-06-02", 10.5, 12, 10, 9, 10), _t("B", "2025-06-02", 10.6, 12, 10, 9, 10),
                 _t("C", "2025-06-02", 10.7, 12, 10, 9, 10), _t("A", "2025-06-02", 10.8, 12, 10, 9, 10),
                 _t("D", "2025-06-02", 13.0, 14, 10, 9, 10)])           # depois que A e B fecharam
    r = simular(t, p)
    assert list(r.operacoes.ativo) == ["A", "B", "D"] and r.bloqueios["posicoes"] == 2


def test_stop_diario_e_teto_mensal():
    p = ParametrosDT(pote=500, risco_pct=2, stop_diario_pct=3.5, teto_perda_mes_pct=10, max_entradas_dia=10,
                     **SEM_CUSTO)
    perdas = [_t("A", "2025-06-02", 10 + i, 10.5 + i, 10, 9, 9) for i in range(4)]   # -10 cada
    r = simular(_trades(perdas), p)
    # -10 e depois -9 (o pote encolheu): R$ 19 >= 3,5% de 500 -> parou
    assert len(r.operacoes) == 2 and r.bloqueios["stop_diario"] == 2
    # mês: ~R$ 19 por dia; passou de R$ 50 (10%) no 3º dia -> nos dias seguintes não opera
    mes = [_t("A", f"2025-06-0{d}", 10 + i, 10.5 + i, 10, 9, 9) for d in (2, 3, 4, 5, 6) for i in range(2)]
    r2 = simular(_trades(mes), p)
    assert r2.bloqueios["teto_mes"] == 4 and len(r2.operacoes) == 6


def test_vendido_bloqueado_por_padrao():
    r = simular(_trades([_t("A", "2025-06-02", 10.5, 11, 10, 11, 9.5, lado=-1)]), ParametrosDT(**SEM_CUSTO))
    assert r.operacoes.empty and r.bloqueios["vendido"] == 1


def test_ir_com_prejuizo_compensado():
    p = ParametrosDT(pote=500, risco_pct=2, **SEM_CUSTO)
    t = _trades([_t("A", "2025-06-02", 10.5, 11, 10, 9, 9),          # junho: -10
                 _t("A", "2025-07-01", 10.5, 11, 10, 9, 12)])        # julho: 9 ações (2% de 490) x 2 = +18
    r = simular(t, p)
    imp = r.impostos.set_index("mes")
    assert imp.loc["2025-06", "imposto"] == 0 and imp.loc["2025-06", "prejuizo_a_compensar"] == 10
    assert imp.loc["2025-07", "imposto"] == pytest.approx(1.6)      # 20% de (18 - 10)
    m = metricas(r, p)
    assert m["lucro_liquido"] == pytest.approx(6.4) and m["operacoes"] == 2 and m["imposto_total"] == 1.6


def test_vaga_so_libera_depois_da_barra_de_saida():
    p = ParametrosDT(pote=500, risco_pct=1, max_posicoes=1, **SEM_CUSTO)
    t = _trades([_t("A", "2025-06-02", 10.5, 11, 10, 9, 10),
                 _t("B", "2025-06-02", 11.0, 12, 10, 9, 10),     # entra na abertura da barra em que A sai
                 _t("C", "2025-06-02", 11.1, 12, 10, 9, 10)])
    r = simular(t, p)
    assert list(r.operacoes.ativo) == ["A", "C"]
