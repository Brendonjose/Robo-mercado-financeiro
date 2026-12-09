"""Decisão diária do swing (carteira simulada) com dados inventados."""

import pandas as pd
import pytest

from cerebro.dados import variaveis as V
from cerebro.modelos import diario as D
from cerebro.modelos.backtest import Custos, Parametros
from comum.estado import EstadoRobo
from tests.test_variaveis import _ibov_variaveis, ibov_falso, precos_falsos


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    p = precos_falsos(n=700, ativos=tuple(f"A{i:02d}" for i in range(30)))
    v = V.calcular(p, ibov=_ibov_variaveis(ibov_falso(700)))
    monkeypatch.setattr(D, "parametros", lambda capital: Parametros(
        capital=capital, risco_pct=1.5, max_posicoes=4, max_valor_ordem_pct=25, stop_atr=2.0, alvo_atr=3.0,
        max_dias=10, custos=Custos()))
    estado = EstadoRobo(tmp_path / "r.db")
    return v, D.Carteira(tmp_path / "r.db"), estado, tmp_path / "models"


def test_treina_uma_vez_por_trimestre(ambiente):
    v, car, est, pasta = ambiente
    datas = sorted(v["data"].unique())
    d1 = D.decidir(v[v["data"] <= datas[-60]], car, est, pasta)
    d2 = D.decidir(v[v["data"] <= datas[-59]], car, est, pasta)
    assert d1.treinou
    if D.trimestre(pd.Timestamp(datas[-60]).date()) == D.trimestre(pd.Timestamp(datas[-59]).date()):
        assert not d2.treinou
    assert len(list(pasta.glob("logistica_*.json"))) >= 1
    assert d1.modelo["regua"] > 0 and d1.modelo["colunas"] == V.COLUNAS_MODELO


def test_robo_parado_nao_compra(ambiente):
    v, car, est, pasta = ambiente
    for d in sorted(v["data"].unique())[-40:]:
        dec = D.decidir(v[v["data"] <= d], car, est, pasta)
    assert not est.ligado()
    assert dec.carteira.operacoes.empty and dec.carteira.abertas.empty
    assert (car.sinais()["executavel"] == 0).all()
    assert "PARADO" in D.texto_resumo(dec)


def test_robo_ligado_opera_e_resume(ambiente):
    v, car, est, pasta = ambiente
    est.retomar("teste")
    for d in sorted(v["data"].unique())[-60:]:
        dec = D.decidir(v[v["data"] <= d], car, est, pasta)
    s = car.sinais()
    assert len(s) > 0 and (s["executavel"] == 1).all()
    assert len(dec.carteira.operacoes) + len(dec.carteira.abertas) > 0
    assert len(dec.carteira.abertas) <= 4
    texto = D.texto_resumo(dec)
    assert "SIMULADA" in texto and "Nenhuma ordem real" in texto
    for c in dec.candidatos.itertuples():
        assert c.qtd >= 1 and c.stop_ref < c.preco_ref < c.alvo_ref


def test_resumo_do_telegram_mostra_a_ultima_decisao(tmp_path):
    from cerebro.telegram import comandos
    est = EstadoRobo(tmp_path / "r.db")
    assert "nenhuma decisão ainda" in comandos.texto_resumo(est)
    car = D.Carteira(tmp_path / "r.db")
    car.gravar("2026-12-04", pd.DataFrame(columns=["ativo", "prob", "regua"]), "logistica_teste", False)
    car.salvar_resumo("2026-12-04", "📈 Swing — decisão de 04/12/2026")
    assert "decisão de 04/12/2026" in comandos.texto_resumo(est)
