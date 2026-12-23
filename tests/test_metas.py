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
    assert any("vale o que custou" in f and "BBBB3" in f and "AAAA3" not in f for f in m["faltam"])


def test_aceita_data_e_29_de_fevereiro(con):
    from datetime import date
    assert metas.um_ano_antes(date(2028, 2, 29)) == "2027-02-28"
    assert metas.medir(con, date(2026, 6, 10))["valor"] == 0


def _evento(con, ticker, dia, fator):
    con.execute("INSERT INTO inv_eventos_cota (ticker, data, tipo, valor) VALUES (?, ?, 'desdobramento', ?)",
                (ticker, dia, fator))
    con.commit()


def _um_ano(con, ticker="AAAA3", antes=10.0, agora=11.0, cotas=100):
    _compra(con, "2025-01-10", ticker, cotas, 1000)
    _precos(con, ticker, {"2025-06-10": antes, HOJE: agora})


def _crescimento(m):
    return m["crescimento_12m"], m["parte_dividendo"], m["parte_preco"]


def test_dividendo_que_ninguem_lancou_deixa_o_crescimento_sem_dado(con):
    _um_ano(con)
    _pagou(con, "AAAA3", {"2025-12-01": 0.5})
    m = metas.medir(con, HOJE)
    assert _crescimento(m) == (None, None, pytest.approx(0.10))
    assert any("AAAA3" in f and "provento" in f for f in m["faltam"])


def test_dividendo_recente_ainda_nao_caiu_e_nao_falta(con):
    _um_ano(con)
    _pagou(con, "AAAA3", {"2026-05-20": 0.5})
    assert metas.medir(con, HOJE)["crescimento_12m"] == pytest.approx(0.10)


def test_dividendo_de_antes_da_compra_nao_falta(con):
    _um_ano(con)
    _compra(con, "2026-01-10", "BBBB3", 10, 1000)
    _precos(con, "BBBB3", {"2025-06-10": 10.0, HOJE: 10.0})
    _pagou(con, "BBBB3", {"2025-12-01": 0.5, "2026-01-10": 0.5})        # comprou no próprio dia: não recebe
    assert metas.medir(con, HOJE)["parte_dividendo"] == 0


def test_sem_historico_nao_se_sabe_se_pagou(con):
    _um_ano(con)
    _compra(con, "2025-09-10", "BBBB3", 10, 1000)
    cotacoes.definir_manual(con, "BBBB3", 1000, HOJE)
    m = metas.medir(con, HOJE)
    assert m["crescimento_12m"] is None and m["parte_dividendo"] is None
    assert any("BBBB3" in f and "provento" in f for f in m["faltam"])


@pytest.mark.parametrize("fator, antes, agora", [(2, 20.0, 11.0), (0.1, 1.0, 11.0)])
@pytest.mark.parametrize("dispensado", [False, True])
def test_desdobramento_nao_lancado_fica_fora(con, fator, antes, agora, dispensado):
    _um_ano(con, antes=antes, agora=agora)
    _um_ano(con, "BBBB3")
    _evento(con, "AAAA3", "2025-12-10", fator)
    if dispensado:
        con.execute("INSERT INTO inv_avisos_dispensados VALUES ('AAAA3', '2025-12-10', ?)", (HOJE,))
    m = metas.medir(con, HOJE)
    assert m["crescimento_12m"] == pytest.approx(0.10)          # só BBBB3
    assert any("AAAA3" in f and "desdobramento" in f for f in m["faltam"])


def test_desdobramento_nao_lancado_de_quem_ja_saiu_da_carteira(con):
    _um_ano(con, antes=20.0)
    _um_ano(con, "BBBB3")
    _evento(con, "AAAA3", "2025-12-10", 2)
    _venda(con, "2026-02-10", "AAAA3", 100, 1000)
    assert metas.medir(con, HOJE)["crescimento_12m"] == pytest.approx(0.10)


def test_desdobramento_lancado_continua_na_conta(con):
    _um_ano(con, antes=20.0)
    _compra(con, "2025-12-12", "AAAA3", 100, 0)
    _evento(con, "AAAA3", "2025-12-10", 2)
    m = metas.medir(con, HOJE)
    assert m["crescimento_12m"] == pytest.approx(0.10)
    assert not any("desdobramento" in f for f in m["faltam"])


def test_desdobramento_de_antes_dos_12_meses_nao_atrapalha(con):
    _um_ano(con)
    _evento(con, "AAAA3", "2025-05-10", 2)
    assert metas.medir(con, HOJE)["crescimento_12m"] == pytest.approx(0.10)


def test_recebido_so_de_quem_ainda_esta_na_carteira(con):
    _um_ano(con)
    _um_ano(con, "BBBB3")
    _venda(con, "2026-03-10", "BBBB3", 100, 1000)
    _provento(con, "2026-02-01", "AAAA3", 1200)
    _provento(con, "2026-02-01", "BBBB3", 99900)
    assert metas.medir(con, HOJE)["recebido_mes"] == pytest.approx(1200 / 12 / 110000)


@pytest.mark.parametrize("dia, avisa", [("2026-05-31", False), ("2026-05-30", True)])
def test_cotacao_velha_aparece_com_a_data(con, dia, avisa):
    _compra(con, "2026-01-10", "AAAA3", 10, 1000)
    cotacoes.definir_manual(con, "AAAA3", 1000, dia)
    achou = [f for f in metas.medir(con, HOJE)["faltam"] if "Cotação antiga" in f]
    assert bool(achou) is avisa
    assert not avisa or "AAAA3 (30/05/2026)" in achou[0]


# um pagamento por mês, de 15/06/2025 a 15/05/2026; os de até 11/04/2026 já deveriam ter caído na conta
MESES = [f"2025-{m:02d}-15" for m in range(6, 13)] + [f"2026-{m:02d}-15" for m in range(1, 6)]


@pytest.mark.parametrize("parte, lancados, conhecido", [
    (1.0, MESES, True), (0.85, MESES, True), (0.825, MESES, True),      # JCP chega sem o imposto
    (1.0, MESES[:6], False), (1.0, [], False)])
def test_proventos_lancados_comparados_com_os_pagos(con, parte, lancados, conhecido):
    _um_ano(con)
    _pagou(con, "AAAA3", {d: 0.10 for d in MESES})
    for d in lancados:
        _provento(con, d, "AAAA3", int(1000 * parte))
    m = metas.medir(con, HOJE)
    avisos = [f for f in m["faltam"] if "Movimentação" in f]
    assert (m["crescimento_12m"] is not None) is (m["parte_dividendo"] is not None) is conhecido
    assert m["parte_preco"] == pytest.approx(0.10)
    assert len(avisos) == (0 if conhecido else 1)
    assert not [f for f in m["faltam"] if f not in avisos]          # um aviso só, sem repetir


def test_centavo_arredondado_nao_vira_falta(con):
    _um_ano(con, cotas=1)
    _pagou(con, "AAAA3", {d: 0.024 for d in MESES})                  # 2,4 centavos, líquido 1,98: cai 1
    for d in MESES:
        _provento(con, d, "AAAA3", 1)
    assert metas.medir(con, HOJE)["crescimento_12m"] is not None


def test_comparacao_usa_as_cotas_de_cada_data(con):
    _um_ano(con, antes=20.0)
    _pagou(con, "AAAA3", {"2025-07-15": 0.10, "2026-01-15": 0.10})  # Yahoo já fala na cota de hoje
    _compra(con, "2025-12-12", "AAAA3", 100, 0)
    _evento(con, "AAAA3", "2025-12-10", 2)
    _compra(con, "2026-02-10", "AAAA3", 800, 1100)                  # não tinha estas cotas nos pagamentos
    _provento(con, "2025-07-20", "AAAA3", 2000)
    _provento(con, "2026-01-20", "AAAA3", 2000)
    assert metas.medir(con, HOJE)["crescimento_12m"] is not None
    con.execute("DELETE FROM inv_proventos WHERE data = '2026-01-20'")
    con.commit()
    assert metas.medir(con, HOJE)["crescimento_12m"] is None        # 100 cotas antigas = 200 de hoje: metade


def test_bdr_tem_mais_imposto_la_fora(con):
    _compra(con, "2025-01-10", "AAAA34", 100, 1000, "BDR")
    _precos(con, "AAAA34", {"2025-06-10": 10.0, HOJE: 11.0})
    _pagou(con, "AAAA34", {"2025-12-15": 1.0})
    _provento(con, "2026-01-15", "AAAA34", 6700)
    assert metas.medir(con, HOJE)["crescimento_12m"] is not None


def test_aviso_unico_cita_ate_5_ativos(con):
    for letra in "ABCDEFG":
        _um_ano(con, f"AAA{letra}3")
        _pagou(con, f"AAA{letra}3", {"2025-12-15": 0.10})
    avisos = [f for f in metas.medir(con, HOJE)["faltam"] if "Movimentação" in f]
    assert len(avisos) == 1 and avisos[0].count("AAA") == 5 and "mais 2" in avisos[0]
