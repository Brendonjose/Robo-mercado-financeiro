"""Página do robô: conta demo, situação, sinal do executor, pregões da fase 5 e o botão de parar."""

import re
from datetime import date, datetime

import pytest

from cerebro.painel import dados as painel
from cerebro.web import demo
from comum import estado as est
from tests.formulario import formulario
from tests.robo_inventado import parar_relogio, semear
from tests.test_web import _texto, con, site  # noqa: F401  (fixtures)


@pytest.fixture
def robo(site, monkeypatch):  # noqa: F811
    parar_relogio(monkeypatch)
    return semear(est.CAMINHO_PADRAO)


def _bloco(html: str, id_: str) -> str:
    return re.search(rf'<section class="bloco[^>]*id="{id_}".*?</section>', html, re.S)[0]


def _topo(site) -> str:  # noqa: F811
    return _texto(re.search(r'<section class="topo".*?</section>', site.get("/robo").text, re.S)[0])


# ---------------------------------------------------------------- calendário da fase 5
@pytest.mark.parametrize("dia, tem", [("2026-12-22", True), ("2026-12-24", False), ("2026-12-25", False), ("2026-12-26", False),
                                      ("2026-12-30", True), ("2026-12-31", False), ("2027-01-01", False), ("2027-02-09", False)])
def test_dia_de_pregao(dia, tem):
    assert demo.tem_pregao(date.fromisoformat(dia)) is tem


def test_andamento_dos_vinte_pregoes():
    a = demo.andamento(date(2026, 12, 21), set())
    assert (a["n"], a["total"], a["fim"], a["terminou"]) == (1, 20, "2027-01-21", False)
    assert demo.andamento(date(2026, 12, 27), set())["n"] == 3                 # 24 e 25 sem pregão, 26 e 27 fim de semana
    a = demo.andamento(date(2027, 1, 21), set())
    assert (a["n"], a["terminou"]) == (20, False)
    a = demo.andamento(date(2027, 3, 1), set())
    assert (a["n"], a["terminou"]) == (20, True)
    assert demo.andamento(date(2026, 12, 20), set())["n"] == 0


def test_andamento_conta_os_dias_em_que_o_executor_rodou():
    fotos = {"2026-12-18", "2026-12-21", "2026-12-25", "2026-12-23"}           # antes da fase e feriado não contam
    a = demo.andamento(date(2026, 12, 23), fotos)
    assert (a["n"], a["rodou"]) == (3, 2)


@pytest.mark.parametrize("contato, mt5, agora, espera", [
    (None, True, "2026-12-22 11:00", "nunca"),
    ("2026-12-22 10:05:00", True, "2026-12-22 11:00", "ok"),
    ("2026-12-21 10:05:00", True, "2026-12-22 09:00", "ok"),                   # hoje ele ainda não rodou
    ("2026-12-21 10:05:00", True, "2026-12-22 10:31", "sem sinal"),
    ("2026-12-23 10:05:00", True, "2026-12-27 15:00", "ok"),                   # feriado e fim de semana
    ("2026-12-22 10:05:00", False, "2026-12-22 11:00", "sem mt5"),
    ("2026-12-18 10:05:00", False, "2026-12-22 11:00", "sem sinal")])
def test_sinal_do_executor(contato, mt5, agora, espera):
    c = contato and {"data_hora": contato, "mt5_conectado": mt5, "detalhe": ""}
    assert demo.sinal(c, datetime.fromisoformat(agora)) == espera


# ---------------------------------------------------------------- a página
def test_vazia_orienta(site, monkeypatch):  # noqa: F811
    parar_relogio(monkeypatch)
    html = site.get("/robo").text
    t = _texto(html)
    assert "Parado" in t and "O computador do robô ainda não mandou nada" in t
    assert "Pregão" not in t                                                   # sem dado, sem contagem
    assert "Nenhuma posição aberta" in t and "Nenhuma compra prevista" in t and "Nenhuma operação encerrada" in t
    r = site.get("/dados/robo").json()
    assert r["frase"] and r["series"] == []


def test_mostra_situacao_e_pregao(site, robo):  # noqa: F811
    t = _topo(site)
    assert "Ligado" in t and "Pregão 2 de 20" in t and "21/01/2027" in t
    assert "R$ 752,72" in t and "R$ 415,11" in t and "Hoje às 10:05" in t
    assert "O computador do robô rodou nos 2" in _texto(site.get("/robo").text)
    assert "sem sinal" not in t.lower()


def test_posicoes_compras_e_motivos(site, robo):  # noqa: F811
    html = site.get("/robo").text
    p = _texto(_bloco(html, "posicoes"))
    assert "ALFA3" in p and "+R$ 4,97" in p and "−R$ 2,25" in p and "R$ 22,90" in p and "22/12/2026 às 10:05" in p
    c = _texto(_bloco(html, "compras"))
    assert "ZETA3" in c and "47%" in c and "21/12/2026" in c
    e = _texto(_bloco(html, "encerradas"))
    assert "9 operações" in e and "67% com lucro" in e
    assert all(m in e for m in ("Chegou ao alvo", "Bateu no stop", "Acabou o prazo"))


def test_curva_em_dados(site, robo):  # noqa: F811
    r = site.get("/dados/robo").json()
    assert r["frase"] is None and r["numeros"] == {"valor": 76_812, "resultado": 1_812, "resultado_pct": pytest.approx(2.416)}
    assert r["eixo"][0] == "2026-12-08" and len(r["eixo"]) == 10
    assert r["series"][0]["valores"][-1] == 76_812 and set(r["series"][1]["valores"]) == {75_000}


def test_posicao_sem_stop_aparece_com_alerta(site, monkeypatch):  # noqa: F811
    parar_relogio(monkeypatch)
    semear(est.CAMINHO_PADRAO, sem_stop=True)
    html = site.get("/robo").text
    assert "BETA4 está sem stop na corretora" in _texto(html) and "Sem stop" in _texto(_bloco(html, "posicoes"))


def test_sem_sinal_diz_o_que_fazer(site, robo, monkeypatch):  # noqa: F811
    parar_relogio(monkeypatch, "2026-12-23 11:00:00")
    t = _texto(site.get("/robo").text)
    assert "não deu sinal" in t and "Ligue o computador" in t and "stops continuam na corretora" in t
    assert "Computador sem sinal" in _topo(site)


def test_textos_do_robo_sao_escapados_e_sem_emoji(site, robo):  # noqa: F811
    html = site.get("/robo").text
    assert "<b>XIS</b>" not in html and "&lt;b&gt;XIS" in html
    assert not re.search("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", html)
    assert "Atenção: 14/12 BETA4" in _texto(html)
    # o olho esconde também os valores dos textos prontos
    sem = re.sub(r'<span class="valor[^"]*"[^>]*><span class="v">.*?</span></span>', "", html)
    assert "24,31" not in sem and "758,30" not in sem and "752,72" not in sem


# ---------------------------------------------------------------- parar e retomar
def test_parar_e_retomar_pela_tela(site, robo):  # noqa: F811
    html = site.get("/robo").text
    controle = _texto(_bloco(html, "controle"))
    assert "Parar compras novas" in controle and "stop e alvo na corretora" in controle and "prazo de 10 pregões" in controle
    campos = formulario(html, "/robo/chave")
    assert campos["campos"] == {"acao": "parar"}                               # a confirmação não vem marcada
    r = site.post("/robo/chave", data=campos["campos"])
    assert "Marque a confirmação" in _texto(r.text) and est.EstadoRobo(est.CAMINHO_PADRAO).ligado()

    r = site.post("/robo/chave", data={**campos["campos"], "confirmo": "sim"})
    s = est.EstadoRobo(est.CAMINHO_PADRAO).status()
    assert not s["ligado"] and s["motivo"] == "parado pelo site"
    assert "Parado" in _topo(site) and "Parado pelo site" in _texto(r.text)
    assert "Retomar compras" in _texto(_bloco(r.text, "controle"))

    site.post("/robo/chave", data={**formulario(r.text, "/robo/chave")["campos"], "confirmo": "sim"})
    s = est.EstadoRobo(est.CAMINHO_PADRAO).status()
    assert s["ligado"] and s["motivo"] == "retomado pelo site"


def test_backtest(site, robo, tmp_path):  # noqa: F811
    assert "/robo/backtest" not in site.get("/robo").text and site.get("/robo/backtest").status_code == 404
    painel.PASTA_RELATORIOS.mkdir(exist_ok=True)
    (painel.PASTA_RELATORIOS / "backtest_2026.html").write_text("<p>teste</p>", encoding="utf-8")
    assert "/robo/backtest" in site.get("/robo").text and "teste" in site.get("/robo/backtest").text


def test_ligado_mostra_o_ultimo_comando(site, robo):  # noqa: F811
    t = _texto(_bloco(site.get("/robo").text, "controle"))
    assert "Ligado desde" in t and "Motivo: liberado pelo comando /retomar no Telegram" in t


@pytest.mark.parametrize("quando", ["2026-12-22 10:05:12", "2026-12-23 11:00:00"])
def test_nao_promete_stop_para_quem_esta_sem(site, monkeypatch, quando):  # noqa: F811
    parar_relogio(monkeypatch)
    semear(est.CAMINHO_PADRAO, sem_stop=True)
    parar_relogio(monkeypatch, quando)
    t = _texto(site.get("/robo").text)
    assert "BETA4 está sem stop na corretora" in t
    assert "stops continuam na corretora" not in t and "O que já foi comprado continua com stop" not in t
    assert "O stop de ALFA3 continua na corretora" in t
