"""Regras de risco (seção 8 do briefing): cada regra com um caso que passa e um que bloqueia."""

import math
from dataclasses import replace

import pytest

from comum.config import Configuracao, Risco
from executor.risco.regras import (Contexto, Ordem, ativo_operavel, stop_diario_atingido,
                                   tamanho_posicao, validar)

RISCO = Risco(capital_inicial=750, risco_por_operacao_pct=1.5, stop_diario_pct=2.0, max_posicoes_abertas=4,
              max_ordens_por_dia=6, max_valor_por_ordem_pct=25, stop_obrigatorio=True)
CFG = Configuracao(ativos={"acoes": {"operar": True},
                           "futuros": {"WIN": {"operar": False}, "WDO": {"operar": False}}},
                   risco=RISCO, horarios={})
CTX = Contexto(capital=750.0, caixa=750.0, ultimo_preco={"PETR4": 30.0})
# R$ 11,25 de risco: 5 ações x (30 - 28) = R$ 10; valor R$ 150 (20% do capital)
BOA = Ordem("PETR4", "compra", 5, 30.0, stop=28.0)


def motivos(ordem=BOA, ctx=CTX, cfg=CFG):
    return " | ".join(validar(ordem, ctx, cfg).motivos)


def test_ordem_boa_passa():
    v = validar(BOA, CTX, CFG)
    assert v.aprovada and v.motivos == [] and bool(v)


def test_tamanho_da_posicao_pelo_risco_e_pelo_valor():
    assert tamanho_posicao(750, 750, 30.0, 28.0, RISCO) == 5          # 11,25 / 2 = 5,6 -> 5
    assert tamanho_posicao(750, 750, 30.0, 29.9, RISCO) == 6          # risco permitiria 112; 25% = R$ 187,50 -> 6
    assert tamanho_posicao(750, 100, 30.0, 29.9, RISCO) == 3          # caixa de R$ 100 -> 3
    assert tamanho_posicao(750, 750, 30.0, 30.0, RISCO) == 0          # stop no preço: não compra
    assert tamanho_posicao(750, 750, 30.0, 0.0, RISCO) == 0


def test_tamanho_calculado_sempre_passa_na_validacao():
    for preco, stop in [(30, 28), (8.5, 8.1), (55.2, 49.9), (12.34, 12.0)]:
        q = tamanho_posicao(750, 750, preco, stop, RISCO)
        if q:
            assert validar(Ordem("VALE3", "compra", q, preco, stop), CTX, CFG)


def test_robo_parado_ou_sem_conexao_nao_compra_mas_vende():
    assert "PARADO" in motivos(ctx=replace(CTX, ligado=False))
    assert "sem conexão" in motivos(ctx=replace(CTX, conectado=False))
    venda = Ordem("PETR4", "venda", 5, 30.0)
    ctx = replace(CTX, ligado=False, conectado=False, posicoes={"PETR4": 5})
    assert validar(venda, ctx, CFG)


def test_stop_diario():
    assert stop_diario_atingido(-15.0, 750, RISCO)                    # 2% de 750
    assert not stop_diario_atingido(-14.99, 750, RISCO)
    assert "stop diário" in motivos(ctx=replace(CTX, resultado_dia=-20.0))


def test_compra_precisa_de_stop_abaixo_do_preco():
    assert "sem stop" in motivos(replace(BOA, stop=None))
    assert "abaixo do preço" in motivos(replace(BOA, stop=31.0))
    assert "abaixo do preço" in motivos(replace(BOA, stop=0.0))


def test_risco_por_operacao():
    assert "risco por operação" in motivos(replace(BOA, qtd=6, stop=27.0))   # 6 x 3 = R$ 18


def test_valor_maximo_e_caixa():
    barata = Ordem("PETR4", "compra", 7, 30.0, stop=29.0)                     # R$ 210 > 25% (R$ 187,50)
    assert "25% do capital" in motivos(barata)
    assert "saldo insuficiente" in motivos(ctx=replace(CTX, caixa=100.0))


def test_limites_de_posicoes_e_ordens():
    cheio = replace(CTX, posicoes={"A": 1, "B": 1, "C": 1, "D": 1})
    assert "posições abertas" in motivos(ctx=cheio)
    assert validar(BOA, replace(cheio, posicoes={"PETR4": 1, "B": 1, "C": 1, "D": 1}), CFG)  # aumentar posição existente
    assert "ordens por dia" in motivos(ctx=replace(CTX, ordens_hoje=6))


def test_ativos_operaveis():
    assert ativo_operavel("PETR4", CFG) and ativo_operavel("TAEE11", CFG) and ativo_operavel("PETR4F", CFG)
    assert not ativo_operavel("WINZ26", CFG) and not ativo_operavel("WDOF27", CFG)
    assert not ativo_operavel("BOVA11X", CFG) and not ativo_operavel("petr4", CFG)
    assert "não é operável" in motivos(Ordem("WINZ26", "compra", 1, 30.0, stop=29.0))


@pytest.mark.parametrize("qtd,preco", [(0, 30.0), (-5, 30.0), (2.5, 30.0), (True, 30.0),
                                       (5, 0.0), (5, -1.0), (5, math.nan), (5, math.inf)])
def test_sanidade_bloqueia_absurdos(qtd, preco):
    assert not validar(replace(BOA, qtd=qtd, preco=preco), CTX, CFG)


def test_preco_longe_do_ultimo_preco():
    assert "longe demais" in motivos(replace(BOA, preco=40.0, stop=39.0))
    assert "longe demais" in motivos(Ordem("PETR4", "venda", 1, 3.0), replace(CTX, posicoes={"PETR4": 5}))


def test_nao_vende_a_descoberto():
    assert "descoberto" in motivos(Ordem("PETR4", "venda", 6, 30.0), replace(CTX, posicoes={"PETR4": 5}))
    assert "descoberto" in motivos(Ordem("VALE3", "venda", 1, 60.0))


def test_lado_invalido():
    assert "lado inválido" in motivos(replace(BOA, lado="short"))


def test_config_real_do_projeto_e_valida():
    from comum.config import carregar_config
    cfg = carregar_config()
    assert cfg.risco.stop_obrigatorio and cfg.risco.risco_por_operacao_pct <= 2.0
    assert ativo_operavel("PETR4", cfg) and not ativo_operavel("WINZ26", cfg)
