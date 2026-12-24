"""Contas das telas do robô de longo prazo. Dados inventados."""

from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from cerebro.coleta import cotahist
from cerebro.longo_prazo import mercado, pagina, universo

HOJE = date(2026, 12, 22)


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(cotahist, "PASTA_PRECOS", tmp_path / "acoes")
    monkeypatch.setattr(cotahist, "PASTA_FIIS", tmp_path / "fiis")
    c = mercado.conectar(tmp_path / "lp.db")
    universo.criar_tabelas(c)
    yield c
    c.close()


# ---------- metas ----------

def test_andamento_so_chega_a_100_quando_a_meta_foi_batida():
    assert pagina.andamento(None, 0.008) is None
    assert pagina.andamento(0.004, 0.008) == 50 and pagina.andamento(0.0, 0.008) == 0
    assert pagina.andamento(0.00799, 0.008) == 99 and pagina.andamento(0.0079999, 0.008) == 99
    assert pagina.andamento(0.008, 0.008) == 100 and pagina.andamento(0.02, 0.008) == 100
    assert pagina.andamento(-0.001, 0.008) == 0


def test_lugar_na_faixa_de_crescimento():
    assert pagina.lugar_na_faixa(None, 0.08, 0.15) is None
    assert [pagina.lugar_na_faixa(v, 0.08, 0.15) for v in (0.05, 0.08, 0.15, 0.2)] == ["abaixo", "dentro", "dentro", "acima"]


# ---------- papel ----------

def test_valor_patrimonial_crescimento_e_distancia_do_justo():
    assert pagina.valor_patrimonial_da_cota(95.0, 0.95) == pytest.approx(100)
    assert pagina.valor_patrimonial_da_cota(None, 0.95) is None and pagina.valor_patrimonial_da_cota(95.0, None) is None
    assert pagina.crescimento_do_lucro([1, 1, 1, 1, 2]) == pytest.approx(1)
    assert pagina.crescimento_do_lucro([1, 2]) is None and pagina.crescimento_do_lucro([-1, 1, 1, 1, 2]) is None
    assert pagina.distancia_do_justo(80, 100) == pytest.approx(-0.2)
    assert pagina.distancia_do_justo(80, 0) is None and pagina.distancia_do_justo(None, 100) is None


def test_ha_selo_antigo_para_comparar(con):
    def gravar(ticker, dia, nivel="quase"):
        con.execute("INSERT INTO lp_selos (data, ticker, tipo, nivel, itens, alertas, indicadores) "
                    "VALUES (?, ?, 'comum', ?, '[]', '[]', '{}')", (dia, ticker, nivel))
    gravar("AAAA3", "2026-12-01")
    gravar("BBBB3", "2026-10-01")
    gravar("CCCC3", "2026-10-01", "sem_dados")
    assert not pagina.ha_como_comparar(con, ["AAAA3", "CCCC3"], HOJE, 30) and not pagina.ha_como_comparar(con, [], HOJE, 30)
    assert pagina.ha_como_comparar(con, ["AAAA3", "BBBB3"], HOJE, 30)


# ---------- preço de cada ano ----------

def _semear(con, tmp_path):
    linhas = {2023: [("2023-12-27", 90), ("2023-12-28", 100)], 2024: [("2024-08-01", 70)],
              2025: [("2025-06-02", 40), ("2025-12-30", 60)]}
    (tmp_path / "acoes").mkdir()
    for ano, dias in linhas.items():
        pd.DataFrame([{"data": pd.Timestamp(d), "ticker": t, "fechamento": float(v)} for d, v in dias
                      for t in ("AAAA3", "BBBB3")]).to_parquet(tmp_path / "acoes" / f"{ano}.parquet")
    con.execute("INSERT INTO lp_dividendos_busca VALUES ('AAAA3', '2026-12-22')")
    # 1 ação virou 2 no meio de 2025
    con.execute("INSERT INTO lp_desdobramentos (ticker, data, fator) VALUES ('AAAA3', '2025-05-02', 2)")
    for fim, lucro, patrimonio, acoes in (("2023-12-31", 1000, 5000, 100), ("2025-12-31", -400, 6000, 200)):
        con.execute("INSERT INTO lp_balancos VALUES ('01', ?, 12, 1, ?, ?, ?, 0, 0, 0, 1)", (fim, lucro, patrimonio, lucro))
        con.execute("INSERT INTO lp_acoes (cnpj, fim, quantidade) VALUES ('01', ?, ?)", (fim, acoes))
    # a quantidade do ano anterior diz que a de 2023 ainda não tinha mudado
    con.execute("INSERT INTO lp_acoes (cnpj, fim, quantidade) VALUES ('01', '2022-12-31', 100)")


PAPEL = SimpleNamespace(ticker="AAAA3", cnpj="01", tipo="comum", acoes_por_papel=1, preco=60)


def test_preco_e_por_acao_na_mesma_quantidade_depois_do_desdobramento(con, tmp_path):
    _semear(con, tmp_path)
    anos = {x["ano"]: x for x in pagina.precos_por_ano(con, PAPEL, HOJE)}
    assert list(anos) == [2021, 2022, 2023, 2024, 2025]
    # 2023: R$ 100 eram 2 ações de hoje: 50. Lucro 1000 e patrimônio 5000 em 200 ações de hoje: 5 e 25 por ação
    assert anos[2023]["preco"] == pytest.approx(50)
    assert anos[2023]["pl"] == pytest.approx(10) and anos[2023]["pvp"] == pytest.approx(2)
    # 2025: já na quantidade nova; prejuízo não tem P/L
    assert anos[2025]["preco"] == 60 and anos[2025]["pl"] is None and anos[2025]["prejuizo"]
    assert anos[2025]["pvp"] == pytest.approx(2)
    # sem arquivo, ou parou de negociar antes de dezembro: sem dado
    for ano in (2021, 2022, 2024):
        assert (anos[ano]["preco"], anos[ano]["pl"], anos[ano]["pvp"], anos[ano]["prejuizo"]) == (None, None, None, False)


def test_sem_busca_de_desdobramentos_nao_ha_historico_de_preco(con, tmp_path):
    _semear(con, tmp_path)
    con.execute("DELETE FROM lp_dividendos_busca")
    assert all(x["preco"] is None and x["pl"] is None for x in pagina.precos_por_ano(con, PAPEL, HOJE))


def test_quantidade_de_acoes_absurda_nao_vira_multiplo(con, tmp_path):
    _semear(con, tmp_path)
    con.execute("UPDATE lp_acoes SET quantidade = quantidade * 1000")
    x = pagina.precos_por_ano(con, PAPEL, HOJE)[2]
    assert x["preco"] == pytest.approx(50) and x["pl"] is None and x["pvp"] is None


# ---------- quantidade de ações que não acompanhou o desdobramento ----------

def _contagens(con, *linhas):
    con.execute("DELETE FROM lp_acoes")
    con.executemany("INSERT INTO lp_acoes (cnpj, fim, quantidade) VALUES ('01', ?, ?)", linhas)


@pytest.mark.parametrize("evento, contagens, sem_dado", [
    # 4 viraram 1 em 04/2023 e a CVM só mudou em 2025: 2023 e 2024 não servem
    (("2023-04-28", 0.25), [("2021", 173.5), ("2022", 173.5), ("2023", 173.5), ("2024", 173.5), ("2025", 43.4)], [2023, 2024]),
    # a quantidade nunca mudou
    (("2023-04-28", 0.25), [("2022", 173.5), ("2023", 173.5), ("2024", 173.6)], [2023, 2024]),
    # mudou no próprio ano, com emissão ou recompra comuns junto
    (("2023-04-28", 2), [("2022", 100), ("2023", 212), ("2024", 208)], []),
    (("2023-04-28", 1.1), [("2022", 100), ("2023", 105.5), ("2024", 105)], []),
    # emissão enorme no mesmo ano do grupamento: mudou, só que não dá para separar as duas coisas
    (("2023-04-28", 0.01), [("2022", 900), ("2023", 200), ("2024", 200)], []),
    # o balanço de 2022 foi entregue depois do desdobramento e já trazia a quantidade nova
    (("2023-03-12", 10), [("2022", 2736), ("2023", 2736), ("2024", 2980)], []),
    (("2023-01-03", 2), [("2021", 100), ("2022", 200), ("2023", 198)], []),
    # sem quantidade de antes não há o que comparar
    (("2021-04-28", 2), [("2021", 200), ("2022", 200)], []),
])
def test_anos_em_que_a_quantidade_nao_acompanhou(con, evento, contagens, sem_dado):
    _contagens(con, *((f"{ano}-12-31", q) for ano, q in contagens))
    fora = pagina.quantidade_atrasada(con, "01", [evento])
    assert [int(a) for a, _ in contagens if fora(f"{a}-12-31")] == sem_dado


def test_dois_desdobramentos_cada_um_na_sua_vez(con):
    _contagens(con, ("2021-12-31", 100), ("2022-12-31", 100), ("2023-12-31", 200), ("2024-12-31", 220))
    fora = pagina.quantidade_atrasada(con, "01", [("2022-06-01", 2), ("2024-05-01", 1.1)])
    assert [a for a in (2021, 2022, 2023, 2024) if fora(f"{a}-12-31")] == [2022]


def test_ano_com_quantidade_atrasada_fica_sem_multiplos_mas_com_preco(con, tmp_path):
    _semear(con, tmp_path)
    con.execute("UPDATE lp_acoes SET quantidade = 100")
    x = pagina.precos_por_ano(con, PAPEL, HOJE)
    assert x[4]["preco"] == 60 and x[4]["pvp"] is None and x[4]["pl"] is None
    assert x[2]["pvp"] == pytest.approx(2)
