"""Metas da carteira: dividendo por mês, crescimento sem aportes e projeção (contas feitas à mão)."""

import pytest

from cerebro.investimentos import banco, cotacoes
from cerebro.longo_prazo import metas
from comum import pessoal_db

HOJE = "2026-06-10"


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    monkeypatch.setattr(banco, "agora", lambda: f"{HOJE}T12:00:00-03:00")
    c = pessoal_db.conectar()
    banco.criar_tabelas(c)
    yield c
    c.close()


def _compra(con, data, ticker, q, preco, tipo="Ações"):
    banco.registrar_operacao(con, data, ticker, "compra", q, preco, tipo=tipo)


def _precos(con, ticker, dias):
    con.executemany("INSERT INTO inv_precos_dia (ticker, data, fechamento) VALUES (?, ?, ?)",
                    [(ticker, d, v) for d, v in dias.items()])
    con.commit()


def _pagou(con, ticker, dias):
    con.executemany("INSERT INTO inv_eventos_cota (ticker, data, tipo, valor) VALUES (?, ?, 'dividendo', ?)",
                    [(ticker, d, v) for d, v in dias.items()])
    con.commit()


def _provento(con, data, ticker, valor):
    con.execute("INSERT INTO inv_proventos (data, ticker, tipo, valor, criado_em) VALUES (?, ?, 'Dividendo', ?, ?)",
                (data, ticker, valor, HOJE))
    con.commit()


@pytest.mark.parametrize("taxa, renda, de_hoje", [(.08, 2562, 1216), (.12, 4208, 1997), (.15, 6169, 2928)])
def test_projetar_bate_com_o_desenho(taxa, renda, de_hoje):
    p = metas.projetar(14500, 500, taxa, 19)
    assert p["renda_mes"] == pytest.approx(renda, abs=1)
    assert p["renda_mes_hoje"] == pytest.approx(de_hoje, abs=1)
    assert p["patrimonio"] == pytest.approx(p["renda_mes"] / 0.008)


def test_projetar_sem_rendimento_e_sem_tempo():
    assert metas.projetar(1000, 100, 0, 1, inflacao=0) == pytest.approx(
        {"patrimonio": 2200, "renda_mes": 17.6, "renda_mes_hoje": 17.6})
    assert metas.projetar(1000, 100, .08, 0)["patrimonio"] == 1000


def test_dividendo_usa_cota_de_hoje_so_acoes_e_fii(con):
    _compra(con, "2025-01-10", "AAAA3", 10, 1000)
    _compra(con, "2026-06-01", "AAAA3", 10, 1000)               # cota nova conta inteira
    _compra(con, "2026-01-10", "FUND11", 1, 10000, "FII")
    _compra(con, "2026-01-10", "INDX11", 1, 10000, "ETF")
    _compra(con, "2026-01-10", "TESOURO IPCA+ 2035", 1, 90000, "Renda fixa")
    for t, p in (("AAAA3", 10.0), ("FUND11", 100.0), ("INDX11", 100.0)):
        _precos(con, t, {"2025-06-01": p, HOJE: p})
    _pagou(con, "AAAA3", {"2025-06-10": 9, "2025-06-11": 0.5, HOJE: 0.7, "2026-06-11": 9})
    _pagou(con, "FUND11", {"2026-05-29": 6})
    _pagou(con, "INDX11", {"2026-05-29": 50})
    _provento(con, "2026-03-01", "AAAA3", 360)
    _provento(con, "2025-06-10", "AAAA3", 5000)                 # fora dos 12 meses
    m = metas.medir(con, HOJE)
    # (20 x 1,20 + 1 x 6) / 12 / (200 + 100)
    assert m["dividendo_mes"] == pytest.approx(30 / 12 / 300)
    assert m["recebido_mes"] == pytest.approx(3.6 / 12 / 300)
    assert m["valor"] == 20000 + 10000 + 10000 + 90000


def test_quem_nao_paga_conta_zero_e_quem_nao_tem_dado_fica_fora(con):
    for t in ("AAAA3", "BBBB3", "CCCC3"):
        _compra(con, "2026-01-10", t, 10, 1000)
        cotacoes.definir_manual(con, t, 1000, HOJE)
    _precos(con, "AAAA3", {HOJE: 10.0})
    _precos(con, "BBBB3", {HOJE: 10.0})
    _pagou(con, "AAAA3", {"2026-05-01": 1.2})
    m = metas.medir(con, HOJE)
    assert m["dividendo_mes"] == pytest.approx(12 / 12 / 200)
    assert any("CCCC3" in f and "BBBB3" not in f for f in m["faltam"])
    assert m["recebido_mes"] is None                            # nenhum provento lançado: não é zero


def test_aporte_nao_conta_como_crescimento(con):
    _compra(con, "2025-01-10", "AAAA3", 10, 1000)
    _compra(con, "2026-03-10", "AAAA3", 90, 1000)
    _precos(con, "AAAA3", {"2025-01-10": 10.0, HOJE: 10.0})
    m = metas.medir(con, HOJE)
    assert (m["crescimento_12m"], m["parte_dividendo"], m["parte_preco"]) == (0, 0, 0)


def test_crescimento_separa_dividendo_e_preco(con):
    _compra(con, "2025-01-10", "AAAA3", 100, 1000)
    _precos(con, "AAAA3", {"2025-01-10": 5.0, "2025-06-10": 10.0, "2025-06-11": 10.0, HOJE: 9.8})
    _provento(con, "2026-02-01", "AAAA3", 10000)
    m = metas.medir(con, HOJE)
    assert m["crescimento_12m"] == pytest.approx(0.08)
    assert m["parte_dividendo"] == pytest.approx(0.10)
    assert m["parte_preco"] == pytest.approx(-0.02)
    assert m["faltam"] == []


def _venda(con, data, ticker, q, preco):
    banco.registrar_operacao(con, data, ticker, "venda", q, preco)


def test_compra_na_vespera_quase_nao_pesa(con):
    _compra(con, "2025-01-10", "AAAA3", 100, 1000)
    _compra(con, "2026-06-09", "AAAA3", 100, 1100)
    _precos(con, "AAAA3", {"2025-06-10": 10.0, "2026-06-09": 11.0, HOJE: 11.0})
    m = metas.medir(con, HOJE)
    assert m["crescimento_12m"] == pytest.approx(10000 / (100000 + 110000 / 365))
    assert m["crescimento_12m"] == pytest.approx(0.10, abs=0.001)


def test_venda_no_meio_do_ano_tira_dinheiro_da_base_e_partes_somam(con):
    _compra(con, "2025-01-10", "AAAA3", 100, 1000)
    _venda(con, "2025-12-10", "AAAA3", 50, 1000)                # faltavam 182 dos 365 dias
    _precos(con, "AAAA3", {"2025-06-10": 10.0, "2025-12-10": 10.0, HOJE: 11.0})
    _provento(con, "2026-02-01", "AAAA3", 2000)
    m = metas.medir(con, HOJE)
    base = 100000 - 50000 * 182 / 365
    assert m["crescimento_12m"] == pytest.approx(7000 / base)
    assert m["parte_dividendo"] == pytest.approx(2000 / base)
    assert m["parte_preco"] == pytest.approx(5000 / base)


def test_base_negativa_e_sem_dado_com_motivo(con):
    _compra(con, "2025-01-10", "AAAA3", 100, 1000)
    _venda(con, "2025-06-12", "AAAA3", 90, 3000)
    _precos(con, "AAAA3", {"2025-06-10": 10.0, "2025-06-12": 30.0, HOJE: 30.0})
    m = metas.medir(con, HOJE)
    assert m["crescimento_12m"] is m["parte_dividendo"] is m["parte_preco"] is None
    assert any(f.startswith("Crescimento") and "saiu" in f for f in m["faltam"])


def test_menos_de_12_meses_diz_que_falta_historico(con):
    _compra(con, "2025-06-11", "AAAA3", 10, 1000)
    _precos(con, "AAAA3", {"2025-06-11": 10.0, HOJE: 12.0})
    m = metas.medir(con, HOJE)
    assert m["crescimento_12m"] is m["parte_dividendo"] is m["parte_preco"] is None
    assert any("12 meses" in f and "11/06/2025" in f for f in m["faltam"])


def test_carteira_vazia(con):
    m = metas.medir(con, HOJE)
    assert m["valor"] == 0 and m["faltam"]
    assert all(m[c] is None for c in ("dividendo_mes", "recebido_mes", "crescimento_12m", "parte_dividendo",
                                      "parte_preco"))


def test_so_renda_fixa(con):
    _compra(con, "2025-01-10", "TESOURO IPCA+ 2035", 1, 90000, "Renda fixa")
    cotacoes.definir_manual(con, "TESOURO IPCA+ 2035", 99000, HOJE)
    m = metas.medir(con, HOJE)
    assert m["valor"] == 99000
    assert m["dividendo_mes"] is None and m["crescimento_12m"] is None      # sem o valor de um ano atrás
    assert any("ações nem" in f for f in m["faltam"])
    assert any("TESOURO IPCA+ 2035" in f for f in m["faltam"])


def test_ativo_sem_cotacao(con):
    for t in ("AAAA3", "BBBB3"):
        _compra(con, "2025-01-10", t, 100, 1000)
        _pagou(con, t, {"2026-05-01": 1.2})
    _precos(con, "AAAA3", {"2025-01-10": 10.0, HOJE: 11.0})
    m = metas.medir(con, HOJE)
    assert m["dividendo_mes"] == pytest.approx(1.2 / 12 / 11)
    assert m["crescimento_12m"] == pytest.approx(0.10)          # só o que tem preço
    assert m["valor"] == 110000 + 100000
    assert any("sem cotação" in f and "BBBB3" in f for f in m["faltam"])


def test_aceita_data_e_29_de_fevereiro(con):
    from datetime import date
    assert metas.um_ano_antes(date(2028, 2, 29)) == "2027-02-28"
    assert metas.medir(con, date(2026, 6, 10))["valor"] == 0
