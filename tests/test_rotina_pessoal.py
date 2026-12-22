"""Rotina diária: foto do patrimônio (a dívida total é injetada; nunca a internet)."""

import pytest

from cerebro import rotina_pessoal
from cerebro.financas import banco as fin
from cerebro.investimentos import banco, cotacoes, historico
from comum import pessoal_db


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    c = pessoal_db.conectar()
    banco.criar_tabelas(c)
    fin.criar_tabelas(c)
    yield c
    c.close()


def _divida(con):
    return {"parcelas": 30000, "cartoes": 5000, "total": 35000}


def _cenario(con):
    c1 = fin.salvar_conta(con, "Minha corrente", "corrente", 100000)
    fin.salvar_conta(con, "Minha corretora", "carteira", 20000)
    cartao = fin.salvar_conta(con, "Meu cartão", "cartao", 7777)
    antiga = fin.salvar_conta(con, "Conta antiga", "corrente", 8888)
    fin.salvar_conta(con, "Conta antiga", "corrente", 8888, conta_id=antiga, ativa=False)
    fin.lancar(con, "2026-03-02", "mercado", 1000, "despesa", c1)
    fin.lancar(con, "2026-03-02", "compra no cartão", 500, "despesa", cartao)
    banco.registrar_operacao(con, "2026-03-02", "ITSA4", "compra", 10, 1000)
    cotacoes.definir_manual(con, "ITSA4", 1200, "2026-03-02")


def _fotos(con):
    return [tuple(r) for r in con.execute(
        "SELECT data, contas, parcelas, cartoes, investido FROM pat_diario ORDER BY data")]


def test_foto_grava_partes_e_nao_duplica(con):
    _cenario(con)
    rotina_pessoal.foto(con, "2026-03-02", _divida)
    assert _fotos(con) == [("2026-03-02", 119000, 30000, 5000, 12000)]
    cotacoes.definir_manual(con, "ITSA4", 1300, "2026-03-02")
    rotina_pessoal.foto(con, "2026-03-02", _divida)
    assert _fotos(con) == [("2026-03-02", 119000, 30000, 5000, 13000)]
    assert con.execute("SELECT criado_em FROM pat_diario").fetchone()[0]


def test_rotina_sem_internet_grava_foto(con, monkeypatch):
    _cenario(con)

    def sem_rede(*a, **k):
        raise ConnectionError("sem internet")
    monkeypatch.setattr(cotacoes, "buscar_yahoo", sem_rede)
    monkeypatch.setattr(historico, "buscar_yahoo", sem_rede)
    monkeypatch.setattr(rotina_pessoal, "configurar_logs", lambda *a: None)
    assert rotina_pessoal.main(_divida) == 0
    assert _fotos(con) == [(banco.agora()[:10], 119000, 30000, 5000, 12000)]


def test_rotina_sai_com_erro_se_a_foto_falha(con, monkeypatch):
    monkeypatch.setattr(cotacoes, "buscar_yahoo", lambda t: {})
    monkeypatch.setattr(rotina_pessoal, "configurar_logs", lambda *a: None)

    def quebrada(con):
        raise RuntimeError("banco quebrado")
    assert rotina_pessoal.main(quebrada) == 1
