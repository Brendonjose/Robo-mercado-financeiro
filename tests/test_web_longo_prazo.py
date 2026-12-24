"""Telas do robô de longo prazo: início, página da empresa e relatório do mês. Dados inventados."""

import json
import re
from dataclasses import replace
from datetime import date
from html import unescape

import pytest

from cerebro.coleta import cotahist
from cerebro.longo_prazo import ciclo, ia, mercado, metas, objetivo
from cerebro.web import longo_prazo as tela
from comum import estado
from tests.formulario import enviar, formulario
from tests.longo_prazo_inventado import (CARTEIRA_IA, CVM, HOJE, PAPEIS, TEXTO_IA, gravar_fontes, gravar_selo,
                                         gravar_texto_ia, parar_relogio, semear_carteira, semear_ia, semear_mercado)
from tests.test_web import con, site  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def relogio(monkeypatch):
    parar_relogio(monkeypatch)


@pytest.fixture
def con_m(site):  # noqa: F811
    c = mercado.conectar()
    yield c
    c.close()


@pytest.fixture
def cheio(con, con_m):  # noqa: F811
    ciclo.criar_tabelas(con)
    semear_mercado(con_m, cotahist.PASTA_PRECOS)
    semear_carteira(con)
    return con


@pytest.fixture
def relatorio(cheio, con_m):
    rel = ciclo.montar_relatorio(cheio, con_m, HOJE)
    ciclo.guardar_relatorio(cheio, rel)
    return rel


def _texto(html):
    html = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).replace("\xa0", " ").replace(" ,", ",")


def _bloco(html, id_):
    return re.search(rf'<section[^>]*id="{id_}".*?</section>', html, re.S)[0]


# ---------------------------------------------------------------- abrir
def test_vazio_diz_que_a_primeira_carga_e_hoje_a_noite(site):  # noqa: F811
    r = site.get("/longo-prazo")
    t = _texto(r.text)
    assert r.status_code == 200 and "A primeira carga dos dados roda hoje, às 22:15" in t
    assert ciclo_aviso() in t
    assert "Dentro da meta" not in t and "Fora da meta" not in t
    assert site.get("/longo-prazo/buscar?q=alfa").status_code == 200


def ciclo_aviso():
    return tela.textos.AVISO_FIXO


@pytest.mark.parametrize("quando, esperado", [
    ("2026-12-22T15:00", "roda hoje, às 22:15"), ("2026-12-22T22:40", "roda amanhã, às 22:15"),
    ("2026-12-25T23:00", "roda na segunda-feira, às 22:15"), ("2026-12-26T10:00", "roda na segunda-feira, às 22:15"),
    ("2026-12-27T10:00", "roda amanhã, às 22:15")])
def test_quando_roda_a_primeira_carga(site, monkeypatch, quando, esperado):  # noqa: F811
    parar_relogio(monkeypatch, quando)
    assert esperado in _texto(site.get("/longo-prazo").text)


def test_primeira_carga_que_nao_terminou(site, con_m):  # noqa: F811
    gravar_fontes(con_m)
    con_m.commit()
    t = _texto(site.get("/longo-prazo").text)
    assert "ainda não terminou" in t and "roda hoje" not in t


def test_carteira_cheia_sem_mercado_mostra_as_metas(site, con):  # noqa: F811
    semear_carteira(con)
    t = _texto(site.get("/longo-prazo").text)
    assert "ao mês" in t and "2045" in t and "roda hoje" in t
    # ação da carteira que ainda não foi avaliada tem página
    r = site.get("/longo-prazo/empresa/ALFA3")
    assert r.status_code == 200 and "ainda não tem selo" in _texto(r.text)


def test_so_renda_fixa_abre(site, con):  # noqa: F811
    from cerebro.investimentos import banco as inv
    inv.registrar_operacao(con, "2026-06-02", "CDB Azul", "compra", 1, 100000, tipo="Renda fixa")
    assert site.get("/longo-prazo").status_code == 200
    assert site.get("/longo-prazo/empresa/CDB Azul").status_code == 404


def test_telas_abrem_com_dados(site, relatorio):  # noqa: F811
    for url in ("/longo-prazo", "/longo-prazo/relatorio/2026-12", *(f"/longo-prazo/empresa/{t}" for t in PAPEIS)):
        r = site.get(url)
        assert r.status_code == 200, url
        assert tela.textos.AVISO_FIXO in _texto(r.text), url
        assert "None" not in _texto(r.text) and "nan" not in _texto(r.text).split(), url


def test_fonte_velha_avisa_e_nova_nao(site, cheio, con_m):  # noqa: F811
    for url in ("/longo-prazo", "/longo-prazo/empresa/ALFA3"):
        assert "mais de 7 dias" not in _texto(site.get(url).text), url
    con_m.execute("DELETE FROM lp_selos")
    for t in PAPEIS:
        gravar_selo(con_m, t, "2026-12-10", data_preco="2026-12-09")
    gravar_fontes(con_m, "2026-12-10T22:20:00-03:00", ate="2026-12-10")
    con_m.execute("UPDATE lp_dividendos_busca SET ultima_ok = '2026-12-10'")
    con_m.commit()
    for url, blocos in (("/longo-prazo", ("lista", "compras")),
                        ("/longo-prazo/empresa/ALFA3", ("regras", "indicadores", "dividendos", "justo", "fatos"))):
        r = site.get(url)
        assert r.status_code == 200
        for id_ in blocos:
            t = _texto(_bloco(r.text, id_))
            assert "mais de 7 dias" in t and re.search(r"\d\d/12/2026", t), (url, id_)


# ---------------------------------------------------------------- metas
def test_metas_e_projecao_em_dinheiro_de_la_e_de_hoje(site, cheio):  # noqa: F811
    m = metas.medir(cheio, HOJE)
    t = _texto(site.get("/longo-prazo").text)
    assert m["dividendo_mes"] and m["crescimento_12m"]
    assert "A meta é 0,8% ao mês" in t and "A meta é de 8% a 15% ao ano" in t
    p = metas.projetar(m["valor"] / 100, 500, 0.12, 2045 - 2026)
    for v in (p["renda_mes"], p["renda_mes_hoje"]):
        assert tela.brl(round(v * 100)) in t.replace("R$ ", "R$ ").replace(" ,", ",").replace("R$  ", "R$ ") or \
            tela.brl(round(v * 100)).removeprefix("R$ ").split(",")[0] in t
    assert "2040" in t and "simulação" in t


def test_avisos_do_que_nao_deu_para_medir_aparecem(site, cheio):  # noqa: F811
    cheio.execute("DELETE FROM inv_proventos")
    cheio.commit()
    faltam = metas.medir(cheio, HOJE)["faltam"]
    t = _texto(site.get("/longo-prazo").text)
    assert faltam and all(f in t for f in faltam)


def test_robo_trader_fora_dos_numeros(site, cheio):  # noqa: F811
    from tests.robo_inventado import semear
    antes = {u: site.get(u).text for u in ("/longo-prazo", "/longo-prazo/empresa/ALFA3")}
    semear(estado.CAMINHO_PADRAO)
    assert {u: site.get(u).text for u in antes} == antes


# ---------------------------------------------------------------- pedido do mês
def test_pedido_gravado_pela_tela(site, cheio):  # noqa: F811
    f = formulario(site.get("/longo-prazo").text, "/longo-prazo/objetivo")
    assert f["campos"]["valor"] == "500,00" and "Bancos" in f["opcoes"]["setor"]
    p = enviar(site, "/longo-prazo", "/longo-prazo/objetivo", setor="Bancos", tipo="acoes", dividendo="0,5",
               periodo="mes", pl_max="10", roe_min="12%", valor="1.200,50")
    o = objetivo.atual(cheio, "2026-12")
    assert (o.setor, o.tipo, o.dy_min, o.pl_max, o.roe_min, o.valor, o.origem) == \
        ("Bancos", "acoes", 0.06, 10, 0.12, 120050, "brendon")
    t = _texto(p.text)
    assert "Pedido de dezembro de 2026 guardado" in t
    # o que ele pediu volta preenchido, por ano
    c = formulario(p.text, "/longo-prazo/objetivo")["campos"]
    assert (c["setor"], c["tipo"], c["dividendo"], c["periodo"], c["pl_max"], c["roe_min"]) == \
        ("Bancos", "acoes", "6", "ano", "10", "12")
    enviar(site, "/longo-prazo", "/longo-prazo/objetivo", setor="falta", dividendo="", pl_max="", roe_min="")
    o = objetivo.atual(cheio, "2026-12")
    assert o.o_que_falta and (o.setor, o.dy_min, o.pl_max, o.roe_min) == (None,) * 4


def test_pedido_encerra_a_conversa_aberta_no_telegram(site, cheio):  # noqa: F811
    from cerebro.telegram import cmd_longo_prazo as conversa
    conversa.pergunta_do_mes(cheio, "2026-12")
    enviar(site, "/longo-prazo", "/longo-prazo/objetivo")
    assert cheio.execute("SELECT aberta FROM lp_conversa").fetchone()[0] == 0


@pytest.mark.parametrize("campo, valor, motivo", [
    ("dividendo", "abc", "não entendi"), ("dividendo", "20", "entre 0% e 100%"), ("pl_max", "0", "maior que zero"),
    ("roe_min", "300", "entre 0% e 100%"), ("valor", "", "falta preencher"), ("valor", "-5", "zero ou mais"),
    ("setor", "Setor que não existe", "da lista"), ("tipo", "x", "tipo")])
def test_pedido_com_erro_volta_preenchido_e_nao_grava(site, cheio, campo, valor, motivo):  # noqa: F811
    dados = {"setor": "Bancos", "tipo": "acoes", "dividendo": "1", "periodo": "mes", "pl_max": "9", "roe_min": "10",
             "valor": "700,00", campo: valor}
    r = site.post("/longo-prazo/objetivo", data=dados)
    assert r.status_code == 422 and objetivo.atual(cheio, "2026-12") is None
    erro = _texto(re.search(r'<strong class="campo-erro.*?</strong>', r.text, re.S)[0])
    assert motivo.lower() in erro.lower()
    assert campo == "tipo" or re.search(rf'name="{campo}"[^>]*aria-invalid="true"', r.text)
    if campo != "pl_max":
        assert formulario(r.text, "/longo-prazo/objetivo")["campos"]["pl_max"] == "9"
    assert site.get("/longo-prazo/objetivo").status_code == 200


def test_setor_juntado_pelo_telegram_nao_se_perde(site, cheio):  # noqa: F811
    objetivo.gravar(cheio, objetivo.Objetivo("2026-12", "Bancos | Energia Elétrica", "acoes", None, None, None, 50000))
    enviar(site, "/longo-prazo", "/longo-prazo/objetivo", valor="600")
    assert objetivo.atual(cheio, "2026-12").setor == "Bancos | Energia Elétrica"


def test_ninguem_atende_mostra_os_mais_proximos_e_o_que_faltou(site, cheio):  # noqa: F811
    objetivo.gravar(cheio, objetivo.Objetivo("2026-12", None, "acoes", None, 2.0, None, 50000))
    html = site.get("/longo-prazo").text
    t = _texto(_bloco(html, "lista"))
    assert "Ninguém atende" in t and "P/L está em 7,5; você pediu no máximo 2" in t
    assert "Este mês, espere" in _texto(_bloco(html, "compras"))


# ---------------------------------------------------------------- compras e decisões
def test_compra_sugerida_com_o_motivo_e_sem_mandar_vender(site, relatorio):  # noqa: F811
    assert relatorio["compras"]
    for url in ("/longo-prazo", "/longo-prazo/relatorio/2026-12"):
        html = site.get(url).text
        t = _texto(_bloco(html, "compras"))
        for c in relatorio["compras"]:
            assert c["ticker"] in t and c["motivo"] in t
        assert not re.search(r"\bvend[ae]r?\b", _texto(html[html.index('id="conteudo"'):]), re.I), url


def test_carteira_mostra_o_que_passou_do_limite(site, relatorio):  # noqa: F811
    assert relatorio["analise"]["passou"]
    t = _texto(_bloco(site.get("/longo-prazo").text, "carteira"))
    for grupo in ("falta", "passou", "piorou"):
        for i in relatorio["analise"][grupo]:
            assert i["titulo"] in t and i["texto"] in t


def _decidir(site, ticker, decisao, volta="empresa", mes="2026-12"):  # noqa: F811
    return site.post("/longo-prazo/decisao", data={"mes": mes, "ticker": ticker, "decisao": decisao, "volta": volta},
                     follow_redirects=False)


def test_decisao_guardada_e_marcada(site, relatorio, cheio):  # noqa: F811
    ticker = relatorio["compras"][0]["ticker"]
    html = site.get(f"/longo-prazo/empresa/{ticker}").text
    assert all(nome in _texto(html) for nome in ("Vou comprar", "Não quero", "Acompanhar"))
    r = _decidir(site, ticker, "comprar")
    assert r.status_code == 303 and r.headers["location"].startswith(f"/longo-prazo/empresa/{ticker}?")
    p = site.get(r.headers["location"]).text
    assert ciclo.decisoes(cheio, "2026-12") == {ticker: "comprar"}
    assert "O robô não compra nada" in _texto(p)
    assert re.search(r'value="comprar"[^>]*aria-pressed="true"', p)
    assert cheio.execute("SELECT COUNT(*) FROM inv_operacoes").fetchone()[0] == 3


@pytest.mark.parametrize("decisao, nome", [("nao_quero", "Não quero"), ("acompanhar", "Acompanhar")])
def test_as_outras_decisoes_ficam_guardadas(site, relatorio, cheio, decisao, nome):  # noqa: F811
    fora_da_compra = next(t for t in relatorio["papeis"] if t not in {c["ticker"] for c in relatorio["compras"]})
    r = _decidir(site, fora_da_compra, decisao, "relatorio")
    assert r.headers["location"].startswith("/longo-prazo/relatorio/2026-12?") and "erro=1" not in r.headers["location"]
    assert ciclo.decisoes(cheio, "2026-12") == {fora_da_compra: decisao}
    assert f"“{nome}” anotado para {fora_da_compra}." in _texto(site.get(r.headers["location"]).text)
    p = site.get(f"/longo-prazo/empresa/{fora_da_compra}").text
    assert re.search(rf'value="{decisao}"[^>]*aria-pressed="true"', p)


def test_decisao_errada_nao_quebra_nem_redireciona_para_fora(site, relatorio, cheio):  # noqa: F811
    for args in (("//mau.com", "comprar"), ("ZZZZ3", "comprar"), (relatorio["compras"][0]["ticker"], "xx")):
        r = _decidir(site, *args)
        assert r.status_code == 303 and r.headers["location"].startswith("/longo-prazo?") and "erro=1" in r.headers["location"]
    r = _decidir(site, "ALFA3", "comprar", mes="2020-01")
    assert r.status_code == 303 and "erro=1" in r.headers["location"]
    assert ciclo.decisoes(cheio, "2026-12") == {}


def test_sem_relatorio_nao_ha_botao_de_decisao(site, cheio):  # noqa: F811
    for url in ("/longo-prazo", "/longo-prazo/empresa/ALFA3"):
        assert "/longo-prazo/decisao" not in site.get(url).text


def test_relatorio_antigo_so_leitura(site, relatorio, cheio):  # noqa: F811
    ciclo.guardar_relatorio(cheio, {**relatorio, "mes": "2027-01"})
    assert "/longo-prazo/decisao" not in site.get("/longo-prazo/relatorio/2026-12").text
    assert "/longo-prazo/decisao" in site.get("/longo-prazo/relatorio/2027-01").text


def test_post_de_outro_site_recusado(site, relatorio, cheio):  # noqa: F811
    for url in ("/longo-prazo/objetivo", "/longo-prazo/decisao"):
        r = site.post(url, data={"valor": "1", "mes": "2026-12", "ticker": "ALFA3", "decisao": "comprar"},
                      headers={"sec-fetch-site": "cross-site"})
        assert r.status_code == 403, url
    assert objetivo.atual(cheio, "2026-12") is None and ciclo.decisoes(cheio, "2026-12") == {}


# ---------------------------------------------------------------- empresa
def _regras(html):
    return {_texto(re.search(r"<b>(.*?)</b>", linha)[1]).strip(): linha
            for linha in re.findall(r'<tr data-regra.*?</tr>', html, re.S)}


def test_tabela_mostra_valor_limite_e_situacao(site, cheio):  # noqa: F811
    linhas = _regras(site.get("/longo-prazo/empresa/ALFA3").text)
    assert len(linhas) == 7
    t = _texto(linhas["Preço"])
    assert "R$ 25,00" in t and "Abaixo de R$ 32,42" in t and "Passou" in t
    assert all("<svg" in linha for linha in linhas.values())
    assert "Não passou" in _texto(_regras(site.get("/longo-prazo/empresa/DELT3").text)["Lucro"])


def test_sem_dado_nunca_aparece_como_passou(site, cheio):  # noqa: F811
    html = site.get("/longo-prazo/empresa/GAMA4").text
    linha = _regras(html)["Rentabilidade (ROE)"]
    assert "Sem dado" in linha and "Passou" not in _texto(linha) and "sit-sem_dado" in linha and "sit-passou" not in linha
    assert "sem dado" in _texto(html[:html.index('id="regras"')])
    # as marcas da lista dizem o mesmo
    lista = _bloco(site.get("/longo-prazo").text, "lista")
    assert "Rentabilidade (ROE): sem dado" in unescape(lista)


def test_selo_tem_cor_icone_e_palavra(site, cheio):  # noqa: F811
    for t, nome, nivel in (("ALFA3", "Aprovada", "aprovada"), ("DELT3", "Fora", "fora")):
        html = site.get(f"/longo-prazo/empresa/{t}").text
        selo = re.search(r'<span class="selo selo-(\w+)[^"]*">(.*?)</span>', html, re.S)
        assert selo[1] == nivel and "<svg" in selo[2] and nome in selo[2]


def test_preco_justo_mostra_os_dois_metodos_e_a_media(site, cheio):  # noqa: F811
    t = _texto(_bloco(site.get("/longo-prazo/empresa/ALFA3").text, "justo"))
    assert all(x in t for x in ("Bazin", "R$ 33,33", "Graham", "R$ 31,50", "Média", "R$ 32,42", "estimativa"))
    t = _texto(_bloco(site.get("/longo-prazo/empresa/DELT3").text, "justo"))
    assert "Sem dado" in t and "R$ 0,00" not in t


def test_ticker_desconhecido_404_amigavel(site, cheio):  # noqa: F811
    for t in ("ZZZZ9", "<script>alert(1)</script>", "alfa"):
        r = site.get(f"/longo-prazo/empresa/{t}")
        assert r.status_code == 404 and "<script>alert" not in r.text
        assert "Não achei" in _texto(r.text) and "/longo-prazo/buscar" in r.text
    assert site.get("/longo-prazo/empresa/alfa3").status_code == 200


def test_assunto_de_fato_com_html_aparece_escapado(site, cheio):  # noqa: F811
    html = _bloco(site.get("/longo-prazo/empresa/ALFA3").text, "fatos")
    assert "Compra da usina &lt;b&gt;Serra&lt;/b&gt;" in html and "<b>Serra" not in html


def test_link_de_fato_so_https_da_cvm(site, cheio):  # noqa: F811
    html = _bloco(site.get("/longo-prazo/empresa/ALFA3").text, "fatos")
    assert "Aumento de capital" in html and "exemplo.com" not in html
    link = re.search(r'<a [^>]*href="https://www\.rad\.cvm[^>]*>', html)[0]
    assert "noopener" in link
    assert tela.link_da_cvm(CVM) == CVM and tela.link_da_cvm("https://cvm.gov.br/x") == "https://cvm.gov.br/x"
    for ruim in ("http://www.rad.cvm.gov.br/x", "https://www.rad.cvm.gov.br@mau.com/", "https://maucvm.gov.br/",
                 "https://mau.com\\.cvm.gov.br/", "https://cvm.gov.br.mau.com/", "javascript:alert(1)", "", None,
                 "https://mau.com/?.cvm.gov.br/", " https://www.cvm.gov.br/", "https://www.cvm.gov.br/\nx"):
        assert tela.link_da_cvm(ruim) is None, ruim


def test_na_sua_carteira_antes_e_depois_da_compra(site, cheio):  # noqa: F811
    c = metas.com_a_compra(cheio, "ALFA3", 25.0, 50000, HOJE)
    assert (c["valor"], c["cotas"], c["compra"]) == (500000, 20, 50000)
    assert c["parte"] == pytest.approx(5000 / 9900) and c["parte_depois"] == pytest.approx(5500 / 10400)
    t = _texto(_bloco(site.get("/longo-prazo/empresa/ALFA3").text, "na-carteira"))
    assert "50,5%" in t and "52,9%" in t and "15%" in t
    c = metas.com_a_compra(cheio, "GAMA4", None, 50000, HOJE)
    assert (c["valor"], c["cotas"], c["parte"], c["parte_depois"]) == (0, 0, 0, 0)


def test_historico_do_selo_em_periodos():
    dias = [("2026-10-01", "fora"), ("2026-11-01", "quase"), ("2026-11-02", "quase"), ("2026-12-01", "aprovada")]
    p = tela.periodos_do_selo([{"data": d, "nivel": n} for d, n in dias], date(2026, 12, 11))
    assert [(x["nivel"], x["de"], x["ate"], x["dias"]) for x in p] == [
        ("fora", "2026-10-01", "2026-11-01", 31), ("quase", "2026-11-01", "2026-12-01", 30),
        ("aprovada", "2026-12-01", "2026-12-11", 10)]
    assert tela.periodos_do_selo([], HOJE) == []


# ---------------------------------------------------------------- busca
def test_busca_por_codigo_e_por_nome(site, cheio):  # noqa: F811
    def achados(q):
        return [x["ticker"] for x in site.get("/dados/longo-prazo/busca", params={"q": q}).json()["itens"]]
    assert achados("alfa3") == ["ALFA3"] and achados("energia") == ["ALFA3"] and achados("banco gama") == ["GAMA4"]
    assert achados("logistica") == ["BETA11"] and achados("") == [] and achados("%") == [] and achados("zzz") == []
    assert site.get("/longo-prazo/buscar?q=gama4", follow_redirects=False).headers["location"] == "/longo-prazo/empresa/GAMA4"
    assert "Não achei" in _texto(site.get("/longo-prazo/buscar", params={"q": "<i>x"}).text)


# ---------------------------------------------------------------- dados dos gráficos
def test_dados_dos_graficos(site, cheio):  # noqa: F811
    d = site.get("/dados/longo-prazo/preco/ALFA3").json()
    assert d["publico"] and [s["nome"] for s in d["series"]] == ["Preço", "Preço justo de hoje"]
    assert d["series"][0]["valores"][-1] == 2500 and set(d["series"][1]["valores"]) == {3242}
    assert len(site.get("/dados/longo-prazo/preco/BETA11").json()["series"]) == 1
    d = site.get("/dados/longo-prazo/dividendos/ALFA3").json()
    assert d["eixo"] == ["2021", "2022", "2023", "2024", "2025", "2026"] and d["series"][0]["valores"][0] == pytest.approx(120)
    # antes do primeiro pagamento guardado não se sabe: não vira barra de zero
    d = site.get("/dados/longo-prazo/dividendos/BETA11").json()
    assert d["eixo"] == ["2023", "2024", "2025", "2026"] and "Nenhum pagamento guardado de 2021 a 2022" in d["nota"]
    d = site.get("/dados/longo-prazo/dividendos/BETA11?passo=mes").json()
    assert len(d["eixo"]) == 12 and d["eixo"][-1] == "2026-12"
    d = site.get("/dados/longo-prazo/resultado/DELT3?conta=lucro").json()
    assert d["series"][0]["valores"] == [2e10, 1e10, -5e9, -2e10, -3e10]
    assert site.get("/dados/longo-prazo/resultado/DELT3?conta=patrimonio").json()["series"][0]["nome"] == "Patrimônio"
    for url in ("preco", "dividendos", "resultado"):
        assert site.get(f"/dados/longo-prazo/{url}/ZZZZ9").status_code == 404


def test_grafico_sem_dado_diz_uma_frase(site, con_m):  # noqa: F811
    gravar_selo(con_m, "ALFA3", "2026-12-22")
    con_m.commit()
    for url in ("preco/ALFA3", "dividendos/ALFA3", "resultado/ALFA3?conta=lucro"):
        d = site.get(f"/dados/longo-prazo/{url}").json()
        assert d["frase"], url


# ---------------------------------------------------------------- relatório
def test_relatorio_e_pdf(site, relatorio):  # noqa: F811
    t = _texto(site.get("/longo-prazo/relatorio/2026-12").text)
    assert "dezembro de 2026" in t
    r = site.get("/longo-prazo/relatorio/2026-12/pdf")
    assert r.content.startswith(b"%PDF-") and r.headers["content-type"] == "application/pdf"
    assert 'filename="longo-prazo-2026-12.pdf"' in r.headers["content-disposition"] and r.headers["cache-control"] == "no-store"
    assert "/longo-prazo/relatorio/2026-12" in site.get("/longo-prazo").text
    for mes in ("2026-11", "xx", "2026-13"):
        assert site.get(f"/longo-prazo/relatorio/{mes}").status_code == 404
        assert site.get(f"/longo-prazo/relatorio/{mes}/pdf").status_code == 404


def test_texto_de_fora_no_relatorio_sai_escapado(site, relatorio, cheio):  # noqa: F811
    sujo = json.loads(json.dumps(relatorio).replace("ALFA ENERGIA", "<img src=x onerror=alert(1)>"))
    ciclo.guardar_relatorio(cheio, sujo)
    html = site.get("/longo-prazo/relatorio/2026-12").text
    assert "<img src=x" not in html and "&lt;img src=x" in html


def test_selo_antigo_continua_com_data(site, cheio, con_m):  # noqa: F811
    con_m.execute("DELETE FROM lp_selos WHERE ticker = 'DELT3' AND data > '2026-12-01'")
    con_m.commit()
    r = site.get("/longo-prazo/empresa/DELT3")
    assert r.status_code == 200 and "20/11/2026" in _texto(r.text) and "mais de 7 dias" in _texto(r.text)


def test_objetivo_repetido_diz_a_origem(site, cheio):  # noqa: F811
    o = objetivo.Objetivo("2026-11", None, "fiis", 0.09, None, None, 30000)
    objetivo.gravar(cheio, o)
    t = _texto(_bloco(site.get("/longo-prazo").text, "pedido"))
    assert "repeti o seu último pedido" in t
    objetivo.gravar(cheio, replace(o, mes="2026-12"))
    assert "repeti o seu último pedido" not in _texto(_bloco(site.get("/longo-prazo").text, "pedido"))


# ---------------------------------------------------------------- acertos da revisão
def test_piorou_diz_quando_nao_ha_com_o_que_comparar(site, cheio, con_m):  # noqa: F811
    def piorou():
        return _texto(_bloco(site.get("/longo-prazo").text, "carteira"))
    assert "Nenhum selo piorou em 30 dias" in piorou()
    con_m.execute("DELETE FROM lp_selos WHERE data < '2026-12-01'")
    con_m.commit()
    assert "Ainda não há selos de 30 dias atrás para comparar" in piorou() and "Nenhum selo piorou" not in piorou()
    ciclo.guardar_relatorio(cheio, ciclo.montar_relatorio(cheio, con_m, HOJE))
    assert "Ainda não há selos de 30 dias" in _texto(site.get("/longo-prazo/relatorio/2026-12").text)


def test_papel_sem_selo_com_o_mercado_ja_carregado(site, cheio):  # noqa: F811
    from cerebro.investimentos import banco as inv
    inv.registrar_operacao(cheio, "2026-06-02", "NOVA3", "compra", 10, 1000, tipo="Ações")
    t = _texto(site.get("/longo-prazo/empresa/NOVA3").text)
    assert "ainda não foi avaliado" in t and "primeira carga" not in t


def test_blocos_da_carteira_e_indicadores_tem_data(site, cheio, con_m):  # noqa: F811
    html = site.get("/longo-prazo/empresa/ALFA3").text
    assert "Preços da carteira de 22/12/2026" in _texto(_bloco(html, "na-carteira"))
    t = _texto(_bloco(html, "indicadores"))
    assert "Balanço de 30/09/2026" in t and "Preço de 21/12/2026" in t and "mais de 7 dias" not in t
    assert "Preços da carteira de 22/12/2026" in _texto(_bloco(site.get("/longo-prazo").text, "carteira"))
    gravar_selo(con_m, "ALFA3", "2026-12-22", data_preco="2026-12-01")
    con_m.commit()
    cheio.execute("UPDATE inv_cotacoes SET data = '2026-12-01' WHERE ticker = 'BETA11'")
    cheio.execute("DELETE FROM inv_precos_dia WHERE ticker = 'BETA11' AND data > '2026-12-01'")
    cheio.commit()
    html = site.get("/longo-prazo/empresa/ALFA3").text
    assert "Preço de 01/12/2026. É de mais de 7 dias" in _texto(_bloco(html, "indicadores"))
    for h, id_ in ((html, "na-carteira"), (site.get("/longo-prazo").text, "carteira")):
        t = _texto(_bloco(h, id_))
        assert "Preços da carteira de 01/12/2026 a 22/12/2026" in t and "mais de 7 dias" in t


def test_selo_mais_velho_que_os_outros_mostra_a_data_dele(site, cheio, con_m):  # noqa: F811
    assert "Selo de" not in _texto(_bloco(site.get("/longo-prazo").text, "lista"))
    con_m.execute("DELETE FROM lp_selos WHERE ticker = 'ALFA3'")
    gravar_selo(con_m, "ALFA3", "2026-12-19")
    con_m.commit()
    t = _texto(_bloco(site.get("/longo-prazo").text, "lista"))
    assert t.count("Selo de 19/12/2026") == 1 and "Selos de 22/12/2026" in t


def test_preco_no_fim_de_cada_ano(site, cheio, con_m):  # noqa: F811
    import pandas as pd
    pd.DataFrame([{"data": pd.Timestamp("2025-12-30"), "ticker": "ALFA3", "fechamento": 20.0}]).to_parquet(
        cotahist.PASTA_PRECOS / "2025.parquet")
    con_m.execute("INSERT INTO lp_acoes (cnpj, fim, quantidade) VALUES ('01', '2025-12-31', 1000000000)")
    con_m.commit()
    html = _bloco(site.get("/longo-prazo/empresa/ALFA3").text, "indicadores")
    linhas = {_texto(x).split()[0]: _texto(x) for x in re.findall(r"<tr data-ano.*?</tr>", html, re.S)}
    assert list(linhas) == ["2025", "2024", "2023", "2022", "2021"]
    assert "R$ 20,00" in linhas["2025"] and " 10,0 " in linhas["2025"]
    assert linhas["2022"].count("Sem dado") == 3
    # fundo imobiliário: a B3 guardada só tem os últimos meses
    assert "data-ano" not in site.get("/longo-prazo/empresa/BETA11").text


def test_simula_a_quantidade_sugerida(site, relatorio):  # noqa: F811
    c = relatorio["compras"][0]
    html = site.get("/longo-prazo").text
    assert f'/longo-prazo/empresa/{c["ticker"]}?cotas={c["cotas"]}"' in html
    t = _texto(_bloco(site.get(f"/longo-prazo/empresa/{c['ticker']}").text, "na-carteira"))
    assert f"Comprando {c['cotas']} por" in t and "quantidade sugerida" in t
    t = _texto(_bloco(site.get("/longo-prazo/empresa/ALFA3?cotas=3").text, "na-carteira"))
    # quantidade digitada no endereço não é sugestão
    assert "Comprando 3 por R$ 75,00" in t and "quantidade sugerida" not in t and "A conta é para 3 ações" in t
    for ruim in ("0", "-1", "abc", "1e9", "99999999999"):
        r = site.get(f"/longo-prazo/empresa/ALFA3?cotas={ruim}")
        assert r.status_code == 200 and "Comprando 20 por" in _texto(r.text), ruim


def test_frases_da_tela(site, relatorio):  # noqa: F811
    html = site.get("/longo-prazo").text
    topo = _texto(html[html.index('class="topo"'):html.index('id="projecao"')])
    assert "pesa cada aporte pelo tempo" in topo and "Investimentos" in topo
    assert "pesa cada aporte" not in _texto(_bloco(html, "projecao"))
    frase = tela.textos.por_que_difere(relatorio["objetivo"])           # a mesma do Telegram e do PDF
    for h in (html, site.get("/longo-prazo/relatorio/2026-12").text):
        assert frase in _texto(_bloco(h, "compras"))
    for t in ("ALFA3", "BETA11"):
        texto = _texto(site.get(f"/longo-prazo/empresa/{t}").text)
        assert "sobre o último preço" in texto and "sobre o preço de hoje" not in texto


def test_historico_de_preco_curto_avisa(site, cheio):  # noqa: F811
    import pandas as pd
    assert site.get("/dados/longo-prazo/preco/ALFA3").json()["nota"] is None
    arquivo = cotahist.PASTA_PRECOS / "2026.parquet"
    df = pd.read_parquet(arquivo)
    df[df["data"] >= "2026-09-01"].to_parquet(arquivo)
    assert "Só há preços guardados desde 01/09/2026" in site.get("/dados/longo-prazo/preco/ALFA3").json()["nota"]


def test_quase_na_meta_nao_diz_100(site, relatorio):  # noqa: F811
    rel = json.loads(json.dumps(relatorio))
    rel["medidas"]["dividendo_mes"] = 0.0079999
    m = tela._arrumar(rel)["meta"]
    assert m["andamento"] == 99 and not m["bate_dividendo"] and m["dividendo"] != m["alvo_dividendo"]


def test_preco_justo_zero_nao_vira_reais(site, cheio, con_m):  # noqa: F811
    ind = replace(PAPEIS["DELT3"][3], patrimonio=-5e8, bazin=0.0, graham=None, preco_justo=0.0)
    gravar_selo(con_m, "DELT3", "2026-12-22", ind)
    con_m.commit()
    html = site.get("/longo-prazo/empresa/DELT3").text
    assert "Não dá para calcular: patrimônio negativo" in _texto(_regras(html)["Preço"])
    media = _texto(re.search(r'class="justo-media".*?</dd>', html, re.S)[0])
    assert "Não dá para calcular" in media and "R$ 0,00" not in media


def test_quantidade_de_acoes_atrasada_diz_o_motivo_na_pagina(site, cheio, con_m):  # noqa: F811
    ind = replace(PAPEIS["ALFA3"][3], pl=None, pvp=None, payout=None, graham=None, preco_justo=None, acoes_atrasadas=True)
    gravar_selo(con_m, "ALFA3", "2026-12-22", ind)
    con_m.commit()
    html = site.get("/longo-prazo/empresa/ALFA3").text
    motivo = "a CVM ainda mostra a quantidade de ações de antes do desdobramento ou grupamento"
    regra = _texto(_regras(html)["Preço"])
    assert "Sem dado" in regra and motivo in regra
    assert "Aprovada" not in _texto(html)
    assert motivo in _texto(_bloco(html, "justo"))


def test_lista_alterna_acoes_e_fiis_e_conta_as_aprovadas(site, cheio, con_m):  # noqa: F811
    for n in range(12):         # FIIs que pagam mais que as ações tomariam a lista toda
        gravar_selo(con_m, f"FII{n:02d}11", "2026-12-22", replace(PAPEIS["BETA11"][3], ticker=f"FII{n:02d}11", dy_12m=0.13))
    con_m.commit()
    from cerebro.longo_prazo import busca
    from cerebro.longo_prazo.selo import carregar_limites
    selos = ciclo.ler_selos(cheio, con_m)
    o = objetivo.efetivo(cheio, "2026-12")
    passaram = busca.filtrar(o, selos, None, carregar_limites())
    n = busca.contar(passaram)
    html = _bloco(site.get("/longo-prazo").text, "lista")
    tickers = re.findall(r'<li class="papel">.*?<b>(\w+)</b>', html, re.S)
    assert tickers == [s["ticker"] for s in busca.primeiros(o, passaram)] and "ALFA3" in tickers[:2]
    assert f"{n['aprovadas']} com selo Aprovada, de {n['total']} que cabem no pedido" in _texto(html)


def test_dividendo_saindo_da_conta_explica_a_falta_de_sugestao(site, cheio, con_m):  # noqa: F811
    ind = replace(PAPEIS["ALFA3"][3], dy_12m_em_30_dias=0.02, maior_pagamento_12m=0.7)
    gravar_selo(con_m, "ALFA3", "2026-12-22", ind)
    gravar_selo(con_m, "GAMA4", "2026-12-22", replace(PAPEIS["GAMA4"][3], dy_12m_em_30_dias=0.07, maior_pagamento_12m=0.9))
    con_m.commit()
    html = site.get("/longo-prazo/empresa/ALFA3").text
    t = _texto(_bloco(html, "regras"))
    assert "cai de 8% para 2% em 30 dias" in t and "selo Aprovada" in t and "não entra na sugestão de compra" in t
    lista = _texto(_bloco(site.get("/longo-prazo").text, "lista"))
    assert "cai de 8% para 2% em 30 dias" in lista and "não entra na sugestão" in lista and "veio de um pagamento só" in lista
    t = _texto(_bloco(site.get("/longo-prazo/empresa/GAMA4").text, "regras"))
    assert "veio de um pagamento só" in t and "não entra na sugestão" not in t


# ---------------------------------------------------------------- textos da IA
FEITO_POR_IA = "Texto escrito por IA"


def test_empresa_em_linguagem_simples_logo_depois_do_selo(site, cheio, con_m):  # noqa: F811
    semear_ia(con_m)
    html = site.get("/longo-prazo/empresa/ALFA3").text
    ids = re.findall(r'<section[^>]*id="([\w-]+)"', html)
    assert ids[ids.index("regras") + 1] == "explicada"
    t = _texto(_bloco(html, "explicada"))
    assert "A empresa em linguagem simples" in t and f"{FEITO_POR_IA} em 20/12/2026" in t
    for frase in (TEXTO_IA["empresa"], TEXTO_IA["selo"], *TEXTO_IA["pontos_fortes"], *TEXTO_IA["riscos"]):
        assert frase in t
    gravar_texto_ia(con_m, "empresa:BETA11", TEXTO_IA, selo="aprovada")
    con_m.execute("UPDATE lp_ia_textos SET selo = (SELECT nivel FROM lp_selos WHERE ticker = 'BETA11' ORDER BY data DESC)")
    con_m.commit()
    assert "O fundo em linguagem simples" in _texto(_bloco(site.get("/longo-prazo/empresa/BETA11").text, "explicada"))


def test_analise_da_carteira_com_a_data(site, cheio, con_m):  # noqa: F811
    semear_ia(con_m)
    t = _texto(_bloco(site.get("/longo-prazo").text, "carteira"))
    assert CARTEIRA_IA in t and f"{FEITO_POR_IA} em 20/12/2026" in t and "mais de 7 dias" not in t
    gravar_texto_ia(con_m, "carteira", {"texto": CARTEIRA_IA}, dia="2026-12-01")
    assert f"{FEITO_POR_IA} em 01/12/2026. É de mais de 7 dias" in _texto(_bloco(site.get("/longo-prazo").text, "carteira"))


@pytest.mark.parametrize("peso, palavra, classe", [
    ("favor", "Pesa a favor", "sit-passou"), ("contra", "Pesa contra", "sit-reprovou"), ("neutro", "Neutro", "sit-sem_dado")])
def test_fato_com_resumo_e_peso(site, cheio, con_m, peso, palavra, classe):  # noqa: F811
    semear_ia(con_m)
    con_m.execute("UPDATE lp_fatos SET peso = ? WHERE protocolo = 'p1'", (peso,))
    con_m.commit()
    com, sem = re.findall(r"<li>.*?</li>", _bloco(site.get("/longo-prazo/empresa/ALFA3").text, "fatos"), re.S)
    assert all(x in _texto(com) for x in ("A empresa comprou uma usina. A dívida deve subir.", palavra, FEITO_POR_IA))
    assert re.search(rf'<span class="situacao {classe}"><svg', com)
    assert "Texto escrito por IA em 19/12/2026" in _texto(com)
    con_m.execute("DELETE FROM lp_ia_textos WHERE chave = 'fato:p1'")
    con_m.commit()
    com = re.search(r"<li>.*?</li>", _bloco(site.get("/longo-prazo/empresa/ALFA3").text, "fatos"), re.S)[0]
    assert FEITO_POR_IA in _texto(com) and "IA em" not in _texto(com)
    assert "Aumento de capital" in sem and FEITO_POR_IA not in sem and "situacao" not in sem


def test_sem_texto_guardado_o_bloco_nao_existe(site, cheio, con_m):  # noqa: F811
    def conferir():
        for url in ("/longo-prazo", "/longo-prazo/empresa/ALFA3"):
            html = site.get(url).text
            assert FEITO_POR_IA not in _texto(html) and "linguagem simples" not in html and 'id="explicada"' not in html, url
    conferir()
    # pedido que não serviu ('') e texto que explica um selo que já mudou
    gravar_texto_ia(con_m, "empresa:ALFA3", TEXTO_IA, selo="quase")
    con_m.execute("INSERT INTO lp_ia_textos VALUES ('carteira', '', 'x', '2026-12-20T09:00:00-03:00', NULL)")
    con_m.commit()
    conferir()


@pytest.mark.parametrize("preparar, diz", [
    ("", ("desligados", "guia 15")), ("chave", ("ligados",)), ("chave_invalida", ("parados", "chave", "não foi aceita", "guia 15")),
    ("sem_credito", ("parados", "sem crédito")), ("limite", ("parados", "limite do mês"))])
def test_gasto_e_situacao_da_ia(site, cheio, con_m, monkeypatch, preparar, diz):  # noqa: F811
    semear_ia(con_m)
    if preparar:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "inventada")
    if preparar in ("chave_invalida", "sem_credito"):
        ia._anotar_estado(con_m, "problema", preparar)
    if preparar == "limite":
        ia._anotar_estado(con_m, "limite", ia._mes_atual())
    t = _texto(re.search(r'<div class="rodape-lp">.*?</div>', site.get("/longo-prazo").text, re.S)[0])
    assert "De onde vêm os dados" in t and "Gasto, no máximo, US$ 1,11 em dezembro de 2026" in t and "US$ 8 por mês" in t and "5,00" not in t
    assert all(x in t for x in diz), t


def test_situacao_da_ia_aparece_antes_da_primeira_carga(site):  # noqa: F811
    t = _texto(site.get("/longo-prazo").text)
    assert "guia 15" in t and "US$ 0,00" in t


def test_abrir_pagina_nao_chama_a_ia_nem_escreve_nas_tabelas_dela(site, relatorio, con_m, monkeypatch):  # noqa: F811
    semear_ia(con_m)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "inventada")        # ligada: seria capaz de chamar
    chamadas = []
    for nome in ("_criar_cliente", "_enviar", "_reservar", "_baixar_pdf"):
        monkeypatch.setattr(ia, nome, lambda *a, nome=nome, **k: chamadas.append(nome))
    tabelas = ("lp_ia_textos", "lp_ia_uso", "lp_ia_estado", "lp_ia_tentativas", "lp_fatos")
    con_m.execute("CREATE TABLE escritas (tabela TEXT)")        # os gatilhos pegam até a escrita que deixa tudo igual
    for t in tabelas:
        for acao in ("INSERT", "UPDATE", "DELETE"):
            con_m.execute(f"CREATE TRIGGER vigia_{t}_{acao} AFTER {acao} ON {t} BEGIN INSERT INTO escritas VALUES ('{t}'); END")
    con_m.commit()
    for url in ("/longo-prazo", "/longo-prazo/relatorio/2026-12", "/longo-prazo/buscar?q=energia",
                *(f"/longo-prazo/empresa/{t}" for t in PAPEIS)):
        assert site.get(url).status_code == 200, url
    assert chamadas == [] and con_m.execute("SELECT tabela FROM escritas").fetchall() == []
    con_m.execute("UPDATE lp_fatos SET peso = peso")            # o vigia funciona
    assert con_m.execute("SELECT COUNT(*) FROM escritas").fetchone()[0]


def test_texto_da_ia_sai_escapado_e_sem_link(site, cheio, con_m):  # noqa: F811
    sujo = '<script>alert(1)</script> <a href="https://mau.com">veja</a> https://mau.com [x](https://mau.com)'
    gravar_texto_ia(con_m, "empresa:ALFA3", {"empresa": sujo, "pontos_fortes": [sujo], "riscos": [sujo], "selo": sujo}, selo="aprovada")
    gravar_texto_ia(con_m, "carteira", {"texto": sujo})
    con_m.execute("UPDATE lp_fatos SET resumo = ?, peso = 'neutro' WHERE protocolo = 'p1'", (sujo,))
    con_m.commit()
    for url, vezes in (("/longo-prazo", 1), ("/longo-prazo/empresa/ALFA3", 5)):
        html = site.get(url).text
        assert html.count("&lt;script&gt;alert(1)") == vezes and "<script>alert" not in html, url
        assert not re.search(r'<[^>]*mau\.com', html), url
        assert '<meta name="format-detection" content="telephone=no">' in html, url      # o iPhone faria link de número


def test_relatorio_guardado_mostra_os_textos_dele(site, relatorio, cheio, con_m):  # noqa: F811
    def textos_da_tela():
        html = site.get("/longo-prazo/relatorio/2026-12").text
        return html, {b: _texto(_bloco(html, b)) for b in ("compras", "lista", "carteira")}
    assert FEITO_POR_IA not in _texto(textos_da_tela()[0])
    semear_ia(con_m)                                            # os de agora não entram no relatório guardado
    assert FEITO_POR_IA not in _texto(textos_da_tela()[0])
    comprado = relatorio["compras"][0]["ticker"]
    outro = next(t for t in relatorio["papeis"] if t != comprado)
    sujo = '<script>alert(1)</script> https://mau.com'
    ciclo.guardar_relatorio(cheio, relatorio | {"textos_ia": {comprado: "Texto da comprada.", outro: sujo, "carteira": "Texto da carteira."}})
    html, blocos = textos_da_tela()
    assert f"{FEITO_POR_IA} Texto da comprada." in blocos["compras"] and "Texto da comprada." not in blocos["lista"]
    assert blocos["lista"].count(FEITO_POR_IA) == 1 and "https://mau.com" in blocos["lista"]
    assert f"{FEITO_POR_IA} Texto da carteira." in blocos["carteira"]
    assert "<script>alert" not in html and not re.search(r"<[^>]*mau\.com", html) and "telephone=no" in html


# ---------------------------------------------------------------- dados parados e arquivos estragados
def test_dados_parados_dizem_espere_na_tela_e_no_relatorio(site, cheio, con_m, monkeypatch):  # noqa: F811
    con_m.execute("DELETE FROM lp_selos WHERE data > '2026-12-01'")
    con_m.commit()
    ciclo.guardar_relatorio(cheio, ciclo.montar_relatorio(cheio, con_m, HOJE))
    for endereco in ("/longo-prazo", "/longo-prazo/relatorio/2026-12"):
        t = _texto(_bloco(site.get(endereco).text, "compras"))
        assert "Este mês, espere: dados parados desde 20/11." in t, endereco


@pytest.mark.parametrize("arquivo", ["config/longo_prazo.yaml", "data/longo_prazo.db"])
def test_arquivo_estragado_mostra_pagina_que_explica(site, cheio, tmp_path, monkeypatch, arquivo):  # noqa: F811
    from tests.test_vigia import estragar
    estragar(monkeypatch, tmp_path, arquivo)
    for endereco in ("/longo-prazo", "/longo-prazo/empresa/ALFA3"):
        r = site.get(endereco)
        t = _texto(r.text)
        assert r.status_code == 503 and arquivo in t and "guia 15" in t, endereco
        assert "Traceback" not in t and str(tmp_path) not in t
    r = site.get("/dados/longo-prazo/busca?q=ALFA3")
    assert r.status_code == 503 and arquivo in r.json()["detail"]
    assert site.get("/investimentos").status_code == 200


def test_outro_erro_continua_sendo_erro(site, monkeypatch):  # noqa: F811
    def quebra(*a):
        raise RuntimeError("defeito do programa")
    monkeypatch.setattr(tela, "inicio", quebra)
    with pytest.raises(RuntimeError):
        site.get("/longo-prazo")
