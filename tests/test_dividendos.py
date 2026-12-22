"""Dividendos recebidos e previstos (contas feitas à mão)."""

from datetime import date

import pytest

from cerebro.investimentos import banco, dividendos
from comum import pessoal_db

HOJE = date(2026, 6, 10)


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    monkeypatch.setattr(banco, "agora", lambda: "2026-06-10T12:00:00-03:00")
    c = pessoal_db.conectar()
    banco.criar_tabelas(c)
    yield c
    c.close()


def _eventos(con, ticker, dias):
    con.executemany("INSERT INTO inv_eventos_cota (ticker, data, tipo, valor) VALUES (?, ?, ?, ?)",
                    [(ticker, d, "dividendo", v) for d, v in dias.items()])
    con.commit()


def _mapa(previstos):
    return {(p["mes"], p["ticker"]): p["valor"] for p in previstos}


def test_previsao_mesmo_mes_ano_seguinte(con):
    banco.registrar_operacao(con, "2025-01-02", "BBAS3", "compra", 10, 2000)
    banco.registrar_operacao(con, "2026-05-02", "BBAS3", "compra", 10, 2000)
    _eventos(con, "BBAS3", {"2025-05-20": 9.0,                      # mais de 12 meses: fora
                            "2025-08-21": 0.50, "2025-08-29": 0.10,  # mesmo mês: soma
                            "2026-03-12": 0.33333})
    assert dividendos.previstos(con, HOJE) == [
        {"mes": "2026-08", "ticker": "BBAS3", "tipo_ativo": "Ações", "valor": 1200, "fonte": "yahoo"},
        {"mes": "2027-03", "ticker": "BBAS3", "tipo_ativo": "Ações", "valor": 667, "fonte": "yahoo"}]
    assert _mapa(dividendos.previstos(con, "2026-06-10", meses=3)) == {("2026-08", "BBAS3"): 1200}


def test_previsao_so_do_que_ainda_tem(con):
    banco.registrar_operacao(con, "2025-01-02", "BBAS3", "compra", 10, 2000)
    banco.registrar_operacao(con, "2026-05-02", "BBAS3", "venda", 10, 2000)
    _eventos(con, "BBAS3", {"2025-08-21": 0.50})
    assert dividendos.previstos(con, HOJE) == []


def test_previsao_nao_repete_mes_ja_recebido(con):
    banco.registrar_operacao(con, "2025-01-02", "HGLG11", "compra", 10, 15000, tipo="FII")
    banco.registrar_operacao(con, "2025-01-02", "MXRF11", "compra", 100, 1000, tipo="FII")
    _eventos(con, "HGLG11", {"2025-06-30": 1.10, "2025-07-31": 1.10})
    _eventos(con, "MXRF11", {"2025-06-30": 0.10})
    banco.registrar_provento(con, "2026-06-05", "HGLG11", "Rendimento", 1100)
    # junho: HGLG11 já pagou, MXRF11 ainda não
    assert _mapa(dividendos.previstos(con, HOJE)) == {("2026-06", "MXRF11"): 1000, ("2026-07", "HGLG11"): 1100}
    assert dividendos.ano(con, 2026, hoje=HOJE) == {"recebido": 1100, "previsto": 2100, "total": 3200}


def test_previsao_sem_yahoo_usa_lancados(con):
    banco.registrar_operacao(con, "2025-01-02", "ITSA4", "compra", 10, 1000)
    banco.registrar_provento(con, "2025-09-01", "ITSA4", "JCP", 300)                       # 10 cotas: 0,30
    banco.registrar_provento(con, "2025-10-01", "ITSA4", "Dividendo", 500, quantidade=20)   # 0,25 por cota
    banco.registrar_operacao(con, "2025-12-01", "ITSA4", "compra", 10, 0)                   # desdobrou: 1 virou 2
    # cota de hoje = metade da antiga: 0,15 x 20 e 0,125 x 20
    assert dividendos.previstos(con, HOJE) == [
        {"mes": "2026-09", "ticker": "ITSA4", "tipo_ativo": "Ações", "valor": 300, "fonte": "lancados"},
        {"mes": "2026-10", "ticker": "ITSA4", "tipo_ativo": "Ações", "valor": 250, "fonte": "lancados"}]


def test_previsao_usa_a_maior_posicao_dos_60_dias(con):
    banco.registrar_operacao(con, "2025-01-02", "ITSA4", "compra", 100, 1000)
    banco.registrar_operacao(con, "2025-08-20", "ITSA4", "venda", 99, 1000)
    banco.registrar_provento(con, "2025-09-01", "ITSA4", "Dividendo", 5000)      # pago sobre as 100
    banco.registrar_operacao(con, "2025-10-01", "ITSA4", "compra", 99, 1000)
    assert _mapa(dividendos.previstos(con, HOJE)) == {("2026-09", "ITSA4"): 5000}


def test_previsao_vendeu_tudo_antes_de_receber(con):
    banco.registrar_operacao(con, "2025-01-02", "ITSA4", "compra", 100, 1000)
    banco.registrar_operacao(con, "2025-08-20", "ITSA4", "venda", 100, 1000)
    banco.registrar_provento(con, "2025-09-01", "ITSA4", "Dividendo", 5000)
    banco.registrar_provento(con, "2025-11-20", "ITSA4", "Dividendo", 7000)      # 92 dias depois: sem base
    banco.registrar_operacao(con, "2025-12-01", "ITSA4", "compra", 10, 1000)
    assert _mapa(dividendos.previstos(con, HOJE)) == {("2026-09", "ITSA4"): 500}


def test_previsao_desdobramento_dentro_dos_60_dias(con):
    banco.registrar_operacao(con, "2025-01-02", "ITSA4", "compra", 100, 1000)
    banco.registrar_operacao(con, "2025-08-20", "ITSA4", "compra", 100, 0)       # 1 virou 2
    banco.registrar_operacao(con, "2025-08-25", "ITSA4", "venda", 150, 500)
    banco.registrar_provento(con, "2025-09-01", "ITSA4", "Dividendo", 5000)      # 200 cotas: 0,25
    assert _mapa(dividendos.previstos(con, HOJE)) == {("2026-09", "ITSA4"): 1250}


def test_sem_ativo_fecha_a_soma(con):
    banco.registrar_operacao(con, "2025-01-02", "BBAS3", "compra", 10, 2000)
    banco.registrar_operacao(con, "2025-01-02", "HGLG11", "compra", 1, 15000, tipo="FII")
    banco.registrar_provento(con, "2026-02-10", "BBAS3", "Dividendo", 500)
    banco.registrar_provento(con, "2026-02-12", None, "Rendimento", 70)
    banco.registrar_provento(con, "2026-03-12", "HGLG11", "Rendimento", 110)
    r = dividendos.recebidos(con)
    assert r[1] == {"data": "2026-02-12", "ticker": None, "tipo": "Rendimento", "tipo_ativo": None, "valor": 70}
    assert sum(x["valor"] for x in r) == 680 == dividendos.ano(con, 2026, hoje=HOJE)["recebido"]
    assert [x["valor"] for x in dividendos.recebidos(con, tipos_ativo=["FII"])] == [110]
    assert [x["valor"] for x in dividendos.recebidos(con, tickers=["BBAS3"])] == [500]
    assert [x["valor"] for x in dividendos.recebidos(con, de="2026-02-12", ate="2026-02-28")] == [70]
    assert dividendos.ultimo_lancado(con) == "2026-03-12"


def test_por_mes(con):
    assert dividendos.ultimo_lancado(con) is None
    assert sum(m["recebido"] + m["previsto"] for m in dividendos.por_mes(con, 2026, hoje=HOJE)) == 0
    banco.registrar_operacao(con, "2025-01-02", "BBAS3", "compra", 10, 2000)
    _eventos(con, "BBAS3", {"2025-08-21": 0.50, "2025-12-10": 0.20, "2026-03-10": 0.10})
    banco.registrar_provento(con, "2025-12-20", "BBAS3", "Dividendo", 200)
    banco.registrar_provento(con, "2026-03-20", "BBAS3", "Dividendo", 100)
    m = dividendos.por_mes(con, 2026, hoje=HOJE)
    assert len(m) == 12 and m[0] == {"mes": "2026-01", "recebido": 0, "previsto": 0}
    assert {x["mes"]: (x["recebido"], x["previsto"]) for x in m if x["recebido"] or x["previsto"]} == {
        "2026-03": (100, 0), "2026-08": (0, 500), "2026-12": (0, 200)}
    # sem ano: do primeiro recebido até o fim da previsão, sem buraco
    tudo = dividendos.por_mes(con, hoje=HOJE)
    assert (tudo[0]["mes"], tudo[-1]["mes"], len(tudo)) == ("2025-12", "2027-05", 18)
    assert sum(x["previsto"] for x in tudo) == 800


def test_ano_seguinte_inteiro(con):
    """Agosto de 2027 usa agosto de 2025: o de 2026 ainda não aconteceu."""
    banco.registrar_operacao(con, "2025-01-02", "BBAS3", "compra", 10, 2000)
    _eventos(con, "BBAS3", {"2025-08-21": 0.50, "2026-03-10": 0.10})
    assert dividendos.ano(con, 2027, hoje=HOJE) == {"recebido": 0, "previsto": 600, "total": 600}
    assert dividendos.ano(con, 2025, hoje=HOJE)["previsto"] == 0


# ---------------------------------------------------------------- resumos da tela Dividendos
def test_resumos_fecham_com_o_ano(con):
    banco.registrar_operacao(con, "2025-01-10", "BBAS3", "compra", 100, 2000)
    banco.registrar_operacao(con, "2025-01-10", "HGLG11", "compra", 10, 15000, tipo="FII")
    con.execute("INSERT INTO inv_eventos_cota VALUES ('BBAS3', '2025-12-10', 'dividendo', 0.4)")
    con.commit()
    banco.registrar_provento(con, "2026-03-10", "BBAS3", "JCP", 1_000)
    banco.registrar_provento(con, "2026-04-10", None, "Dividendo", 5_000)
    banco.registrar_provento(con, "2026-05-10", "HGLG11", "Rendimento", 2_000)
    banco.registrar_provento(con, "2025-05-10", "HGLG11", "Rendimento", 300)
    hoje = "2026-12-22"
    r = dividendos.do_ano(con, 2026, hoje)
    linhas = dividendos.por_ativo(r["recebidos"], r["previstos"])
    assert [(x["ticker"], x["recebido"], x["previsto"], x["total"]) for x in linhas] == [
        ("BBAS3", 1_000, 4_000, 5_000), ("HGLG11", 2_000, 0, 2_000), (None, 5_000, 0, 5_000)]   # sem ativo por último
    assert dividendos.somar(linhas) == dividendos.ano(con, 2026, hoje) == {"recebido": 8_000, "previsto": 4_000, "total": 12_000}
    assert [(x["tipo"], x["valor"], x["qtd"]) for x in dividendos.por_tipo(r["recebidos"])] == [
        ("Dividendo", 5_000, 1), ("Rendimento", 2_000, 1), ("JCP", 1_000, 1)]
    assert [x["ano"] for x in dividendos.por_ano(con, hoje)] == ["2025", "2026", "2027"]
    assert dividendos.por_ano(con, hoje)[1] == {"ano": "2026", **dividendos.ano(con, 2026, hoje)}
    tudo = dividendos.do_ano(con, None, hoje)
    meses = dividendos.por_mes(con, None, hoje)
    assert dividendos.somar(dividendos.por_ativo(**tudo))["total"] == sum(m["recebido"] + m["previsto"] for m in meses)
    assert dividendos.por_ano(con, hoje, tickers=["XXXX3"]) == []
