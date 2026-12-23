"""Site pessoal: páginas abrem (vazias e com dados), menu, arquivos estáticos e tela inicial."""

import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from cerebro.financas import apagar, banco as fin, dividas, fixas, resumo as res_fin
from cerebro.investimentos import banco as inv, carteira
from cerebro.web.app import app
from comum import pessoal_db
from comum.dinheiro import brl

HOJE = date(2026, 12, 22)
PAGINAS = ["/", "/apagar", "/gastos", "/gastos/contas", "/gastos/importar", "/investimentos",
           "/investimentos/lancamentos", "/investimentos/importar", "/dividendos", "/relatorios", "/robo"]


@pytest.fixture
def site(tmp_path, monkeypatch):
    """Cliente do site com banco vazio em pasta temporária e o dia parado em 22/12/2026."""
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    monkeypatch.setattr(fin, "hoje", lambda: HOJE)
    monkeypatch.setattr(inv, "agora", lambda: f"{HOJE}T12:00:00-03:00")
    monkeypatch.setattr(carteira, "_hoje", lambda: HOJE)
    return TestClient(app)


@pytest.fixture
def con(site):
    c = pessoal_db.conectar()
    fin.criar_tabelas(c)
    inv.criar_tabelas(c)
    yield c
    c.close()


def _texto(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html)).replace("\xa0", " ")


def _investir(con, ticker="ALFA3", dia="2026-01-05", preco=2000, hoje=2500, qtd=100, tipo=""):
    inv.registrar_operacao(con, dia, ticker, "compra", qtd, preco, tipo=tipo)
    con.execute("INSERT INTO inv_cotacoes (ticker, data, preco, fonte) VALUES (?, ?, ?, 'yahoo')",
                (ticker, HOJE.isoformat(), hoje))
    con.commit()


# ---------------------------------------------------------------- abrir
def test_paginas_abrem_vazias(site):
    for url in PAGINAS:
        assert site.get(url).status_code == 200, url
    t = _texto(site.get("/").text)
    assert "Nenhuma conta para pagar em dezembro" in t
    assert "Você ainda não lançou investimentos" in t


def test_inicio_com_filtro_invalido_abre(site):
    for q in ["mes=2026-13", "mes=abc", "p=xx", "mes=2026-12&p=datas&de=zz", "serie=xx&passo=yy", "mes=9999-12"]:
        assert site.get(f"/?{q}").status_code == 200, q


def test_nada_de_cdn(site):
    for url in PAGINAS:
        html = site.get(url).text
        for tag in re.findall(r"<(?:link|script|img|iframe|source)\b[^>]*>", html):
            assert not re.search(r"""(?:src|href)=["'](?:https?:)?//""", tag), (url, tag)
    for js in ("site.js", "graficos.js"):
        codigo = site.get(f"/static/{js}").text
        assert "http" not in codigo and "innerHTML" not in codigo, js
    css = site.get("/static/site.css").text
    assert "//" not in re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def test_estaticos_com_versao_ficam_guardados(site):
    html = site.get("/").text
    url = re.search(r'href="(/static/site\.css\?v=[0-9a-f]+)"', html)[1]
    assert "max-age=31536000" in site.get(url).headers["cache-control"]
    assert site.get("/static/site.css").headers["cache-control"] == "no-cache"
    assert "max-age=31536000" in site.get("/static/vendor/figtree-5.3.1-latin.woff2").headers["cache-control"]
    assert site.get("/static/nao-existe.css").status_code == 404


def test_menu_so_mostra_rota_que_existe(site):
    from cerebro.web.base import menu_de
    html = site.get("/").text
    for href in set(re.findall(r'href="(/[^"#?]*)', html)):
        assert site.get(href).status_code == 200, href
    assert [m["nome"] for m in menu_de({"/", "/gastos", "/investimentos", "/robo"})] == \
        ["Início", "Gastos", "Investimentos", "Robô"]
    completo = menu_de({"/", "/apagar", "/gastos", "/investimentos", "/dividendos",
                        "/relatorios", "/robo"})
    assert [(m["nome"], m["href"]) for m in completo] == [
        ("Início", "/"), ("A pagar", "/apagar"), ("Gastos", "/gastos"), ("Investimentos", "/investimentos"),
        ("Dividendos", "/dividendos"), ("Relatórios", "/relatorios"), ("Robô", "/robo")]


def test_menu_marca_a_pagina(site):
    for url, nome in [("/", "Início"), ("/apagar", "A pagar"), ("/gastos", "Gastos"), ("/investimentos", "Investimentos"), ("/robo", "Robô")]:
        nav = re.search(r'<nav class="menu".*?</nav>', site.get(url).text, re.S)[0]
        assert nome in _texto(re.search(r'<a[^>]*aria-current="page".*?</a>', nav, re.S)[0]), url


# ---------------------------------------------------------------- Início
def test_inicio_igual_ao_calculo(site, con):
    c1 = fin.contas(con)[0]["id"]
    dividas.salvar(con, "Carro", "2026-10-01", 90_000, 12, 5, c1, pagas_inicio=1)      # nov e dez atrasadas
    fixas.salvar(con, "Internet", 11_990, 28, c1, "Contas da casa", "2026-12")
    fixas.salvar(con, "Aluguel", 150_000, 10, c1, "Moradia", "2026-12")
    apagar.pagar(con, "fixa:2:2026-12")
    _investir(con)
    inv.registrar_provento(con, "2026-12-10", "ALFA3", "Dividendo", 4_321)
    r = apagar.do_mes(con, "2026-12", hoje=HOJE)
    assert r["falta"] == 191_990
    html = site.get("/").text
    grande = re.search(r'<p class="topo-numero">(.*?)</p>', html, re.S)[1]
    assert _texto(grande).strip() == brl(r["falta"])
    t = _texto(html)
    assert f"Já pagou {brl(r['pago'])} de {brl(r['total'])}" in t
    assert brl(carteira.totais(carteira.calcular(con))["valor_atual"]) in t
    assert brl(res_fin.saldo_contas(con)) in t
    assert brl(4_321) in t
    assert t.count("Carro") == 2 and "Atrasada" in t and "Internet" in t


def test_mes_escolhido_muda_a_lista_e_nao_o_topo(site, con):
    c1 = fin.contas(con)[0]["id"]
    fixas.salvar(con, "Só em janeiro", 10_000, 28, c1, "Outros", "2027-01", "2027-01")
    fixas.salvar(con, "Só em dezembro", 20_000, 28, c1, "Outros", "2026-12", "2026-12")
    t = _texto(site.get("/?mes=2027-01").text)
    assert "A pagar em janeiro de 2027" in t and "Só em janeiro" in t and "Só em dezembro" not in t
    assert "Falta pagar em dezembro" in t


def test_item_so_aponta_para_apagar_quando_a_pagina_existe(site, con):
    from cerebro.web.base import templates
    fixas.salvar(con, "Internet", 11_990, 28, None, "Outros", "2026-12")
    html = site.get("/").text
    assert 'href="/apagar?mes=2026-12"' in html and "Ver todas" in _texto(html)
    item = apagar.do_mes(con, "2026-12", hoje=HOJE)["itens"][0]
    peca = templates.env.from_string('{% import "_pecas.html" as p with context %}{{ p.item_pagar(item) }}')
    comum = {"item": item, "hoje": HOJE.isoformat()}
    assert "/apagar?mes=2026-12" in peca.render(**comum, rotas={"/apagar"})
    assert "href" not in peca.render(**comum, rotas=set())
    assert "Internet" in peca.render(item={**item, "pagamento_id": None}, hoje=HOJE.isoformat(), rotas=set())


def test_texto_do_usuario_nao_vira_html(site, con):
    fixas.salvar(con, "<script>alert(1)</script>", 11_990, 28, None, "Outros", "2026-12")
    html = site.get("/").text
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)" in html


def test_robo_fora_do_patrimonio(site, con, monkeypatch):
    from comum.estado import EstadoRobo
    monkeypatch.setattr(EstadoRobo, "carteira_real", lambda self: {"capital": 765_432.10, "caixa": 0, "posicoes": [],
                                                                     "data_hora": "2026-12-22T10:00:00"})
    _investir(con)
    antes = site.get("/").text
    assert "765.432" not in antes and "765432" not in antes
    ponto = site.get("/dados/evolucao?serie=investido&p=7d").json()["series"][0]["valores"][-1]
    assert ponto == 250_000
    assert "conta demo" in _texto(site.get("/robo").text).lower()


def test_aviso_de_provento_antigo(site, con):
    _investir(con)
    inv.registrar_provento(con, "2026-02-14", "ALFA3", "Dividendo", 1_000)
    t = _texto(site.get("/").text)
    assert t.count("Último provento lançado em 14/02/2026") >= 2       # rendimento e dividendos
    topo = _texto(re.search(r'<section class="topo".*?</section>', site.get("/").text, re.S)[0])
    assert "Último provento lançado em 14/02/2026" in topo
    assert "Previsto: mais" not in topo or "(estimativa)" in topo
    assert "/investimentos/importar" in site.get("/").text
    inv.registrar_provento(con, (HOJE - timedelta(days=45)).isoformat(), "ALFA3", "Dividendo", 1_000)
    assert "Último provento lançado" not in _texto(site.get("/").text)


def test_previsao_do_topo_diz_que_e_estimativa(site, con):
    _investir(con, dia="2025-01-06")
    inv.registrar_provento(con, "2025-12-28", "ALFA3", "Dividendo", 1_000)
    assert "Previsto: mais R$ 10,00 (estimativa)" in _texto(site.get("/").text)


def test_aviso_de_preco_parado(site, con):
    """Yahoo fora do ar: a tela abre com o último preço e diz de quando ele é."""
    _investir(con)
    assert "Preços parados" not in _texto(site.get("/").text)
    con.execute("UPDATE inv_cotacoes SET data = '2026-12-10', erro = 'sem resposta'")
    con.commit()
    r = site.get("/")
    assert r.status_code == 200 and "Preços parados em 10/12/2026" in _texto(r.text) and "ALFA3" in r.text


def test_grafico_do_inicio_comeca_pelo_investido(site, con):
    _investir(con)
    html = site.get("/").text
    assert re.search(r'<option value="investido" selected', html)
    html = site.get("/?serie=liquido&p=6m").text
    assert re.search(r'<option value="liquido" selected', html)
    assert re.search(r'value="6m"[^>]*checked', html)


def test_robo_chave_exige_confirmacao(site):
    r = site.post("/robo/chave", data={"acao": "parar"}, follow_redirects=False)
    assert r.status_code == 303 and "aviso" in r.headers["location"]
