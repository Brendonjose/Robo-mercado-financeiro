"""Objetivo do mês: gravar, repetir o do mês anterior e conferir com a meta de longo prazo."""

from dataclasses import replace

import pytest

from cerebro.longo_prazo import busca, objetivo
from cerebro.longo_prazo.objetivo import Objetivo
from comum import pessoal_db
from tests.test_busca import selo

QUALQUER = Objetivo("2026-12", None, "ambos", None, None, None, 50000)


@pytest.fixture
def con(tmp_path):
    c = pessoal_db.conectar(tmp_path / "p.db")
    yield c
    c.close()


def test_grava_e_le_igual_e_vale_o_ultimo_do_mes(con):
    primeiro = Objetivo("2026-12", "Bancos", "acoes", 0.08, 10.5, 0.15, 50000)
    segundo = replace(primeiro, setor=None, o_que_falta=True, dy_min=None, valor=70000)
    assert objetivo.atual(con, "2026-12") is None and objetivo.historico(con) == []
    objetivo.gravar(con, primeiro)
    assert objetivo.atual(con, "2026-12") == primeiro
    objetivo.gravar(con, segundo)
    assert objetivo.atual(con, "2026-12") == segundo
    assert objetivo.historico(con) == [segundo, primeiro]
    assert con.in_transaction is False


def test_efetivo_repete_mes_anterior_e_depois_padrao(con):
    padrao = objetivo.efetivo(con, "2026-12")
    assert padrao == replace(QUALQUER, origem="padrao")
    novembro = Objetivo("2026-11", "Bancos", "acoes", 0.08, None, None, 60000)
    objetivo.gravar(con, novembro)
    assert objetivo.efetivo(con, "2026-10").origem == "padrao"          # mês futuro não conta
    assert objetivo.efetivo(con, "2026-12") == replace(novembro, mes="2026-12", origem="repetido")
    # dois meses sem resposta: continua repetindo o último pedido
    assert objetivo.efetivo(con, "2027-01") == replace(novembro, mes="2027-01", origem="repetido")
    dezembro = replace(QUALQUER, valor=30000)
    objetivo.gravar(con, dezembro)
    assert objetivo.efetivo(con, "2026-12") == dezembro
    assert len(objetivo.historico(con)) == 2                            # efetivo só lê


@pytest.mark.parametrize("mudanca,trecho", [
    ({"mes": "2026-13"}, "Mês"), ({"tipo": "tudo"}, "tipo"), ({"origem": "x"}, "origem"),
    ({"dy_min": 8}, "dividendo"), ({"dy_min": float("nan")}, "dividendo"), ({"roe_min": 15}, "ROE"),
    ({"pl_max": 0}, "P/L"), ({"pl_max": float("inf")}, "P/L"),
    ({"valor": -1}, "valor"), ({"valor": 500.0}, "valor"), ({"valor": 10**12}, "valor"),
])
def test_recusa_pedido_sem_sentido(con, mudanca, trecho):
    with pytest.raises(ValueError, match=trecho):
        objetivo.gravar(con, replace(QUALQUER, **mudanca))
    assert objetivo.historico(con) == []


def test_dy_5_fora_e_16_fora_e_8_dentro():
    selos = [selo("AAAA3", dy=0.20)]
    dentro, porque = objetivo.dentro_da_meta(replace(QUALQUER, dy_min=0.05), selos)
    assert not dentro and "5% ao ano" in porque and "abaixo de 6%" in porque
    dentro, porque = objetivo.dentro_da_meta(replace(QUALQUER, dy_min=0.16), selos)
    assert not dentro and "acima de 15%" in porque and "armadilha" in porque
    for dy in (0.06, 0.08, 0.15, 12 * 0.005, None):
        dentro, porque = objetivo.dentro_da_meta(replace(QUALQUER, dy_min=dy), selos)
        assert dentro and porque.startswith("Dentro da meta")


def test_filtro_que_nao_deixa_nada_e_dito():
    selos = [selo("AAAA3", pl=6), selo("BBBB3", pl=9)]
    dentro, porque = objetivo.dentro_da_meta(replace(QUALQUER, pl_max=2), selos)
    assert not dentro and "P/L de no máximo 2" in porque and "nenhum" in porque.lower()
    # com FIIs no pedido, o P/L barra só as ações: continua dentro, mas avisa
    dentro, porque = objetivo.dentro_da_meta(replace(QUALQUER, pl_max=2), [*selos, selo("FUNA11", tipo="fii", pl=None)])
    assert dentro and "P/L de no máximo 2" in porque


def test_dois_filtros_que_so_juntos_nao_deixam_nada():
    selos = [selo("AAAA3", pl=6, roe=0.10), selo("BBBB3", pl=20, roe=0.30)]
    dentro, porque = objetivo.dentro_da_meta(replace(QUALQUER, pl_max=10, roe_min=0.2), selos)
    assert not dentro and "juntos" in porque


def test_varios_setores_guardados_e_ditos_por_extenso(con):
    pedido = replace(QUALQUER, setor=busca.juntar_setores(["Bancos", "Seguridade"]))
    objetivo.gravar(con, pedido)
    assert objetivo.atual(con, "2026-12") == pedido
    assert "Bancos ou Seguridade" in objetivo.dentro_da_meta(pedido, [selo("AAAA3")])[1]


def test_so_passa_quem_nao_e_aprovada_fica_fora():
    dentro, porque = objetivo.dentro_da_meta(QUALQUER, [selo("AAAA3", nivel="quase")])
    assert not dentro and "Aprovada" in porque


def test_sem_nenhum_selo_diz_que_nao_ha_avaliacao():
    dentro, porque = objetivo.dentro_da_meta(QUALQUER, [])
    assert not dentro and "avaliad" in porque


def test_o_que_falta_entra_na_conferencia_quando_ha_analise():
    pedido = replace(QUALQUER, o_que_falta=True)
    analise = {"falta": [{"titulo": "Nenhum fundo imobiliário", "texto": "", "numeros": {}}],
               "por_ativo": {}, "por_setor": {}}
    assert objetivo.dentro_da_meta(pedido, [selo("AAAA3")], analise)[0] is False
    assert objetivo.dentro_da_meta(pedido, [selo("FUNA11", tipo="fii")], analise)[0] is True
