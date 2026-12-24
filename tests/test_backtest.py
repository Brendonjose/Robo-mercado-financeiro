"""Testes do motor de backtest com mercados inventados (resultados conhecidos)."""

import pandas as pd
import pytest

from cerebro.modelos.backtest import Custos, Parametros, metricas, simular

SEM_CUSTO = Custos(emolumentos_pct=0.0, slippage_pct=0.0)


def mercado(barras: dict[str, list[tuple]], inicio="2024-01-02", atr=1.0, fator=1.0):
    """barras: ativo -> lista de (abertura, maxima, minima, fechamento) por pregão."""
    datas = pd.bdate_range(inicio, periods=max(len(v) for v in barras.values()))
    linhas = []
    for ativo, lista in barras.items():
        for d, (a, mx, mn, f) in zip(datas, lista):
            linhas.append({"data": d, "ativo": ativo, "abertura": a, "maxima": mx, "minima": mn,
                           "fechamento": f, "fator": fator, "atr": atr})
    return pd.DataFrame(linhas)


def sinais(lista):
    """lista de (indice_do_pregao, ativo, entrar, sair, pontuacao)."""
    datas = pd.bdate_range("2024-01-02", periods=300)
    return pd.DataFrame([{"data": datas[i], "ativo": a, "entrar": e, "sair": s, "pontuacao": p}
                         for i, a, e, s, p in lista])


PLANO = (10, 10, 10, 10)


def test_entra_na_abertura_seguinte_e_sai_no_alvo():
    m = mercado({"AAA": [PLANO, (10, 10.5, 9.8, 10.2), (10.3, 12.5, 10.2, 12)]})
    p = Parametros(alvo_atr=2.0, custos=SEM_CUSTO)
    r = simular(m, sinais([(0, "AAA", True, False, 1)]), p)
    op = r.operacoes.iloc[0]
    assert op["entrada"] == m["data"].iloc[1]          # abertura do dia seguinte ao sinal
    assert op["preco_entrada"] == 10
    assert op["motivo"] == "alvo"
    # risco R$ 15 / (2 x ATR = R$ 2 por ação) = 7 ações; alvo 12 -> lucro 7 x 2
    assert op["qtd"] == 7
    assert op["resultado"] == pytest.approx(14)


def test_gap_abaixo_do_stop_sai_na_abertura():
    m = mercado({"AAA": [PLANO, PLANO, (7, 7.5, 6.5, 7)]})
    r = simular(m, sinais([(0, "AAA", True, False, 1)]), Parametros(custos=SEM_CUSTO))
    op = r.operacoes.iloc[0]
    assert op["motivo"] == "gap no stop"
    assert op["resultado"] == pytest.approx(7 * (7 - 10))   # perde mais que o stop: realista


def test_stop_e_alvo_no_mesmo_dia_vale_o_stop():
    m = mercado({"AAA": [PLANO, PLANO, (10, 13, 7.5, 10)]})
    p = Parametros(alvo_atr=2.0, custos=SEM_CUSTO)
    op = simular(m, sinais([(0, "AAA", True, False, 1)]), p).operacoes.iloc[0]
    assert op["motivo"] == "stop"
    assert op["resultado"] == pytest.approx(7 * (8 - 10))


def test_tamanho_respeita_limite_por_ordem_e_fator_de_ajuste():
    # ATR minúsculo -> pelo risco compraria muito; o limite de 40% do capital segura
    m = mercado({"AAA": [PLANO, PLANO]}, atr=0.01)
    r = simular(m, sinais([(0, "AAA", True, False, 1)]), Parametros(custos=SEM_CUSTO))
    assert r.patrimonio.iloc[-1] == pytest.approx(1500)
    # preço ajustado 10 com fator 0,5 -> paga-se R$ 20 por ação de verdade
    m2 = mercado({"AAA": [PLANO, PLANO, (10, 10, 10, 11)]}, fator=0.5)
    r2 = simular(m2, sinais([(0, "AAA", True, False, 1), (2, "AAA", False, True, 0)]),
                 Parametros(custos=SEM_CUSTO))
    assert r2.patrimonio.iloc[-1] == pytest.approx(1500 + 3 * 20 * 0.1)
    assert simular(m, sinais([(0, "AAA", True, False, 1)]),
                   Parametros(custos=SEM_CUSTO)).patrimonio.iloc[-1] == pytest.approx(1500)


def test_quantidade_e_limitada_a_40_por_cento():
    m = mercado({"AAA": [PLANO, PLANO, (10, 10, 10, 10)]}, atr=0.01)
    r = simular(m, sinais([(0, "AAA", True, False, 1), (1, "AAA", False, True, 0)]),
                Parametros(custos=SEM_CUSTO))
    assert r.operacoes.iloc[0]["qtd"] == 60     # 40% de 1500 = 600 / R$ 10


def test_custos_reduzem_o_resultado():
    barras = {"AAA": [PLANO, PLANO, (11, 11, 11, 11)]}
    s = sinais([(0, "AAA", True, False, 1), (1, "AAA", False, True, 0)])
    sem = simular(mercado(barras), s, Parametros(custos=SEM_CUSTO)).operacoes.iloc[0]
    com = simular(mercado(barras), s, Parametros()).operacoes.iloc[0]
    assert sem["resultado"] == pytest.approx(7)
    assert com["resultado"] < sem["resultado"]
    # entrada 10 x 1,001 e saída 11 x 0,999, mais 0,03% de emolumentos em cada ponta
    entrada, saida = 7 * 10.01, 7 * 11 * 0.999
    esperado = saida * (1 - 0.0003) - entrada * (1 + 0.0003)
    assert com["resultado"] == pytest.approx(esperado)


def test_ir_isento_ate_20_mil_e_compensa_prejuizo():
    # mês 1: prejuízo; mês 2: lucro maior que o prejuízo; sem isenção para ver a compensação
    dias = [PLANO] * 60
    dias[2] = (9, 9, 9, 9)       # sai com prejuízo de 7 em janeiro
    dias[30] = (12, 12, 12, 12)  # sai com lucro de 14 em fevereiro
    s = sinais([(0, "AAA", True, False, 1), (1, "AAA", False, True, 0),
                (27, "AAA", True, False, 1), (29, "AAA", False, True, 0)])
    m = mercado({"AAA": dias})
    isento = simular(m, s, Parametros(custos=SEM_CUSTO))
    assert isento.impostos["ir"].sum() == 0
    tributado = simular(m, s, Parametros(custos=SEM_CUSTO, aplicar_isencao=False))
    imp = tributado.impostos.set_index("mes")
    assert imp.loc["2024-01", "ir"] == 0
    assert imp.loc["2024-02", "ir"] == pytest.approx(0.15 * (14 - 7))
    assert tributado.patrimonio.iloc[-1] == pytest.approx(1500 - 7 + 14 - 1.05)


def test_limite_de_posicoes_escolhe_maior_pontuacao():
    barras = {a: [PLANO, PLANO, PLANO] for a in ["AAA", "BBB", "CCC"]}
    s = sinais([(0, "AAA", True, False, 1), (0, "BBB", True, False, 3), (0, "CCC", True, False, 2)])
    r = simular(mercado(barras), s, Parametros(max_posicoes=2, max_dias=1, custos=SEM_CUSTO))
    assert sorted(r.operacoes["ativo"]) == ["BBB", "CCC"]


def test_saida_por_sinal_na_abertura_e_por_prazo_no_fechamento():
    barras = {"AAA": [PLANO, PLANO, PLANO, (10.5, 11, 10, 10.8)]}
    s = sinais([(0, "AAA", True, False, 1), (2, "AAA", False, True, 0)])
    op = simular(mercado(barras), s, Parametros(custos=SEM_CUSTO)).operacoes.iloc[0]
    assert (op["motivo"], op["resultado"]) == ("sinal", pytest.approx(7 * 0.5))
    op = simular(mercado(barras), sinais([(0, "AAA", True, False, 1)]),
                 Parametros(max_dias=2, custos=SEM_CUSTO)).operacoes.iloc[0]
    assert (op["motivo"], op["dias"], op["resultado"]) == ("prazo", 2, pytest.approx(7 * 0.8))


def test_metricas_basicas():
    dias = [PLANO] * 8
    dias[3] = (12, 12, 12, 12)
    dias[6] = (9, 9, 9, 9)
    s = sinais([(0, "AAA", True, False, 1), (2, "AAA", False, True, 0),
                (3, "AAA", True, False, 1), (5, "AAA", False, True, 0)])
    r = simular(mercado({"AAA": dias}), s, Parametros(custos=SEM_CUSTO))
    m = metricas(r, 1500)
    assert m["operacoes"] == 2
    assert m["taxa_acerto_pct"] == 50.0
    assert m["profit_factor"] > 1
    assert m["drawdown_max_pct"] > 0


def test_dinheiro_parado_rende_cdi():
    m = mercado({"AAA": [PLANO] * 5})
    taxa = pd.Series(0.001, index=pd.bdate_range("2024-01-02", periods=5))
    r = simular(m, sinais([]).reindex(columns=["data", "ativo", "entrar", "sair", "pontuacao"]),
                Parametros(custos=SEM_CUSTO, rendimento_caixa=taxa))
    assert r.patrimonio.iloc[-1] == pytest.approx(1500 * 1.001 ** 4)


def test_limite_de_compras_por_dia():
    barras = {a: [PLANO, PLANO, PLANO] for a in ["AAA", "BBB", "CCC"]}
    s = sinais([(0, "AAA", True, False, 1), (0, "BBB", True, False, 3), (0, "CCC", True, False, 2)])
    r = simular(mercado(barras), s, Parametros(max_entradas_dia=1, max_dias=1, custos=SEM_CUSTO))
    assert r.operacoes["ativo"].tolist() == ["BBB"]


def test_posicoes_abertas_no_fim():
    m = mercado({"AAA": [PLANO, PLANO, (10, 11, 9.5, 11)]})
    r = simular(m, sinais([(0, "AAA", True, False, 1)]), Parametros(alvo_atr=3.0, custos=SEM_CUSTO))
    assert r.operacoes.empty
    ab = r.abertas.iloc[0]
    assert (ab["ativo"], ab["qtd"], ab["dias"]) == ("AAA", 7, 1)
    assert ab["stop"] == pytest.approx(8) and ab["alvo"] == pytest.approx(13)
    assert ab["valor_atual"] == pytest.approx(77)


# ---------- lista separada da B3 (recuperação judicial etc.) ----------

def _lista(barras_lista, compra_no=0):
    m = mercado({"AAA": [(10, 10, 10, 10)] * 2 + barras_lista}, atr=1.0)
    dias = sorted(m["data"])
    m["especial"] = m["data"] >= dias[2]
    s = pd.DataFrame([{"data": dias[compra_no], "ativo": "AAA", "entrar": True, "sair": False, "pontuacao": 1}])
    return m, s, Parametros(capital=1000, risco_pct=5, max_valor_ordem_pct=100, custos=SEM_CUSTO)


def test_queda_na_lista_separada_aciona_o_stop_de_quem_ja_tem():
    m, s, p = _lista([(4, 5, 3, 4)])
    op = simular(m, s, p).operacoes
    assert len(op) == 1 and op.iloc[0]["motivo"] == "gap no stop"
    assert op.iloc[0]["valor_saida"] == pytest.approx(op.iloc[0]["qtd"] * 4)


def test_nunca_compra_papel_na_lista_separada():
    m, s, p = _lista([(10, 10, 10, 10)] * 3, compra_no=1)      # sinal na véspera da mudança
    r = simular(m, s, p)
    assert r.operacoes.empty and r.abertas.empty
    assert len(simular(m.drop(columns="especial"), s, p).abertas) == 1       # sem a marca, compraria


# ---------- papel que saiu da bolsa ----------

def _some(dias_antes, dias_fora, volta=0):
    """AAA negocia, some por alguns pregões e (se volta > 0) reaparece. BBB negocia sempre."""
    n = dias_antes + dias_fora + volta
    m = mercado({"AAA": [(10, 10, 10, 10)] * (dias_antes - 1) + [(11, 11, 11, 11)] + [(11, 11, 11, 11)] * (n - dias_antes),
                 "BBB": [(20, 20, 20, 20)] * n}, atr=2.0)
    dias = sorted(m["data"].unique())
    fora = set(dias[dias_antes:dias_antes + dias_fora])
    return m[~((m["ativo"] == "AAA") & m["data"].isin(fora))], dias


def _sinal(dia, ativo):
    return {"data": dia, "ativo": ativo, "entrar": True, "sair": False, "pontuacao": 1}


def test_papel_sem_preco_por_max_dias_e_encerrado_no_ultimo_preco_e_libera_a_vaga():
    m, dias = _some(3, 15)
    # comprada no pregão 1; último preço no pregão 2; 10 pregões sem preço terminam no 12
    s = pd.DataFrame([_sinal(dias[0], "AAA"), _sinal(dias[11], "BBB"), _sinal(dias[12], "BBB")])
    p = Parametros(capital=1000, risco_pct=5, max_valor_ordem_pct=100, max_posicoes=1, max_dias=10, custos=SEM_CUSTO)
    r = simular(m, s, p)
    op = r.operacoes.iloc[0]
    assert (op["ativo"], op["motivo"], op["saida"]) == ("AAA", "sem preço na bolsa", dias[12])
    assert op["resultado"] == pytest.approx(op["qtd"] * 1.0)                  # 10 -> 11, o último preço
    assert metricas(r, 1000)["operacoes"] == 1 and metricas(r, 1000)["profit_factor"] == float("inf")
    assert list(r.abertas["ativo"]) == ["BBB"] and r.abertas.iloc[0]["entrada"] == dias[13]


def test_papel_que_volta_antes_do_limite_segue_como_hoje():
    m, dias = _some(3, 9, volta=3)
    s = pd.DataFrame([_sinal(dias[0], "AAA")])
    p = Parametros(capital=1000, risco_pct=5, max_valor_ordem_pct=100, max_dias=10, custos=SEM_CUSTO)
    op = simular(m, s, p).operacoes
    assert list(op["motivo"]) == ["prazo"] and op.iloc[0]["saida"] == dias[12]    # 1º pregão da volta


def test_ausencias_curtas_nao_se_somam():
    m, dias = _some(3, 16)
    volta = m[m["ativo"] == "AAA"].iloc[-1:].assign(data=dias[10])                # um negócio solto no meio
    p = Parametros(capital=1000, risco_pct=5, max_valor_ordem_pct=100, max_dias=10, custos=SEM_CUSTO)
    m = pd.concat([m, volta])
    r = simular(m, pd.DataFrame([_sinal(dias[1], "AAA")]), p)
    assert r.operacoes.empty and list(r.abertas["ativo"]) == ["AAA"]              # 7 fora + 8 fora: nunca 10 seguidos
