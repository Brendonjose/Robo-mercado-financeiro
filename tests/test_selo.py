from dataclasses import replace

import pytest
import yaml

from cerebro.longo_prazo.indicadores import Indicadores
from cerebro.longo_prazo.selo import NIVEIS, avaliar, carregar_limites
from comum.config import ErroConfiguracao
from tests.conftest import DADOS

LIMITES = carregar_limites(DADOS / "longo_prazo.yaml")

COMUM = Indicadores(
    "AAAA3", "comum", preco=10.0, dy_12m=0.064, anos_com_dividendo=5, payout=0.5, roe=0.2,
    lucro_12m=100.0, lucros_anuais=(50.0, 60.0, 70.0, 80.0, 90.0), patrimonio=500.0,
    ebitda=200.0, divida_liquida=300.0, divida_ebitda=1.5, preco_justo=15.0,
)
BANCO = replace(COMUM, ticker="BBBB4", tipo="financeira", ebitda=None,
                divida_liquida=None, divida_ebitda=None)
FII = Indicadores("CCCC11", "fii", preco=100.0, dy_12m=0.10, meses_pagos_12=12,
                  rendimento_6m=5.0, rendimento_6m_anterior=5.0, pvp=0.95)


def selo(base=COMUM, **mudancas):
    return avaliar(replace(base, **mudancas), LIMITES)


def item(s, chave):
    return next(i for i in s.itens if i.chave == chave)


@pytest.mark.parametrize("ind,quantos", [(COMUM, 7), (BANCO, 6), (FII, 4)])
def test_empresa_perfeita_e_aprovada(ind, quantos):
    s = avaliar(ind, LIMITES)
    assert (s.nivel, s.nota, len(s.itens), s.alertas) == ("aprovada", 1.0, quantos, ())
    assert all(i.situacao == "passou" and i.valor and i.limite and i.porque for i in s.itens)
    assert s.nivel in NIVEIS


@pytest.mark.parametrize("base,chave,mudanca", [
    (COMUM, "dividendos", {"dy_12m": 0.03}),
    (COMUM, "sustentacao", {"payout": 0.95}),
    (COMUM, "divida", {"divida_liquida": 800.0}),
    (COMUM, "preco", {"preco": 20.0}),
    (BANCO, "dividendos", {"dy_12m": 0.03}),
    (BANCO, "sustentacao", {"payout": 0.85}),
    (BANCO, "preco", {"preco": 20.0}),
    (FII, "dividendos", {"dy_12m": 0.08}),
    (FII, "sustentacao", {"rendimento_6m": 3.0}),
    (FII, "preco", {"pvp": 1.2}),
])
def test_reprovar_qualquer_essencial_tira_o_verde(base, chave, mudanca):
    s = selo(base, **mudanca)
    assert item(s, chave).essencial and item(s, chave).situacao == "reprovou"
    assert s.nivel != "aprovada"


def test_essenciais_de_cada_tipo():
    essenciais = lambda ind: {i.chave for i in avaliar(ind, LIMITES).itens if i.essencial}
    assert essenciais(COMUM) == {"dividendos", "sustentacao", "preco", "divida"}
    assert essenciais(BANCO) == essenciais(FII) == {"dividendos", "sustentacao", "preco"}


def test_nao_essencial_reprovado_com_6_de_7_e_verde():
    s = selo(roe=0.05)
    assert s.nivel == "aprovada" and s.nota == pytest.approx(6 / 7)


@pytest.mark.parametrize("mudanca", [
    {"dy_12m": None}, {"payout": None}, {"preco_justo": None},
    {"ebitda": None, "divida_liquida": None, "divida_ebitda": None},
])
def test_essencial_sem_dado_no_maximo_quase(mudanca):
    s = selo(**mudanca)
    assert s.nivel == "quase" and s.nota == 1.0


def test_mais_de_30_por_cento_sem_dado_vira_sem_dados():
    assert selo(roe=None, lucros_anuais=()).nivel == "aprovada"            # 2 de 7
    assert selo(roe=None, lucros_anuais=(), anos_com_dividendo=None).nivel == "sem_dados"
    vazio = avaliar(Indicadores("DDDD3", "comum"), LIMITES)
    assert (vazio.nivel, vazio.nota) == ("sem_dados", None)
    assert all(i.situacao == "sem_dado" for i in vazio.itens)


def test_alerta_vence_sem_dados():
    s = avaliar(Indicadores("DDDD3", "comum", recuperacao_judicial=True), LIMITES)
    assert s.nivel == "atencao" and len(s.alertas) == 1


def test_niveis_por_nota_sem_alerta():
    # 4 de 7, 3 de 7 e 2 de 7
    tres = {"dy_12m": 0.01, "payout": 0.95, "preco": 20.0}
    assert selo(**tres).nivel == "atencao"
    assert selo(dy_12m=0.01, payout=0.95).nivel == "quase"
    assert selo(**tres, roe=0.01, anos_com_dividendo=1).nivel == "fora"


@pytest.mark.parametrize("mudanca", [
    {"lucro_12m": -1.0}, {"patrimonio": -1.0}, {"recuperacao_judicial": True},
    {"dy_12m": 0.1501}, {"divida_liquida": 1001.0},
])
def test_cada_alerta_grave(mudanca):
    s = selo(**mudanca)
    assert len(s.alertas) == 1 and s.nivel == "atencao"


def test_um_alerta_atencao_dois_alertas_fora():
    assert selo(recuperacao_judicial=True).nivel == "atencao"
    assert selo(recuperacao_judicial=True, dy_12m=0.2).nivel == "fora"


def test_um_alerta_com_nota_abaixo_de_40_fora():
    s = selo(recuperacao_judicial=True, dy_12m=0.01, payout=0.95, preco=20.0,
             roe=0.01, anos_com_dividendo=1)
    assert s.nota < 0.40 and s.nivel == "fora"


def test_lucro_negativo_reprova_payout_e_roe():
    s = selo(lucro_12m=-10.0, payout=-0.5, roe=0.2)
    assert item(s, "sustentacao").situacao == item(s, "rentabilidade").situacao == "reprovou"


def test_patrimonio_negativo_com_prejuizo_nao_passa_roe():
    s = selo(lucro_12m=-10.0, patrimonio=-50.0, roe=0.2)
    assert item(s, "rentabilidade").situacao == "reprovou"
    assert item(s, "sustentacao").situacao == "reprovou"
    assert s.nivel == "fora"


def test_ebitda_negativo_reprova_divida():
    for ebitda in (-100.0, 0.0):
        s = selo(ebitda=ebitda, divida_ebitda=-3.0)
        assert item(s, "divida").situacao == "reprovou"
        assert s.alertas == ("Tem dívida e o EBITDA é negativo ou zero",)
        assert s.nivel == "atencao"


def test_alerta_de_ebitda_negativo_so_na_empresa_comum():
    assert selo(BANCO, ebitda=-100.0, divida_liquida=300.0).alertas == ()


def test_patrimonio_negativo_reprova_so_o_roe():
    s = selo(patrimonio=-50.0, payout=0.5)
    assert item(s, "rentabilidade").situacao == "reprovou"
    assert item(s, "sustentacao").situacao == "passou"


def test_ebitda_negativo_sem_divida_liquida_fica_sem_dado():
    for ebitda in (-100.0, 0.0):
        s = selo(ebitda=ebitda, divida_liquida=None, divida_ebitda=6.0)
        assert item(s, "divida").situacao == "sem_dado"
        assert s.alertas == ()


def test_caixa_liquido_passa_divida_mesmo_com_ebitda_negativo():
    s = selo(ebitda=-100.0, divida_liquida=-50.0, divida_ebitda=0.5)
    assert item(s, "divida").situacao == "passou" and s.alertas == ()


def test_divida_so_com_o_indice():
    so = {"ebitda": None, "divida_liquida": None}
    assert item(selo(**so, divida_ebitda=3.0), "divida").situacao == "passou"
    assert item(selo(**so, divida_ebitda=3.1), "divida").situacao == "reprovou"
    assert item(selo(**so, divida_ebitda=-2.0), "divida").situacao == "sem_dado"
    assert selo(**so, divida_ebitda=5.1).alertas


@pytest.mark.parametrize("base,mudanca,chave,situacao", [
    (COMUM, {"dy_12m": 0.06}, "dividendos", "passou"),
    (COMUM, {"dy_12m": 0.0599}, "dividendos", "reprovou"),
    (FII, {"dy_12m": 0.09}, "dividendos", "passou"),
    (COMUM, {"anos_com_dividendo": 4}, "constancia", "passou"),
    (COMUM, {"anos_com_dividendo": 3}, "constancia", "reprovou"),
    (FII, {"meses_pagos_12": 11}, "constancia", "passou"),
    (FII, {"meses_pagos_12": 10}, "constancia", "reprovou"),
    (COMUM, {"payout": 0.9}, "sustentacao", "passou"),
    (BANCO, {"payout": 0.8}, "sustentacao", "passou"),
    (COMUM, {"roe": 0.12}, "rentabilidade", "passou"),
    (COMUM, {"divida_liquida": 600.0}, "divida", "passou"),
    (COMUM, {"preco": 15.0}, "preco", "reprovou"),
    (FII, {"pvp": 0.70}, "preco", "passou"),
    (FII, {"pvp": 1.05}, "preco", "passou"),
    (FII, {"pvp": 0.6999}, "preco", "reprovou"),
    (FII, {"pvp": 1.0501}, "preco", "reprovou"),
])
def test_bordas(base, mudanca, chave, situacao):
    assert item(selo(base, **mudanca), chave).situacao == situacao


def test_bordas_dos_alertas():
    assert selo(dy_12m=0.15).alertas == ()
    assert selo(dy_12m=0.1501).alertas
    assert selo(divida_liquida=1000.0).alertas == ()


def test_lucro_ultimo_igual_ao_primeiro_reprova():
    assert item(selo(lucros_anuais=(5, 6, 7, 8, 5)), "lucro").situacao == "reprovou"
    assert item(selo(lucros_anuais=(5, -1, 7, 8, 9)), "lucro").situacao == "reprovou"
    assert item(selo(lucros_anuais=(5, 6, 7, 8)), "lucro").situacao == "sem_dado"


def test_queda_de_rendimento_15_por_cento_passa_e_16_nao():
    base = replace(FII, rendimento_6m_anterior=1.0)
    assert item(selo(base, rendimento_6m=0.85), "sustentacao").situacao == "passou"
    assert item(selo(base, rendimento_6m=0.84), "sustentacao").situacao == "reprovou"


def test_textos_prontos_para_a_tela():
    s = selo()
    assert item(s, "dividendos").valor == "6,4% ao ano"
    assert item(s, "dividendos").limite == "mínimo 6%"
    assert item(selo(dy_12m=0.0599), "dividendos").valor == "5,99% ao ano"
    assert item(s, "preco").valor == "R$ 10,00"
    assert item(s, "preco").limite == "abaixo de R$ 15,00"


def test_limites_com_erro_explicam_em_portugues(tmp_path):
    bom = yaml.safe_load((DADOS / "longo_prazo.yaml").read_text(encoding="utf-8"))
    caminho = tmp_path / "longo_prazo.yaml"
    with pytest.raises(ErroConfiguracao, match="não encontrado"):
        carregar_limites(caminho)
    for ruim, trecho in [
        ({k: v for k, v in bom.items() if k != "roe_min"}, "faltam.*roe_min"),
        ({**bom, "roe_min": "doze"}, "roe_min"),
        ({**bom, "dy_min_fii": 9}, "dy_min_fii"),
        ({**bom, "pvp_min": 2}, "pvp_min"),
        ({**bom, "nota_quase": 0.9}, "nota_quase"),
        ({k: v for k, v in bom.items() if k != "metas"}, "falta a seção metas"),
        ({**bom, "carteira": {**bom["carteira"], "ativo_max": 15}}, "carteira.ativo_max"),
        ({**bom, "metas": {**bom["metas"], "inflacao": None}}, "metas.inflacao"),
        ({**bom, "carteira": {**bom["carteira"], "patrimonio_min_limites": 0}}, "patrimonio_min_limites"),
        ({k: v for k, v in bom.items() if k != "objetivo"}, "falta a seção objetivo"),
        ({**bom, "objetivo": {**bom["objetivo"], "dy_min": 0.2}}, "objetivo.dy_min"),
        ({**bom, "objetivo": {**bom["objetivo"], "compras_max": 1.5}}, "objetivo.compras_max"),
        ({**bom, "metas": {**bom["metas"], "crescimento_min": 0.2}}, "crescimento_min"),
        ({**bom, "carteira": {**bom["carteira"], "setores_classicos": ["bancos"]}}, "setores_classicos"),
    ]:
        caminho.write_text(yaml.safe_dump(ruim), encoding="utf-8")
        with pytest.raises(ErroConfiguracao, match=trecho):
            carregar_limites(caminho)


def test_yaml_mal_escrito_explica_em_portugues(tmp_path):
    caminho = tmp_path / "longo_prazo.yaml"
    caminho.write_text("roe_min: [0.12\n", encoding="utf-8")
    with pytest.raises(ErroConfiguracao, match="mal escrito"):
        carregar_limites(caminho)


def test_preco_justo_zero_explica_por_que_nao_da_para_calcular():
    sem_patrimonio = item(selo(patrimonio=-10.0, preco_justo=0.0), "preco")
    assert sem_patrimonio.limite == "não dá para calcular: patrimônio negativo" and sem_patrimonio.situacao == "reprovou"
    prejuizo = item(selo(lucro_12m=-10.0, preco_justo=0.0), "preco")
    assert prejuizo.limite == "não dá para calcular: prejuízo e nenhum dividendo" and prejuizo.situacao == "reprovou"
    assert item(selo(patrimonio=-10.0, preco_justo=12.0), "preco").limite == "abaixo de R$ 12,00"


def test_quantidade_de_acoes_atrasada_nao_deixa_aprovar_e_diz_por_que():
    s = avaliar(replace(COMUM, preco_justo=None, payout=None, pl=None, pvp=None, graham=None, acoes_atrasadas=True), LIMITES)
    itens = {i.chave: i for i in s.itens}
    assert s.nivel != "aprovada"
    assert itens["preco"].situacao == itens["sustentacao"].situacao == "sem_dado"
    motivo = "a CVM ainda mostra a quantidade de ações de antes do desdobramento"
    assert motivo in itens["preco"].limite and motivo in itens["sustentacao"].valor
