"""O que não pode ser gravado na carteira (site e Telegram), código do ativo, quantidades com fração e datas antigas."""

import time

import pytest

from cerebro.investimentos import banco, carteira, cotacoes, dividendos, evolucao
from cerebro.telegram import cmd_investimentos as cmd
from comum import pessoal_db
from comum.dinheiro import centavos, quantidade, quantidade_br

HOJE = "2026-12-22"


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    monkeypatch.setattr(banco, "agora", lambda: f"{HOJE}T12:00:00-03:00")
    c = pessoal_db.conectar()
    banco.criar_tabelas(c)
    yield c
    c.close()


def _op(con, data, operacao, q, preco=2_000, ticker="ALFA3", **k):
    return banco.registrar_operacao(con, data, ticker, operacao, q, preco, **k)


def _recusa(campo, trecho, f, *a, **k):
    with pytest.raises(banco.ErroCampo) as e:
        f(*a, **k)
    assert e.value.campo == campo and trecho in str(e.value), (e.value.campo, str(e.value))


# ---------------------------------------------------------------- vendas
def test_venda_maior_que_a_posicao_do_dia(con):
    _op(con, "2026-01-05", "compra", 10)
    _op(con, "2026-03-05", "compra", 5)
    _recusa("quantidade", "você tinha 10 cotas de ALFA3 em 05/02/2026", _op, con, "2026-02-05", "venda", 12)
    _recusa("quantidade", "você não tinha ALFA3 em 04/01/2026", _op, con, "2026-01-04", "venda", 1)
    _recusa("quantidade", "você não tinha NADA3", _op, con, "2026-02-05", "venda", 1, ticker="NADA3")
    assert len(banco.operacoes(con)) == 2
    assert not con.execute("SELECT 1 FROM inv_ativos WHERE ticker = 'NADA3'").fetchone()
    assert _op(con, "2026-01-05", "venda", 10)              # no mesmo dia da compra pode


def test_venda_que_deixaria_uma_data_seguinte_negativa(con):
    _op(con, "2026-01-05", "compra", 10)
    _op(con, "2026-03-05", "venda", 8)
    _recusa("quantidade", "no máximo 2 cotas", _op, con, "2026-02-05", "venda", 5)
    assert _op(con, "2026-02-05", "venda", 2)
    _recusa("quantidade", "já foram vendidas depois", _op, con, "2026-02-05", "venda", 1)


def test_importacao_aceita_venda_sem_compra(con):
    assert _op(con, "2026-02-05", "venda", 3, chave="b3|1", origem="b3")
    assert _op(con, "1989-02-05", "compra", 3, chave="b3|2", origem="b3")


# ---------------------------------------------------------------- limites
@pytest.mark.parametrize("campo,trecho,muda", [
    ("data", "1990", {"data": "1989-12-31"}), ("data", "futuro", {"data": "2026-12-23"}),
    ("data", "não existe", {"data": "2026-02-30"}), ("taxas", "negativas", {"taxas": -1}),
    ("taxas", "limite", {"taxas": 10**12}), ("preco", "limite", {"preco": 10**12}), ("preco", "negativo", {"preco": -1}),
    ("quantidade", "limite", {"q": 1e12}), ("quantidade", "limite", {"q": 1e8, "preco": 10**6}),
    ("quantidade", "maior que zero", {"q": 0}), ("ticker", "código", {"ticker": " "})])
def test_operacao_recusada(con, campo, trecho, muda):
    certo = {"data": HOJE, "q": 1, "preco": 100}
    k = {**certo, **muda}
    _recusa(campo, trecho, _op, con, k.pop("data"), "compra", k.pop("q"), k.pop("preco"), **k)
    assert not banco.operacoes(con)


@pytest.mark.parametrize("campo,trecho,muda", [
    ("data", "1990", {"data": "1980-01-01"}), ("data", "futuro", {"data": "2027-01-01"}),
    ("valor", "maior que zero", {"valor": 0}), ("valor", "limite", {"valor": 10**12})])
def test_provento_recusado(con, campo, trecho, muda):
    k = {"data": HOJE, "ticker": "ALFA3", "tipo": "JCP", "valor": 100, **muda}
    _recusa(campo, trecho, banco.registrar_provento, con, **k)
    assert not banco.proventos(con)


def test_valor_da_renda_fixa(con):
    for ruim in (0, -5, 10**12):
        _recusa("valor", "", cotacoes.definir_manual, con, "CDB", ruim)


def test_telegram_mostra_o_motivo(con):
    assert "você não tinha ALFA3" in cmd.texto_venda(["ALFA3", "5", "10"])
    cmd.texto_compra(["ALFA3", "2", "10"])
    assert "você tinha 2 cotas de ALFA3" in cmd.texto_venda(["ALFA3", "5", "10"])
    assert "grande demais" in cmd.texto_compra(["ALFA3", "9" * 400, "10"])
    assert "limite" in cmd.texto_compra(["ALFA3", "1", "9999999999"])
    resposta = cmd.texto_provento(["ALFA3", "9" * 400])
    assert "alto demais" in resposta and ".." not in resposta
    assert "maior que zero" in cmd.texto_provento(["ALFA3", "-3"])
    assert "maior que zero" in cmd.texto_compra(["ALFA3", "0", "10"])
    assert len(banco.operacoes(con)) == 1


# ---------------------------------------------------------------- código do ativo
def test_provento_de_ativo_com_nome_comprido(con):
    _op(con, "2026-01-05", "compra", 1, ticker="Tesouro IPCA 2035", tipo="Renda fixa")
    banco.registrar_provento(con, HOJE, "tesouro  ipca 2035", "Rendimento", 500)
    banco.registrar_provento(con, HOJE, "Tesouro Selic 2031", "Rendimento", 500)
    banco.registrar_provento(con, HOJE, "bbas3f", "Dividendo", 500)
    assert {r["ticker"] for r in banco.proventos(con)} == {"TESOURO IPCA 2035", "TESOURO SELIC 2031", "BBAS3"}
    assert dividendos.recebidos(con, tickers=["TESOURO IPCA 2035"])[0]["tipo_ativo"] == "Renda fixa"


def test_telegram_ativo_com_nome_comprido(con):
    _op(con, "2026-01-05", "compra", 2, ticker="Tesouro IPCA 2035", tipo="Renda fixa")
    assert "Rendimento de TESOURO IPCA 2035" in cmd.texto_provento(["tesouro", "ipca", "2035", "5,00", "rendimento"])
    r = cmd.texto_venda(["Tesouro", "IPCA", "2035", "0,5", "30"])
    assert "TESOURO IPCA 2035" in r and "Posição: 1,5 cotas" in r


# ---------------------------------------------------------------- números digitados
def test_quantidade_ate_oito_casas():
    for texto, q in {"10": 10, "0,12345678": 0.12345678, "1.234,5": 1234.5, "0.125": 0.125, "1.234": 1234, "0,5": 0.5}.items():
        assert quantidade(texto) == q, texto
    for ruim in ("0,123456789", "abc", "", "1,2,3", "9" * 400):
        with pytest.raises(ValueError):
            quantidade(ruim)
    assert [quantidade_br(q) for q in (10, 0.12345678, 1234567.5, 0.5)] == ["10", "0,12345678", "1.234.567,5", "0,5"]


def test_erros_de_numero_em_portugues():
    for ruim in ("abc", "", "1,2,3", "9" * 400):
        for ler in (centavos, quantidade):
            with pytest.raises(ValueError) as e:
                ler(ruim)
            assert not any(x in str(e.value) for x in ("inválido", "could", "float", "infinity")), e.value


def test_fracoes_fecham_nos_totais(con):
    _op(con, "2026-01-05", "compra", 0.12345678, 300_000, ticker="TESOURO X", tipo="Renda fixa", taxas=7)
    _op(con, "2026-01-06", "compra", 0.3, 310_000, ticker="TESOURO X", tipo="Renda fixa")
    _op(con, "2026-01-07", "venda", 0.12345678, 320_000, ticker="TESOURO X")
    p = carteira.calcular(con)[0]
    assert p.quantidade == 0.3
    comprado, vendido = 37_037 + 7 + 93_000, 39_506
    assert p.custo + (vendido - p.lucro_realizado) == comprado         # nada some nem aparece
    assert carteira.totais([p])["investido"] == p.custo
    assert evolucao.serie(con)[-1]["valor"] == p.valor_atual
    _op(con, "2026-01-08", "venda", 0.3, 320_000, ticker="TESOURO X")
    assert not carteira.calcular(con)
    assert "0,12345678 TESTE3" in cmd.texto_compra(["TESTE3", "0,12345678", "10"])


# ---------------------------------------------------------------- data antiga já gravada
@pytest.mark.parametrize("velha", ["0001-01-01", "0202-05-03", "1700-01-01"])
def test_data_muito_antiga_nao_trava(con, velha):
    for n in range(20):
        _op(con, "2025-01-05", "compra", 10, ticker=f"AB{chr(65 + n)}X3")
    con.execute("UPDATE inv_operacoes SET data = ? WHERE id = 1", (velha,))
    con.execute("INSERT INTO inv_proventos (data, ticker, tipo, valor, criado_em) VALUES (?, 'ABAX3', 'JCP', 700, '')", (velha,))
    con.commit()
    comeco = time.perf_counter()
    s = evolucao.serie(con)
    assert s[-1]["colocado"] == carteira.totais(carteira.calcular(con))["investido"]
    assert s[0]["data"] == banco.DATA_MINIMA
    evolucao.rendimento(con, "2026-01-01", HOJE)
    anos = dividendos.por_ano(con, HOJE)
    assert sum(a["recebido"] for a in anos) == 700 and len(anos) < 50
    assert sum(m["recebido"] for m in dividendos.por_mes(con, None, HOJE)) == 700
    r = dividendos.do_ano(con, 1990, HOJE)
    assert sum(x["valor"] for x in r["recebidos"]) == 700
    assert time.perf_counter() - comeco < 3


# ---------------------------------------------------------------- aviso dispensado
def test_dispensar_desdobramento(con):
    _op(con, "2026-01-05", "compra", 10)
    for dia, fator in (("2026-02-02", 2), ("2026-06-02", 3), ("2026-08-02", 0.1)):
        con.execute("INSERT INTO inv_eventos_cota VALUES ('ALFA3', ?, 'desdobramento', ?)", (dia, fator))
    con.commit()
    dias = lambda: [d["data"] for d in carteira.desdobramentos_pendentes(con)]         # noqa: E731
    assert dias() == ["2026-02-02", "2026-06-02", "2026-08-02"]
    banco.dispensar_desdobramento(con, "ALFA3", "2026-02-02")
    banco.dispensar_desdobramento(con, "ALFA3", "2026-02-02")
    assert dias() == ["2026-06-02", "2026-08-02"]
    banco.dispensar_desdobramento(con, "ALFA3", "2026-08-02")
    assert dias() == ["2026-06-02"]


# ---------------------------------------------------------------- código colado com o nome da empresa
@pytest.mark.parametrize("escrito, tipo, codigo", [
    ("BBAS3 - BANCO DO BRASIL S/A", "", "BBAS3"), ("bbas3f - Banco do Brasil", "Ações", "BBAS3"), ("B3SA3 – B3 S.A.", "", "B3SA3"),
    ("M1TA34 - META", "", "M1TA34"), ("TESOURO IPCA+ 2035 - NTN-B", "", "TESOURO IPCA+ 2035 - NTN-B"),
    ("CDB108 - BANCO ALFA", "", "CDB108 - BANCO ALFA"), ("CDB13 - BANCO ALFA", "", "CDB13 - BANCO ALFA"), ("LCI - BANCO ALFA", "", "LCI - BANCO ALFA"),
    ("BBAS3 - LETRA", "Renda fixa", "BBAS3 - LETRA"), ("BANCO DO BRASIL", "", "BANCO DO BRASIL")])
def test_codigo_com_o_nome_da_empresa(escrito, tipo, codigo):
    assert banco.limpar_codigo(escrito, tipo) == codigo


def test_codigo_colado_da_b3_entra_como_acao(con):
    _op(con, "2026-01-05", "compra", 10, 2_500, ticker="BBAS3")
    _op(con, "2026-01-06", "compra", 5, 2_600, ticker="BBAS3 - BANCO DO BRASIL S/A")
    (p,) = carteira.calcular(con)
    assert (p.ticker, p.quantidade, p.tipo) == ("BBAS3", 15, "Ações")
