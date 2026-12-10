"""API do cérebro: token obrigatório, plano do dia e heartbeat do executor."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from cerebro.api import servidor
from cerebro.modelos.backtest import Resultado
from cerebro.modelos.diario import Carteira
from comum.estado import EstadoRobo

TOKEN = "t" * 40


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    caminho = tmp_path / "robo.db"
    c = Carteira(caminho)
    c.gravar("2026-12-04", pd.DataFrame(columns=["ativo", "prob", "regua"]), "logistica_2026T4", True)
    datas = pd.bdate_range("2026-12-01", "2026-12-04")
    abertas = pd.DataFrame([{"ativo": "VALE3", "entrada": datas[1], "qtd": 3, "preco_entrada": 60.0,
                             "stop": 57.0, "alvo": float("nan"), "valor_atual": 182.0, "dias": 2}])
    r = Resultado(patrimonio=pd.Series(750.0, index=datas), operacoes=pd.DataFrame([]),
                  impostos=pd.DataFrame(), abertas=abertas)
    c.salvar_foto(r, pd.DataFrame([{"ativo": "ITUB4", "qtd": 7, "preco_ref": 35.0, "stop_ref": 33.0,
                                    "alvo_ref": 38.0, "prob": 0.41}]))
    monkeypatch.setenv("API_TOKEN", TOKEN)
    servidor.app.dependency_overrides[servidor.estado] = lambda: EstadoRobo(caminho)
    yield TestClient(servidor.app), EstadoRobo(caminho)
    servidor.app.dependency_overrides.clear()


def _auth(token=TOKEN):
    return {"Authorization": f"Bearer {token}"}


def test_saude_sem_token(cliente):
    c, _ = cliente
    assert c.get("/api/saude").json() == {"ok": True}


def test_sem_token_ou_token_errado_bloqueia(cliente):
    c, _ = cliente
    assert c.get("/api/status").status_code == 401
    assert c.get("/api/status", headers=_auth("x" * 40)).status_code == 401
    assert c.post("/api/heartbeat", json={"mt5_conectado": True}).status_code == 401


def test_sem_token_no_servidor_recusa_tudo(cliente, monkeypatch):
    c, _ = cliente
    monkeypatch.setenv("API_TOKEN", "")
    assert c.get("/api/status", headers=_auth("")).status_code == 503


def test_plano_respeita_parado(cliente):
    c, e = cliente
    e.parar("teste")
    p = c.get("/api/plano", headers=_auth()).json()
    assert p["ligado"] is False and p["compras"] == []
    assert p["posicoes"][0]["ativo"] == "VALE3" and p["posicoes"][0]["alvo"] is None
    e.retomar("teste")
    p = c.get("/api/plano", headers=_auth()).json()
    assert p["compras"][0]["ativo"] == "ITUB4" and p["data_decisao"] == "2026-12-04"


def test_heartbeat_e_evento_ficam_registrados(cliente):
    c, e = cliente
    r = c.post("/api/heartbeat", headers=_auth(), json={"mt5_conectado": True, "detalhe": "Rico-DEMO"})
    assert r.status_code == 200
    assert e.ultimo_contato()["mt5_conectado"] is True
    assert c.post("/api/eventos", headers=_auth(), json={"tipo": "ORDEM", "detalhe": "teste"}).status_code == 200
    assert e.ultimos_eventos(1)[0]["detalhe"] == "executor: teste"
    assert c.post("/api/eventos", headers=_auth(), json={"tipo": "x; drop", "detalhe": "a"}).status_code == 422


def test_status(cliente):
    c, _ = cliente
    s = c.get("/api/status", headers=_auth()).json()
    assert s["ultima_decisao"]["modelo"] == "logistica_2026T4" and "ligado" in s["robo"]


def test_carteira_real_vai_para_o_painel(cliente):
    c, e = cliente
    corpo = {"capital": 760.5, "caixa": 500.0,
             "posicoes": [{"ativo": "ITUB4", "qtd": 5, "preco_medio": 35.0, "preco_atual": 36.0,
                           "stop": 33.0, "alvo": None}]}
    assert c.post("/api/carteira", headers=_auth(), json=corpo).status_code == 200
    r = e.carteira_real()
    assert r["capital"] == 760.5 and r["posicoes"][0]["ativo"] == "ITUB4"
    assert c.post("/api/carteira", json=corpo).status_code == 401


def test_plano_traz_regras_e_pregoes(cliente):
    c, _ = cliente
    p = c.get("/api/plano", headers=_auth()).json()
    assert p["pregoes"][-1] == "2026-12-04" and p["regras"] == {}


def test_evento_com_aviso_vai_ao_telegram(cliente, monkeypatch):
    c, _ = cliente
    enviados = []
    monkeypatch.setattr(servidor.avisos, "enviar", lambda t: enviados.append(t))
    c.post("/api/eventos", headers=_auth(), json={"tipo": "EXECUTOR", "detalhe": "resumo", "avisar": True})
    c.post("/api/eventos", headers=_auth(), json={"tipo": "EXECUTOR", "detalhe": "só registro"})
    assert enviados == ["resumo"]


def test_negocios_chegam_ao_servidor(cliente):
    c, e = cliente
    n = {"conta": "Rico-DEMO", "demo": True, "ticket": 11, "data_hora": "2026-12-11T10:05:03", "ativo": "ITUB4", "simbolo": "ITUB4F",
         "lado": "C", "qtd": 5, "preco": 35.1, "custos": 0.0, "posicao": 7, "resultado": None}
    assert c.post("/api/negocios", json={"negocios": [n]}).status_code == 401
    r = c.post("/api/negocios", headers=_auth(), json={"negocios": [n]})
    assert r.status_code == 200 and r.json()["recebidos"] == 1
    assert e.negocios().iloc[0]["ativo"] == "ITUB4"
    ruim = {**n, "ticket": 12, "lado": "X"}
    bom = {**n, "ticket": 13}
    r = c.post("/api/negocios", headers=_auth(), json={"negocios": [ruim, bom]}).json()
    assert r["recebidos"] == 1 and r["recusados"][0]["ticket"] == 12      # o ruim não derruba o lote
    assert set(e.negocios()["ticket"]) == {11, 13}
