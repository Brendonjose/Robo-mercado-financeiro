"""Indicadores e preço justo do robô de longo prazo. Números inventados, sem internet."""

from datetime import date

import pytest

from cerebro.longo_prazo import indicadores, mercado, universo
from cerebro.longo_prazo.indicadores import bazin, calcular, graham, historico, media_dos_que_existem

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
    con.executemany("INSERT INTO lp_dividendos VALUES (?, ?, ?)", [(ticker, d, v) for d, v in pagamentos])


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


def test_empresa_nova_nao_tem_bazin(con):
    empresa_boa(con)
    con.execute("DELETE FROM lp_dividendos WHERE data < '2023'")
    balanco(con, "2021-12-31", 12, lucro=100, patrimonio=900, versao=0)    # só como "ano anterior"
    i = calcular(con, papel(), HOJE)
    assert i.bazin is None and i.preco_justo == i.graham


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
def test_falta_um_dos_acumulados_usa_ano_fechado(con, fim):
    _com_trimestre(con)
    balanco(con, fim, 9, lucro=None, patrimonio=1100)
    assert calcular(con, papel(), HOJE).lucro_12m == 100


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


def test_sem_busca_de_dividendos_nao_ha_preco_justo_so_com_graham(con):
    empresa_boa(con)
    con.execute("DELETE FROM lp_dividendos_busca")
    i = calcular(con, papel(), HOJE)
    assert i.graham is not None and i.preco_justo is None and i.payout is None


def test_dy_nao_conta_o_mesmo_dia_do_ano_passado_nem_o_futuro(con):
    dividendos(con, [("2025-12-23", 1.0), ("2025-12-24", 0.2), ("2026-12-23", 0.3), ("2026-12-24", 5.0)])
    assert calcular(con, papel(), HOJE).dy_12m == pytest.approx(0.05)


def test_busca_antiga_conta_os_12_meses_ate_o_dia_dela(con):
    dividendos(con, [("2025-11-10", 1.0), ("2026-05-10", 1.0)], buscado="2026-10-01")
    assert calcular(con, papel(), HOJE).dy_12m == pytest.approx(0.2)


def test_sem_preco_nao_ha_nada_que_dependa_dele(con):
    empresa_boa(con)
    i = calcular(con, papel(preco=None), HOJE)
    assert (i.dy_12m, i.pl, i.pvp) == (None,) * 3 and i.preco_justo is not None and i.payout == 0.6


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
    vp(con, "2026-10", 200.0), vp(con, "2026-11", 125.0)
    i = calcular(con, fii(), HOJE)
    assert i.pvp == 0.8 and i.data_balanco == "2026-11-30"
    assert (i.pl, i.preco_justo, i.roe, i.bazin, i.ebitda) == (None,) * 5


@pytest.mark.parametrize("mes,valor,pvp", [
    ("2026-07", 100.0, 1.0), ("2026-06", 100.0, None),                  # até 5 meses
    ("2026-11", None, None), ("2026-11", 0.0, None), ("2026-11", -5.0, None),
    ("2026-11", 400.0, None), ("2026-11", 30.0, None),                  # 0,25 e 3,33: cota desdobrada
    ("2026-11", 320.0, 0.3125), ("2026-11", 34.0, 100 / 34)])
def test_fii_valor_patrimonial_velho_ou_absurdo_fica_sem_dado(con, mes, valor, pvp):
    vp(con, mes, valor)
    assert calcular(con, fii(), HOJE).pvp == pvp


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
    assert linhas[3] == {"ano": 2024, "lucro": 100, "receita": 900, "roe": 0.1, "divida_ebitda": 2.0, "dividendo": 0.75}
    assert linhas[4] == {"ano": 2025, "lucro": None, "receita": None, "roe": None, "divida_ebitda": None, "dividendo": 0}
    assert historico(con, papel("financeira"), HOJE)[3]["divida_ebitda"] is None


def test_historico_sem_busca_de_dividendos(con):
    assert {l["dividendo"] for l in historico(con, papel(), HOJE)} == {None}
