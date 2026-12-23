"""Tela Gastos: lançamentos, busca, contas e cartões, importação com conferência. Dados inventados."""

import json
import re


from cerebro.financas import apagar, banco as fin, dividas, fixas
from cerebro.investimentos import banco as inv
from cerebro.web import envios
from comum.dinheiro import brl
from tests.formulario import enviar
from tests.test_web import _texto, con, site  # noqa: F401  (con e site são fixtures)
from tests.test_web_apagar import _postar, cartao, corrente, pasta  # noqa: F401


# ---------------------------------------------------------------- abrir e filtrar
def test_paginas_abrem_vazias(site):  # noqa: F811
    for url in ["/gastos", "/gastos?p=xx&conta=abc&categoria=zz&n=-3", "/gastos?q=%25%27", "/gastos/lancamentos/novo",
                "/gastos/lancamentos/novo?tipo=receita", "/gastos/lancamentos/novo?tipo=xx", "/gastos/contas",
                "/gastos/contas/nova", "/gastos/contas/1", "/gastos/importar", "/gastos/regras",
                "/gastos/importar/resultado", "/gastos/importar/resultado?novos=abc"]:
        assert site.get(url).status_code == 200, url
    assert "Nenhum lançamento" in _texto(site.get("/gastos").text)


def _lista(site, q=""):  # noqa: F811
    bloco = re.search(r'<section[^>]*id="lancamentos".*?</section>', site.get(f"/gastos?{q}").text, re.S)[0]
    return _texto(bloco)


def test_busca_de_lancamento(site, con, corrente):  # noqa: F811
    outra = fin.achar_conta(con, "nubank")["id"]
    fin.lancar(con, "2026-12-01", "Padaria São João", 10_00, "despesa", corrente, "Alimentação fora")
    fin.lancar(con, "2026-12-02", "Cinema", 20_00, "despesa", outra, "Lazer")
    assert "Padaria" in _lista(site) and "Cinema" in _lista(site)
    assert "Padaria" in _lista(site, "q=sao+joao") and "Cinema" not in _lista(site, "q=sao+joao")
    assert "Padaria" not in _lista(site, f"conta={outra}") and "Padaria" not in _lista(site, "categoria=Lazer")
    assert "Padaria" not in _lista(site, "p=datas&de=2026-12-02&ate=2026-12-03")
    assert site.get("/dados/gastos?q=cinema").json()["numeros"]["despesas"] == 20_00
    assert "Nenhum lançamento" in _lista(site, "q=zzz")


def test_ver_mais(site, con, corrente):  # noqa: F811
    for i in range(60):
        fin.lancar(con, "2026-12-01", f"Gasto {i:02d}.", 1_00, "despesa", corrente)
    assert _lista(site).count("Gasto ") < 60 and "60" in _lista(site)
    assert _lista(site, "n=100").count("Gasto ") == 60


def test_descricao_com_html_nao_executa(site, con, corrente, cartao):  # noqa: F811
    ruim = '<script>alert(1)</script>"><img src=x onerror=alert(2)>'
    fin.lancar(con, "2026-12-02", ruim, 20_00, "despesa", cartao)
    fixas.salvar(con, ruim, 10_00, 28, corrente, "Outros", "2026-12")
    dividas.salvar(con, ruim, "2026-12-01", 10_00, 3, 28, corrente)
    fin.salvar_conta(con, ruim[:39], "cartao", 0)
    fin.salvar_regra(con, "<b>x</b>", "Lazer")
    for url in ["/", "/apagar", "/apagar?mes=2027-01", "/apagar/dividas/1", "/apagar/fixas/1", "/gastos", "/gastos/contas",
                "/gastos/lancamentos/1", "/gastos/regras", "/gastos/importar", f"/gastos?q={ruim}", "/apagar?aviso=" + ruim]:
        html = site.get(url).text
        assert "<script>alert(1)" not in html and "<img src=x" not in html and "<b>x</b>" not in html, url


# ---------------------------------------------------------------- lançar, editar, apagar
def test_lancar_gasto_receita_e_transferencia(site, con, corrente):  # noqa: F811
    outra = fin.achar_conta(con, "nubank")["id"]
    base = dict(data="2026-12-10", conta_id=corrente, conta_destino_id="", categoria="")
    _postar(site, "/gastos/lancamentos", tipo="despesa", valor="1.234,56", descricao="Supermercado", **base)
    _postar(site, "/gastos/lancamentos", tipo="receita", valor="900", descricao="Salário", **base)
    _postar(site, "/gastos/lancamentos", tipo="transferencia", valor="50", descricao="", **{**base, "conta_destino_id": outra})
    ls = [fin.lancamento(con, i) for i in (1, 2, 3)]
    assert [(x["tipo"], x["valor"], x["categoria"]) for x in ls] == [
        ("despesa", 1234_56, "Mercado"), ("receita", 900_00, "Salário"), ("transferencia", 50_00, "Transferência")]
    p = _postar(site, "/gastos/lancamentos", tipo="despesa", valor="abc", descricao="Feira", **base)
    assert 'class="aviso erro"' in p.text and 'value="Feira"' in p.text and fin.lancamento(con, 4) is None
    html = site.get("/").text                                              # o botão Lançar leva a cada um
    for tipo in ("despesa", "receita", "transferencia"):
        assert f"/gastos/lancamentos/novo?tipo={tipo}" in html


def test_editar_e_apagar(site, con, corrente):  # noqa: F811
    lid = fin.lancar(con, "2026-12-10", "Feira", 10_00, "despesa", corrente)
    _postar(site, f"/gastos/lancamentos/{lid}", data="2026-12-11", descricao="Feira grande", valor="20", tipo="despesa",
            categoria="Mercado", conta_id=corrente, conta_destino_id="")
    assert fin.lancamento(con, lid)["valor"] == 20_00
    _postar(site, f"/gastos/lancamentos/{lid}/excluir")
    assert fin.lancamento(con, lid) is None


def test_lancamento_de_investimento_so_se_muda_em_investimentos(site, con, corrente):  # noqa: F811
    inv.registrar_operacao(con, "2026-12-10", "ALFA3", "compra", 10, 20_00, conta_id=corrente)
    lid = con.execute("SELECT id FROM fin_lancamentos").fetchone()[0]
    assert "ALFA3" in _lista(site) and "Investimento" in _lista(site)
    assert site.get("/dados/gastos").json()["numeros"]["despesas"] == 0
    html = site.get(f"/gastos/lancamentos/{lid}").text
    assert "/investimentos" in html and f'action="/gastos/lancamentos/{lid}' not in html
    dados = dict(data="2026-12-11", descricao="x", valor="1", tipo="despesa", categoria="", conta_id=corrente, conta_destino_id="")
    assert 'class="aviso erro"' in _postar(site, f"/gastos/lancamentos/{lid}", **dados).text
    assert 'class="aviso erro"' in _postar(site, f"/gastos/lancamentos/{lid}/excluir").text
    assert fin.lancamento(con, lid)["valor"] == 200_00


# ---------------------------------------------------------------- contas e cartões
def test_saldo_das_contas_nao_soma_cartao(site, con, corrente, cartao):  # noqa: F811
    con.execute("UPDATE fin_contas SET saldo_inicial = 100000 WHERE id = ?", (corrente,))
    con.commit()
    fin.lancar(con, "2026-12-10", "Loja", 300_00, "despesa", cartao)
    t = _texto(site.get("/gastos").text)
    assert brl(1000_00) in t and brl(700_00) not in t and brl(300_00) in t


def test_configurar_cartao(site, con):  # noqa: F811
    dados = dict(nome="Cartão Verde", tipo="cartao", devia="0", saldo_hoje="", dia_fechamento="28", dia_vencimento="",
                 fatura_desde="2026-12", ativa="sim")
    p = _postar(site, "/gastos/contas", **dados)                            # os três andam juntos
    assert 'class="aviso erro"' in p.text and 'value="Cartão Verde"' in p.text
    _postar(site, "/gastos/contas", **{**dados, "dia_vencimento": "5", "devia": "20,00"})
    c = fin.achar_conta(con, "Cartão Verde")
    assert (c["dia_fechamento"], c["dia_vencimento"], c["fatura_desde"], c["saldo_inicial"]) == (28, 5, "2026-12", -20_00)
    html = site.get(f"/gastos/contas/{c['id']}").text
    assert "Acompanhar faturas a partir de" in _texto(html) and "dívida total" in _texto(html)
    url = f"/gastos/contas/{c['id']}"
    _postar(site, url, **{**dados, "dia_vencimento": "8", "devia": "20,00"})
    assert fin.conta(con, c["id"])["dia_vencimento"] == 8
    vazio = dict(dia_fechamento="", dia_vencimento="", fatura_desde="")
    assert 'class="aviso erro"' in _postar(site, url, **{**dados, **vazio, "dia_vencimento": "8"}).text
    _postar(site, url, **{**dados, **vazio})
    assert fin.conta(con, c["id"])["fatura_desde"] is None
    _postar(site, url, **{**dados, "dia_vencimento": "8"})
    _postar(site, url, **{**dados, "dia_vencimento": "8", "limpar": "sim"})
    assert fin.conta(con, c["id"])["dia_fechamento"] is None


def test_contas_criar_acertar_saldo_e_desativar(site, con, corrente):  # noqa: F811
    _postar(site, "/gastos/contas", nome="Inter", tipo="corrente", saldo_hoje="1.000,00", devia="", ativa="sim")
    fin.lancar(con, "2026-12-10", "x", 100_00, "despesa", corrente)
    base = dict(nome="Bradesco", tipo="corrente", devia="", ativa="sim")
    _postar(site, f"/gastos/contas/{corrente}", saldo_hoje="250,00", **base)
    saldos = {c["nome"]: c["saldo"] for c in fin.contas(con)}
    assert saldos["Inter"] == 1000_00 and saldos["Bradesco"] == 250_00
    _postar(site, f"/gastos/contas/{corrente}", saldo_hoje="", **base)      # vazio mantém
    assert {c["nome"]: c["saldo"] for c in fin.contas(con)}["Bradesco"] == 250_00
    p = _postar(site, "/gastos/contas", nome="Inter", tipo="corrente", saldo_hoje="", devia="", ativa="sim")
    assert "Já existe" in _texto(p.text)
    _postar(site, f"/gastos/contas/{corrente}", saldo_hoje="", **{**base, "ativa": ""})
    assert not fin.conta(con, corrente)["ativa"]


def test_regras(site, con):  # noqa: F811
    _postar(site, "/gastos/regras", palavra="Escalada", categoria="Lazer")
    assert "escalada" in _texto(site.get("/gastos/regras").text)
    rid = next(r["id"] for r in fin.regras(con) if r["palavra"] == "escalada")
    _postar(site, f"/gastos/regras/{rid}/excluir")
    assert "escalada" not in [r["palavra"] for r in fin.regras(con)]


# ---------------------------------------------------------------- importar extrato
def _csv(*linhas) -> bytes:
    return ("Data,Valor,Identificador,Descrição\n" + "\n".join(linhas) + "\n").encode()


def _enviar(site, conta_id, conteudo, nome="extrato.csv"):  # noqa: F811
    return site.post("/gastos/importar", data={"conta_id": str(conta_id)}, files={"arquivo": (nome, conteudo, "text/csv")},
                     follow_redirects=False)


def _conferencia(site, r):  # noqa: F811
    assert r.status_code == 303 and "erro" not in r.headers["location"], r.headers["location"]
    html = site.get(r.headers["location"]).text
    return html, {n: re.search(rf'name="{n}" value="(\w+)"', html)[1] for n in ("envio", "vistos")}


def test_importar_mostra_pares_e_confirma(site, con, corrente, pasta):  # noqa: F811
    fin.lancar(con, "2026-12-09", "Mercado Bom", 50_00, "despesa", corrente)
    r = _enviar(site, corrente, _csv("10/12/2026,-50.00,a1,MERCADO BOM LTDA", "11/12/2026,-30.00,a2,Cinema"))
    html, dados = _conferencia(site, r)
    t = _texto(html)
    assert "Já lançado: Mercado Bom" in t and "Cinema" in t
    caixa = re.search(r'<input[^>]*name="par_0"[^>]*>', html)[0]
    assert 'type="checkbox"' in caixa and "checked" in caixa
    assert len(fin.lancamentos_mes(con, "2026-12")) == 1                    # conferir não grava
    p = _postar(site, "/gastos/importar/gravar", **dados, par_0=re.search(r'value="([^"]*)"', caixa)[1])
    assert sorted(x["descricao"] for x in fin.lancamentos_mes(con, "2026-12")) == ["Cinema", "Mercado Bom"]
    assert "1 lançamento novo" in _texto(p.text) and list(pasta.iterdir()) == []
    # o mesmo arquivo de novo não duplica
    html, dados = _conferencia(site, _enviar(site, corrente, _csv("10/12/2026,-50.00,a1,MERCADO BOM LTDA")))
    _postar(site, "/gastos/importar/gravar", **dados)
    assert len(fin.lancamentos_mes(con, "2026-12")) == 2


def test_par_desmarcado_entra_como_novo_e_da_para_refazer(site, con, corrente):  # noqa: F811
    fin.lancar(con, "2026-12-09", "Mercado Bom", 50_00, "despesa", corrente)
    arquivo = _csv("10/12/2026,-50.00,a1,MERCADO BOM LTDA")
    _, dados = _conferencia(site, _enviar(site, corrente, arquivo))
    p = _postar(site, "/gastos/importar/gravar", **dados)
    ls = fin.lancamentos_mes(con, "2026-12")
    assert len(ls) == 2 and "importe o mesmo arquivo" in _texto(p.text)
    _postar(site, f"/gastos/lancamentos/{ls[0]['id']}/excluir")
    html, _ = _conferencia(site, _enviar(site, corrente, arquivo))
    assert 'name="par_0"' in html


def test_par_incerto_exige_escolha(site, con, corrente, cartao):  # noqa: F811
    fin.lancar(con, "2026-11-20", "Loja", 80_00, "despesa", cartao)
    r = _enviar(site, corrente, _csv("05/12/2026,-80.00,a1,PIX ENVIADO"))
    html, dados = _conferencia(site, r)
    radios = re.findall(r'<input[^>]*type="radio"[^>]*name="par_0"[^>]*>', html)
    assert len(radios) == 2 and not any("checked" in x for x in radios) and all("required" in x for x in radios)
    assert "É o mesmo pagamento" in _texto(html) and "É outro gasto" in _texto(html)
    p = _postar(site, "/gastos/importar/gravar", **dados)                   # sem escolher, volta
    assert 'class="aviso erro"' in p.text and 'name="par_0"' in p.text and len(fin.lancamentos_mes(con, "2026-12")) == 0
    valores = [re.search(r'value="([^"]*)"', x)[1] for x in radios]
    _postar(site, "/gastos/importar/gravar", **dados, par_0=next(v for v in valores if v != "outro"))
    assert fin.lancamentos_mes(con, "2026-12")[0]["tipo"] == "transferencia"
    assert apagar.do_mes(con, "2026-12")["falta"] == 0


def test_dados_mudaram_volta_para_a_conferencia(site, con, corrente):  # noqa: F811
    lid = fin.lancar(con, "2026-12-09", "Mercado Bom", 50_00, "despesa", corrente)
    fin.lancar(con, "2026-12-09", "Farmácia", 31_00, "despesa", corrente)
    r = _enviar(site, corrente, _csv("10/12/2026,-50.00,a1,MERCADO BOM LTDA", "11/12/2026,-31.00,a2,Farmacia"))
    html, dados = _conferencia(site, r)
    par = re.search(r'<input[^>]*name="par_0"[^>]*value="([^"]*)"', html)[1]
    fin.excluir(con, lid)
    dados |= dict(re.findall(r'type="hidden" name="(mostrado_\d+)" value="([^"]*)"', html))
    p = _postar(site, "/gastos/importar/gravar", **dados, par_0=par)        # par_1 desmarcado
    assert "Nada foi gravado" in _texto(p.text) and [x["descricao"] for x in fin.lancamentos_mes(con, "2026-12")] == ["Farmácia"]
    assert 'name="par_0"' not in p.text
    assert "checked" not in re.search(r'<input[^>]*name="par_1"[^>]*>', p.text)[0]      # a escolha dele ficou
    novo = {n: re.search(rf'name="{n}" value="(\w+)"', p.text)[1] for n in ("envio", "vistos")}
    _postar(site, "/gastos/importar/gravar", **novo)
    assert len(fin.lancamentos_mes(con, "2026-12")) == 3


def test_recusa_da_importacao_volta_com_o_texto(site, con, corrente):  # noqa: F811
    dividas.salvar(con, "Carro", "2026-11-01", 90_00, 12, 10, corrente)
    r = _enviar(site, corrente, _csv("10/12/2026,-90.00,a1,CARRO FINANC"))
    html, dados = _conferencia(site, r)
    par = re.search(r'<input[^>]*name="par_0"[^>]*value="([^"]*)"', html)
    p = _postar(site, "/gastos/importar/gravar", **dados, par_0=par[1])
    assert "Pague primeiro a parcela de 11/2026" in _texto(p.text) and 'name="par_0"' in p.text
    assert fin.lancamentos_mes(con, "2026-12") == []


def test_pagamento_do_cartao_sem_a_saida_explica(site, con, cartao):  # noqa: F811
    conteudo = b"date,title,amount\n2026-12-05,Pagamento recebido,-80.00\n2026-12-06,Padaria,12.00\n"
    html, dados = _conferencia(site, _enviar(site, cartao, conteudo))
    p = _postar(site, "/gastos/importar/gravar", **dados)
    t = _texto(p.text)
    assert "1 pagamento do cartão" in t and "extrato da conta de onde saiu o dinheiro" in t
    assert [x["descricao"] for x in fin.lancamentos_mes(con, "2026-12")] == ["Padaria"]


def test_arquivo_que_nao_serve(site, con, corrente, pasta):  # noqa: F811
    for conteudo, nome in [(b"", "x.csv"), (b"qualquer coisa", "x.txt"), (b"x" * (envios.LIMITE + 1), "x.csv"),
                           (_csv("99/99/2026,1,a,b"), "x.csv")]:
        r = _enviar(site, corrente, conteudo, nome)
        assert r.status_code == 303 and "erro=1" in r.headers["location"], nome
    r = _enviar(site, 999, _csv("10/12/2026,-1.00,a,b"))
    assert "erro=1" in r.headers["location"]
    assert not pasta.exists() or list(pasta.iterdir()) == []
    p = _postar(site, "/gastos/importar/gravar", envio="0" * 32, vistos="")
    assert "Envie o arquivo de novo" in _texto(p.text)


def test_envio_guarda_so_as_linhas(site, con, corrente, pasta):  # noqa: F811
    """Número de conta que vem no arquivo do banco não pode ficar guardado nem por um instante."""
    ofx = b"<OFX><ACCTID>12345-6<BANKTRANLIST><STMTTRN><TRNAMT>-5.00<DTPOSTED>20261203<FITID>1<MEMO>Loja</STMTTRN></BANKTRANLIST></OFX>"
    _enviar(site, corrente, ofx, "x.ofx")
    guardado = next(pasta.iterdir()).read_text()
    assert "12345" not in guardado and "Loja" in json.loads(guardado)["transacoes"][0]["descricao"]


# ---------------------------------------------------------------- endereços antigos e segurança
def test_financas_redireciona(site):  # noqa: F811
    for velho, novo in [("/financas", "/gastos"), ("/financas?mes=2026-02", "/gastos?p=datas&de=2026-02-01&ate=2026-02-28"),
                        ("/financas/contas", "/gastos/contas"), ("/financas/importar", "/gastos/importar"),
                        ("/financas/lancamentos/7", "/gastos/lancamentos/7"), ("/financas/dividas/3", "/apagar/dividas/3"),
                        ("/financas/qualquer", "/gastos")]:
        r = site.get(velho, follow_redirects=False)
        assert (r.status_code, r.headers["location"]) == (301, novo), velho


def test_envio_de_outro_site_e_recusado(site, con, corrente):  # noqa: F811
    dados = dict(tipo="despesa", valor="1", descricao="x", data="2026-12-10", conta_id=str(corrente), categoria="", conta_destino_id="")
    posta = lambda **h: site.post("/gastos/lancamentos", data=dados, headers=h, follow_redirects=False).status_code      # noqa: E731
    assert posta(**{"sec-fetch-site": "cross-site"}) == 403
    assert posta(**{"sec-fetch-site": "same-site"}) == 403
    assert posta(origin="https://outro.exemplo") == 403
    assert posta(origin="null") == 403
    assert fin.lancamentos_mes(con, "2026-12") == []
    # o Caddy manda Referrer-Policy no-referrer: o navegador põe Origin null mesmo no envio do próprio site
    assert posta(origin="null", **{"sec-fetch-site": "same-origin"}) == 303
    assert posta(origin="http://testserver") == 303
    assert site.post("/investimentos/operacoes", data={}, headers={"sec-fetch-site": "cross-site"}).status_code == 403


def test_barra_do_celular(site):  # noqa: F811
    barra = re.search(r'<nav class="barra".*?</nav>', site.get("/").text, re.S)[0]
    diretos = re.findall(r'<a href="([^"]+)"', barra.split("<details")[0])
    assert diretos[:3] == ["/", "/apagar", "/investimentos"] and "/gastos" not in diretos
    assert "/gastos" in barra and "/robo" in barra and "Mais" in _texto(barra)


# ---------------------------------------------------------------- o saldo depois do extrato
def _hoje(con, conta_id) -> int:
    return fin.saldo_ate_hoje(con, conta_id)


def _saldo_em(con, conta_id, valor):
    fin.salvar_conta(con, fin.conta(con, conta_id)["nome"], "corrente", valor, conta_id=conta_id)


def test_conferencia_mostra_o_saldo_e_o_informado_vale_para_hoje(site, con, corrente):  # noqa: F811
    _saldo_em(con, corrente, 1_000_00)
    fin.lancar(con, "2026-12-09", "Mercado Bom", 50_00, "despesa", corrente)
    fin.lancar(con, "2026-12-30", "Matrícula", 100_00, "despesa", corrente)       # futuro: fora da conta
    arquivo = _csv("10/12/2026,-50.00,a1,MERCADO BOM LTDA", "11/12/2026,-30.00,a2,Cinema")
    url = _enviar(site, corrente, arquivo).headers["location"]
    html = site.get(url).text
    nome = fin.conta(con, corrente)["nome"]
    assert f"Com este extrato, o saldo de {nome} fica R$ 920,00" in _texto(html)  # o Mercado já lançado não conta de novo
    assert "Se no banco está outro valor, escreva aqui" in _texto(html)
    assert _hoje(con, corrente) == 950_00 and len(fin.lancamentos_mes(con, "2026-12")) == 2      # mostrar não grava
    p = enviar(site, url, "/gastos/importar/gravar", saldo_no_banco="905,50")
    assert _hoje(con, corrente) == 905_50 and f"Saldo de {nome} hoje: R$ 905,50" in _texto(p.text)
    assert {c["id"]: c["saldo"] for c in fin.contas(con)}[corrente] == 805_50     # a matrícula continua descontada

    # o mesmo arquivo de novo não muda nada, com o campo vazio ou com o mesmo valor
    for informado in ("", "905,50"):
        url = _enviar(site, corrente, arquivo).headers["location"]
        assert f"o saldo de {nome} fica R$ 905,50" in _texto(site.get(url).text)
        enviar(site, url, "/gastos/importar/gravar", saldo_no_banco=informado)
        assert _hoje(con, corrente) == 905_50


def test_saldo_vazio_nao_ajusta_e_zero_ou_negativo_ajusta(site, con, corrente):  # noqa: F811
    _saldo_em(con, corrente, 1_000_00)
    for i, (informado, esperado) in enumerate((("", 970_00), ("0", 0), ("-12,30", -12_30))):
        url = _enviar(site, corrente, _csv(f"11/12/2026,-30.00,z{i},Cinema {i}")).headers["location"]
        enviar(site, url, "/gastos/importar/gravar", saldo_no_banco=informado)
        assert _hoje(con, corrente) == esperado


def test_saldo_que_nao_da_para_ler_nao_grava_nada(site, con, corrente):  # noqa: F811
    _saldo_em(con, corrente, 1_000_00)
    fin.lancar(con, "2026-12-09", "Mercado Bom", 50_00, "despesa", corrente)
    url = _enviar(site, corrente, _csv("10/12/2026,-50.00,a1,MERCADO BOM LTDA")).headers["location"]
    for ruim in ("mil", "99999999999999999,00"):
        p = enviar(site, url, "/gastos/importar/gravar", sem=("par_0",), saldo_no_banco=ruim)
        assert "Nada foi gravado" in _texto(p.text) and f'value="{ruim}"' in p.text
        assert "checked" not in re.search(r'<input[^>]*name="par_0"[^>]*>', p.text)[0]
        # a conta segue a resposta dada: agora o Mercado entra separado
        assert "fica R$ 900,00" in _texto(p.text)
        assert _hoje(con, corrente) == 950_00


def test_importacao_recusada_nao_ajusta_o_saldo(site, con, corrente):  # noqa: F811
    _saldo_em(con, corrente, 1_000_00)
    dividas.salvar(con, "Carro", "2026-11-01", 90_00, 12, 10, corrente)
    url = _enviar(site, corrente, _csv("10/12/2026,-90.00,a1,CARRO FINANC")).headers["location"]
    par = re.search(r'<input[^>]*name="par_0"[^>]*value="([^"]*)"', site.get(url).text)[1]
    p = enviar(site, url, "/gastos/importar/gravar", par_0=par, saldo_no_banco="500,00")
    assert "Pague primeiro" in _texto(p.text) and _hoje(con, corrente) == 1_000_00


def test_saldo_com_pergunta_em_aberto_diz_o_que_considera(site, con, corrente, cartao):  # noqa: F811
    fin.lancar(con, "2026-11-20", "Loja", 80_00, "despesa", cartao)
    t = _texto(site.get(_enviar(site, corrente, _csv("05/12/2026,-80.00,a1,PIX ENVIADO")).headers["location"]).text)
    assert "Com este extrato, o saldo de" in t and "ainda não respondeu" in t


def test_cartao_nao_tem_o_campo_do_saldo(site, con, cartao):  # noqa: F811
    url = _enviar(site, cartao, b"date,title,amount\n2026-12-06,Padaria,12.00\n").headers["location"]
    assert "saldo_no_banco" not in site.get(url).text and "Com este extrato" not in _texto(site.get(url).text)
    p = enviar(site, url, "/gastos/importar/gravar", saldo_no_banco="500,00")
    assert fin.conta(con, cartao)["saldo_inicial"] == 0 and "Saldo de" not in _texto(p.text)


def test_saldo_de_hoje_na_conta_nao_inclui_o_futuro(site, con, corrente):  # noqa: F811
    _saldo_em(con, corrente, 1_000_00)
    fin.lancar(con, "2026-12-30", "Matrícula", 100_00, "despesa", corrente)
    pagina = f"/gastos/contas/{corrente}"
    assert "O site calcula R$ 1.000,00" in _texto(site.get(pagina).text)
    enviar(site, pagina, pagina, saldo_hoje="1.000,00")                    # o que a tela mostra: nada muda
    assert _hoje(con, corrente) == 1_000_00


def test_conta_fora_de_uso_so_fica_no_filtro_se_tem_o_que_mostrar(site, con, corrente):  # noqa: F811
    vazia, usada = (fin.salvar_conta(con, n, "corrente", 0) for n in ("Sem nada", "Antiga"))
    fin.lancar(con, "2026-12-09", "Café", 5_00, "despesa", usada)
    fixas.salvar(con, "Luz", 80_00, 28, usada, "Outros", "2026-12")
    for c, nome in ((vazia, "Sem nada"), (usada, "Antiga")):
        fin.salvar_conta(con, nome, "corrente", 0, conta_id=c, ativa=False)

    def filtro(url):
        return _texto(re.search(r'<select name="conta".*?</select>', site.get(url).text, re.S)[0])
    for url in ("/gastos", "/apagar"):
        assert "Antiga" in filtro(url) and "Sem nada" not in filtro(url), url
    assert "Antiga" not in filtro("/apagar?mes=2026-11")
    assert "Sem nada" in filtro(f"/apagar?conta={vazia}") and "Sem nada" in filtro(f"/gastos?conta={vazia}")    # a escolhida fica
