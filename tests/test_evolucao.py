"""Evolução dos investimentos: valor, quanto colocou, CDI e rendimento (contas feitas à mão)."""

import time

import pandas as pd
import pytest

from cerebro.coleta import bcb
from cerebro.investimentos import banco, carteira, cotacoes, evolucao
from comum import pessoal_db

HOJE = "2026-06-10"


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    monkeypatch.setattr(bcb, "PASTA_MACRO", tmp_path / "macro")      # nunca o CDI de verdade
    monkeypatch.setattr(banco, "agora", lambda: f"{HOJE}T12:00:00-03:00")
    c = pessoal_db.conectar()
    banco.criar_tabelas(c)
    yield c
    c.close()


def _op(con, data, ticker, op, q, preco, **k):
    return banco.registrar_operacao(con, data, ticker, op, q, preco, **k)


def _precos(con, ticker, dias):
    con.executemany("INSERT INTO inv_precos_dia (ticker, data, fechamento) VALUES (?, ?, ?)",
                    [(ticker, d, v) for d, v in dias.items()])
    con.commit()


def _por_dia(serie, campo="valor"):
    return {x["data"]: x[campo] for x in serie}


def test_carteira_vazia(con):
    assert evolucao.serie(con) == []
    assert evolucao.rendimento(con, "2026-01-01", HOJE) == {"valor": 0, "pct": None}
    assert evolucao.total(con, None, None, "dia") == []


def test_ultimo_ponto_igual_carteira(con):
    _op(con, "2026-06-01", "BBAS3", "compra", 10, 2000, taxas=100)
    _op(con, "2026-06-02", "HGLG11", "compra", 3, 15000, tipo="FII")      # sem cotação: vale o custo
    _op(con, "2026-06-03", "BBAS3", "venda", 3, 2500)
    _op(con, "2026-06-01", "TESOURO IPCA+ 2035", "compra", 0.37, 300000, tipo="Renda fixa")
    _precos(con, "BBAS3", {"2026-06-01": 20.0, "2026-06-09": 21.0, HOJE: 21.5})
    cotacoes.definir_manual(con, "BBAS3", 2233, HOJE)
    cotacoes.definir_manual(con, "TESOURO IPCA+ 2035", 310001, "2026-06-05")
    s = evolucao.serie(con)
    t = carteira.totais(carteira.calcular(con))
    assert s[-1] == {"data": HOJE, "valor": t["valor_atual"], "colocado": t["investido"], "cdi": None}
    assert all(type(x[c]) is int for x in s for c in ("valor", "colocado"))
    assert (s[0]["data"], len(s)) == ("2026-06-01", 10)


def test_operacao_com_data_futura_conta_hoje_como_na_carteira(con):
    _op(con, "2026-06-09", "BBAS3", "compra", 10, 2000)
    # digitada não passa mais; pode ter vindo de um arquivo
    banco.registrar_operacao(con, "2026-07-01", "BBAS3", "compra", 5, 2000, origem="b3", chave="b3|futura")
    s = evolucao.serie(con, cdi=pd.Series(dtype=float))
    assert [(x["data"], x["valor"], x["colocado"], x["cdi"]) for x in s] == [
        ("2026-06-09", 20000, 20000, 20000), (HOJE, 30000, 30000, 30000)]


def test_venda_parcial_na_serie(con):
    _op(con, "2026-06-01", "BBAS3", "compra", 10, 2000)
    _op(con, "2026-06-03", "BBAS3", "venda", 4, 3000)
    _precos(con, "BBAS3", {"2026-06-01": 20.0, "2026-06-02": 25.0, "2026-06-03": 30.0})
    s = evolucao.serie(con, ate="2026-06-03")
    assert _por_dia(s) == {"2026-06-01": 20000, "2026-06-02": 25000, "2026-06-03": 18000}
    # o custo baixa pelo preço médio: 6 x 20,00
    assert _por_dia(s, "colocado") == {"2026-06-01": 20000, "2026-06-02": 20000, "2026-06-03": 12000}


def test_dia_sem_preco_usa_anterior(con):
    _op(con, "2026-06-02", "BBAS3", "compra", 10, 1900)
    _precos(con, "BBAS3", {"2026-06-01": 20.0, "2026-06-04": 22.0})
    s = _por_dia(evolucao.serie(con, ate="2026-06-05"))
    # dia 2 e 3 usam o fechamento do dia 1, que é anterior à compra
    assert s == {"2026-06-02": 20000, "2026-06-03": 20000, "2026-06-04": 22000, "2026-06-05": 22000}


def test_antes_do_primeiro_preco_usa_o_da_operacao(con):
    _op(con, "2026-06-01", "BBAS3", "compra", 10, 1900, taxas=50)
    _op(con, "2026-06-02", "BBAS3", "compra", 10, 0)            # bonificação não é preço
    _precos(con, "BBAS3", {"2026-06-03": 10.0})
    s = _por_dia(evolucao.serie(con, ate="2026-06-03"))
    assert s == {"2026-06-01": 19000, "2026-06-02": 38000, "2026-06-03": 20000}


def test_desdobramento_lancado_como_compra_a_zero(con):
    _op(con, "2026-06-01", "BBAS3", "compra", 10, 4000)
    _op(con, "2026-06-03", "BBAS3", "compra", 10, 0)
    _precos(con, "BBAS3", {"2026-06-01": 40.0, "2026-06-02": 40.0, "2026-06-03": 20.0})
    s = evolucao.serie(con, ate="2026-06-03")
    assert set(_por_dia(s).values()) == {40000}
    assert set(_por_dia(s, "colocado").values()) == {40000}


def test_renda_fixa_custo_ate_o_valor_manual(con):
    _op(con, "2026-06-01", "TESOURO IPCA+ 2035", "compra", 2, 100000, tipo="Renda fixa", taxas=10)
    cotacoes.definir_manual(con, "TESOURO IPCA+ 2035", 110000, "2026-06-03")
    s = _por_dia(evolucao.serie(con, ate="2026-06-04"))
    assert s == {"2026-06-01": 200010, "2026-06-02": 200010, "2026-06-03": 220000, "2026-06-04": 220000}


def test_cotacao_mais_nova_que_o_historico(con):
    _op(con, "2026-06-01", "BBAS3", "compra", 10, 2000)
    _precos(con, "BBAS3", {"2026-06-01": 20.0})
    cotacoes.definir_manual(con, "BBAS3", 2400, "2026-06-08")
    s = _por_dia(evolucao.serie(con))
    assert (s["2026-06-07"], s["2026-06-08"], s["2026-06-09"], s[HOJE]) == (20000, 24000, 24000, 24000)


def test_ultimo_dia_sem_queda_falsa_com_cotacao_velha(con):
    _op(con, "2026-06-01", "BBAS3", "compra", 10, 2000)
    _op(con, "2026-06-01", "ITSA4", "compra", 10, 1000)
    _precos(con, "BBAS3", {"2026-06-01": 20.0, "2026-06-09": 30.0})
    _precos(con, "ITSA4", {"2026-06-01": 10.0, "2026-06-09": 15.0})      # nunca teve cotação
    cotacoes.definir_manual(con, "BBAS3", 2100, "2026-06-05")
    s = _por_dia(evolucao.serie(con))
    assert s["2026-06-09"] == s[HOJE] == 45000 == carteira.totais(carteira.calcular(con))["valor_atual"]


def test_cdi_com_aporte_e_retirada(con):
    _op(con, "2026-06-01", "BBAS3", "compra", 10, 10000)          # entra 1.000,00
    _op(con, "2026-06-03", "BBAS3", "compra", 5, 9900, taxas=500)  # entra 500,00
    _op(con, "2026-06-04", "BBAS3", "venda", 3, 10100, taxas=300)  # sai 300,00
    banco.registrar_provento(con, "2026-06-04", "BBAS3", "Dividendo", 5000)
    banco.registrar_provento(con, "2026-06-04", None, "Dividendo", 3100)    # sem ativo: sai 31,00
    # 05/06 (sexta) está fora do arquivo, mas há taxa depois: é feriado, não rende
    cdi = pd.Series(0.10, index=pd.to_datetime(["2026-05-29", "2026-06-01", "2026-06-02", "2026-06-03",
                                                "2026-06-04", "2026-06-08"]))
    s = evolucao.serie(con, ate="2026-06-05", cdi=cdi)
    # 1000 -> 1100 -> 1210+500 -> 1881-300-81 -> sem taxa no dia
    assert _por_dia(s, "cdi") == {"2026-06-01": 100000, "2026-06-02": 110000, "2026-06-03": 171000,
                                  "2026-06-04": 150000, "2026-06-05": 150000}
    # com filtro por ativo, o provento sem ativo fica fora
    s = evolucao.serie(con, ate="2026-06-05", cdi=cdi, tickers=["BBAS3"])
    assert s[-1]["cdi"] == 153100
    # começar a tela mais tarde não muda a conta
    assert evolucao.serie(con, de="2026-06-04", ate="2026-06-05", cdi=cdi)[0]["cdi"] == 150000


def test_cdi_atrasado_repete_a_ultima_taxa(con):
    _op(con, "2026-06-03", "BBAS3", "compra", 10, 10000)
    cdi = pd.Series([0.50, 0.10], index=pd.to_datetime(["2026-06-02", "2026-06-04"]))
    s = _por_dia(evolucao.serie(con, ate="2026-06-08", cdi=cdi), "cdi")
    # quinta 10% (publicada), sexta 10% (repetida), fim de semana parado, segunda 10%
    assert s == {"2026-06-03": 100000, "2026-06-04": 110000, "2026-06-05": 121000, "2026-06-06": 121000,
                 "2026-06-07": 121000, "2026-06-08": 133100}


def test_ler_cdi(con, tmp_path):
    assert evolucao.ler_cdi() is None
    (tmp_path / "macro").mkdir()
    pd.DataFrame({"data": pd.to_datetime(["2026-06-01", "2026-06-02"]), "valor": [0.05, 0.06]}).to_parquet(
        tmp_path / "macro" / "cdi_diario.parquet")
    s = evolucao.ler_cdi()
    assert list(s) == pytest.approx([0.0005, 0.0006])
    _op(con, "2026-06-01", "BBAS3", "compra", 1000, 10000)          # 100.000,00
    assert evolucao.serie(con, ate="2026-06-02")[-1]["cdi"] == 10006000
    (tmp_path / "macro" / "cdi_diario.parquet").write_bytes(b"quebrado")
    assert evolucao.ler_cdi() is None


def _cenario_rendimento(con):
    _op(con, "2026-03-02", "BBAS3", "compra", 10, 9000)
    _op(con, "2026-04-10", "BBAS3", "compra", 5, 10000)
    _op(con, "2026-04-15", "BBAS3", "venda", 5, 4000)
    banco.registrar_provento(con, "2026-04-20", "BBAS3", "Dividendo", 3000)
    banco.registrar_provento(con, "2026-05-01", "BBAS3", "Dividendo", 9999)      # fora do período
    _precos(con, "BBAS3", {"2026-03-31": 100.0, "2026-04-01": 101.0, "2026-04-30": 145.0, "2026-05-04": 1.0})


def test_rendimento_formula(con):
    _cenario_rendimento(con)
    # 1.450,00 - 1.000,00 - 500,00 + 200,00 + 30,00 = 180,00 sobre 1.500,00
    r = evolucao.rendimento(con, "2026-04-01", "2026-04-30")
    assert r["valor"] == 18000 and r["pct"] == pytest.approx(12.0)
    assert evolucao.rendimento(con, "2025-01-01", "2025-12-31") == {"valor": 0, "pct": None}
    assert evolucao.rendimento(con, "2027-01-01", "2027-12-31") == {"valor": 0, "pct": None}


def test_rendimento_desde_o_inicio_com_taxas(con):
    _op(con, "2026-06-01", "BBAS3", "compra", 10, 2000, taxas=100)
    _op(con, "2026-06-05", "BBAS3", "venda", 10, 2200, taxas=100)
    # 220,00 - 1,00 - (200,00 + 1,00) = 18,00, igual ao lucro realizado da carteira
    r = evolucao.rendimento(con, None, HOJE)
    assert r["valor"] == 1800 == carteira.calcular(con, incluir_zeradas=True)[0].lucro_realizado
    assert r["pct"] == pytest.approx(100 * 1800 / 20100)


def test_rendimento_sem_ativo_so_no_total(con):
    _cenario_rendimento(con)
    banco.registrar_provento(con, "2026-04-20", None, "Dividendo", 1000)
    assert evolucao.rendimento(con, "2026-04-01", "2026-04-30")["valor"] == 19000
    assert evolucao.rendimento(con, "2026-04-01", "2026-04-30", tickers=["BBAS3"])["valor"] == 18000
    assert evolucao.rendimento(con, "2026-04-01", "2026-04-30", tipos=["Ações"])["valor"] == 18000


def test_passo_mes_pega_o_ultimo_dia(con):
    _op(con, "2025-12-30", "BBAS3", "compra", 10, 1000)
    _precos(con, "BBAS3", {"2025-12-31": 11.0, "2026-01-30": 12.0, "2026-02-27": 13.0})
    s = evolucao.serie(con, ate="2026-02-10", passo="mes")
    assert _por_dia(s) == {"2025-12-31": 11000, "2026-01-31": 12000, "2026-02-10": 12000}
    s = evolucao.serie(con, ate="2026-02-28", passo="ano")
    assert _por_dia(s) == {"2025-12-31": 11000, "2026-02-28": 13000}
    with pytest.raises(ValueError):
        evolucao.serie(con, passo="semana")


def test_filtro_por_tipo(con):
    _op(con, "2026-06-01", "BBAS3", "compra", 10, 2000)
    _op(con, "2026-06-02", "HGLG11", "compra", 2, 15000, tipo="FII")
    assert _por_dia(evolucao.serie(con, tipos=["FII"], ate="2026-06-03")) == {
        "2026-06-02": 30000, "2026-06-03": 30000}
    assert evolucao.serie(con, tipos=["Ações"])[-1]["valor"] == 20000
    assert evolucao.serie(con, tipos=["Ações", "FII"])[-1]["valor"] == 50000
    assert evolucao.serie(con, tickers=["hglg11"])[-1]["valor"] == 30000
    assert evolucao.serie(con, tipos=["FII"], tickers=["BBAS3"]) == []


def test_total_da_foto_diaria(con):
    con.executemany("INSERT INTO pat_diario VALUES (?, ?, ?, ?, ?, 'x')", [
        ("2026-05-30", 1000, 300, 50, 5000), ("2026-05-31", 1100, 300, 60, 5100),
        ("2026-06-09", 900, 200, 0, 5200)])
    con.commit()
    assert evolucao.total(con, None, None, "mes") == [
        {"data": "2026-05-31", "contas": 1100, "dividas": 360, "investido": 5100, "total": 6200, "liquido": 5840},
        {"data": "2026-06-09", "contas": 900, "dividas": 200, "investido": 5200, "total": 6100, "liquido": 5900}]
    assert [x["data"] for x in evolucao.total(con, "2026-05-31", "2026-05-31", "dia")] == ["2026-05-31"]


def test_dois_anos_e_meio_com_30_ativos_e_rapido(con):
    dias = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2024-01-01", "2026-06-10")]
    for i in range(30):
        t = f"AAA{chr(65 + i % 26)}{3 + i // 26}"
        con.execute("INSERT INTO inv_ativos VALUES (?, ?, 'Ações')", (t, t))
        con.executemany("INSERT INTO inv_operacoes (data, ticker, operacao, quantidade, preco, valor, criado_em)"
                        " VALUES (?, ?, 'compra', 1, 1000, 1000, 'x')", [(d, t) for d in dias[i::40]])
        con.executemany("INSERT INTO inv_precos_dia VALUES (?, ?, 10.5)", [(t, d) for d in dias])
    con.commit()
    inicio = time.perf_counter()
    s = evolucao.serie(con, cdi=pd.Series(0.0004, index=pd.to_datetime(dias)))
    assert time.perf_counter() - inicio < 5      # folga para máquina ocupada; o normal é 0,1 s
    assert len(s) > 850
