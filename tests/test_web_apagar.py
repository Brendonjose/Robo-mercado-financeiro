"""Tela A pagar: lista do mês, pagar e desfazer, dívidas, contas fixas e planilha. Dados inventados."""

import io
import re
import zipfile
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest

from cerebro.financas import apagar, banco as fin, dividas, fixas, quitacao, resumo
from cerebro.web import envios
from comum.dinheiro import brl
from tests.formulario import enviar, formulario
from tests.test_web import _texto, con, site  # noqa: F401  (con e site são fixtures)

CARTAO = dict(dia_fechamento=28, dia_vencimento=5, fatura_desde="2026-12")


@pytest.fixture(autouse=True)
def pasta(tmp_path, monkeypatch):
    monkeypatch.setattr(envios, "PASTA", tmp_path / "envios")
    return tmp_path / "envios"


@pytest.fixture
def corrente(con):  # noqa: F811
    return fin.achar_conta(con, "bradesco")["id"]


@pytest.fixture
def cartao(con):  # noqa: F811
    return fin.salvar_conta(con, "Cartão Azul", "cartao", 0, **CARTAO)


def _postar(site, url, **dados):  # noqa: F811
    """POST e, em seguida, a página para onde ele manda. Todo envio redireciona (F5 não repete)."""
    r = site.post(url, data=dados, follow_redirects=False)
    assert r.status_code == 303, (url, r.status_code, r.text[:300])
    p = site.get(r.headers["location"])
    assert p.status_code == 200, r.headers["location"]
    return p


def _item(con, item_id):  # noqa: F811
    return next(i for i in apagar.do_mes(con, item_id[-7:])["itens"] if i["id"] == item_id)


def _linha(html, item_id):
    """O pedaço da lista que fala daquele item."""
    return re.search(rf'<li[^>]*data-item="{re.escape(item_id)}".*?</li>', html, re.S)[0]


# ---------------------------------------------------------------- abrir
def test_paginas_abrem_vazias(site):  # noqa: F811
    for url in ["/apagar", "/apagar?mes=xx&conta=abc&origem=zz&situacao=nada", "/apagar?mes=2030-01",
                "/apagar/dividas/nova", "/apagar/fixas/nova", "/apagar/dividas/planilha"]:
        assert site.get(url).status_code == 200, url
    t = _texto(site.get("/apagar").text)
    assert "Nenhuma conta" in t and "Nova dívida" in t and "Nova conta fixa" in t


def test_numeros_iguais_aos_do_inicio(site, con, corrente, cartao):  # noqa: F811
    dividas.salvar(con, "Carro", "2026-11-01", 900_00, 12, 5, corrente)
    fin.lancar(con, "2026-12-10", "Loja", 100_00, "despesa", cartao)
    fixas.salvar(con, "Internet", 119_90, 28, corrente, "Contas da casa", "2026-12")
    t, inicio = _texto(site.get("/apagar").text), _texto(site.get("/").text)
    for valor in (apagar.do_mes(con, "2026-12")["falta"], apagar.divida_total(con)["total"]):
        assert brl(valor) in t and brl(valor) in inicio
    assert brl(resumo.saldo_contas(con)) in _texto(site.get("/gastos").text)


# ---------------------------------------------------------------- pagar e desfazer
def test_pagar_e_desfazer_pela_tela(site, con, corrente):  # noqa: F811
    fixas.salvar(con, "Internet", 119_90, 28, corrente, "Contas da casa", "2026-12")
    item = "fixa:1:2026-12"
    antes = site.get("/apagar").text
    assert "Paguei" in _linha(antes, item) and "Desfazer" not in _linha(antes, item)
    p = _postar(site, "/apagar/pagar", item_id=item, conta_id=corrente, data="2026-12-20", mes="2026-12")
    assert "Internet" in _texto(p.text) and _item(con, item)["situacao"] == "paga"
    lanc = fin.lancamentos_mes(con, "2026-12")[0]
    assert (lanc["data"], lanc["conta_id"], lanc["valor"]) == ("2026-12-20", corrente, 119_90)
    linha = _linha(p.text, item)
    assert "Desfazer" in linha and "Paguei" not in linha
    p = _postar(site, "/apagar/desfazer", item_id=item, mes="2026-12")
    assert _item(con, item)["falta"] == 119_90 and fin.lancamentos_mes(con, "2026-12") == []
    # tocar duas vezes não quebra: diz o que houve
    p = _postar(site, "/apagar/desfazer", item_id=item, mes="2026-12")
    assert "não está paga" in _texto(p.text) and 'class="aviso erro"' in p.text


def test_volta_para_o_mesmo_filtro(site, con, corrente):  # noqa: F811
    fixas.salvar(con, "Internet", 119_90, 28, corrente, "Contas da casa", "2026-12")
    r = site.post("/apagar/pagar", data={"item_id": "fixa:1:2027-01", "conta_id": corrente, "data": "2026-12-20",
                                         "mes": "2027-01", "origem": "fixa", "conta": str(corrente)},
                  follow_redirects=False)
    assert "mes=2027-01" in r.headers["location"] and "origem=fixa" in r.headers["location"]


def test_parcela_so_em_ordem_e_fatura_mais_antiga_primeiro(site, con, corrente, cartao):  # noqa: F811
    dividas.salvar(con, "Curso", "2026-11-01", 50_00, 6, 10, corrente)
    fin.lancar(con, "2026-11-20", "Loja", 30_00, "despesa", cartao)
    fin.lancar(con, "2026-12-20", "Loja", 40_00, "despesa", cartao)
    html = site.get("/apagar?mes=2026-12").text
    assert "Paguei" in _linha(html, "parcela:1:2026-11")
    linha = _linha(html, "parcela:1:2026-12")
    assert "Paguei" not in linha and "Pague primeiro a parcela de 11/2026" in _texto(linha)
    assert "Paguei" in _linha(html, f"fatura:{cartao}:2026-12")
    linha = _linha(site.get("/apagar?mes=2027-01").text, f"fatura:{cartao}:2027-01")
    assert "Paguei" not in linha and "Pague primeiro a fatura de 12/2026" in _texto(linha)
    p = _postar(site, "/apagar/pagar", item_id=f"fatura:{cartao}:2027-01", conta_id=corrente, data="2026-12-20")
    assert "Pague primeiro" in _texto(p.text)


def test_fatura_paga_por_transferencia_aponta_para_ela(site, con, corrente, cartao):  # noqa: F811
    fin.lancar(con, "2026-11-20", "Loja", 30_00, "despesa", cartao)
    fin.lancar(con, "2026-11-21", "Loja", 10_00, "receita", cartao)
    lid = fin.lancar(con, "2026-12-05", "", 20_00, "transferencia", corrente, conta_destino_id=cartao)
    html = site.get("/apagar").text
    linha = _linha(html, f"fatura:{cartao}:2026-12")
    assert "Desfazer" not in linha and f"/gastos/lancamentos/{lid}" in linha and "05/12" in _texto(linha)


def test_fatura_mostra_o_que_tem_dentro(site, con, corrente, cartao):  # noqa: F811
    fin.salvar_conta(con, "Cartão Azul", "cartao", -70_00, cartao)
    dividas.salvar(con, "Geladeira", "2026-12-01", 90_00, 6, 5, cartao)
    fin.lancar(con, "2026-11-20", "Padaria", 30_00, "despesa", cartao)
    fin.lancar(con, "2026-11-21", "Loja devolveu", 10_00, "receita", cartao)
    fin.lancar(con, "2026-11-22", "Pix no crédito", 5_00, "transferencia", cartao, conta_destino_id=corrente)
    t = _texto(site.get("/apagar").text)
    for nome in ("Saldo anterior", "Geladeira", "Padaria", "Loja devolveu", "Pix no crédito"):
        assert nome in t, nome
    assert brl(185_00) in t


def test_so_conta_que_pode_pagar_aparece(site, con, corrente, cartao):  # noqa: F811
    fixas.salvar(con, "Internet", 119_90, 28, corrente, "Contas da casa", "2026-12")
    dividas.salvar(con, "Carro", "2026-12-01", 900_00, 12, 28, corrente)
    html = site.get("/apagar").text
    assert "Cartão Azul" in _linha(html, "fixa:1:2026-12")
    assert "Cartão Azul" not in _linha(html, "parcela:1:2026-12")


def test_cartao_sem_dias_pede_configuracao(site, con):  # noqa: F811
    cid = fin.salvar_conta(con, "Cartão Novo", "cartao", 0)
    assert f'href="/gastos/contas/{cid}"' in site.get("/apagar").text
    assert "Cartão Novo" in _texto(site.get("/apagar").text)


def test_filtros_da_pagina(site, con, corrente):  # noqa: F811
    outra = fin.achar_conta(con, "nubank")["id"]
    fixas.salvar(con, "Internet", 119_90, 28, corrente, "Contas da casa", "2026-12")
    fixas.salvar(con, "Academia", 99_90, 2, outra, "Saúde", "2026-12")
    dividas.salvar(con, "Carro", "2026-12-01", 900_00, 12, 28, corrente)
    ids = lambda q: set(re.findall(r'data-item="([^"]+)"', site.get(f"/apagar?{q}").text))     # noqa: E731
    assert ids("") == {"fixa:1:2026-12", "fixa:2:2026-12", "parcela:1:2026-12"}
    assert ids(f"conta={outra}") == {"fixa:2:2026-12"}
    assert ids("origem=parcela") == {"parcela:1:2026-12"}
    assert ids("situacao=atrasada") == {"fixa:2:2026-12"}
    assert ids("mes=2027-01&origem=fixa") == {"fixa:1:2027-01", "fixa:2:2027-01"}
    html = site.get(f"/apagar?mes=2027-01&conta={outra}").text
    assert 'data-passo="1"' in html and 'data-passo="-1"' in html
    assert "2027-02" in re.search(r'<a[^>]*data-passo="1"[^>]*>', html)[0]


# ---------------------------------------------------------------- contas fixas
def test_fixa_criar_mudar_valor_encerrar(site, con, corrente):  # noqa: F811
    _postar(site, "/apagar/fixas", descricao="Luz", valor="213,90", dia="12", conta_id=corrente,
            categoria="Contas da casa", mes_inicio="2026-12", mes_fim="")
    f = fixas.listar(con)[0]
    assert (f["descricao"], f["valor"], f["dia"], f["mes_inicio"], f["mes_fim"]) == ("Luz", 213_90, 12, "2026-12", None)
    assert "Luz" in _texto(site.get("/apagar/fixas/1").text)
    _postar(site, "/apagar/fixas/1/valor", mes="2027-01", valor="300,00")
    assert _item(con, "fixa:1:2027-01")["valor"] == 300_00 and _item(con, "fixa:1:2027-02")["valor"] == 213_90
    _postar(site, "/apagar/fixas/1", descricao="Energia", valor="220", dia="15", conta_id="", categoria="Contas da casa",
            mes_inicio="2026-12", mes_fim="")
    assert _item(con, "fixa:1:2027-02")["valor"] == 220_00 and fixas.listar(con)[0]["conta_id"] is None
    _postar(site, "/apagar/fixas/1/encerrar", mes_fim="2027-02")
    assert apagar.do_mes(con, "2027-03")["itens"] == []


def test_erro_no_formulario_nao_perde_o_que_foi_digitado(site, con):  # noqa: F811
    p = _postar(site, "/apagar/fixas", descricao="Água", valor="abc", dia="12", conta_id="", categoria="Contas da casa",
                mes_inicio="2026-12", mes_fim="")
    assert 'value="Água"' in p.text and 'class="aviso erro"' in p.text and fixas.listar(con) == []
    p = _postar(site, "/apagar/dividas", descricao="Sofá", data_inicio="2026-12", valor_parcela="", qtd_parcelas="x",
                dia_vencimento="10", conta_id="", pagas_inicio="0")
    assert 'value="Sofá"' in p.text and dividas.listar(con) == []


# ---------------------------------------------------------------- dívidas
def test_fluxo_da_divida(site, con, corrente):  # noqa: F811
    _postar(site, "/apagar/dividas", descricao="Sofá", data_inicio="2026-12", valor_parcela="199,90", qtd_parcelas="5",
            dia_vencimento="28", conta_id=corrente, pagas_inicio="0")
    t = _texto(site.get("/apagar").text)
    assert "Sofá" in t and brl(5 * 199_90) in t and "abril de 2027" in t       # quanto falta e quando termina
    assert site.get("/apagar/dividas/1").status_code == 200
    _postar(site, "/apagar/dividas/1", descricao="Sofá novo", data_inicio="2026-12", valor_parcela="150", qtd_parcelas="5",
            dia_vencimento="28", conta_id="", pagas_inicio="1")
    d = dividas.obter(con, 1)
    assert (d["descricao"], d["valor_parcela"], d["pagas"], d["conta_id"]) == ("Sofá novo", 150_00, 1, None)
    assert "Marque" in _texto(_postar(site, "/apagar/dividas/1/excluir").text)
    _postar(site, "/apagar/dividas/1/excluir", confirmo="sim")
    assert dividas.obter(con, 1) is None


def test_o_que_nao_existe_avisa(site):  # noqa: F811
    for url in ["/apagar/dividas/99", "/apagar/fixas/99", "/gastos/contas/99", "/gastos/lancamentos/99"]:
        r = site.get(url)
        assert r.status_code == 200 and 'class="aviso erro"' in r.text, url
    for url, dados in [("/apagar/dividas/99", dict(descricao="x", data_inicio="2026-12", valor_parcela="1", qtd_parcelas="1",
                                                    dia_vencimento="1", conta_id="", pagas_inicio="0")),
                       ("/apagar/fixas/99/valor", dict(mes="2026-12", valor="1")),
                       ("/apagar/fixas/99/encerrar", dict(mes_fim="2026-12")),
                       ("/apagar/pagar", dict(item_id="fixa:99:2026-12", conta_id="1", data="2026-12-20")),
                       ("/apagar/pagar", dict(item_id="lixo", conta_id="x", data="zz"))]:
        assert 'class="aviso erro"' in _postar(site, url, **dados).text, url


# ---------------------------------------------------------------- planilha
def _planilha(linhas) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Controle Financeiro"
    ws.append(["Data", "Valor Parcelas", "Qnt. Parcelas", "Descrição", "Vencimento", "Banco", "Parcelas pagas",
               "Primeira Parcela"])
    for linha in linhas:
        ws.append(linha)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def _enviar_planilha(site, conteudo, nome="controle.xlsx"):  # noqa: F811
    return site.post("/apagar/dividas/planilha", files={"arquivo": (nome, conteudo, "application/octet-stream")},
                     follow_redirects=False)


def test_conferir_dividas_da_planilha(site, con, corrente, cartao, pasta):  # noqa: F811
    dia = datetime(2026, 9, 1)
    r = _enviar_planilha(site, _planilha([[dia, 100, 10, "Geladeira", 10, "Bradesco", 1, dia],
                                          [dia, 50, 6, "Curso", 5, "Outro banco", 3, None],
                                          [dia, 70, 6, "Não quero", 5, "Nubank", 3, dia]]))
    assert r.status_code == 303
    url = r.headers["location"]
    html = site.get(url).text
    t = _texto(html)
    assert "Geladeira" in t and "Parcelas pagas na planilha" in t and "Pelas datas" in t
    assert re.search(r'name="pagas_0"[^>]*value="3"', html)              # começa no número das datas
    assert "está vazia" in t and "Cartão Azul" in t
    assert re.search(r'name="incluir_0"[^>]*checked', html)
    assert dividas.listar(con) == []
    dados = {"envio": re.search(r'name="envio" value="(\w+)"', html)[1]}
    for i, (nome, valor, qtd, pagas) in enumerate([("Geladeira", "100,00", 10, 2), ("Curso", "50,00", 6, 3), ("Não quero", "70", 6, 3)]):
        dados |= {f"descricao_{i}": nome, f"valor_{i}": valor, f"qtd_{i}": qtd, f"inicio_{i}": "2026-09", f"dia_{i}": 10,
                  f"conta_{i}": "", f"pagas_{i}": pagas}
    dados |= {"incluir_0": "sim", "incluir_1": "sim", "conta_0": cartao, "qtd_1": "0"}
    p = _postar(site, "/apagar/dividas/planilha/gravar", **dados)          # erro: volta para a conferência, nada some
    assert dividas.listar(con) == [] and "Curso" in _texto(p.text) and 'class="aviso erro"' in p.text
    assert re.search(r'name="pagas_0"[^>]*value="2"', p.text) and not re.search(r'name="incluir_2"[^>]*checked', p.text)
    dados["qtd_1"] = 6
    _postar(site, "/apagar/dividas/planilha/gravar", **dados)
    ds = {d["descricao"]: d for d in dividas.listar(con)}
    assert set(ds) == {"Geladeira", "Curso"}
    assert (ds["Geladeira"]["pagas"], ds["Geladeira"]["conta_id"]) == (2, cartao)
    assert list(pasta.iterdir()) == []                                     # nada fica guardado
    # de novo: as que já existem não mudam
    r = _enviar_planilha(site, _planilha([[dia, 100, 10, "Geladeira", 10, "Bradesco", 1, dia]]))
    assert "já cadastrada" in _texto(site.get(r.headers["location"]).text).lower()


def test_planilha_que_nao_serve(site, pasta):  # noqa: F811
    for conteudo in (b"", b"nao e planilha", b"x" * (envios.LIMITE + 1)):
        r = _enviar_planilha(site, conteudo)
        assert r.status_code == 303 and "erro=1" in r.headers["location"], len(conteudo)
    assert not pasta.exists() or list(pasta.iterdir()) == []
    p = site.get("/apagar/dividas/planilha/conferir?envio=../../etc/passwd")
    assert 'class="aviso erro"' in p.text


def test_envio_velho_e_apagado(site, pasta):  # noqa: F811
    velho = envios.guardar({"x": 1})
    caminho = pasta / f"{velho}.json"
    import os
    os.utime(caminho, (1, 1))
    envios.guardar({"x": 2})
    assert not caminho.exists() and envios.ler(velho) is None
    assert "static" not in str(envios.PASTA) and Path(pasta).stat().st_mode & 0o077 == 0


def test_planilha_que_incha_ao_abrir_e_recusada(site, pasta):  # noqa: F811
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", b"0" * (envios.LIMITE_ABERTO + 1))
    r = _enviar_planilha(site, b.getvalue())
    assert "erro=1" in r.headers["location"] and "grande+demais" in r.headers["location"]


# ---------------------------------------------------------------- juros e quitação
CONSIGNADO = dict(descricao="Consignado", data_inicio="2027-01", valor_parcela="300,00", qtd_parcelas="60", dia_vencimento="10",
                  pagas_inicio="0")


def _consignado(site, conta_id="", **juros):  # noqa: F811
    return _postar(site, "/apagar/dividas", **CONSIGNADO, conta_id=conta_id, **juros)


def test_cadastro_com_cada_jeito_de_informar_os_juros(site, con):  # noqa: F811
    for juros, origem, diz in [
            (dict(juros_origem="taxa", juros_taxa="1,78%"), "taxa", "Taxa que você informou"),
            (dict(juros_origem="emprestado", juros_emprestado="11.000"), "emprestado", "que você pegou emprestado"),
            (dict(juros_origem="banco", juros_banco="11.000,00", juros_data="2026-12-22"), "banco", "que o banco mostrou em 22/12/2026")]:
        _consignado(site, **juros)
        d = max(dividas.listar(con), key=lambda d: d["id"])
        assert d["juros_origem"] == origem and 0.0175 < d["juros_mes"] < 0.0185
        t = _texto(site.get(f"/apagar/dividas/{d['id']}").text)
        assert diz in t and "Se quitar hoje" in t and "Você economiza" in t and "confirme com o banco" in t.lower()
        # salvar de novo sem mexer em nada não muda nada
        enviar(site, f"/apagar/dividas/{d['id']}", f"/apagar/dividas/{d['id']}")
        assert dividas.obter(con, d["id"]) == d


def test_juros_errados_voltam_com_o_que_foi_digitado(site, con):  # noqa: F811
    for juros, diz in [(dict(juros_origem="taxa", juros_taxa="abc"), "1,78"), (dict(juros_origem="taxa", juros_taxa=""), "1,78"),
                       (dict(juros_origem="taxa", juros_taxa="-1"), "negativa"), (dict(juros_origem="banco", juros_banco="1", juros_data=""), "data"),
                       (dict(juros_origem="emprestado", juros_emprestado="20.000"), "maior que a soma"),
                       (dict(juros_origem="zzz"), "juros")]:
        p = _consignado(site, **juros)
        assert 'class="aviso erro"' in p.text and diz in _texto(p.text), juros
        assert 'value="Consignado"' in p.text
    assert 'value="20.000"' in _consignado(site, juros_origem="emprestado", juros_emprestado="20.000").text
    assert dividas.listar(con) == []


def test_sem_juros_so_convida(site, con):  # noqa: F811
    _consignado(site)
    t = _texto(site.get("/apagar/dividas/1").text)
    assert "Se quitar hoje" not in t and "Você economiza" not in t and "% ao mês" not in t and "Informar os juros" in t
    assert "Para quitar hoje" not in _texto(site.get("/apagar").text)


def test_lista_mostra_a_que_mais_economiza_sem_mudar_a_ordem(site, con):  # noqa: F811
    _consignado(site, juros_origem="emprestado", juros_emprestado="11.000")
    assert "Economiza mais" not in site.get("/apagar").text       # uma só: não há o que comparar
    antes = _texto(site.get("/apagar").text)
    dividas.salvar(con, "Carro", "2027-01-01", 100_00, 10, 5, None)
    _postar(site, "/apagar/dividas", **{**CONSIGNADO, "descricao": "Sofá", "qtd_parcelas": "12"}, juros_origem="taxa", juros_taxa="2")
    html = site.get("/apagar").text
    lista = re.search(r'<ul class="dividas">.*?</ul>', html, re.S)[0]
    assert [n for n in re.findall(r"Consignado|Carro|Sofá", _texto(lista))] == ["Carro", "Sofá", "Consignado"]
    assert lista.count("Para quitar hoje") == 2 and lista.count("Economiza mais") == 1
    assert "Economiza mais" in lista[lista.index("Consignado"):]
    assert brl(18_000_00) in antes and brl(18_000_00 + 1_000_00 + 3_600_00) in _texto(html)


def test_quitar_pela_tela_e_desfazer(site, con, corrente):  # noqa: F811
    _consignado(site, corrente, juros_origem="banco", juros_banco="11.000,00", juros_data="2026-12-22")
    p = enviar(site, "/apagar/dividas/1", "/apagar/dividas/1/quitar")
    assert "Preencha o valor pago" in _texto(p.text) and dividas.obter(con, 1)["restantes"] == 60     # estimativa não é pagamento
    assert f"estimativa de hoje é {brl(11_000_00)}" in _texto(p.text)
    p = enviar(site, "/apagar/dividas/1", "/apagar/dividas/1/quitar", pago_valor="11.000")
    t = _texto(p.text)
    assert "quitada" in t and brl(7_000_00) in t and dividas.obter(con, 1)["restantes"] == 0
    assert "Falta pagar" not in t and "Se quitar" not in t
    lanc = fin.lancamentos_mes(con, "2026-12")
    assert [(x["valor"], x["conta_id"]) for x in lanc] == [(11_000_00, corrente)]
    assert "quita" in _texto(site.get(f"/gastos/lancamentos/{lanc[0]['id']}").text).lower()
    p = enviar(site, "/apagar/dividas/1", "/apagar/dividas/1/quitacoes/1/desfazer")
    assert dividas.obter(con, 1)["restantes"] == 60 and fin.lancamentos_mes(con, "2026-12") == []
    p = _postar(site, "/apagar/dividas/1/quitacoes/1/desfazer")
    assert "já foi desfeita" in _texto(p.text)


def test_antecipar_as_ultimas_pela_tela(site, con, corrente):  # noqa: F811
    _consignado(site, corrente, juros_origem="taxa", juros_taxa="1,78")
    url = "/apagar/dividas/1?parcelas=10&em=2026-12-22"
    assert "últimas 10 parcelas" in _texto(site.get(url).text)
    p = enviar(site, url, "/apagar/dividas/1/quitar", pago_valor="1.200")
    d = dividas.obter(con, 1)
    assert (d["restantes"], d["mes_final"]) == (50, "2031-02") and brl(1_800_00) in _texto(p.text)
    # apagar o gasto pela tela de Gastos também desfaz, e diz
    lid = d["quitacoes"][0]["lancamento_id"]
    p = enviar(site, f"/gastos/lancamentos/{lid}", f"/gastos/lancamentos/{lid}/excluir")
    assert "quitação" in _texto(p.text) and dividas.obter(con, 1)["restantes"] == 60


def test_reenvio_da_quitacao_nao_grava_duas_vezes(site, con, corrente):  # noqa: F811
    _consignado(site, corrente, juros_origem="taxa", juros_taxa="1,78")
    dados = formulario(site.get("/apagar/dividas/1?parcelas=10").text, "/apagar/dividas/1/quitar")["campos"] | {"pago_valor": "1.200"}
    _postar(site, "/apagar/dividas/1/quitar", **dados)
    assert "mudou" in _texto(_postar(site, "/apagar/dividas/1/quitar", **dados).text)
    assert dividas.obter(con, 1)["restantes"] == 50 and len(fin.lancamentos_mes(con, "2026-12")) == 1


def test_quitar_sem_juros_pede_o_valor_e_a_quantidade(site, con, corrente):  # noqa: F811
    _consignado(site, corrente)
    campos = formulario(site.get("/apagar/dividas/1").text, "/apagar/dividas/1/quitar")["campos"]
    assert (campos["pago_valor"], campos["parcelas"]) == ("", "60")
    p = enviar(site, "/apagar/dividas/1", "/apagar/dividas/1/quitar", parcelas="5")
    assert "Preencha o valor pago" in _texto(p.text) and 'value="5"' in p.text
    enviar(site, "/apagar/dividas/1", "/apagar/dividas/1/quitar", parcelas="5", pago_valor="1.400")
    assert dividas.obter(con, 1)["restantes"] == 55


def test_quitar_pergunta_se_e_o_gasto_que_veio_do_extrato(site, con, corrente):  # noqa: F811
    _consignado(site, corrente, juros_origem="taxa", juros_taxa="1,78")
    lid = fin.lancar(con, "2026-12-20", "PIX BANCO", 11_000_00, "despesa", corrente)
    p = enviar(site, "/apagar/dividas/1", "/apagar/dividas/1/quitar", pago_valor="11.000")
    assert "mesmo pagamento" in _texto(p.text) and "PIX BANCO" in p.text and dividas.obter(con, 1)["restantes"] == 60
    f = formulario(p.text, "/apagar/dividas/1/quitar")
    assert f["opcoes"]["mesmo"] == [str(lid), "0"] and "mesmo" not in f["campos"]
    _postar(site, f["action"], **f["campos"], mesmo=str(lid))
    assert dividas.obter(con, 1)["restantes"] == 0 and len(fin.lancamentos_mes(con, "2026-12")) == 1


def test_divida_de_cartao_explica_por_que_nao_quita(site, con, cartao):  # noqa: F811
    _consignado(site, cartao, juros_origem="taxa", juros_taxa="1,78")
    html = site.get("/apagar/dividas/1").text
    assert "Se quitar hoje" in _texto(html) and "/quitar" not in html and "fatura do Cartão Azul" in _texto(html)


def test_endereco_da_simulacao_com_lixo_abre(site, con, corrente):  # noqa: F811
    _consignado(site, corrente, juros_origem="taxa", juros_taxa="1,78")
    for q in ["em=zz&parcelas=abc", "em=9999-12-31&parcelas=" + "9" * 40, "parcelas=-3", "em=2027-06-15&parcelas=0", "em=&parcelas=",
              "erro=1&pago_valor=x&pago_em=y&pago_conta=z"]:
        assert site.get(f"/apagar/dividas/1?{q}").status_code == 200, q
    assert "5 parcelas que vencem até lá" in _texto(site.get("/apagar/dividas/1?em=2027-06-05").text)


def test_gasto_de_valor_parecido_tambem_e_perguntado(site, con, corrente):  # noqa: F811
    _consignado(site, corrente, juros_origem="taxa", juros_taxa="1,78")
    lid = fin.lancar(con, "2026-12-20", "LIQUIDACAO", 11_003_27, "despesa", corrente)
    p = enviar(site, "/apagar/dividas/1", "/apagar/dividas/1/quitar", pago_valor="11.000")
    assert "LIQUIDACAO" in p.text and brl(11_003_27) in _texto(p.text) and dividas.obter(con, 1)["restantes"] == 60
    f = formulario(p.text, "/apagar/dividas/1/quitar")
    p = _postar(site, f["action"], **f["campos"], mesmo=str(lid))
    assert brl(18_000_00 - 11_003_27) in _texto(p.text)          # vale o valor do gasto que já estava lá
    assert [x["valor"] for x in fin.lancamentos_mes(con, "2026-12")] == [11_003_27]


def test_diminuir_as_parcelas_depois_de_antecipar_pede_confirmacao(site, con, corrente):  # noqa: F811
    did = dividas.salvar(con, "Curso", "2027-01-01", 100_00, 12, 10, corrente)
    quitacao.quitar(con, did, 4, "2026-12-22", corrente, 350_00)
    url = f"/apagar/dividas/{did}"
    p = enviar(site, url, url, qtd_parcelas="8")
    t = _texto(p.text)
    assert "já estão descontadas" in t and f"faltariam 4 ({brl(400_00)})" in t and dividas.obter(con, did)["qtd_parcelas"] == 12
    f = formulario(p.text, url)
    assert f["campos"]["qtd_parcelas"] == "8" and "confirmo_qtd" not in f["campos"] and f["opcoes"]["confirmo_qtd"] == ["8"]
    _postar(site, url, **{**f["campos"], "confirmo_qtd": "8", "qtd_parcelas": "7"})        # confirmou outro número
    assert dividas.obter(con, did)["qtd_parcelas"] == 12
    _postar(site, url, **f["campos"], confirmo_qtd="8")
    assert (dividas.obter(con, did)["qtd_parcelas"], dividas.obter(con, did)["restantes"]) == (8, 4)
    enviar(site, url, url, qtd_parcelas="20")                    # aumentar não tira dívida: não pergunta
    assert dividas.obter(con, did)["restantes"] == 16


def test_cartao_sem_dias_da_fatura_nao_fala_em_fatura(site, con):  # noqa: F811
    roxo = fin.salvar_conta(con, "Roxo", "cartao", 0)
    _consignado(site, roxo, juros_origem="taxa", juros_taxa="1,78")
    t = _texto(site.get("/apagar/dividas/1").text)
    assert "entram na fatura" not in t and "ainda não tem os dias da fatura" in t


def test_extrato_com_a_quitacao_de_valor_parecido_pergunta(site, con, corrente):  # noqa: F811
    _consignado(site, corrente)
    quitacao.quitar(con, 1, 60, "2026-12-20", corrente, 11_000_00)
    csv = "Data,Valor,Identificador,Descrição\n21/12/2026,-11003.27,a1,LIQUIDACAO CONTRATO\n"
    r = site.post("/gastos/importar", data={"conta_id": corrente}, files={"arquivo": ("e.csv", csv.encode(), "text/csv")},
                  follow_redirects=False)
    p = site.get(r.headers["location"])
    f = formulario(p.text, "/gastos/importar/gravar")
    assert "par_0" not in f["campos"] and "outro" in f["opcoes"]["par_0"] and "A quitação passa a valer" in _texto(p.text)
    _postar(site, f["action"], **f["campos"], par_0=f["opcoes"]["par_0"][0])
    assert [x["valor"] for x in fin.lancamentos_mes(con, "2026-12")] == [11_003_27]
