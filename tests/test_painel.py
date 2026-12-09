"""Painel: leitura dos dados e o app do Streamlit rodando sem navegador."""

from pathlib import Path

import pandas as pd
import pytest

from cerebro.modelos.backtest import Resultado
from cerebro.modelos.diario import Carteira
from cerebro.painel import dados as D
from comum.estado import EstadoRobo


def _resultado():
    datas = pd.bdate_range("2026-11-02", "2026-12-04")
    pat = pd.Series([750 + 2.0 * i for i in range(len(datas))], index=datas)
    ops = pd.DataFrame([{"ativo": "PETR4", "entrada": datas[1], "saida": datas[5], "qtd": 10,
                         "preco_entrada": 30.0, "valor_entrada": 300.0, "valor_saida": 310.0,
                         "resultado": 10.0, "retorno_pct": 3.3, "dias": 4, "motivo": "alvo"}])
    abertas = pd.DataFrame([{"ativo": "VALE3", "entrada": datas[-3], "qtd": 3, "preco_entrada": 60.0,
                             "stop": 57.0, "alvo": 64.5, "valor_atual": 182.0, "dias": 2}])
    return Resultado(patrimonio=pat, operacoes=ops, impostos=pd.DataFrame(), abertas=abertas)


@pytest.fixture
def banco(tmp_path):
    caminho = tmp_path / "robo.db"
    c = Carteira(caminho)
    c.gravar("2026-12-04", pd.DataFrame(columns=["ativo", "prob", "regua"]), "logistica_2026T4", True)
    cand = pd.DataFrame([{"ativo": "ITUB4", "qtd": 7, "preco_ref": 35.0, "stop_ref": 33.0,
                          "alvo_ref": 38.0, "prob": 0.41, "outra": 1}])
    c.salvar_foto(_resultado(), cand)
    return caminho


def test_foto_da_carteira_e_leitura(banco):
    p = D.ler(banco)
    assert len(p.patrimonio) == 25 and p.patrimonio.iloc[-1] == 798.0
    assert p.operacoes.loc[0, "saida"] == "2026-11-09"
    assert list(p.posicoes["ativo"]) == ["VALE3"] and list(p.candidatos["ativo"]) == ["ITUB4"]
    assert "outra" not in p.candidatos.columns
    assert p.decisao["modelo"] == "logistica_2026T4"


def test_banco_vazio_ou_inexistente(tmp_path):
    assert D.ler(tmp_path / "nao_existe.db").decisao is None
    Carteira(tmp_path / "novo.db")
    p = D.ler(tmp_path / "novo.db")
    assert len(p.patrimonio) == 0 and p.decisao is None


def test_resultado_por_periodo():
    datas = pd.to_datetime(["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"])
    pat = pd.Series([700.0, 710.0, 720.0, 715.0, 730.0], index=datas)
    r = D.resultado_periodos(pat)
    assert r["Último pregão"][0] == 15.0
    assert r["Semana"][0] == 30.0          # semana começou seg 30/11: base = sexta 27/11 (700)
    assert r["Mês"][0] == 20.0             # base = último dia de novembro (710)
    assert r["Desde o início"] == (30.0, pytest.approx(100 * 30 / 700))


def test_formatos():
    assert D.rs(1234.5) == "R$ 1.234,50" and D.rs(-3.2, True) == "R$ -3,20"
    assert D.proximo_retreino("2026T4") == "jan/2027" and D.proximo_retreino("2027T1") == "abr/2027"


def test_app_abre_e_botao_parar_funciona(banco, monkeypatch):
    from streamlit.testing.v1 import AppTest
    estado = EstadoRobo(banco)
    estado.retomar("teste")
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "cerebro" / "painel" / "app.py"), default_timeout=30)
    # o app cria EstadoRobo() e chama D.ler() sem argumentos: apontamos os padrões para o banco de teste
    monkeypatch.setattr(EstadoRobo.__init__, "__defaults__", (banco,))
    monkeypatch.setattr(D.ler, "__defaults__", (banco,))
    at.run()
    assert not at.exception
    textos = " ".join(m.value for m in at.markdown) + " ".join(s.value for s in at.success)
    assert "LIGADO" in textos and "VALE3" not in [e.value for e in at.error]
    assert at.metric[0].value == "R$ 798,00"
    at.checkbox[0].check().run()
    at.button[0].click().run()
    assert not at.exception
    assert EstadoRobo(banco).ligado() is False
    assert any("PARADO" in e.value for e in at.error)


def test_foto_sem_operacoes_nem_posicoes(tmp_path):
    caminho = tmp_path / "robo.db"
    r = _resultado()
    vazio = Resultado(patrimonio=r.patrimonio, operacoes=pd.DataFrame([]), impostos=pd.DataFrame(),
                      abertas=pd.DataFrame([]))
    Carteira(caminho).salvar_foto(vazio, pd.DataFrame())
    p = D.ler(caminho)
    assert len(p.patrimonio) == 25 and len(p.operacoes) == 0 and len(p.posicoes) == 0
