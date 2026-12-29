"""Telas Investimentos e Dividendos: mesmos números dos cálculos, filtros, avisos e formulários."""

import asyncio
import re
from datetime import timedelta

import pytest

from cerebro.financas import banco as fin
from cerebro.coleta.b3_dividendos import EventoCotas
from cerebro.investimentos import banco as inv, carteira, cotacoes, desdobramentos, dividendos, evolucao
from cerebro.web.rotas import investimentos as rota
from comum.dinheiro import brl
from tests.test_web import HOJE, _investir, _texto, con, site  # noqa: F401  (con e site são fixtures)

FIXO = "Estimativa, valor bruto. O mês é aproximado."
PAGINAS = ["/investimentos", "/investimentos/lancamentos", "/investimentos/importar/resultado", "/dividendos"]


def _bloco(html: str, id_: str) -> str:
    return re.search(rf'<section[^>]*id="{id_}".*?</section>', html, re.S)[0]


def _erro(html: str, bloco: str, campo: str) -> str:
    """Mensagem ao lado do campo recusado, dentro do bloco do formulário."""
    rotulo = next(x for x in re.findall(r"<label.*?</label>", _bloco(html, bloco), re.S) if f'name="{campo}"' in x)
    assert 'aria-invalid="true"' in rotulo and html.count('aria-invalid="true"') == 1, rotulo
    return _texto(re.search(r'<strong class="campo-erro".*?</strong>', rotulo, re.S)[0])


def _evento(con, ticker, dia, valor, tipo="dividendo"):  # noqa: F811
    con.execute("INSERT INTO inv_eventos_cota (ticker, data, tipo, valor) VALUES (?, ?, ?, ?)", (ticker, dia, tipo, valor))
    con.commit()


@pytest.fixture
def cheia(con):  # noqa: F811
    """Uma ação que ganha, um FII que perde, dividendos com e sem ativo, e previsão para dezembro."""
    _investir(con)                                                      # ALFA3: 100 x 20 -> 25
    _investir(con, "OMIC11", preco=10_000, hoje=9_000, qtd=10, tipo="FII")
    _evento(con, "ALFA3", "2025-12-28", 0.5)
    _evento(con, "OMIC11", "2026-03-10", 1)
    inv.registrar_provento(con, "2026-03-20", "OMIC11", "Rendimento", 1_000)
    inv.registrar_provento(con, "2026-11-20", "ALFA3", "JCP", 7_000)
    inv.registrar_provento(con, "2026-11-25", None, "Dividendo", 900)
    inv.registrar_provento(con, "2025-06-20", "ALFA3", "Dividendo", 3_300)
    return con


# ---------------------------------------------------------------- abrir
def test_paginas_vazias(site):  # noqa: F811
    for url in PAGINAS + ["/investimentos?ativo=NADA3&tipo=xx&p=yy&ordem=zz", "/dividendos?ano=xx&mes=99&tipo=zz&ativo=NADA3",
                          "/dividendos?ano=2024&mes=2024-13", "/dividendos?ano=0", "/investimentos/lancamentos?corretora=zz&p=datas&de=xx",
                          "/investimentos?registrar=ALFA3&dia=zz"]:
        r = site.get(url)
        assert r.status_code == 200, url
        assert 'class="largura conteudo antiga"' not in r.text, url     # visual novo
    assert "Nenhuma operação lançada" in _texto(site.get("/investimentos").text)
    assert "/investimentos#importar" in site.get("/investimentos").text
    t = _texto(site.get("/dividendos").text)
    assert "Nenhum dividendo" in t and "Importar investimentos" in t


def test_menu_e_inicio_levam_as_paginas(site, cheia):  # noqa: F811
    html = site.get("/").text
    nav = re.search(r'<nav class="menu".*?</nav>', html, re.S)[0]
    assert 'href="/dividendos"' in nav
    assert 'href="/dividendos"' in _bloco(html, "dividendos") and 'href="/investimentos"' in _bloco(html, "alocacao")


# ---------------------------------------------------------------- Investimentos
def test_topo_e_tabela_iguais_ao_calculo(site, cheia):  # noqa: F811
    html = site.get("/investimentos").text
    pos = carteira.calcular(cheia)
    tot = carteira.totais(pos)
    assert _texto(re.search(r'<p class="topo-numero">(.*?)</p>', html, re.S)[1]).strip() == brl(tot["valor_atual"])
    t = _texto(_bloco(html, "carteira"))
    for p in pos:
        for v in (p.valor_atual, p.custo, p.cotacao, round(p.preco_medio)):
            assert brl(v) in t, (p.ticker, v)
        assert brl(p.resultado, sinal=True) in t
    assert "+25,0%" in t and "−10,0%" in t and "73,5%" in t and "26,5%" in t
    assert brl(7_000) in t and brl(1_000) in t                          # dividendos em 12 meses de cada um
    assert "22/12/2026" in t                                            # data do preço


def test_tabela_ordenada_pelo_endereco(site, cheia):  # noqa: F811
    def ordem(q):
        html = _bloco(site.get(f"/investimentos?{q}").text, "carteira")
        corpo = re.search(r"<tbody>.*?</tbody>", html, re.S)[0]
        return re.findall(r'<b class="ativo-codigo">(\w+)</b>', corpo), html
    assert ordem("")[0] == ["ALFA3", "OMIC11"]                          # maior valor primeiro
    assert ordem("ordem=valor-asc")[0] == ["OMIC11", "ALFA3"]
    assert ordem("ordem=ativo-desc")[0] == ["OMIC11", "ALFA3"]
    assert ordem("ordem=pct-asc")[0] == ["OMIC11", "ALFA3"]
    lista, html = ordem("ordem=quantidade-asc")
    assert lista == ["OMIC11", "ALFA3"]
    assert re.findall(r'aria-sort="(\w+)"', html) == ["ascending"]
    assert 'data-escolhe="ordem=quantidade-desc"' in html               # tocar de novo inverte
    assert ordem("tipo=FII")[0] == ["OMIC11"]


def test_ativo_sem_preco_fica_no_fim_da_ordem(site, con):  # noqa: F811
    _investir(con)
    inv.registrar_operacao(con, "2026-01-05", "BETA4", "compra", 1, 100)
    for sentido in ("asc", "desc"):
        html = _bloco(site.get(f"/investimentos?ordem=preco-{sentido}").text, "carteira")
        assert re.findall(r'<b class="ativo-codigo">(\w+)</b>', html)[-1] == "BETA4", sentido


def test_ativo_escolhido_mostra_o_que_e_dele(site, cheia):  # noqa: F811
    inv.registrar_operacao(cheia, "2026-02-10", "OMIC11", "compra", 1, 9_800)
    html = site.get("/investimentos?ativo=OMIC11").text
    assert re.search(r'<option value="OMIC11" selected', html)
    t = _texto(_bloco(html, "ativo"))
    assert "OMIC11" in t and "10/02/2026" in t and brl(9_800) in t and brl(1_000) in t
    assert "ALFA3" not in t and brl(7_000) not in t
    assert "Previsto" in t                                              # março de 2027
    assert "hidden" in re.search(r'<section[^>]*id="ativo"[^>]*>', site.get("/investimentos").text)[0]
    # vendido por inteiro continua com histórico
    inv.registrar_operacao(cheia, "2026-06-10", "ALFA3", "venda", 100, 2_600)
    html = site.get("/investimentos?ativo=ALFA3").text
    assert "ALFA3 (vendido)" in _texto(html) and brl(2_600) in _texto(_bloco(html, "ativo"))


def test_evolucao_diz_ate_quando_vai_o_cdi(site, cheia, monkeypatch):  # noqa: F811
    import pandas as pd
    monkeypatch.setattr(evolucao, "ler_cdi", lambda: pd.Series([.0005], index=pd.to_datetime(["2026-12-03"])))
    d = site.get("/dados/evolucao?ativo=ALFA3").json()
    assert "CDI" in d["nota"] and "03/12/2026" in d["nota"] and "repete" in d["nota"]
    assert [s["nome"] for s in d["series"]] == ["Valor da carteira", "Quanto você colocou", "Se estivesse no CDI"]
    monkeypatch.setattr(evolucao, "ler_cdi", lambda: None)
    assert site.get("/dados/evolucao").json()["nota"] is None


def test_variacao_em_reais_ou_porcentagem(site, cheia):  # noqa: F811
    _investir(cheia, "MINI3", preco=100, hoje=200, qtd=1)
    d = site.get("/dados/variacao").json()
    assert d["medida"] == "pct" and [i["nome"] for i in d["itens"]] == ["MINI3", "ALFA3", "OMIC11"]
    d = site.get("/dados/variacao?medida=valor").json()
    assert d["medida"] == "valor" and [i["nome"] for i in d["itens"]] == ["ALFA3", "MINI3", "OMIC11"]
    assert site.get("/dados/variacao?medida=xx&tipo=FII").json()["medida"] == "pct"


def test_texto_do_usuario_escapado(site, con):  # noqa: F811
    ruim = '<img src=x onerror=alert(1)>'
    inv.registrar_operacao(con, "2026-01-05", ruim, "compra", 1, 1_000, tipo="Renda fixa", nome=ruim, corretora=ruim)
    fin.salvar_conta(con, "<b>Conta</b>", "corrente", 0)
    for url in PAGINAS + ["/investimentos?ativo=%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E"]:
        html = site.get(url).text
        assert "<img" not in html.lower() and "<b>Conta" not in html, url


# ---------------------------------------------------------------- desdobramento
def test_aviso_de_desdobramento(site, con):  # noqa: F811
    _investir(con)
    assert "Desdobramento" not in _texto(site.get("/investimentos").text)
    _evento(con, "ALFA3", "2026-05-12", 2, "desdobramento")
    html = site.get("/investimentos").text
    assert "Desdobramento de ALFA3 em 12/05/2026" in _texto(html)
    link = re.search(r'href="(/investimentos\?registrar=[^"]+)"', html)[1].replace("&amp;", "&")
    form = _bloco(site.get(link).text, "lancar")
    assert 'value="ALFA3"' in form and 'value="100"' in form and 'value="2026-05-12"' in form and 'value="0,00"' in form
    r = site.post("/investimentos/operacao", data={"operacao": "compra", "ticker": "ALFA3", "quantidade": "100", "preco": "0,00",
                                                   "data": "2026-05-12"}, follow_redirects=False)
    assert "erro" not in r.headers["location"]
    assert "Desdobramento de" not in _texto(site.get("/investimentos").text)


# ---------------------------------------------------------------- formulários com conta
def test_operacao_com_conta_mexe_no_saldo(site, con):  # noqa: F811
    corrente = fin.salvar_conta(con, "Banco Azul", "corrente", 100_000)
    corretora = fin.salvar_conta(con, "Corretora Um", "carteira", 0)
    cartao = fin.salvar_conta(con, "Cartão Roxo", "cartao", 0)
    saldo = lambda i: fin.conta(con, i)["saldo"] if "saldo" in fin.conta(con, i) else \
        next(c["saldo"] for c in fin.contas(con) if c["id"] == i)       # noqa: E731
    html = site.get("/investimentos").text
    form, prov = _bloco(html, "lancar"), _bloco(html, "lancar-provento")
    assert "Tirar o dinheiro de" in _texto(form) and "Pôr o dinheiro em" in _texto(prov)
    for f in (form, prov):
        opcoes = re.search(r'<select name="conta_id".*?</select>', f, re.S)[0]
        assert re.search(r'<option value="">Não mexer no saldo', opcoes)
        assert "Banco Azul" in opcoes and "Corretora Um" in opcoes and "Cartão Roxo" not in opcoes
    op = {"operacao": "compra", "ticker": "ALFA3", "quantidade": "10", "preco": "20,00", "taxas": "1,00", "data": "2026-12-01"}
    site.post("/investimentos/operacao", data=op)
    assert saldo(corrente) == 100_000                                   # padrão: não mexe
    r = site.post("/investimentos/operacao", data={**op, "conta_id": corrente}, follow_redirects=False)
    assert "erro" not in r.headers["location"] and saldo(corrente) == 79_900
    r = site.post("/investimentos/provento", data={"ticker": "ALFA3", "valor": "12,34", "tipo": "JCP", "data": "2026-12-02",
                                                   "conta_id": corretora}, follow_redirects=False)
    assert "erro" not in r.headers["location"] and saldo(corretora) == 1_234
    antes = len(inv.operacoes(con))
    for ruim in (cartao, "999", "abc", "-1"):
        r = site.post("/investimentos/operacao", data={**op, "conta_id": ruim}, follow_redirects=False)
        assert r.status_code == 422 and "escolha uma conta" in _erro(r.text, "lancar", "conta_id").lower(), ruim
    assert len(inv.operacoes(con)) == antes


# ---------------------------------------------------------------- lançamentos
def test_lancamentos_por_corretora_e_periodo(site, con):  # noqa: F811
    inv.registrar_operacao(con, "2024-06-03", "ALFA3", "compra", 10, 2_000, corretora="XP")
    inv.registrar_operacao(con, "2026-11-03", "BETA4", "compra", 10, 1_000, taxas=50, corretora="Rico")
    inv.registrar_operacao(con, "2026-11-04", "BETA4", "venda", 5, 1_000, taxas=50, corretora="Rico")
    inv.registrar_provento(con, "2026-11-10", "BETA4", "JCP", 777, corretora="Rico")
    linhas = lambda q: _texto(_bloco(site.get(f"/investimentos/lancamentos?{q}").text, "operacoes"))    # noqa: E731
    assert "BETA4" in linhas("") and "ALFA3" not in linhas("")          # padrão: 1 ano
    assert "ALFA3" in linhas("p=tudo") and "BETA4" in linhas("p=tudo")
    t = linhas("p=tudo&corretora=XP")
    assert "ALFA3" in t and "BETA4" not in t
    assert "Nenhuma operação" in linhas("corretora=XP")
    assert brl(10_050) in linhas("") and brl(4_950) in linhas("")       # taxa soma na compra e sai da venda
    html = site.get("/investimentos/lancamentos").text
    assert brl(777) in _texto(_bloco(html, "proventos"))
    assert "/investimentos/operacao/2/apagar" in html and "/investimentos/provento/1/apagar" in html


# ---------------------------------------------------------------- Dividendos
def test_total_do_ano_igual_ao_calculo(site, cheia):  # noqa: F811
    r = dividendos.ano(cheia, 2026, HOJE)
    assert r == {"recebido": 8_900, "previsto": 5_000, "total": 13_900}
    html = site.get("/dividendos").text
    topo = _texto(re.search(r'<section class="topo".*?</section>', html, re.S)[0])
    for v in r.values():
        assert brl(v) in topo
    assert "Recebido em 2026" in topo and "Previsto até dezembro" in topo
    assert site.get("/dados/dividendos?ano=2026").json()["numeros"] == r
    t = _texto(_bloco(html, "por-ativo"))
    assert brl(8_900) in t and brl(5_000) in t and brl(13_900) in t     # o rodapé fecha com o ano
    anos = site.get("/dados/dividendos?passo=ano").json()
    assert anos["passo"] == "ano" and anos["eixo"] == ["2025", "2026", "2027"]
    assert [s["valores"][1] for s in anos["series"]] == [8_900, 5_000]


def test_aviso_e_linha_sem_ativo(site, con):  # noqa: F811
    _investir(con)
    inv.registrar_provento(con, "2026-02-14", "ALFA3", "Dividendo", 1_000)
    inv.registrar_provento(con, "2026-02-10", None, "JCP", 900)
    html = site.get("/dividendos").text
    t = _texto(html)
    assert "Último provento lançado em 14/02/2026" in t
    assert 'href="/investimentos#importar">Importar investimentos</a></span>' in html
    passos = _texto(_bloco(site.get("/investimentos").text, "importar"))
    assert "Área do Investidor" in passos and "Extratos" in passos and "Movimentação" in passos
    linha = _texto(_bloco(html, "por-ativo"))
    assert "Sem ativo identificado" in linha and brl(900) in linha and brl(1_900) in linha
    assert "Sem ativo identificado" not in _texto(_bloco(site.get("/dividendos?ativo=ALFA3").text, "por-ativo"))
    inv.registrar_provento(con, "2026-12-14", "ALFA3", "Dividendo", 1_000)
    assert "Último provento lançado" not in _texto(site.get("/dividendos").text)


def test_previsto_tem_rotulo_e_texto_fixo(site, cheia):  # noqa: F811
    html = site.get("/dividendos").text
    assert FIXO in _texto(html)
    item = re.search(r'<li class="conta[^"]*previsto.*?</li>', _bloco(html, "mes"), re.S)[0]
    assert "Previsto" in _texto(item) and "ALFA3" in item and brl(5_000) in _texto(item)
    d = site.get("/dados/dividendos?ano=2026").json()
    assert d["series"][1]["nome"] == "Previsto" and d["series"][1]["estilo"] == "previsto" and d["nota"] == FIXO


def test_mes_escolhido(site, cheia):  # noqa: F811
    for q in ("ano=2026&mes=11", "ano=2026&mes=2026-11"):
        b = _bloco(site.get(f"/dividendos?{q}").text, "mes")
        t = _texto(b)
        assert "novembro" in t.lower() and brl(7_000) in t and brl(900) in t and brl(1_000) not in t, q
        assert 'data-passo="-1"' in b and 'data-passo="1"' in b
    assert "dezembro de 2025" in _texto(_bloco(site.get("/dividendos?ano=2025").text, "mes")).lower()


def test_filtros_combinados(site, cheia):  # noqa: F811
    def blocos(q):
        html = site.get(f"/dividendos?{q}").text
        return _texto(_bloco(html, "por-ativo")), _texto(_bloco(html, "por-tipo"))
    ativo, tipo = blocos("ano=2026&tipo=FII")
    assert "OMIC11" in ativo and "ALFA3" not in ativo and "Rendimento" in tipo and "JCP" not in tipo
    ativo, tipo = blocos("ano=2025&ativo=ALFA3")
    assert brl(3_300) in ativo and brl(7_000) not in ativo and "Dividendo" in tipo
    assert "Nenhum dividendo" in blocos("ano=2025&tipo=FII")[0]
    ativo, _ = blocos("ano=tudo")
    assert brl(7_000 + 3_300) in ativo and "OMIC11" in ativo
    n = site.get("/dados/dividendos?ano=2026&tipo=Ações&ativo=ALFA3&mes=2026-11").json()
    assert n["numeros"] == dividendos.ano(cheia, 2026, HOJE, ["Ações"], ["ALFA3"]) and len(n["eixo"]) == 12
    v = site.get("/investimentos?tipo=FII&ordem=ativo-asc&p=30d").text
    assert re.search(r'<option value="FII" selected', v) and re.search(r'value="30d"[^>]*checked', v)
    assert "ALFA3" not in _texto(_bloco(v, "carteira"))


def test_quantidade_por_extenso():
    assert [rota.cotas(q) for q in (10, 1234567, 0.5, 12.345678)] == ["10", "1.234.567", "0,5", "12,345678"]


# ---------------------------------------------------------------- formulário recusado
OPERACAO = {"operacao": "venda", "ticker": "alfa3", "tipo": "Ações", "quantidade": "150", "preco": "20,00", "taxas": "1,50",
            "corretora": "Rico", "data": "2026-12-01", "conta_id": ""}
PROVENTO = {"ticker": "ALFA3", "valor": "12,34", "tipo": "JCP", "data": "2026-12-02", "corretora": "XP", "conta_id": ""}


def _valores(html: str, bloco: str) -> dict:
    b = _bloco(html, bloco)
    v = {}
    for tag in re.findall(r"<input[^>]*>", b):
        v[re.search(r'name="([^"]*)"', tag)[1]] = (re.search(r'value="([^"]*)"', tag) or ["", ""])[1]
    for nome, miolo in re.findall(r'<select name="([^"]*)"[^>]*>(.*?)</select>', b, re.S):
        escolhido = re.search(r'<option(?: value="([^"]*)")? selected>([^<]*)', miolo)
        v[nome] = (escolhido[1] if escolhido[1] is not None else escolhido[2]) if escolhido else ""
    return v


def test_recusa_fica_no_formulario_com_o_que_foi_digitado(site, con):  # noqa: F811
    corretora = fin.salvar_conta(con, "Corretora Um", "carteira", 0)
    _investir(con)
    r = site.post("/investimentos/operacao", data={**OPERACAO, "conta_id": corretora, "volta": "p=30d&ativo=ALFA3&aviso=x"})
    assert r.status_code == 422
    assert "Você tinha 100 cotas de ALFA3" in _erro(r.text, "lancar", "quantidade")
    v = _valores(r.text, "lancar")
    assert {k: v[k] for k in OPERACAO} == {**OPERACAO, "conta_id": str(corretora)}
    assert v["volta"] == "p=30d&amp;ativo=ALFA3"
    assert re.search(r'name="p" value="30d" checked', r.text)            # os filtros continuam
    r = site.post("/investimentos/provento", data={**PROVENTO, "data": "2027-01-01"})
    assert "futuro" in _erro(r.text, "lancar-provento", "data")
    assert {k: v for k, v in _valores(r.text, "lancar-provento").items() if k in PROVENTO} == {**PROVENTO, "data": "2027-01-01"}
    assert _valores(r.text, "lancar")["quantidade"] == ""                # o outro formulário fica limpo
    assert len(inv.operacoes(con)) == 1 and not inv.proventos(con)


@pytest.mark.parametrize("campo,ruim", [
    ("quantidade", "abc"), ("quantidade", "0"), ("quantidade", "9" * 400), ("quantidade", ""), ("quantidade", "0,123456789"),
    ("preco", "x"), ("preco", ""), ("preco", "9" * 400), ("preco", "-1"), ("taxas", "-1"), ("taxas", "abc"), ("ticker", " "), ("ticker", ""),
    ("data", "2026-02-30"), ("data", "1989-12-31"), ("data", "2026-12-23"), ("conta_id", "999"), ("operacao", "")])
def test_operacao_aponta_o_campo(site, con, campo, ruim):  # noqa: F811
    r = site.post("/investimentos/operacao", data={**OPERACAO, "operacao": "compra", campo: ruim})
    assert r.status_code == 422
    erro = _erro(r.text, "lancar", campo)
    assert not re.search("inválid|could not|out of range|isoformat|float", erro) and erro.endswith(".") and len(erro) < 160
    assert not inv.operacoes(con)


def test_primeiro_campo_errado_na_ordem_da_tela(site):  # noqa: F811
    r = site.post("/investimentos/operacao", data={**OPERACAO, "data": "1900-01-01", "quantidade": "abc", "taxas": "x"})
    assert "1990" in _erro(r.text, "lancar", "data")
    r = site.post("/investimentos/provento", data={**PROVENTO, "valor": "abc", "data": "1900-01-01"})
    assert "Não entendi" in _erro(r.text, "lancar-provento", "valor")


def test_valor_da_renda_fixa_recusado(site, con):  # noqa: F811
    inv.registrar_operacao(con, "2026-01-05", "CDB A", "compra", 1, 1_000, tipo="Renda fixa")
    inv.registrar_operacao(con, "2026-01-05", "CDB B", "compra", 1, 1_000, tipo="Renda fixa")
    for ruim in ("0", "-5", "abc", "9" * 400, "99999999999", ""):
        r = site.post("/investimentos/cotacao-manual", data={"ticker": "CDB B", "valor": ruim})
        assert r.status_code == 422 and _erro(r.text, "precos", "valor"), ruim
        assert _valores(r.text, "precos") | {"volta": ""} == {"ticker": "CDB B", "valor": ruim, "volta": ""}
    assert not con.execute("SELECT 1 FROM inv_cotacoes").fetchone()


def test_texto_recusado_sai_escapado(site):  # noqa: F811
    ruim = '"><img src=x onerror=alert(1)>'
    r = site.post("/investimentos/operacao", data={**OPERACAO, "quantidade": ruim, "ticker": ruim, "volta": "ativo=" + ruim})
    assert r.status_code == 422 and "<img" not in r.text


def test_endereco_do_formulario_leva_a_pagina(site):  # noqa: F811
    for url in ("operacao", "provento", "cotacao-manual"):
        r = site.get(f"/investimentos/{url}", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/investimentos"


def test_gravar_mantem_os_filtros(site, con):  # noqa: F811
    _investir(con)
    volta = "p=30d&tipo=A%C3%A7%C3%B5es&ordem=pct-asc&registrar=ALFA3&dia=2026-01-01&erro=1&aviso=velho&xx=1"
    for url, d in (("operacao", {**OPERACAO, "quantidade": "1"}), ("provento", PROVENTO)):
        r = site.post(f"/investimentos/{url}", data={**d, "volta": volta}, follow_redirects=False)
        assert r.status_code == 303
        destino = r.headers["location"]
        assert destino.startswith("/investimentos?p=30d&tipo=A%C3%A7%C3%B5es&ordem=pct-asc&aviso=") and "velho" not in destino
        assert "registrar" not in destino and "erro" not in destino and "xx" not in destino
    html = site.get("/investimentos?p=30d&ordem=pct-asc").text
    assert all(_valores(html, b)["volta"] == "p=30d&amp;ordem=pct-asc" for b in ("lancar", "lancar-provento"))


def test_quantidade_com_oito_casas(site, con):  # noqa: F811
    r = site.post("/investimentos/operacao", data={**OPERACAO, "operacao": "compra", "ticker": "Tesouro X", "quantidade": "0,12345678",
                                                   "preco": "3.000,00", "tipo": "Renda fixa"}, follow_redirects=False)
    assert r.status_code == 303 and inv.operacoes(con)[0]["quantidade"] == 0.12345678
    for url in ("/investimentos?ativo=TESOURO X", "/investimentos/lancamentos"):
        assert "0,12345678" in _texto(site.get(url).text), url


def test_dividendo_de_nome_da_lista(site, con):  # noqa: F811
    inv.registrar_operacao(con, "2026-01-05", "TESOURO IPCA 2035", "compra", 1, 1_000, tipo="Renda fixa")
    assert '<option value="TESOURO IPCA 2035">' in site.get("/investimentos").text
    site.post("/investimentos/provento", data={**PROVENTO, "ticker": "TESOURO IPCA 2035"})
    assert inv.proventos(con)[0]["ticker"] == "TESOURO IPCA 2035"


def test_dispensar_aviso(site, con):  # noqa: F811
    _investir(con)
    _evento(con, "ALFA3", "2026-05-12", 2, "desdobramento")
    _evento(con, "ALFA3", "2026-06-12", 0.5, "desdobramento")
    html = site.get("/investimentos?p=30d").text
    assert html.count("/investimentos/desdobramento/dispensar") == 2
    r = site.post("/investimentos/desdobramento/dispensar", data={"ticker": "ALFA3", "data": "2026-06-12", "volta": "p=30d"},
                  follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/investimentos?p=30d&aviso=")
    t = _texto(site.get("/investimentos").text)
    assert "Grupamento de" not in t and "Desdobramento de ALFA3 em 12/05/2026" in t


# ---------------------------------------------------------------- mês de outro ano
def test_ano_e_mes_nao_se_misturam(site, cheia):  # noqa: F811
    inv.registrar_provento(cheia, "2025-12-10", "ALFA3", "JCP", 4_321)
    html = site.get("/dividendos?ano=2025&mes=2026-03").text
    mes = _texto(_bloco(html, "mes"))
    assert "Dezembro de 2025" in mes and "43,21" in mes and "arço" not in mes
    assert 'name="mes" value=""' in html
    assert "Junho de 2025" in _texto(_bloco(site.get("/dividendos?mes=2025-06").text, "mes"))
    assert "Março" in _texto(_bloco(site.get("/dividendos?ano=tudo&mes=2026-03").text, "mes"))


# ---------------------------------------------------------------- desdobramento automático
def _automatico(con, ticker="ALFA3", fator=2, especie="desdobramento"):  # noqa: F811
    _evento(con, ticker, "2026-05-12", fator, "desdobramento")
    con.execute("UPDATE inv_operacoes SET criado_em = data")        # lançadas na época
    con.commit()
    lista = lambda raiz: [EventoCotas("ACNOR", "2026-05-11", fator, especie)]      # noqa: E731
    assert desdobramentos.lancar(con, lista, lambda *a: {})["lancados"] == 1


def test_automatico_aparece_uma_vez_e_da_para_desfazer(site, con):  # noqa: F811
    _investir(con)
    _automatico(con)
    html = site.get("/investimentos").text
    aviso = _texto(html[html.index('id="automaticos"'):html.index('class="grade"')])
    assert "cada cota virou 2. Você tinha 100, agora tem 200" in aviso and "R$ 20,00 para R$ 10,00" in aviso
    assert "Faltam" not in _texto(html)
    numero = carteira.automaticos(con)[0]["ajuste"]
    for tela in ("/investimentos/lancamentos?p=tudo", "/investimentos?ativo=ALFA3"):
        assert "100 para 200" in _texto(site.get(tela).text), tela
    r = site.post("/investimentos/desdobramento/visto", data={"ids": str(numero), "volta": "p=30d"}, follow_redirects=False)
    assert r.headers["location"].startswith("/investimentos?p=30d&aviso=")
    assert 'id="automaticos"' not in site.get("/investimentos").text

    r = site.post("/investimentos/desdobramento/desfazer", data={"id": str(numero), "tela": "lancamentos"})
    assert "voltou a ser a de antes" in _texto(r.text) and "Desfeito" in _texto(_bloco(r.text, "operacoes"))
    assert carteira.calcular(con)[0].quantidade == 100
    assert "Desdobramento de" not in _texto(site.get("/investimentos").text)
    assert "já tinha mudado" in _texto(site.post("/investimentos/desdobramento/desfazer", data={"id": str(numero)}).text)
    site.post("/investimentos/desdobramento/refazer", data={"id": str(numero), "tela": "lancamentos", "hoje": "100.0", "ficaria": "200.0"})
    assert carteira.calcular(con)[0].quantidade == 200


def test_varios_automaticos_num_aviso_so(site, con):  # noqa: F811
    for t in ("ALFA3", "BETA3", "GAMA3"):
        _investir(con, t)
        _automatico(con, t, 1.1, "bonificacao")
    html = site.get("/investimentos").text
    assert html.count("lembrete-alto") == 1 and "3 mudanças" in _texto(html) and html.count("Desfazer o lançamento") == 3
    assert "imposto de renda" in _texto(html)


def test_aviso_diz_por_que_nao_lancou(site, con):  # noqa: F811
    _investir(con)
    con.execute("UPDATE inv_operacoes SET criado_em = data")
    _evento(con, "ALFA3", "2026-05-12", 0.1, "desdobramento")
    desdobramentos.lancar(con, lambda raiz: [], lambda *a: {})
    t = _texto(site.get("/investimentos").text)
    assert "cada 10 cotas viraram 1" in t and "não mostra esse evento" in t


@pytest.mark.parametrize("acao, dados", [("desfazer", {}), ("desfazer", {"id": "x"}), ("nada", {"id": "1"}), ("refazer", {"id": "9" * 40}),
                                         ("visto", {"ids": "a,,²"})])
def test_pedido_estranho_nao_quebra(site, acao, dados):  # noqa: F811
    assert site.post(f"/investimentos/desdobramento/{acao}", data=dados).status_code == 200


def test_desfazer_com_venda_depois(site, con):  # noqa: F811
    _investir(con)
    _automatico(con)
    inv.registrar_operacao(con, "2026-06-10", "ALFA3", "venda", 150, 1_000)
    r = site.post("/investimentos/desdobramento/desfazer", data={"id": str(carteira.automaticos(con)[0]["ajuste"])})
    assert "Não desfiz" in _texto(r.text) and carteira.calcular(con)[0].quantidade == 50


def test_lancar_pelo_aviso_com_um_toque(site, con):  # noqa: F811
    _investir(con)
    _evento(con, "ALFA3", "2026-05-12", 0.1, "desdobramento")
    html = site.get("/investimentos?p=30d").text
    assert "Hoje você tem 100; se tocar em Lançar, fica com 10." in _texto(html) and "Lançar ALFA3, de 100 para 10" in html
    r = site.post("/investimentos/desdobramento/lancar", data={"ticker": "ALFA3", "data": "2026-05-12", "volta": "p=30d", "hoje": "9.0", "ficaria": "1.0"})
    assert "mudaram desde que a página foi aberta" in _texto(r.text) and carteira.calcular(con)[0].quantidade == 100
    campos = dict(re.findall(r'name="(hoje|ficaria)" value="([^"]+)"', html))
    r = site.post("/investimentos/desdobramento/lancar", data={"ticker": "ALFA3", "data": "2026-05-12", "volta": "p=30d", **campos})
    assert "ALFA3 foi de 100 para 10" in _texto(r.text) and "Grupamento de" not in _texto(r.text) and 'id="automaticos"' not in r.text
    assert "Confirmado por você" in site.get("/investimentos/lancamentos?p=tudo").text
    assert "já não estava" in _texto(site.post("/investimentos/desdobramento/lancar", data={"ticker": "ALFA3", "data": "2026-05-12"}).text)
    assert site.post("/investimentos/desdobramento/lancar", data={}).status_code == 200


def test_aviso_do_que_saiu_da_conta(site, con, monkeypatch):  # noqa: F811
    pedidos = []
    monkeypatch.setattr(desdobramentos, "rever", lambda con, ticker=None: pedidos.append(ticker))
    _investir(con)
    _automatico(con)
    site.post("/investimentos/operacao", data={"operacao": "compra", "ticker": "ALFA3", "quantidade": "50", "preco": "20,00", "data": "2026-02-13"})
    html = site.get("/investimentos").text
    t = _texto(html)
    assert "tirou da conta, porque surgiu uma dúvida" in t and "fica com 300" in t and "Faltam" not in t and "Dispensar deixa em 150" in t
    assert pedidos == ["ALFA3"]
    for tela in ("/", "/dividendos", "/longo-prazo", "/relatorios"):
        assert "A quantidade de ALFA3 pode estar errada" in _texto(site.get(tela).text), tela
    r = site.post("/investimentos/desdobramento/dispensar", data={"ticker": "ALFA3", "data": "2026-05-12"})
    assert "ALFA3 continua com 150" in _texto(r.text) and "Refazer" in _texto(r.text)
    assert "pode estar errada" not in _texto(site.get("/").text)


def test_dispensado_pode_voltar(site, con):  # noqa: F811
    _investir(con)
    _evento(con, "ALFA3", "2026-05-12", 2, "desdobramento")
    dados = {"ticker": "ALFA3", "data": "2026-05-12"}
    assert "Mostrar o aviso" in _texto(site.post("/investimentos/desdobramento/dispensar", data=dados).text)
    assert "Aviso dispensado" in _texto(_bloco(site.get("/investimentos/lancamentos?p=tudo").text, "operacoes"))
    assert "Desdobramento de ALFA3" in _texto(site.post("/investimentos/desdobramento/mostrar", data=dados).text)
    assert site.post("/investimentos/desdobramento/mostrar", data={}).status_code == 200


def test_compra_parecida_depois_do_entendi(site, con):  # noqa: F811
    _investir(con)
    _automatico(con)
    con.execute("UPDATE inv_desdobramentos SET visto_em = '2026-05-13T10:00:00'")
    con.commit()
    assert 'id="automaticos"' not in site.get("/investimentos").text
    site.post("/investimentos/operacao", data={"operacao": "compra", "ticker": "ALFA3", "quantidade": "100", "preco": "10,00", "data": "2026-05-14"})
    html = site.get("/investimentos").text
    assert "uma compra de 100 em 14/05" in _texto(html) and carteira.calcular(con)[0].quantidade == 300
    assert 'id="automaticos"' not in html and "Desfazer o automático</button>" in html      # sem "Entendi"
    a = carteira.automaticos(con)[0]
    site.post("/investimentos/desdobramento/visto", data={"ids": str(a["ajuste"])})
    for tela in ("/", "/dividendos", "/longo-prazo", "/relatorios"):
        assert "ALFA3 pode estar errada" in _texto(site.get(tela).text), tela
    campos = dict(re.findall(r'name="(id|ate)" value="([^"]+)"', html))
    assert "são outras cotas" in _texto(site.post("/investimentos/desdobramento/outras", data=campos).text)
    assert "uma compra de 100" not in _texto(site.get("/investimentos").text) and "errada" not in _texto(site.get("/").text)
    assert "já tinha mudado" in _texto(site.post("/investimentos/desdobramento/outras", data=campos).text)


def test_importacao_nao_segura_o_site(site, con, monkeypatch):  # noqa: F811
    def importar(con, caminho, nome):
        with pytest.raises(RuntimeError):               # nesta linha não corre a que atende o site
            asyncio.get_running_loop()
        lidos.append(1)
        raise ValueError("chega")
    lidos = []
    monkeypatch.setattr(rota, "importar_arquivo", importar)
    with pytest.raises(ValueError, match="chega"):
        site.post("/investimentos/importar", files={"arquivo": ("x.xlsx", b"x")})
    assert lidos


def test_preco_que_saltou_ganha_uma_linha(site, con):  # noqa: F811
    _investir(con)
    con.execute("INSERT INTO inv_precos_dia VALUES ('ALFA3', ?, 50.0)", ((HOJE - timedelta(days=1)).isoformat(),))
    con.commit()
    assert "caiu de R$ 50,00 para R$ 25,00 de um pregão para o outro" in _texto(site.get("/investimentos").text)
