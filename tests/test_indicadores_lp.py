"""Indicadores e preço justo do robô de longo prazo. Números inventados, sem internet."""

from datetime import date

import pytest
import yaml

from cerebro.longo_prazo import indicadores, mercado, universo
from cerebro.longo_prazo.indicadores import bazin, calcular, graham, historico, media_dos_que_existem, pagamentos
from comum.config import ErroConfiguracao
from tests.conftest import DADOS

HOJE = date(2026, 12, 23)
CNPJ, FUNDO = "11.111.111/0001-11", "22.222.222/0001-22"


@pytest.fixture
def con(tmp_path):
    c = mercado.conectar(tmp_path / "longo_prazo.db")
    universo.criar_tabelas(c)
    yield c
    c.close()


def papel(tipo="comum", preco=10.0, acoes=1, ticker="AAAA3", cnpj=CNPJ):
    return universo.Papel(ticker, cnpj, "Inventada", tipo, "Setor", acoes, preco, "2026-12-22", 5e6, True)


def fii(preco=100.0):
    return papel("fii", preco, ticker="FFFF11", cnpj=FUNDO)


def balanco(con, fim, meses, lucro=None, patrimonio=None, ebit=None, depreciacao=None,
            divida=None, caixa=None, receita=None, versao=1):
    con.execute("INSERT OR REPLACE INTO lp_balancos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (CNPJ, fim, meses, versao, lucro, patrimonio, ebit, depreciacao, divida, caixa, receita))


def acoes(con, quantidade, fim="2025-12-31"):
    con.execute("INSERT OR REPLACE INTO lp_acoes VALUES (?, ?, ?)", (CNPJ, fim, quantidade))


def dividendos(con, pagamentos=(), ticker="AAAA3", buscado="2026-12-23"):
    con.execute("INSERT OR REPLACE INTO lp_dividendos_busca VALUES (?, ?)", (ticker, buscado))
    con.executemany("INSERT INTO lp_dividendos (ticker, data, valor) VALUES (?, ?, ?)", [(ticker, d, v) for d, v in pagamentos])


def todo_ano(valor=1.2):
    return [(f"{ano}-05-10", valor) for ano in range(2021, 2027)]


def empresa_boa(con):
    """Lucro 200, patrimônio 1000, 100 ações: por ação, lucro 2 e patrimônio 10."""
    balanco(con, "2025-12-31", 12, lucro=200, patrimonio=1000)
    acoes(con, 100)
    dividendos(con, todo_ano())


def vp(con, mes, valor):
    con.execute("INSERT INTO lp_fii_mes VALUES (?, ?, 'BRFFFFCTF001', ?, 1000, 'Logística')", (FUNDO, mes, valor))


# ---------- preço justo ----------

def test_bazin_exige_cinco_anos():
    assert bazin([1.2] * 5) == 20.0
    assert bazin([1.2] * 4) is None


def test_graham_so_com_lucro_e_patrimonio_positivos():
    assert graham(2, 10) == pytest.approx(21.2132, abs=1e-3)
    assert graham(-1, 10) is None and graham(2, -1) is None and graham(-2, -10) is None
    assert graham(0, 10) is None and graham(None, 10) is None and graham(2, None) is None


def test_preco_justo_media_e_so_um():
    assert media_dos_que_existem(20.0, 10.0) == 15.0
    assert media_dos_que_existem(20.0, None) == 20.0 and media_dos_que_existem(None, 10.0) == 10.0
    assert media_dos_que_existem(None, None) is None


def test_empresa_boa_tem_todas_as_contas_por_acao(con):
    empresa_boa(con)
    i = calcular(con, papel(), HOJE)
    assert (i.pl, i.pvp, i.roe, i.payout) == (5.0, 1.0, 0.2, 0.6)
    assert i.dy_12m == pytest.approx(0.12)
    assert i.bazin == pytest.approx(20) and i.graham == pytest.approx(21.2132, abs=1e-3)
    assert i.preco_justo == pytest.approx((20 + 21.2132) / 2, abs=1e-3)
    assert (i.data_balanco, i.volume_medio, i.preco) == ("2025-12-31", 5e6, 10.0)


def test_prejuizo_deixa_so_o_bazin(con):
    empresa_boa(con)
    balanco(con, "2025-12-31", 12, lucro=-200, patrimonio=1000)
    i = calcular(con, papel(), HOJE)
    assert i.graham is None and i.preco_justo == i.bazin == pytest.approx(20)
    assert i.pl is None and i.payout is None and i.roe == -0.2


def test_patrimonio_negativo_nao_tem_pvp_nem_roe(con):
    empresa_boa(con)
    balanco(con, "2025-12-31", 12, lucro=200, patrimonio=-1000)
    i = calcular(con, papel(), HOJE)
    assert i.patrimonio == -1000 and i.pvp is None and i.roe is None and i.graham is None and i.pl == 5


def test_ano_sem_pagamento_entra_como_zero_no_bazin(con):
    empresa_boa(con)
    con.execute("DELETE FROM lp_dividendos WHERE data < '2023'")
    balanco(con, "2021-12-31", 12, lucro=100, patrimonio=900)         # já era companhia aberta em 2021
    i = calcular(con, papel(), HOJE)
    assert i.bazin == pytest.approx(1.2 * 3 / 5 / 0.06) and i.anos_com_dividendo == 3


def _so_paga_desde_2023(con):
    empresa_boa(con)
    con.execute("DELETE FROM lp_dividendos WHERE data < '2023'")
    balanco(con, "2021-12-31", 12, lucro=100, patrimonio=900, versao=0)    # só como "ano anterior"


def test_empresa_nova_nao_tem_bazin_e_vale_o_graham(con):
    """A carga tem os balanços de 2021 das outras empresas, e ela não entregou: ainda não era aberta."""
    _so_paga_desde_2023(con)
    con.execute("INSERT INTO lp_balancos (cnpj, fim, meses, versao) VALUES (?, '2021-12-31', 12, 1)", (FUNDO,))
    i = calcular(con, papel(), HOJE)
    assert i.bazin is None and i.preco_justo == i.graham is not None


def test_sem_prova_dos_cinco_anos_o_graham_nao_vale_sozinho(con):
    _so_paga_desde_2023(con)                                            # sem nenhum balanço de 2021 carregado
    i = calcular(con, papel(), HOJE)
    assert i.bazin is None and i.graham is not None and i.preco_justo is None


# ---------- ações por papel ----------

def test_unit_multiplica_por_acao(con):
    empresa_boa(con)
    i = calcular(con, papel(preco=30.0, acoes=3), HOJE)
    assert (i.pl, i.pvp) == (5.0, 1.0)
    assert i.payout == pytest.approx(0.2)                               # 1,2 por unit; a unit lucra 6
    assert i.graham == pytest.approx(3 * 21.2132, abs=1e-2)


def _sem_nada_por_papel(i):
    assert (i.pl, i.pvp, i.payout, i.graham, i.preco_justo) == (None,) * 5
    assert i.roe == 0.2 and i.dy_12m is not None


def test_composicao_none_deixa_pl_pvp_payout_e_preco_justo_sem_dado(con):
    empresa_boa(con)
    _sem_nada_por_papel(calcular(con, papel(acoes=None), HOJE))


def test_quantidade_none_ou_de_outra_data_deixa_tudo_por_papel_sem_dado(con):
    empresa_boa(con)
    acoes(con, None)
    _sem_nada_por_papel(calcular(con, papel(), HOJE))
    con.execute("DELETE FROM lp_acoes")
    acoes(con, 100, "2024-12-31")
    _sem_nada_por_papel(calcular(con, papel(), HOJE))


@pytest.mark.parametrize("quantidade", [0.1, 100_000])
def test_quantidade_mil_vezes_errada_deixa_tudo_por_papel_sem_dado(con, quantidade):
    """Caso real: CBAV3 informa as ações e o lucro por ação em milhares; o preço denuncia."""
    empresa_boa(con)
    acoes(con, quantidade)
    _sem_nada_por_papel(calcular(con, papel(), HOJE))


# ---------- desdobramento ----------

def desdobrou(con, data, fator, ticker="AAAA3"):
    con.execute("INSERT INTO lp_desdobramentos VALUES (?, ?, ?)", (ticker, data, fator))


def _com_quantidades(con, antes, no_balanco):
    empresa_boa(con)
    acoes(con, antes, "2025-09-30")
    acoes(con, no_balanco)


@pytest.mark.parametrize("fator,antes,no_balanco", [
    (2, 100, 100), (2, 97, 100),            # desdobrou 2 para 1; antes houve pequena emissão
    (0.1, 100, 100),                        # grupamento 10 para 1
    (1.1, 100, 100)])                       # bonificação de 10%
def test_desdobramento_depois_do_balanco_corrige_a_quantidade(con, fator, antes, no_balanco):
    _com_quantidades(con, antes, no_balanco)
    desdobrou(con, "2026-02-10", fator)
    i = calcular(con, papel(preco=10 / fator), HOJE)
    assert i.pl == pytest.approx(5) and i.pvp == pytest.approx(1)
    assert i.graham == pytest.approx(21.2132 / fator, abs=1e-3)
    assert i.payout == pytest.approx(0.6 * fator)       # o dividendo do Yahoo já vem na ação de hoje


@pytest.mark.parametrize("fator,antes", [(2, 50), (0.1, 1000), (0.1, 850), (1.1, 100 / 1.1)])
def test_desdobramento_que_o_balanco_ja_mostra_nao_conta_duas_vezes(con, fator, antes):
    _com_quantidades(con, antes, 100)
    desdobrou(con, "2026-02-10", fator)
    i = calcular(con, papel(), HOJE)
    assert (i.pl, i.pvp) == (5.0, 1.0)


@pytest.mark.parametrize("antes", [71, 25, None])       # no meio do caminho, fora dos dois, sem período anterior
def test_desdobramento_sem_como_saber_deixa_tudo_por_papel_sem_dado(con, antes):
    _com_quantidades(con, antes, 100)
    desdobrou(con, "2026-02-10", 2)
    _sem_nada_por_papel(calcular(con, papel(), HOJE))


def test_dois_desdobramentos_e_so_o_primeiro_no_balanco(con):
    _com_quantidades(con, 50, 100)
    desdobrou(con, "2026-01-10", 2), desdobrou(con, "2026-05-10", 3)
    assert calcular(con, papel(preco=10 / 3), HOJE).pl == pytest.approx(5)


def test_grupamento_e_desdobramento_seguidos_se_anulam(con):
    _com_quantidades(con, 100, 100)
    desdobrou(con, "2026-02-10", 0.01), desdobrou(con, "2026-02-11", 100)
    assert calcular(con, papel(), HOJE).pl == pytest.approx(5)


def test_desdobramento_entre_os_dois_periodos_nao_confunde_o_de_depois(con):
    _com_quantidades(con, 50, 100)                      # dobrou por causa do de novembro
    desdobrou(con, "2025-11-10", 2), desdobrou(con, "2026-02-10", 2)
    assert calcular(con, papel(preco=5.0), HOJE).pl == pytest.approx(5)


@pytest.mark.parametrize("data", ["2025-12-31", "2026-12-24"])
def test_desdobramento_ate_o_dia_do_balanco_ou_no_futuro_nao_muda_nada(con, data):
    empresa_boa(con)
    desdobrou(con, data, 2)
    assert calcular(con, papel(), HOJE).pl == 5


# ---------- a quantidade da CVM não acompanhou o desdobramento ----------

def _contagens(con, *linhas):
    for fim, quantidade in linhas:
        acoes(con, quantidade, f"{fim}-12-31" if len(fim) == 4 else fim)


ANTES, DEPOIS = ("2024-12-31", "2025-03-31", "2025-06-30"), ("2025-09-30", "2025-12-31")


@pytest.mark.parametrize("fator, depois", [
    (0.1, 100), (0.1, 101),         # grupamento não acompanhado
    (0.02, 200),                    # nem com emissão grande no meio: grupar só faz a quantidade cair
    (2, 100), (3, 98), (1.1, 100),  # desdobramento e bonificação não acompanhados
])
def test_quantidade_que_nao_acompanhou_deixa_tudo_por_acao_sem_dado(con, fator, depois):
    empresa_boa(con)
    _contagens(con, *((f, 100) for f in ANTES), *((f, depois) for f in DEPOIS))
    desdobrou(con, "2025-08-10", fator)
    i = calcular(con, papel(), HOJE)
    _sem_nada_por_papel(i)
    assert i.acoes_atrasadas
    # o que não usa a quantidade de ações continua
    assert i.dy_12m == pytest.approx(0.12) and i.roe == pytest.approx(0.2) and i.bazin == pytest.approx(20)


@pytest.mark.parametrize("fator, depois", [
    (0.1, 10), (2, 200), (1.1, 110),    # acompanhou
    (2, 212), (0.1, 9.7), (1.1, 107),   # com emissão ou recompra comum junto
    (0.01, 20),                         # grupou e emitiu muito: caiu, não dá para dizer que ficou parada
    (1.03, 100),                        # diferença pequena, que uma recompra comum esconde
])
def test_quantidade_que_acompanhou_mantem_as_contas(con, fator, depois):
    empresa_boa(con)
    _contagens(con, *((f, 100) for f in ANTES), *((f, depois) for f in DEPOIS))
    desdobrou(con, "2025-08-10", fator)
    i = calcular(con, papel(preco=200 / depois), HOJE)
    assert i.pl == pytest.approx(1) and i.preco_justo is not None and not i.acoes_atrasadas


def test_desdobramento_depois_do_ultimo_balanco_continua_ajustado_pelo_programa(con):
    _com_quantidades(con, 100, 100)
    desdobrou(con, "2026-02-10", 0.1)
    i = calcular(con, papel(preco=100.0), HOJE)
    assert i.pl == pytest.approx(5) and not i.acoes_atrasadas


@pytest.mark.parametrize("eventos, contagens, sem_dado", [
    # 4 viraram 1 em 04/2023 e a CVM só mudou em 2025
    ([("2023-04-28", 0.25)], [("2021", 173.5), ("2022", 173.5), ("2023", 173.5), ("2024", 173.5), ("2025", 43.4)], [2023, 2024]),
    # nunca mudou, com e sem trimestre logo antes
    ([("2023-04-28", 0.25)], [("2022", 173.5), ("2023", 173.5), ("2024", 173.6)], [2023, 2024]),
    ([("2023-04-28", 0.25)], [("2022", 173.5), ("2023-03-31", 173.5), ("2023", 173.5)], [2023]),
    # o balanço de antes foi entregue depois do desdobramento e já trazia a quantidade nova
    ([("2023-03-12", 10)], [("2022", 2736), ("2023", 2736), ("2024", 2980)], []),
    ([("2023-01-03", 2)], [("2021", 100), ("2022", 200), ("2023", 198)], []),
    # uma emissão antiga do mesmo tamanho não é o desdobramento
    ([("2024-05-01", 2)], [("2021", 100), ("2022", 200), ("2023", 200), ("2024", 200)], [2024]),
    # sem quantidade de antes não há o que comparar
    ([("2021-04-28", 2)], [("2021", 200), ("2022", 200)], []),
    # um em cada ano, só o segundo acompanhado na hora
    ([("2022-06-01", 2), ("2024-05-01", 1.1)], [("2021", 100), ("2022", 100), ("2023", 200), ("2024", 220)], [2022]),
    # dois no mesmo intervalo: nenhum, só o primeiro, os dois
    ([("2022-06-01", 0.5), ("2022-08-01", 8)], [("2021", 100), ("2022", 100)], [2022]),
    ([("2022-06-01", 2), ("2022-08-01", 3)], [("2021", 100), ("2022", 200), ("2023", 600)], [2022]),
    ([("2022-06-01", 0.01), ("2022-06-02", 100)], [("2021", 100), ("2022", 100)], []),
])
def test_anos_em_que_a_quantidade_nao_acompanhou(con, eventos, contagens, sem_dado):
    _contagens(con, *contagens)
    assert [int(a) for a, _ in contagens if len(a) == 4
            and indicadores.quantidade_atrasada(con, CNPJ, eventos, f"{a}-12-31")] == sem_dado


def test_unit_desdobra_como_as_acoes(con):
    _com_quantidades(con, 100, 100)
    desdobrou(con, "2026-02-10", 2)
    assert calcular(con, papel(preco=15.0, acoes=3), HOJE).pl == pytest.approx(5)


def test_preco_de_antes_do_desdobramento_nao_serve(con):
    """O preço é de 22/12 e o papel desdobrou em 23/12."""
    _com_quantidades(con, 100, 100)
    desdobrou(con, "2026-12-23", 2)
    i = calcular(con, papel(), HOJE)
    assert (i.preco, i.dy_12m, i.pl, i.pvp) == (None,) * 4 and i.preco_justo is not None


# ---------- 12 meses ----------

def _com_trimestre(con):
    balanco(con, "2025-12-31", 12, lucro=100, patrimonio=1000)
    balanco(con, "2026-09-30", 3, lucro=999, patrimonio=1100)           # só o trimestre: não serve
    balanco(con, "2026-09-30", 9, lucro=90, patrimonio=1100)
    balanco(con, "2025-09-30", 3, lucro=888)
    balanco(con, "2025-09-30", 9, lucro=70)


def test_12_meses_soma_ano_mais_acumulado_menos_anterior(con):
    _com_trimestre(con)
    i = calcular(con, papel(), HOJE)
    assert i.lucro_12m == 120 and i.patrimonio == 1100 and i.data_balanco == "2026-09-30"
    assert i.roe == pytest.approx(120 / 1100)


def test_12_meses_de_empresa_que_fecha_o_ano_em_fevereiro(con):
    balanco(con, "2024-02-29", 12, lucro=50)
    balanco(con, "2025-02-28", 12, lucro=100)
    balanco(con, "2025-08-31", 6, lucro=30)
    balanco(con, "2026-02-28", 12, lucro=110)
    balanco(con, "2026-08-31", 6, lucro=40)
    i = calcular(con, papel(), HOJE)
    assert i.lucro_12m == 120 and i.lucros_anuais == (50, 100, 110)


def test_sem_trimestre_usa_ano_fechado(con):
    balanco(con, "2025-12-31", 12, lucro=100, patrimonio=1000)
    assert calcular(con, papel(), HOJE).lucro_12m == 100


@pytest.mark.parametrize("fim", ["2025-09-30", "2026-09-30"])
def test_falta_um_dos_acumulados_fica_sem_dado(con, fim):
    _com_trimestre(con)
    balanco(con, fim, 9, lucro=None, patrimonio=1100)
    i = calcular(con, papel(), HOJE)
    assert i.lucro_12m is None and i.roe is None and i.lucros_anuais == (100,)
    con.execute("DELETE FROM lp_balancos WHERE fim = ? AND meses = 9", (fim,))
    assert calcular(con, papel(), HOJE).lucro_12m is None


def test_trimestre_entregue_todo_zerado_nao_vira_lucro(con):
    """Caso real: GPAR3 em 09/2026. Prejuízo no ano, menos o prejuízo de 9 meses, parecia lucro."""
    balanco(con, "2025-12-31", 12, lucro=-10, patrimonio=1000, ebit=80, depreciacao=-20, receita=500)
    balanco(con, "2025-09-30", 9, lucro=-50, ebit=60, depreciacao=-15, receita=400)
    balanco(con, "2026-09-30", 9, lucro=0, patrimonio=0, ebit=0, depreciacao=0, divida=0, caixa=0, receita=0)
    acoes(con, 100, "2026-09-30")
    dividendos(con, todo_ano())
    i = calcular(con, papel(), HOJE)
    assert (i.lucro_12m, i.patrimonio, i.ebitda, i.divida_liquida, i.roe, i.pl, i.pvp, i.preco_justo) == (None,) * 8
    assert i.data_balanco == "2026-09-30"


def test_patrimonio_sem_dado_deixa_sem_dado_o_que_depende_dele(con):
    empresa_boa(con)
    balanco(con, "2025-12-31", 12, lucro=200, patrimonio=None)
    i = calcular(con, papel(), HOJE)
    assert (i.patrimonio, i.roe, i.pvp, i.graham, i.preco_justo) == (None,) * 5 and i.pl == 5


def test_falta_o_ultimo_ano_fechado_nao_usa_o_de_antes(con):
    _com_trimestre(con)
    con.execute("DELETE FROM lp_balancos WHERE fim = '2025-12-31'")
    balanco(con, "2024-12-31", 12, lucro=500, patrimonio=900)
    i = calcular(con, papel(), HOJE)
    assert i.lucro_12m is None and i.lucros_anuais == () and i.patrimonio == 1100


def test_balanco_velho_demais_fica_sem_dado_mas_mostra_a_data(con):
    empresa_boa(con)
    i = calcular(con, papel(), date(2027, 1, 5))                        # mês 12 -> 13 meses depois
    assert (i.lucro_12m, i.patrimonio, i.roe, i.pl, i.preco_justo, i.lucros_anuais) == (None,) * 5 + ((),)
    assert i.data_balanco == "2025-12-31"


def test_lucros_anuais_sao_os_cinco_ultimos_e_param_no_buraco(con):
    for ano in range(2019, 2026):
        balanco(con, f"{ano}-12-31", 12, lucro=ano)
    assert calcular(con, papel(), HOJE).lucros_anuais == (2021, 2022, 2023, 2024, 2025)
    balanco(con, "2023-12-31", 12, lucro=None)
    assert calcular(con, papel(), HOJE).lucros_anuais == (2024, 2025)


# ---------- dívida ----------

def test_ebitda_soma_a_depreciacao_e_divide_a_divida(con):
    balanco(con, "2025-12-31", 12, ebit=80, depreciacao=-20, divida=250, caixa=50)
    i = calcular(con, papel(), HOJE)
    assert (i.ebitda, i.divida_liquida, i.divida_ebitda) == (100, 200, 2.0)


def test_caixa_maior_que_divida_da_divida_negativa(con):
    balanco(con, "2025-12-31", 12, ebit=80, depreciacao=-20, divida=50, caixa=250)
    i = calcular(con, papel(), HOJE)
    assert i.divida_liquida == -200 and i.divida_ebitda == -2.0


def test_ebitda_negativo_nao_tem_divida_ebitda(con):
    balanco(con, "2025-12-31", 12, ebit=-80, depreciacao=-20, divida=250, caixa=50)
    i = calcular(con, papel(), HOJE)
    assert i.ebitda == -60 and i.divida_ebitda is None


@pytest.mark.parametrize("depreciacao", [None, 0, 20])
def test_depreciacao_ausente_zerada_ou_com_sinal_trocado_nao_da_ebitda(con, depreciacao):
    balanco(con, "2025-12-31", 12, ebit=80, depreciacao=depreciacao, divida=250, caixa=50)
    i = calcular(con, papel(), HOJE)
    assert i.ebitda is None and i.divida_ebitda is None and i.divida_liquida == 200


def test_financeira_nao_tem_ebitda(con):
    balanco(con, "2025-12-31", 12, lucro=100, patrimonio=1000, ebit=80, depreciacao=-20, divida=250, caixa=50)
    i = calcular(con, papel("financeira"), HOJE)
    assert (i.ebitda, i.divida_liquida, i.divida_ebitda) == (None,) * 3 and i.roe == 0.1


# ---------- dividendos ----------

def test_empresa_sem_nenhum_dividendo_tem_dy_zero_se_yahoo_respondeu_e_none_se_falhou(con):
    i = calcular(con, papel(), HOJE)
    assert i.dy_12m is None and i.anos_com_dividendo is None and i.bazin is None
    dividendos(con)
    i = calcular(con, papel(), HOJE)
    assert i.dy_12m == 0 and i.anos_com_dividendo == 0


def test_sem_busca_no_yahoo_nao_ha_conta_por_papel(con):
    empresa_boa(con)
    con.execute("DELETE FROM lp_dividendos_busca")
    i = calcular(con, papel(), HOJE)
    assert (i.graham, i.preco_justo, i.payout, i.pl, i.pvp) == (None,) * 5      # nem se sabe se desdobrou
    assert i.roe == 0.2


def test_dy_nao_conta_o_mesmo_dia_do_ano_passado_nem_o_futuro(con):
    dividendos(con, [("2025-12-23", 1.0), ("2025-12-24", 0.2), ("2026-12-23", 0.3), ("2026-12-24", 5.0)])
    assert calcular(con, papel(), HOJE).dy_12m == pytest.approx(0.05)


def test_busca_antiga_conta_os_12_meses_ate_o_dia_dela(con):
    dividendos(con, [("2025-11-10", 1.0), ("2026-05-10", 1.0)], buscado="2026-11-08")      # 45 dias
    assert calcular(con, papel(), HOJE).dy_12m == pytest.approx(0.2)


def test_busca_com_mais_de_45_dias_vale_como_nao_feita(con):
    empresa_boa(con)
    dividendos(con, buscado="2026-11-07")
    i = calcular(con, papel(), HOJE)
    assert (i.dy_12m, i.payout, i.bazin, i.preco_justo, i.anos_com_dividendo, i.pl) == (None,) * 6
    assert {l["dividendo"] for l in historico(con, papel(), HOJE)} == {None}


def test_sem_preco_nao_ha_nada_que_dependa_dele(con):
    empresa_boa(con)
    i = calcular(con, papel(preco=None), HOJE)
    assert (i.dy_12m, i.pl, i.pvp) == (None,) * 3 and i.preco_justo is not None and i.payout == 0.6


def test_dividendo_que_ainda_conta_daqui_a_30_dias(con):
    # em 22/01/2027 a conta começa depois de 22/01/2026
    dividendos(con, [("2025-12-30", 0.5), ("2026-01-22", 0.2), ("2026-01-23", 0.1), ("2026-08-10", 0.2)])
    i = calcular(con, papel(), HOJE)
    assert (i.dy_12m, i.dy_12m_em_30_dias) == (pytest.approx(0.10), pytest.approx(0.03))
    assert i.maior_pagamento_12m == pytest.approx(0.5)


def test_pagamento_unico_que_esta_saindo_da_conta(con):
    dividendos(con, [("2025-11-01", 9.0), ("2025-12-30", 0.5)])
    i = calcular(con, papel(), HOJE)
    assert (i.dy_12m_em_30_dias, i.maior_pagamento_12m) == (0, 1)


def test_os_30_dias_contam_do_dia_da_busca(con):
    dividendos(con, [("2025-12-10", 1.0), ("2026-05-10", 1.0)], buscado="2026-11-08")     # até 08/12/2025
    assert calcular(con, papel(), HOJE).dy_12m_em_30_dias == pytest.approx(0.2)


@pytest.mark.parametrize("p,pagos", [(papel(), []), (papel(preco=None), [("2026-05-10", 1.0)]),
                                     (fii(), [("2026-05-10", 1.0)])])
def test_sem_dividendo_sem_preco_ou_fii_nao_tem_a_conta_dos_30_dias(con, p, pagos):
    dividendos(con, pagos, ticker=p.ticker)
    i = calcular(con, p, HOJE)
    assert (i.dy_12m_em_30_dias, i.maior_pagamento_12m) == (None, None)


def test_29_de_fevereiro_nao_quebra(con):
    dividendos(con, [("2027-03-01", 1.0)], buscado="2028-02-29")
    assert calcular(con, papel(), date(2028, 2, 29)).dy_12m == pytest.approx(0.1)


# ---------- FII ----------

def por_mes(valor=1.0, meses=range(1, 13), ano=2026):
    return [(f"{ano}-{m:02d}-01", valor) for m in meses]


def test_dois_pagamentos_no_mes_contam_um_mes(con):
    dividendos(con, por_mes() + [("2026-06-30", 0.5)], "FFFF11")
    i = calcular(con, fii(), HOJE)
    assert i.meses_pagos_12 == 12 and i.dy_12m == pytest.approx(0.125)
    assert (i.rendimento_6m_anterior, i.rendimento_6m) == (6.5, 6.0)


def test_mes_ainda_sem_pagamento_nao_conta_contra_o_fundo(con):
    dividendos(con, [("2025-12-31", 1.0)] + por_mes(meses=range(1, 12)), "FFFF11")
    i = calcular(con, fii(), HOJE)
    assert i.meses_pagos_12 == 12 and (i.rendimento_6m_anterior, i.rendimento_6m) == (6.0, 6.0)


def test_pagamento_no_ultimo_dia_do_mes_nao_vira_treze_no_ano(con):
    dividendos(con, [("2025-12-31", 1.0)] + por_mes(meses=range(1, 12)) + [("2026-12-30", 1.0)], "FFFF11")
    i = calcular(con, fii(), date(2026, 12, 30))
    assert i.meses_pagos_12 == 12 and i.dy_12m == pytest.approx(0.12)


def test_fundo_novo_nao_tem_os_seis_meses_anteriores(con):
    dividendos(con, por_mes(meses=range(5, 13)), "FFFF11")
    i = calcular(con, fii(), HOJE)
    assert i.rendimento_6m == 6.0 and i.rendimento_6m_anterior is None and i.meses_pagos_12 == 8


def test_fii_sem_pagamento_ou_sem_busca(con):
    assert calcular(con, fii(), HOJE).meses_pagos_12 is None
    dividendos(con, ticker="FFFF11")
    i = calcular(con, fii(), HOJE)
    assert (i.meses_pagos_12, i.rendimento_6m, i.dy_12m) == (0, 0, 0)


def test_fii_usa_o_valor_patrimonial_do_mes_mais_novo(con):
    dividendos(con, ticker="FFFF11")
    vp(con, "2026-10", 200.0), vp(con, "2026-11", 125.0)
    i = calcular(con, fii(), HOJE)
    assert i.pvp == 0.8 and i.data_balanco == "2026-11-30"
    assert (i.pl, i.preco_justo, i.roe, i.bazin, i.ebitda) == (None,) * 5


@pytest.mark.parametrize("mes,valor,pvp", [
    ("2026-07", 100.0, 1.0), ("2026-06", 100.0, None),                  # até 5 meses
    ("2026-11", None, None), ("2026-11", 0.0, None), ("2026-11", -5.0, None),
    ("2026-11", 1100.0, None), ("2026-11", 19.0, None),                 # 0,09 e 5,3: erro de escala
    ("2026-11", 400.0, 0.25), ("2026-11", 1000.0, 0.1), ("2026-11", 20.0, 5.0)])
def test_fii_valor_patrimonial_velho_ou_absurdo_fica_sem_dado(con, mes, valor, pvp):
    dividendos(con, ticker="FFFF11")
    vp(con, mes, valor)
    assert calcular(con, fii(), HOJE).pvp == pvp


@pytest.mark.parametrize("anterior,fator,pvp", [
    (101.0, 10, 1.0), (99.0, 0.1, 1.0),                 # a CVM ainda não mostra: corrige
    (1000.0, 10, 0.1), (10.0, 0.1, 0.1),                # a CVM já mostra: não aplica de novo
    (300.0, 10, None), (None, 10, None)])               # sem como saber
def test_fii_desdobrado_depois_do_mes_do_valor_patrimonial(con, anterior, fator, pvp):
    dividendos(con, ticker="FFFF11")
    vp(con, "2026-10", anterior), vp(con, "2026-11", 100.0)
    desdobrou(con, "2026-12-10", fator, "FFFF11")
    assert calcular(con, fii(preco=100 / fator if pvp == 1.0 else 10.0), HOJE).pvp == (pvp and pytest.approx(pvp))


def test_fii_desdobrado_no_proprio_mes_nao_muda_nada(con):
    dividendos(con, ticker="FFFF11")
    vp(con, "2026-11", 100.0)
    desdobrou(con, "2026-11-30", 10, "FFFF11")
    assert calcular(con, fii(), HOJE).pvp == 1.0


def test_fii_sem_busca_no_yahoo_nao_tem_pvp(con):
    vp(con, "2026-11", 100.0)
    assert calcular(con, fii(), HOJE).pvp is None


# ---------- limites do yaml ----------

def _yaml(tmp_path, **trocas):
    dados = yaml.safe_load((DADOS / "longo_prazo.yaml").read_text(encoding="utf-8"))
    dados["indicadores"].update(trocas)
    (tmp_path / "longo_prazo.yaml").write_text(yaml.safe_dump(dados), encoding="utf-8")
    return tmp_path


def test_limites_do_yaml_mandam_na_conta(con, tmp_path):
    empresa_boa(con)
    apertado = indicadores.carregar_limites(_yaml(tmp_path, balanco_meses_max=11))
    assert calcular(con, papel(), HOJE, apertado).lucro_12m is None
    assert calcular(con, papel(), HOJE).lucro_12m == 200


@pytest.mark.parametrize("trocas,trecho", [
    ({"busca_dias_max": 0}, "busca_dias_max"), ({"cota_meses_max": "5"}, "cota_meses_max"),
    ({"pvp_fii_min": 9}, "pvp_fii_min"), ({"pvp_acao_max": None}, "pvp_acao_max"),
    ({"dividendo_dias_a_frente": 0}, "dividendo_dias_a_frente"),
    ({"dividendo_dias_a_frente": 30.5}, "dividendo_dias_a_frente"),
    ({"pagamento_unico_min": 80}, "pagamento_unico_min")])
def test_limite_errado_no_yaml_da_erro_claro(tmp_path, trocas, trecho):
    with pytest.raises(ErroConfiguracao, match=trecho):
        indicadores.carregar_limites(_yaml(tmp_path, **trocas))


# ---------- cadastro e histórico ----------

@pytest.mark.parametrize("gravado,esperado", [(1, True), (0, False), (None, False)])
def test_recuperacao_judicial_vem_do_cadastro(con, gravado, esperado):
    con.execute("INSERT INTO lp_empresas VALUES (?, 'Inventada', 'Setor', 'comum', ?)", (CNPJ, gravado))
    assert calcular(con, papel(), HOJE).recuperacao_judicial is esperado


def test_papel_sem_cadastro_na_cvm_so_tem_preco_e_dividendo(con):
    dividendos(con, todo_ano())
    i = calcular(con, papel(cnpj=None, acoes=None), HOJE)
    assert i.dy_12m == pytest.approx(0.12) and i.anos_com_dividendo == 5
    assert (i.lucro_12m, i.preco_justo, i.data_balanco) == (None,) * 3


def test_historico_de_cinco_anos_com_buraco_sem_dado(con):
    balanco(con, "2024-12-31", 12, lucro=100, patrimonio=1000, ebit=80, depreciacao=-20, divida=250, caixa=50, receita=900)
    dividendos(con, [("2024-05-10", 0.5), ("2024-08-10", 0.25), ("2026-05-10", 9.0)])
    linhas = historico(con, papel(), HOJE)
    assert [l["ano"] for l in linhas] == [2021, 2022, 2023, 2024, 2025]
    assert linhas[3] == {"ano": 2024, "lucro": 100, "receita": 900, "patrimonio": 1000, "roe": 0.1,
                         "divida_ebitda": 2.0, "dividendo": 0.75}
    assert linhas[4] == {"ano": 2025, "lucro": None, "receita": None, "patrimonio": None, "roe": None,
                         "divida_ebitda": None, "dividendo": 0}
    assert historico(con, papel("financeira"), HOJE)[3]["divida_ebitda"] is None


def test_pagamentos_por_ano_e_por_mes(con):
    dividendos(con, [("2021-03-01", 1.0), ("2025-05-01", 0.5), ("2025-05-20", 0.25), ("2026-01-10", 0.3)])
    p = pagamentos(con, papel(), HOJE)
    assert p["ate"] == HOJE.isoformat()
    assert p["anos"] == [("2021", 1.0), ("2022", 0), ("2023", 0), ("2024", 0), ("2025", 0.75), ("2026", 0.3)]
    assert len(p["meses"]) == 12 and p["meses"][-1][0] == HOJE.isoformat()[:7]
    assert dict(p["meses"])["2026-01"] == 0.3 and dict(p["meses"])["2026-02"] == 0


def test_pagamentos_sem_busca_nao_viram_zero(con):
    assert pagamentos(con, papel(), HOJE) is None


def test_historico_sem_busca_de_dividendos(con):
    assert {l["dividendo"] for l in historico(con, papel(), HOJE)} == {None}
