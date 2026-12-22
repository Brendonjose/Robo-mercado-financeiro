"""Consultas da tela Gastos: somas do período e lista de lançamentos com filtro e busca."""

from datetime import date

import pytest

from cerebro.financas import banco, gastos


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(banco, "hoje", lambda: date(2026, 12, 22))
    c = banco.abrir(tmp_path / "p.db")
    yield c
    c.close()


@pytest.fixture
def lancados(con):
    a, b = [c["id"] for c in banco.contas(con)][:2]
    banco.lancar(con, "2026-11-10", "Padaria São João", 10_00, "despesa", a, "Alimentação fora")
    banco.lancar(con, "2026-12-02", "Supermercado", 70_00, "despesa", a, "Mercado")
    banco.lancar(con, "2026-12-03", "Cinema 100%", 20_00, "despesa", b, "Lazer")
    banco.lancar(con, "2026-12-05", "Salário", 900_00, "receita", a, "Salário")
    banco.lancar(con, "2026-12-06", "Reserva", 50_00, "transferencia", a, conta_destino_id=b)
    banco.lancar(con, "2026-12-07", "Compra de ALFA3", 60_00, "despesa", a, "Investimentos", origem="investimento")
    return a, b


def _nomes(r):
    return [x["descricao"] for x in r["lancamentos"]]


def test_somas_ignoram_transferencia_e_investimento(con, lancados):
    r = gastos.resumo(con, "2026-11-01", "2026-12-31")
    assert (r["receitas"], r["despesas"], r["sobra"]) == (900_00, 100_00, 800_00)
    dezembro = gastos.resumo(con, "2026-12-01", "2026-12-31")
    assert {k: dezembro[k] for k in ("receitas", "despesas", "sobra")} == banco.totais_mes(con, "2026-12")


def test_lista_mostra_tudo_e_filtra(con, lancados):
    a, b = lancados
    r = gastos.lancamentos(con, None, "2026-12-31")
    assert r["total"] == 6 and _nomes(r)[0] == "Compra de ALFA3" and _nomes(r)[-1] == "Padaria São João"
    assert _nomes(gastos.lancamentos(con, "2026-12-01", "2026-12-31", conta_id=b)) == ["Reserva", "Cinema 100%"]
    assert _nomes(gastos.lancamentos(con, None, "2026-12-31", categoria="Mercado")) == ["Supermercado"]
    r = gastos.lancamentos(con, None, "2026-12-31", limite=2)
    assert len(r["lancamentos"]) == 2 and r["total"] == 6


def test_busca_sem_acento_e_sem_curinga(con, lancados):
    ate = "2026-12-31"
    assert _nomes(gastos.lancamentos(con, None, ate, busca="SAO joao")) == ["Padaria São João"]
    assert _nomes(gastos.lancamentos(con, None, ate, busca="alimentacao")) == ["Padaria São João"]
    assert _nomes(gastos.lancamentos(con, None, ate, busca="0%")) == ["Cinema 100%"]
    assert _nomes(gastos.lancamentos(con, None, ate, busca="_")) == []
    assert gastos.resumo(con, None, ate, busca="super")["despesas"] == 70_00
