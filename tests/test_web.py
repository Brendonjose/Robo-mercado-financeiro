"""Site pessoal: as páginas abrem e a visão geral soma certo."""

from fastapi.testclient import TestClient

from cerebro.web.app import app
from cerebro.web.rotas.geral import montar


def test_paginas_abrem(tmp_path, monkeypatch):
    from comum import pessoal_db
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    c = TestClient(app)
    for url in ["/", "/financas", "/investimentos", "/robo", "/static/site.css"]:
        r = c.get(url)
        assert r.status_code == 200, url


def test_montar_soma(monkeypatch):
    from cerebro.financas import resumo as fin
    from cerebro.investimentos import resumo as inv
    monkeypatch.setattr(fin, "patrimonio", lambda con: {"contas": 100_000, "dividas": 30_000,
                                                         "receitas_mes": 500_000, "despesas_mes": 420_000})
    monkeypatch.setattr(inv, "patrimonio", lambda con: {"investido": 200_000, "valor_atual": 220_000,
                                                         "proventos_12m": 9_000})
    ctx = montar(None, {"capital": 750.0})
    assert ctx["ativos"] == 100_000 + 220_000 + 75_000
    assert ctx["liquido"] == ctx["ativos"] - 30_000
    assert ctx["sobra_mes"] == 80_000
    assert round(ctx["rent_inv"], 1) == 10.0


def test_robo_chave_exige_confirmacao(tmp_path, monkeypatch):
    c = TestClient(app)
    r = c.post("/robo/chave", data={"acao": "parar"}, follow_redirects=False)
    assert r.status_code == 303 and "aviso" in r.headers["location"]
