"""Simulador de tendência (rompimento de canal) com dados sintéticos: execução no dia
seguinte ao sinal, stop, saída pelo canal, custos, IR com prejuízo acumulado, limite de
25% por ETF, venda só nos futuros com `vendido=True` e nada antes do aquecimento."""

import numpy as np
import pandas as pd
import pytest

from cerebro.tendencia.dados import Ativo
from cerebro.tendencia.simulador import Regras, simular

ETF = {"AAA11": Ativo("AAA11", "etf")}
FUT = {"FUT": Ativo("FUT", "futuro", multiplicador=1.0, tick=0.0, rolagem_dias=0, taxa_b3=0.0)}
SEM_CUSTO = dict(taxa_b3_pct=0.0, slippage_pct=0.0, ir_pct=0.0)
CURTO = dict(entrada=5, saida=3, janela_vol=3, stop_vol=2.0)


def serie(valores, nome="AAA11", ini="2020-01-01"):
    idx = pd.bdate_range(ini, periods=len(valores))
    return pd.DataFrame({nome: np.asarray(valores, dtype=float)}, index=idx)


def cdi_zero(df):
    return pd.Series(0.0, index=df.index)


def rodar(df, ativos=ETF, **kw):
    r = Regras(**{"capital": 10000.0, **CURTO, **SEM_CUSTO, **kw})
    return simular(df, df, ativos, cdi_zero(df), r, str(df.index[0].date()), None)


def lateral(n=12):
    """Preço oscilando 100/101 (aquecimento das janelas, oscilação média = 1)."""
    return [100.0 + (i % 2) for i in range(n)]


def test_rompimento_compra_no_dia_seguinte_ao_sinal():
    v = lateral() + [105, 106, 107, 108]          # rompe no índice 12
    df = serie(v)
    res = rodar(df)
    op = res.operacoes.iloc[0]
    assert op["lado"] == "compra"
    assert op["entrada"] == df.index[13]          # sinal no dia 12, execução no dia 13
    assert op["motivo"] == "fim do teste"
    # comprou a 106, terminou a 108
    assert op["resultado"] == pytest.approx(op["qtd"] * 2.0)


def test_nada_antes_do_aquecimento():
    df = serie([100.0 + i for i in range(5)])     # menos dias que a janela de entrada
    assert rodar(df).operacoes.empty
    df = serie([100.0 + i for i in range(10)])    # sobe todo dia desde o início
    op = rodar(df).operacoes.iloc[0]
    # 1ª máxima de 5 dias anteriores existe no índice 5 → sinal no 5, execução no 6
    assert op["entrada"] == df.index[6]


def test_saida_no_stop_no_mesmo_dia():
    v = lateral() + [105, 106, 90, 90, 90]        # entra a 106 (dia 13), despenca no dia 14
    df = serie(v)
    op = rodar(df).operacoes.iloc[0]
    assert op["motivo"] == "stop" and op["saida"] == df.index[14]
    assert op["resultado"] == pytest.approx(op["qtd"] * (90 - 106))


def test_saida_pelo_canal_no_dia_seguinte():
    v = lateral() + [105, 106, 107, 106.5, 106.2, 105.5, 105.0]
    df = serie(v)
    op = rodar(df, stop_vol=50.0).operacoes.iloc[0]   # stop bem longe
    # dia 17: 105,5 < mínima dos 3 dias anteriores (106,2) → sai no fechamento do dia 18
    assert op["motivo"] == "canal de saída"
    assert op["saida"] == df.index[18]
    assert op["resultado"] == pytest.approx(op["qtd"] * (105.0 - 106))


def test_custos_reduzem_o_resultado():
    v = lateral() + [105, 106, 107, 108]
    df = serie(v)
    sem = rodar(df).operacoes.iloc[0]
    com = rodar(df, taxa_b3_pct=0.03, slippage_pct=0.05).operacoes.iloc[0]
    assert com["qtd"] == sem["qtd"]
    esperado = com["qtd"] * (106 + 108) * 0.08 / 100
    assert com["custos"] == pytest.approx(esperado)
    assert com["resultado"] == pytest.approx(sem["resultado"] - esperado)


def _mes_perda_e_mes_ganho():
    """Janeiro: entra e toma stop (prejuízo). Fevereiro: entra e termina com lucro maior."""
    jan = lateral(12) + [105, 106, 90]                      # 15 dias úteis, stop no dia 14
    resto = 22 - len(jan)                                   # completa janeiro (22 dias úteis em 2020-01)
    jan += [90 + (i % 2) for i in range(resto + 8)]         # lateral de novo, já em fevereiro
    fev = [95, 96, 120, 125]                                # rompe e sobe
    return serie(jan + fev)


def test_ir_15_pct_com_prejuizo_compensado():
    df = _mes_perda_e_mes_ganho()
    res = rodar(df, ir_pct=15.0)
    ops = res.operacoes
    assert len(ops) == 2
    perda, ganho = ops.resultado.iloc[0], ops.resultado.iloc[1]
    assert perda < 0 < ganho + perda
    assert ops.saida.iloc[0].month == 1 and ops.saida.iloc[1].month == 2
    # IR só sobre o que sobra depois de abater o prejuízo de janeiro (inclusive no último mês)
    assert res.ir_pago == pytest.approx(0.15 * (ganho + perda))
    assert res.patrimonio.iloc[-1] == pytest.approx(10000 + perda + ganho - res.ir_pago)


def test_ir_sem_lucro_no_mes_nao_cobra():
    v = lateral() + [105, 106, 90, 90]
    res = rodar(serie(v), ir_pct=15.0)
    assert res.operacoes.resultado.iloc[0] < 0
    assert res.ir_pago == 0.0


def test_etf_limitado_a_25_pct_do_capital():
    v = lateral() + [105, 106, 107]
    df = serie(v)
    op = rodar(df, risco_pct=100.0).operacoes.iloc[0]   # risco enorme: o teto de 25% manda
    assert op["qtd"] == int(10000 * 0.25 // 106)


def test_futuro_vendido_so_com_permissao():
    v = [100.0 + (i % 2) for i in range(12)] + [95, 94, 93, 92]
    df = serie(v, nome="FUT")
    assert rodar(df, FUT).operacoes.empty
    op = rodar(df, FUT, vendido=True).operacoes.iloc[0]
    assert op["lado"] == "venda" and op["entrada"] == df.index[13]
    assert op["resultado"] == pytest.approx(op["qtd"] * (94 - 92))
    # ETF nunca fica vendido, mesmo com vendido=True
    assert rodar(serie(v), vendido=True).operacoes.empty


def test_futuro_ajuste_usa_valor_de_ontem():
    """Ganho do futuro = qtd x (preço de hoje − preço de ontem), sem o termo extra rt²."""
    v = lateral() + [105, 110, 121, 133.1]
    df = serie(v, nome="FUT")
    op = rodar(df, FUT).operacoes.iloc[0]
    assert op["resultado"] == pytest.approx(op["qtd"] * (133.1 - 110))
