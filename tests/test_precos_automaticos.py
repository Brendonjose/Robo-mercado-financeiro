"""Preço automático da carteira: busca depois de importar, a cada minuto com a bolsa aberta, uma por vez."""

import logging
import threading
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import pytest

from cerebro.investimentos import banco as inv, carteira, cotacoes
from cerebro.web.rotas import dados
from tests.conftest import AtualizadorDeTeste, linhas_encerradas
from tests.test_investimentos_importar import planilha_sintetica
from tests.test_web import HOJE, _texto, con, site  # noqa: F401  (fixtures)

RF = "CDB INVENTADO"


class Yahoo:
    """Busca inventada: conta os pedidos; com `segurar`, só responde depois de `soltar`."""

    def __init__(self, preco=30.0, dia=HOJE.isoformat(), segurar=False):
        self.pedidos, self.preco, self.dia, self.livre, self.comecou = [], preco, dia, threading.Event(), threading.Event()
        if not segurar:
            self.livre.set()

    def __call__(self, tickers):
        self.pedidos.append(list(tickers))
        self.comecou.set()
        assert self.livre.wait(10)
        if self.preco is None:
            raise OSError("Yahoo fora do ar")
        return {t: (self.dia, self.preco) for t in tickers}


@pytest.fixture
def yahoo(monkeypatch):
    y = Yahoo()
    monkeypatch.setattr(cotacoes, "buscar_yahoo", y)
    yield y
    y.livre.set()                           # quem espera as buscas acabarem é o conftest


@pytest.fixture
def relogio(monkeypatch):
    """Os segundos do atualizador, para passar um minuto sem esperar."""
    agora = [1000.0]
    monkeypatch.setattr(cotacoes.atualizador, "_segundos", lambda: agora[0])
    return agora


def _hora(monkeypatch, texto):
    monkeypatch.setattr(inv, "agora", lambda: texto)


def _comprar(con, ticker="ALFA3", qtd=100, preco=2000, **extra):  # noqa: F811
    inv.registrar_operacao(con, "2026-01-05", ticker, "compra", qtd, preco, **extra)


def _posicao(resposta, ticker="ALFA3"):
    return next(p for p in resposta["posicoes"] if p["ticker"] == ticker)


def _botao(site):  # noqa: F811
    r = site.post("/investimentos/cotacoes", follow_redirects=False)
    return parse_qs(urlsplit(r.headers["location"]).query)["aviso"][0]


def _guardar(con, ticker, data, preco_em=None, preco=2500, fonte="yahoo"):  # noqa: F811
    con.execute("INSERT OR REPLACE INTO inv_cotacoes (ticker, data, preco, fonte, preco_em) VALUES (?, ?, ?, ?, ?)",
                (ticker, data, preco, fonte, preco_em))
    con.commit()


def _textos(con):  # noqa: F811
    return dados.textos_precos(con, carteira.calcular(con), HOJE)


def _importar(site, tmp_path):  # noqa: F811
    planilha_sintetica(tmp_path / "plan.xlsx")
    with open(tmp_path / "plan.xlsx", "rb") as f:
        return site.post("/investimentos/importar/planilha", files={"arquivo": ("plan.xlsx", f)}, follow_redirects=False)


# ---------------------------------------------------------------- horário
@pytest.mark.parametrize("momento, aberta", [
    ("2026-12-22T09:59:59-03:00", False), ("2026-12-22T10:00:00-03:00", True), ("2026-12-22T18:30:00-03:00", True),
    ("2026-12-22T18:31:00-03:00", False), ("2026-12-22T13:00:00+00:00", True), ("2026-12-22T12:59:00+00:00", False),
    ("2026-12-26T12:00:00-03:00", False), ("2026-12-24T12:00:00-03:00", False), ("2026-12-25T12:00:00-03:00", False)])
def test_horario_da_bolsa(momento, aberta):
    assert cotacoes.bolsa_aberta(datetime.fromisoformat(momento)) is aberta


# ---------------------------------------------------------------- depois de importar
def test_importar_busca_preco_e_nao_espera(site, con, yahoo, tmp_path, monkeypatch):  # noqa: F811
    _hora(monkeypatch, "2026-12-26T21:00:00-03:00")         # bolsa fechada: depois de importar busca do mesmo jeito
    yahoo.livre.clear()
    r = _importar(site, tmp_path)
    assert r.status_code == 303 and "erro" not in r.headers["location"]       # respondeu com o Yahoo parado
    assert yahoo.comecou.wait(5)
    d = site.get("/dados/precos").json()
    assert d["buscando"] and not d["aberta"] and _posicao(d)["preco"] is None
    yahoo.livre.set()
    assert cotacoes.atualizador.esperar(10)
    d = site.get("/dados/precos").json()
    assert not d["buscando"] and _posicao(d)["preco"] == 3000 and len(yahoo.pedidos) == 1


def test_importar_durante_outra_busca_nao_perde_o_ativo_novo(site, con, yahoo, relogio, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cotacoes, "INTERVALO", 60)
    esperas = []
    monkeypatch.setattr(cotacoes.atualizador, "_dormir", lambda s: (esperas.append(s), relogio.__setitem__(0, relogio[0] + s)))
    _comprar(con, "GAMA3")
    yahoo.livre.clear()
    cotacoes.atualizador.pedir()
    assert yahoo.comecou.wait(5)
    _importar(site, tmp_path)
    yahoo.livre.set()
    assert cotacoes.atualizador.esperar(10)
    assert "ALFA3" not in yahoo.pedidos[0] and "ALFA3" in yahoo.pedidos[1] and len(yahoo.pedidos) == 2
    assert sum(esperas) >= 60                               # respeitou o minuto


def test_importar_com_yahoo_fora_so_anota(site, con, yahoo, tmp_path, caplog):  # noqa: F811
    yahoo.preco = None
    with caplog.at_level(logging.ERROR):
        assert _importar(site, tmp_path).status_code == 303
        assert cotacoes.atualizador.esperar(10)
    assert "preços" in caplog.text.lower()
    assert site.get("/investimentos").status_code == 200


def test_arquivo_sem_nada_nao_busca(site, yahoo):  # noqa: F811
    site.post("/investimentos/importar/planilha", files={"arquivo": ("x.xlsx", b"nada")}, follow_redirects=False)
    assert cotacoes.atualizador.esperar(5) and not yahoo.pedidos


# ---------------------------------------------------------------- a cada minuto
def test_dois_pedidos_no_mesmo_minuto_uma_busca(site, con, yahoo, relogio):  # noqa: F811
    _comprar(con)
    for _ in range(2):
        d = site.get("/dados/precos").json()
        assert d["aberta"] and _posicao(d)["preco"] == 3000
    assert len(yahoo.pedidos) == 1
    relogio[0] += 59
    site.get("/dados/precos")
    assert len(yahoo.pedidos) == 1
    relogio[0] += 1
    yahoo.preco = 31.0
    assert _posicao(site.get("/dados/precos").json())["preco"] == 3100
    assert len(yahoo.pedidos) == 2


def test_pedidos_ao_mesmo_tempo_uma_busca(site, con, yahoo, relogio, monkeypatch):  # noqa: F811
    _comprar(con)
    yahoo.livre.clear()
    saidas, chegaram, pedir = [], threading.Semaphore(0), cotacoes.atualizador.pedir
    monkeypatch.setattr(cotacoes.atualizador, "pedir", lambda: (pedir(), chegaram.release())[0])
    linhas = [threading.Thread(target=lambda: saidas.append(site.get("/dados/precos").json())) for _ in range(6)]
    [x.start() for x in linhas]
    assert all(chegaram.acquire(timeout=5) for _ in linhas) and yahoo.comecou.wait(5)
    relogio[0] += 120                       # passou do minuto, mas a primeira ainda não acabou
    pedir()
    yahoo.livre.set()
    [x.join(10) for x in linhas]
    assert [_posicao(d)["preco"] for d in saidas] == [3000] * 6 and len(yahoo.pedidos) == 1


def test_busca_marcada_nao_passa_para_o_teste_seguinte(con, yahoo):  # noqa: F811
    """Duas importações no mesmo minuto deixam a segunda busca marcada, dormindo."""
    _comprar(con)
    atualizador = AtualizadorDeTeste()
    with linhas_encerradas(atualizador.acabou):
        atualizador.garantir()
        assert atualizador.esperar(10) and len(yahoo.pedidos) == 1
        atualizador.garantir()
        assert atualizador.buscando
    assert len(yahoo.pedidos) == 1


def test_linha_que_nao_acaba_reprova_o_teste():
    livre = threading.Event()
    linha = threading.Thread(target=livre.wait, name="esquecida", daemon=True)
    with pytest.raises(AssertionError, match="esquecida"), linhas_encerradas(threading.Event(), .05):
        linha.start()
    livre.set()


def test_yahoo_lento_responde_com_o_que_tem(site, con, yahoo, monkeypatch):  # noqa: F811
    monkeypatch.setattr(dados, "ESPERA_PRECOS", .05)
    _comprar(con)
    yahoo.livre.clear()
    d = site.get("/dados/precos").json()
    assert d["buscando"] and _posicao(d)["preco"] is None and _posicao(d)["valor"] == 200_000


def test_botao_e_pagina_dividem_a_mesma_busca(site, con, yahoo, relogio):  # noqa: F811
    _comprar(con)
    site.get("/dados/precos")
    aviso = _botao(site)
    assert len(yahoo.pedidos) == 1 and "atualizados" not in aviso
    assert "há menos de um minuto" in aviso and "Preços de 22/12/2026 às 12:00" in aviso
    relogio[0] += 60
    assert "Preços atualizados: 1." in _botao(site) and len(yahoo.pedidos) == 2


def test_botao_com_busca_em_andamento_avisa(site, con, yahoo):  # noqa: F811
    _comprar(con)
    yahoo.livre.clear()
    cotacoes.atualizador.pedir()
    assert yahoo.comecou.wait(5)
    aviso = _botao(site)                    # não espera o Yahoo, que está parado
    assert "em andamento" in aviso and "atualizados" not in aviso and len(yahoo.pedidos) == 1


def test_botao_logo_depois_de_busca_que_falhou(site, con, yahoo, relogio):  # noqa: F811
    _comprar(con)
    yahoo.preco = None
    site.get("/dados/precos")
    r = site.post("/investimentos/cotacoes", follow_redirects=False)
    assert "erro=1" in r.headers["location"] and "atualizados" not in r.headers["location"]


def test_bolsa_fechada_nao_busca(site, con, yahoo, monkeypatch):  # noqa: F811
    _comprar(con)
    for hora in ("2026-12-22T09:00:00-03:00", "2026-12-22T20:00:00-03:00", "2026-12-26T12:00:00-03:00"):
        _hora(monkeypatch, hora)
        assert site.get("/dados/precos").json()["aberta"] is False
    assert not yahoo.pedidos


def test_feriado_nao_busca(site, con, yahoo, monkeypatch):  # noqa: F811
    _comprar(con)
    _hora(monkeypatch, "2026-12-25T12:00:00-03:00")         # sexta-feira
    assert site.get("/dados/precos").json()["aberta"] is False
    assert not yahoo.pedidos


# ---------------------------------------------------------------- o que a resposta traz
def test_yahoo_fora_devolve_ultimo_preco_e_data(site, con, yahoo, relogio, monkeypatch):  # noqa: F811
    _comprar(con)
    _hora(monkeypatch, "2026-12-21T15:07:00-03:00")
    yahoo.dia = "2026-12-21"
    site.get("/dados/precos")
    _hora(monkeypatch, "2026-12-22T12:00:00-03:00")
    for preco, resposta in ((None, None), (30.0, {})):      # erro de rede; resposta vazia
        relogio[0] += 60
        yahoo.preco = preco
        if resposta is not None:
            monkeypatch.setattr(cotacoes, "buscar_yahoo", lambda t: {})
        d = site.get("/dados/precos").json()
        p = _posicao(d)
        assert (p["preco"], p["data"], d["atualizado_em"]) == (3000, "2026-12-21", "2026-12-21T15:07:00-03:00")
        assert "21/12/2026 às 15:07" in d["nota_curta"]


def test_renda_fixa_manual_intacta(site, con, yahoo):  # noqa: F811
    _comprar(con)
    _comprar(con, RF, 1, 100_000, tipo="Renda fixa")
    cotacoes.definir_manual(con, RF, 110_000, "2026-12-01")
    d = site.get("/dados/precos").json()
    assert yahoo.pedidos == [["ALFA3"]]
    assert (_posicao(d, RF)["preco"], _posicao(d, RF)["data"]) == (110_000, "2026-12-01")
    assert dict(con.execute("SELECT fonte, data FROM inv_cotacoes WHERE ticker = ?", (RF,)).fetchone()) == {
        "fonte": "manual", "data": "2026-12-01"}


def test_numeros_iguais_aos_da_carteira(site, con, yahoo):  # noqa: F811
    _comprar(con)
    _comprar(con, "BETA11", 10, 9000, tipo="FII")
    d = site.get("/dados/precos").json()
    posicoes = carteira.calcular(con)
    t = carteira.totais(posicoes)
    assert {k: d["patrimonio"][k] for k in ("valor", "investido", "resultado", "resultado_pct")} == {
        "valor": t["valor_atual"], "investido": t["investido"], "resultado": t["resultado"], "resultado_pct": t["resultado_pct"]}
    assert d["patrimonio"]["rendeu_ano"] is not None
    assert d["por_tipo"] == {"Ações": 300_000, "FII": 30_000}
    p = _posicao(d, "BETA11")
    assert (p["valor"], p["resultado"], p["data"]) == (30_000, -60_000, HOJE.isoformat())
    assert round(sum(x["parte"] for x in d["posicoes"])) == 100


def test_carteira_vazia_ou_so_renda_fixa(site, con, yahoo):  # noqa: F811
    d = site.get("/dados/precos").json()
    assert d["posicoes"] == [] and d["atualizado_em"] == "" and d["patrimonio"]["valor"] == 0
    _comprar(con, RF, 1, 100_000, tipo="Renda fixa")
    d = site.get("/dados/precos").json()
    assert d["patrimonio"]["valor"] == 100_000 and d["atualizado_em"] == "" and not yahoo.pedidos


def test_telas_dizem_o_atraso(site, con, yahoo):  # noqa: F811
    _comprar(con)
    for url in ("/", "/investimentos"):
        assert "Ainda sem preço da bolsa" in _texto(site.get(url).text)
    site.get("/dados/precos")
    for url in ("/", "/investimentos"):
        assert "Preços de 22/12/2026 às 12:00, com atraso de 15 minutos" in _texto(site.get(url).text)


def test_preco_mais_antigo_nao_troca_o_novo(con):  # noqa: F811
    _comprar(con)
    em = "2026-12-22T11:00:00-03:00"
    _guardar(con, "ALFA3", "2026-12-22", em)
    assert cotacoes.atualizar_cotacoes(con, lambda ts: {"ALFA3": ("2026-12-21", 19.0)}) == {"ok": [], "falhou": ["ALFA3"]}
    c = con.execute("SELECT * FROM inv_cotacoes").fetchone()
    assert (c["preco"], c["data"], c["preco_em"]) == (2500, "2026-12-22", em)
    assert c["erro"] and c["tentativa_em"] == inv.agora()
    # o digitado à mão segue a regra de sempre: o preço da bolsa entra no lugar
    cotacoes.definir_manual(con, "ALFA3", 2600, "2026-12-22")
    assert con.execute("SELECT preco_em FROM inv_cotacoes").fetchone()[0] is None
    assert cotacoes.atualizar_cotacoes(con, lambda ts: {"ALFA3": ("2026-12-21", 19.0)})["ok"] == ["ALFA3"]
    assert con.execute("SELECT preco FROM inv_cotacoes").fetchone()[0] == 1900


# ---------------------------------------------------------------- uns com preço novo, outros não
def test_falha_em_parte_diz_quem_ficou_atrasado(site, con, yahoo, relogio, monkeypatch):  # noqa: F811
    _comprar(con)
    _comprar(con, "BETA11", 1, 9000, tipo="FII")
    _hora(monkeypatch, "2026-12-22T11:40:00-03:00")
    site.get("/dados/precos")
    monkeypatch.setattr(cotacoes, "buscar_yahoo", lambda ts: {"ALFA3": (HOJE.isoformat(), 31.0)})
    for hora, atrasado in (("11:50", False), ("11:51", True)):
        relogio[0] += 60
        _hora(monkeypatch, f"2026-12-22T{hora}:00-03:00")
        d = site.get("/dados/precos").json()
        assert f"às {hora}" in d["nota_curta"]
        assert ("1 ativo com preço atrasado" in d["nota_curta"]) is atrasado
        assert ("BETA11 (11:40)" in d["nota"]) is atrasado and "ALFA3" not in d["nota"]
    for url in ("/", "/investimentos"):
        assert "1 ativo com preço atrasado" in _texto(site.get(url).text)


def test_nomeia_tres_atrasados_e_conta_o_resto(con):  # noqa: F811
    _comprar(con)
    _guardar(con, "ALFA3", "2026-12-22", "2026-12-22T14:00:00-03:00")
    for n, t in enumerate(("BETA3", "CASA3", "DADO3", "ELMO3", "FARO3")):
        _comprar(con, t)
        _guardar(con, t, "2026-12-21" if n else "2026-12-10", "2026-12-21T20:00:00-03:00")
    d = _textos(con)
    assert "5 ativos com preço atrasado" in d["nota_curta"]
    assert "BETA3 (10/12/2026), CASA3 (21/12/2026), DADO3 (21/12/2026) e mais 2." in d["nota"]


@pytest.mark.parametrize("beta, atrasado", [
    ("2026-12-22T20:00:00-03:00", False), ("2026-12-22T18:25:00-03:00", False), ("2026-12-22T14:00:00-03:00", True),
    (None, True)])
def test_atraso_depois_do_fechamento(con, beta, atrasado):  # noqa: F811
    for t, em in (("ALFA3", "2026-12-22T20:15:00-03:00"), ("BETA3", beta)):
        _comprar(con, t)
        _guardar(con, t, "2026-12-22", em)
    d = _textos(con)
    assert d["nota_curta"].startswith("Fechamento de 22/12/2026")
    assert ("1 ativo com preço atrasado" in d["nota_curta"]) is atrasado


@pytest.mark.parametrize("data, em, texto", [
    ("2026-12-18", None, "Preço de 18/12/2026"),                                # guardado antes de haver a hora
    ("2026-12-21", "2026-12-22T10:05:00-03:00", "Fechamento de 21/12/2026"),    # buscado no dia seguinte
    ("2026-12-21", "2026-12-21T20:00:00-03:00", "Fechamento de 21/12/2026"),
    ("2026-12-21", "2026-12-21T09:00:00-03:00", "Preço de 21/12/2026"),
    ("2026-12-21", "2026-12-21T15:00:00-03:00", "Preços de 21/12/2026 às 15:00, com atraso de 15 minutos")])
def test_fechamento_so_quando_se_sabe(con, data, em, texto):  # noqa: F811
    _comprar(con)
    _guardar(con, "ALFA3", data, em)
    assert _textos(con)["nota_curta"] == texto


def test_fechamento_do_historico(con):  # noqa: F811
    _comprar(con)
    _guardar(con, "ALFA3", "2026-12-18", "2026-12-18T14:00:00-03:00")
    con.execute("INSERT INTO inv_precos_dia VALUES ('ALFA3', '2026-12-21', 26.0)")
    assert _textos(con)["nota_curta"] == "Fechamento de 21/12/2026"


def test_banco_antigo_ganha_a_coluna(tmp_path):
    import sqlite3
    c = sqlite3.connect(tmp_path / "velho.db")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE inv_cotacoes (ticker TEXT PRIMARY KEY, data TEXT, preco INTEGER, fonte TEXT, tentativa_em TEXT, erro TEXT)")
    c.execute("INSERT INTO inv_cotacoes VALUES ('ALFA3', '2026-12-18', 2500, 'yahoo', '2026-12-18T20:00:00-03:00', NULL)")
    c.commit()
    for _ in range(2):
        inv.criar_tabelas(c)
    assert dict(c.execute("SELECT preco, preco_em FROM inv_cotacoes").fetchone()) == {"preco": 2500, "preco_em": None}
    c.close()
