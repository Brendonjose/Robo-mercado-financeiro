"""Análise da carteira: o que falta, o que passou do limite, o que piorou e a estratégia."""

import pytest

from cerebro.investimentos import banco, cotacoes
from cerebro.longo_prazo import analise
from cerebro.longo_prazo.selo import carregar_limites
from comum import pessoal_db

HOJE = "2026-06-10"
LIMITES = carregar_limites()


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    monkeypatch.setattr(banco, "agora", lambda: f"{HOJE}T12:00:00-03:00")
    c = pessoal_db.conectar()
    banco.criar_tabelas(c)
    yield c
    c.close()


def _tem(con, ticker, reais, tipo="Ações", cotado=True):
    banco.registrar_operacao(con, "2026-01-10", ticker, "compra", 1, reais * 100, tipo=tipo)
    if cotado:
        cotacoes.definir_manual(con, ticker, reais * 100, HOJE)


def _item(situacao="passou", valor="2 vezes o EBITDA"):
    return {"chave": "divida", "nome": "Dívida", "valor": valor, "limite": "no máximo 3 vezes o EBITDA",
            "situacao": situacao, "essencial": True, "porque": ""}


def _selo(ticker, setor="Alimentos", nivel="aprovada", tipo="comum", itens=(), alertas=(), nota=0.9):
    return {"ticker": ticker, "nome": ticker, "tipo": tipo, "setor": setor, "data": HOJE, "nivel": nivel,
            "nota": nota, "itens": list(itens), "alertas": list(alertas), "indicadores": {}}


def _analisar(con, selos=(), **k):
    r = analise.analisar(con, list(selos), LIMITES, HOJE, **k)
    for grupo in ("falta", "passou", "piorou"):
        assert all(set(i) == {"titulo", "texto", "numeros"} for i in r[grupo])
    textos = [t for g in ("falta", "passou", "piorou") for i in r[g] for t in (i["titulo"], i["texto"])]
    textos += r["estrategia"]
    # vale para todos os casos deste arquivo (test_nenhum_texto_manda_vender junta os piores)
    assert not [t for t in textos if "venda" in t.lower() or "vender" in t.lower()]
    assert not [t for t in textos if "R$" in t]
    return r


def _titulos(itens):
    return " | ".join(i["titulo"] for i in itens)


def test_ativo_16_por_cento_passou_e_15_nao(con):
    _tem(con, "AAAA3", 160)
    _tem(con, "BBBB3", 150)
    _tem(con, "TESOURO IPCA+ 2035", 690, "Renda fixa")
    r = _analisar(con)
    assert len(r["passou"]) == 1 and "AAAA3" in r["passou"][0]["titulo"]
    assert "reveja esta posição" in r["passou"][0]["texto"].lower()
    assert r["passou"][0]["numeros"] == {"parte": 0.16, "limite": 0.15}
    assert r["por_ativo"] == {"TESOURO IPCA+ 2035": 0.69, "AAAA3": 0.16, "BBBB3": 0.15}
    assert any("AAAA3" in e and "próximos aportes" in e for e in r["estrategia"])


def test_setor_31_por_cento(con):
    for t, v in (("AAAA3", 110), ("BBBB3", 100), ("CCCC3", 100), ("DDDD3", 150), ("EEEE3", 150)):
        _tem(con, t, v)
    _tem(con, "TESOURO IPCA+ 2035", 390, "Renda fixa")
    selos = [_selo("AAAA3", "Energia Elétrica"), _selo("BBBB3", "Emp. Adm. Part. - Energia Elétrica"),
             _selo("CCCC3", "Energia Elétrica"), _selo("DDDD3", "Bancos", tipo="financeira"),
             _selo("EEEE3", "Bancos", tipo="financeira")]
    r = _analisar(con, selos)
    assert r["por_setor"] == {"Renda fixa": 0.39, "Energia Elétrica": 0.31, "Bancos": 0.30}
    assert len(r["passou"]) == 1 and "Energia Elétrica" in r["passou"][0]["titulo"]


def test_fiis_sao_um_setor_so(con):
    for t in ("FUNA11", "FUNB11", "FUNC11"):
        _tem(con, t, 110, "FII")
    _tem(con, "TESOURO IPCA+ 2035", 670, "Renda fixa")
    r = _analisar(con, [_selo("FUNA11", "Logística", tipo="fii")])
    assert r["por_setor"]["Fundos imobiliários"] == 0.33
    assert "Fundos imobiliários" in _titulos(r["passou"])


def test_sem_setor_aparece_e_nunca_passa_do_limite(con):
    for i in range(7):
        _tem(con, f"AAA{'ABCDEFG'[i]}3", 100)
    _tem(con, "TESOURO IPCA+ 2035", 300, "Renda fixa")
    r = _analisar(con, [_selo("AAAA3", None), _selo("AAAB3", "Emp. Adm. Part. - Sem Setor Principal")])
    assert r["por_setor"]["Sem setor"] == 0.7
    assert r["passou"] == []
    assert any("sem setor conhecido" in i["texto"] for i in r["falta"])


def test_renda_fixa_sem_limite_mas_no_total(con):
    _tem(con, "TESOURO IPCA+ 2035", 900, "Renda fixa")
    _tem(con, "AAAA3", 100)
    r = _analisar(con)
    assert r["passou"] == []
    assert r["por_ativo"]["AAAA3"] == 0.10


def test_falta_tipo_setor_e_metas(con):
    _tem(con, "AAAA3", 100)
    con.execute("INSERT INTO inv_eventos_cota (ticker, data, tipo, valor) VALUES ('AAAA3', '2026-05-01', 'dividendo', 7.2)")
    r = _analisar(con, [_selo("AAAA3")])
    t = _titulos(r["falta"])
    assert "Dividendos" in t and "fundo imobiliário" in t and "Setores" in t and "ação" not in t
    div = next(i for i in r["falta"] if "Dividendos" in i["titulo"])
    assert div["numeros"] == pytest.approx({"atual": 0.006, "meta": 0.008, "falta": 0.002})
    assert "0,6%" in div["texto"] and "0,8%" in div["texto"]
    assert len(r["falta"]) <= 5


@pytest.mark.parametrize("setor", ["Bancos", "Emp. Adm. Part. - Energia Elétrica", "Saneamento, Serv. Água e Gás",
                                   "Seguradoras e Corretoras"])
def test_um_setor_classico_basta(con, setor):
    _tem(con, "AAAA3", 100)
    _tem(con, "FUND11", 100, "FII")
    r = _analisar(con, [_selo("AAAA3", setor)])
    assert r["falta"] == []


def test_crescimento_abaixo_da_meta(con):
    banco.registrar_operacao(con, "2025-01-10", "AAAA3", "compra", 100, 1000)
    con.executemany("INSERT INTO inv_precos_dia VALUES ('AAAA3', ?, ?)", [("2025-01-10", 10.0), (HOJE, 10.5)])
    con.commit()
    r = _analisar(con)
    item = next(i for i in r["falta"] if "Crescimento" in i["titulo"])
    assert item["numeros"] == pytest.approx({"atual": 0.05, "meta": 0.08, "falta": 0.03})
    assert len(r["falta"]) <= 5


def test_carteira_vazia(con):
    r = _analisar(con)
    assert (r["passou"], r["piorou"], r["por_ativo"], r["por_setor"]) == ([], [], {}, {})
    assert "ação" in _titulos(r["falta"]) and r["estrategia"]


def test_so_renda_fixa(con):
    _tem(con, "TESOURO IPCA+ 2035", 900, "Renda fixa")
    r = _analisar(con)
    assert r["passou"] == [] and r["por_setor"] == {"Renda fixa": 1.0}
    assert len(r["falta"]) == 3


def test_ativo_sem_cotacao(con):
    _tem(con, "AAAA3", 100, cotado=False)
    r = _analisar(con)
    assert r["por_ativo"] == {"AAAA3": 1.0}         # vale o custo


def test_carteira_que_vale_zero_nao_quebra(con):
    _tem(con, "AAAA3", 0, cotado=False)
    assert _analisar(con)["passou"] == []


def test_piorou_traz_motivo(con):
    _tem(con, "AAAA3", 100)
    antes = [_selo("AAAA3", itens=[_item()]), _selo("ZZZZ3")]
    agora = [_selo("AAAA3", nivel="atencao", itens=[_item("reprovou", "6 vezes o EBITDA")], nota=0.5,
                   alertas=["Dívida acima de 5 vezes o EBITDA"]), _selo("ZZZZ3", nivel="fora")]
    r = _analisar(con, agora, selos_antes=antes)
    assert len(r["piorou"]) == 1                    # ZZZZ3 não está na carteira
    item = r["piorou"][0]
    assert "AAAA3" in item["titulo"]
    assert "6 vezes o EBITDA" in item["texto"] and "Dívida acima de 5 vezes" in item["texto"]
    assert item["numeros"] == {"nivel_antes": "aprovada", "nivel": "atencao", "nota_antes": 0.9, "nota": 0.5}
    assert any("AAAA3" in e for e in r["estrategia"])


@pytest.mark.parametrize("antes, agora, piorou", [
    ("quase", "aprovada", False), ("quase", "quase", False), ("aprovada", "quase", True),
    ("aprovada", "sem_dados", True), ("fora", "sem_dados", False), ("sem_dados", "fora", False)])
def test_o_que_conta_como_pior(con, antes, agora, piorou):
    _tem(con, "AAAA3", 100)
    r = _analisar(con, [_selo("AAAA3", nivel=agora)], selos_antes=[_selo("AAAA3", nivel=antes)])
    assert bool(r["piorou"]) is piorou
    if agora == "sem_dados" and piorou:
        assert "não dá para avaliar" in r["piorou"][0]["texto"]


def test_sem_selos_de_antes_nao_inventa_piora(con):
    _tem(con, "AAAA3", 100)
    assert _analisar(con, [_selo("AAAA3", nivel="fora")])["piorou"] == []


def test_nenhum_texto_manda_vender(con):
    _tem(con, "AAAA3", 500)
    _tem(con, "BBBB3", 400)
    con.execute("INSERT INTO inv_eventos_cota (ticker, data, tipo, valor) VALUES ('AAAA3', '2026-05-01', 'dividendo', 1)")
    r = _analisar(con, [_selo("AAAA3", nivel="fora"), _selo("BBBB3", nivel="sem_dados")],
                  selos_antes=[_selo("AAAA3"), _selo("BBBB3")])       # _analisar confere os textos
    assert all(r[g] for g in ("falta", "passou", "piorou", "estrategia"))
