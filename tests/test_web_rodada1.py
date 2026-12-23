"""A pagar e Gastos: o que a revisão achou. Os testes seguem o link ou o formulário que está na tela."""

import io
import re
import zipfile

import pytest

from cerebro.financas import apagar, banco as fin, dividas, fixas
from cerebro.telegram import cmd_financas as tg
from cerebro.web import envios
from tests.formulario import enviar, formulario, link
from tests.test_web import _texto, con, site  # noqa: F401
from tests.test_web_apagar import _enviar_planilha, _linha, _planilha, cartao, corrente, pasta  # noqa: F401
from tests.test_web_gastos import _csv, _enviar, _lista

BOLETO = "34191790010104351004791020150008291070026000"
NOVO = "/gastos/lancamentos/novo"


def _erro(p) -> str:
    return _texto(re.search(r'<p class="aviso erro".*?</p>', p.text, re.S)[0])


# ---------------------------------------------------------------- 1. ver mais
def test_ver_mais_segue_o_link_e_guarda_os_filtros(site, con, corrente):  # noqa: F811
    outra = fin.achar_conta(con, "nubank")["id"]
    for i in range(70):
        fin.lancar(con, "2026-12-01", f"Café {i:02d}.", 1_00, "despesa", corrente, "Lazer")
    fin.lancar(con, "2026-12-01", "Café da outra", 1_00, "despesa", outra, "Lazer")
    url = f"/gastos?p=30d&categoria=Lazer&conta={corrente}&q=caf%C3%A9"
    vistos = []
    for _ in range(3):
        html = site.get(url).text
        vistos.append(_texto(html).count("Café "))
        if "Ver mais" not in html:
            break
        url = link(html, "Ver mais")
    assert vistos == [30, 60, 70]
    assert "Café da outra" not in _texto(html) and "categoria=Lazer" in url and "p=30d" in url


# ---------------------------------------------------------------- 2. olho
def test_olho_esconde_valores_em_avisos_pares_e_campos(site, con, corrente):  # noqa: F811
    fixas.salvar(con, "<b>Luz</b>", 80_00, 28, corrente, "Outros", "2026-12")
    p = enviar(site, "/apagar", "/apagar/pagar")
    aviso = re.search(r'<p class="aviso.*?</p>', p.text, re.S)[0]
    assert '<span class="valor">' in aviso and "80,00" not in aviso
    assert "&lt;b&gt;Luz&lt;/b&gt;" in aviso and "<b>Luz" not in aviso
    fin.lancar(con, "2026-12-09", "Mercado Bom", 50_00, "despesa", corrente)
    html = site.get(_enviar(site, corrente, _csv("10/12/2026,-50.00,a1,MERCADO BOM")).headers["location"]).text
    par = re.search(r'<span class="par-sistema">.*?</label>', html, re.S)[0]
    assert '<span class="valor">' in par and "50,00" not in par
    css = site.get("/static/site.css").text
    assert re.search(r"\.esconder \.com-prefixo input:not\(:focus\)", css)


# ---------------------------------------------------------------- 3. crédito do cartão recusado
def test_credito_recusado_nao_promete_lancamento_e_da_para_corrigir(site, con, corrente, cartao):  # noqa: F811
    fin.lancar(con, "2026-11-20", "Loja", 80_00, "despesa", cartao)
    despesa = fin.lancar(con, "2026-12-05", "PIX ENVIADO", 80_00, "despesa", corrente)
    extrato = b"date,title,amount\n2026-12-05,Pagamento recebido,-80.00\n"
    url = _enviar(site, cartao, extrato).headers["location"]
    t = _texto(site.get(url).text)
    assert "Não é este pagamento" in t and "Entra separado" not in t and "É outro gasto" not in t
    p = enviar(site, url, "/gastos/importar/gravar", par_0="outro")
    t = _texto(p.text)
    assert "apague em Gastos" not in t and "importe o mesmo arquivo" not in t and "Transferência" in t
    assert len(fin.lancamentos_mes(con, "2026-12")) == 1
    # o caminho que a tela ensina: abrir a despesa, virar transferência para o cartão
    pagina = link(p.text, "PIX ENVIADO")
    assert pagina == f"/gastos/lancamentos/{despesa}"
    enviar(site, pagina, pagina, sem=("categoria",), tipo="transferencia", conta_destino_id=cartao)
    assert apagar.do_mes(con, "2026-12")["falta"] == 0 and apagar.divida_total(con)["total"] == 0
    assert fin.totais_mes(con, "2026-12")["receitas"] == 0
    # os dois extratos de novo não repetem nada
    for conta, arquivo in ((cartao, extrato), (corrente, _csv("05/12/2026,-80.00,a1,PIX ENVIADO"))):
        enviar(site, _enviar(site, conta, arquivo).headers["location"], "/gastos/importar/gravar")
    assert len(fin.lancamentos_mes(con, "2026-12")) == 1 and apagar.divida_total(con)["total"] == 0


def test_despesa_recusada_ensina_a_refazer(site, con, corrente):  # noqa: F811
    fin.lancar(con, "2026-12-09", "Mercado Bom", 50_00, "despesa", corrente)
    arquivo = _csv("10/12/2026,-50.00,a1,MERCADO BOM")
    p = enviar(site, _enviar(site, corrente, arquivo).headers["location"], "/gastos/importar/gravar", sem=("par_0",))
    assert "importe o mesmo arquivo" in _texto(p.text)
    novo = max(x["id"] for x in fin.lancamentos_mes(con, "2026-12"))
    enviar(site, f"/gastos/lancamentos/{novo}", f"/gastos/lancamentos/{novo}/excluir")
    assert "Já lançado: Mercado Bom" in _texto(site.get(_enviar(site, corrente, arquivo).headers["location"]).text)


# ---------------------------------------------------------------- 4. limites
@pytest.mark.parametrize("campos", [dict(valor=BOLETO), dict(valor="9" * 400), dict(valor="100.000.000,01"),
                                    dict(valor="10", data="9999-12-31"), dict(valor="10", data="1999-12-31")])
def test_lancamento_fora_do_limite_e_recusado(site, con, campos):  # noqa: F811
    p = enviar(site, NOVO, "/gastos/lancamentos", descricao="Feira", **campos)
    assert ("2000 e 2100" if "data" in campos else "alto demais") in _erro(p) and 'value="Feira"' in p.text
    assert con.execute("SELECT COUNT(*) FROM fin_lancamentos").fetchone()[0] == 0


def test_divida_fixa_e_conta_fora_do_limite(site, con):  # noqa: F811
    d = dict(descricao="Carro", valor_parcela="10", qtd_parcelas="12", dia_vencimento="5", data_inicio="2026-12")
    for muda, diz in [(dict(qtd_parcelas="601"), "1 a 600"), (dict(qtd_parcelas="9" * 30), "1 a 600"),
                      (dict(valor_parcela=BOLETO), "alto demais"), (dict(data_inicio="9999-12"), "2000 e 2100")]:
        assert diz in _erro(enviar(site, "/apagar/dividas/nova", "/apagar/dividas", **{**d, **muda})), muda
    f = dict(descricao="Luz", valor="10", dia="5")
    for muda, diz in [(dict(valor=BOLETO), "alto demais"), (dict(mes_inicio="0001-01"), "2000 e 2100")]:
        assert diz in _erro(enviar(site, "/apagar/fixas/nova", "/apagar/fixas", **{**f, **muda})), muda
    c = dict(nome="Inter", saldo_hoje=BOLETO)
    assert "alto demais" in _erro(enviar(site, "/gastos/contas/nova", "/gastos/contas", **c))
    assert dividas.listar(con) == [] and fixas.listar(con) == []


def test_planilha_fora_do_limite(site, con):  # noqa: F811
    from datetime import datetime
    linha = [datetime(2026, 11, 1), 100, 12, "Sofá", 5, "", 1, datetime(2026, 11, 1)]
    url = _enviar_planilha(site, _planilha([linha])).headers["location"]
    for muda, diz in [(dict(qtd_0="601"), "1 a 600"), (dict(valor_0=BOLETO), "alto demais"), (dict(inicio_0="9999-12"), "2000 e 2100")]:
        base = dict(qtd_0="12", valor_0="100", inicio_0="2026-11")
        assert diz in _erro(enviar(site, url, "/apagar/dividas/planilha/gravar", **{**base, **muda})), muda
    # número absurdo na própria planilha também abre a conferência
    linha[1:3] = [1e300, 1e300]
    assert site.get(_enviar_planilha(site, _planilha([linha])).headers["location"]).status_code == 200


def test_extrato_fora_do_limite(site, corrente):  # noqa: F811
    for linha in ("10/12/2026,-99999999999999999999.00,a1,X", "10/12/9999,-5.00,a1,X"):
        assert "erro=1" in _enviar(site, corrente, _csv(linha)).headers["location"]


def test_telegram_tem_os_mesmos_limites(con, tmp_path):  # noqa: F811
    from comum import pessoal_db
    caminho = pessoal_db.CAMINHO_PADRAO
    assert "alto demais" in tg.texto_gasto([BOLETO, "mercado"], caminho)
    assert "alto demais" in tg.texto_gasto(["9" * 400, "mercado"], caminho)
    for f in (tg.texto_desfazer, tg.texto_pagar):
        for n in ("9" * 30, "9" * 5000, "²"):
            assert f([n], caminho)
    assert con.execute("SELECT COUNT(*) FROM fin_lancamentos").fetchone()[0] == 0


@pytest.fixture
def absurdos(con, corrente, cartao):  # noqa: F811
    """Linhas gravadas antes de existir limite, postas direto no banco."""
    enorme = 2**63 - 1
    con.executemany("INSERT INTO fin_lancamentos (data, descricao, valor, tipo, conta_id) VALUES (?, ?, ?, ?, ?)", [
        ("9999-12-31", "Longe", 10_00, "despesa", cartao), ("0001-01-01", "Antigo", 10_00, "despesa", cartao),
        ("2026-12-10", "Enorme A", enorme, "despesa", corrente), ("2026-12-10", "Enorme B", enorme, "despesa", corrente),
        ("2026-12-10", "Enorme C", enorme, "despesa", cartao), ("2026-12-11", "Enorme D", enorme, "despesa", cartao)])
    con.execute("INSERT INTO fin_dividas (descricao, data_inicio, valor_parcela, qtd_parcelas, dia_vencimento, conta_id) "
                "VALUES ('Sem fim', '9999-12-01', 1000, 999999999, 5, ?)", (corrente,))
    con.execute("INSERT INTO fin_fixas (descricao, valor, dia, mes_inicio, mes_fim) VALUES ('Velha', 100, 5, '0001-01', '9999-12')")
    con.commit()


def test_linhas_absurdas_nao_derrubam_o_site_e_da_para_apagar(site, con, absurdos):  # noqa: F811
    paginas = ["/", "/gastos", "/gastos?p=tudo", "/gastos?p=datas&de=0001-01-01&ate=9999-12-31", "/apagar", "/gastos/contas",
               "/apagar?mes=2100-12", "/dados/gastos?p=tudo", "/dados/proximos", "/dados/apagar", "/apagar/dividas/1",
               "/apagar/fixas/1", "/gastos/lancamentos/1"]
    for url in paginas:
        assert site.get(url).status_code == 200, url
    html = site.get("/gastos?p=tudo").text
    for nome in ("Longe", "Antigo", "Enorme A", "Enorme C"):
        pagina = link(html, nome)
        enviar(site, pagina, pagina + "/excluir")
    enviar(site, "/apagar/dividas/1", "/apagar/dividas/1/excluir", confirmo="sim")
    assert [r[0] for r in con.execute("SELECT descricao FROM fin_lancamentos")] == ["Enorme B", "Enorme D"]
    assert dividas.listar(con) == [] and site.get("/").status_code == 200


# ---------------------------------------------------------------- 5. lançamentos com data futura
def test_futuros_em_proximos_e_dentro_de_tudo(site, con, corrente):  # noqa: F811
    fin.lancar(con, "2026-12-01", "Feira", 10_00, "despesa", corrente)
    fin.lancar(con, "2026-12-30", "Presente", 40_00, "despesa", corrente)
    fin.lancar(con, "2027-01-15", "Matrícula", 70_00, "despesa", corrente)
    for p in ("7d", "30d", "6m", "1a"):
        t = _lista(site, f"p={p}")
        assert "Próximos" in t and t.index("Presente") < t.index("Matrícula"), p
        assert "Feira" not in t or t.index("Matrícula") < t.index("Feira"), p
        assert site.get(f"/dados/gastos?p={p}").json()["numeros"]["despesas"] == (0 if p == "7d" else 10_00), p
        assert "até hoje" in _texto(re.search(r'id="alcance".*?</p>', site.get(f"/gastos?p={p}").text, re.S)[0]), p
    t = _lista(site, "p=tudo")
    assert all(x in t for x in ("Feira", "Presente", "Matrícula", "3 lançamentos"))
    assert site.get("/dados/gastos?p=tudo").json()["numeros"]["despesas"] == 120_00
    assert "Presente" not in _lista(site, "p=6m&q=feira")                    # os filtros valem para eles
    assert "Próximos" not in _lista(site, "p=datas&de=2026-12-01&ate=2026-12-03")
    topo = _texto(re.search(r'class="topo".*?</section>', site.get("/gastos").text, re.S)[0])
    assert "R$ 40,00 com data depois de hoje" in topo


# ---------------------------------------------------------------- 6. saldo anterior do cartão
def test_apagar_o_que_o_cartao_ja_devia(site, con):  # noqa: F811
    c = fin.salvar_conta(con, "Cartão Verde", "cartao", -300_00)
    url = f"/gastos/contas/{c}"
    assert formulario(site.get(url).text, url)["campos"]["devia"] == "300,00"
    enviar(site, url, url, devia="")
    assert fin.conta(con, c)["saldo_inicial"] == 0


# ---------------------------------------------------------------- 7. desfazer fatura
def test_desfazer_so_na_fatura_paga_mais_nova(site, con, corrente, cartao):  # noqa: F811
    fin.lancar(con, "2026-11-20", "Loja", 30_00, "despesa", cartao)
    fin.lancar(con, "2026-12-20", "Loja", 40_00, "despesa", cartao)
    dez, jan = f"fatura:{cartao}:2026-12", f"fatura:{cartao}:2027-01"
    apagar.pagar(con, dez, corrente, "2026-12-05")
    assert "Desfazer" in _linha(site.get("/apagar?mes=2026-12").text, dez)
    apagar.pagar(con, jan, corrente, "2026-12-22")
    linha = _linha(site.get("/apagar?mes=2026-12").text, dez)
    assert "Desfazer</button>" not in linha and "desfaça antes a fatura de 01/2027" in _texto(linha)
    assert "Desfazer</button>" in _linha(site.get("/apagar?mes=2027-01").text, jan)
    with pytest.raises(ValueError, match="01/2027"):
        apagar.desfazer_item(con, dez)
    apagar.desfazer_item(con, jan)
    apagar.desfazer_item(con, dez)
    assert apagar.do_mes(con, "2026-12")["falta"] == 30_00


def test_desfazer_quando_a_seguinte_foi_paga_por_transferencia(site, con, corrente, cartao):  # noqa: F811
    """A seguinte não tem "Desfazer": o que sai é a transferência digitada."""
    fin.lancar(con, "2026-11-20", "Loja", 30_00, "despesa", cartao)
    fin.lancar(con, "2026-12-20", "Loja", 40_00, "despesa", cartao)
    dez = f"fatura:{cartao}:2026-12"
    apagar.pagar(con, dez, corrente, "2026-12-05")
    lid = fin.lancar(con, "2026-12-21", "Cartão", 25_00, "transferencia", corrente, conta_destino_id=cartao)
    linha = _texto(_linha(site.get("/apagar?mes=2026-12").text, dez))
    assert "Desfazer" not in linha
    assert "apague antes a transferência de 21/12 que pagou a fatura de 01/2027 deste cartão" in linha
    fin.lancar(con, "2026-12-22", "Cartão", 15_00, "transferencia", corrente, conta_destino_id=cartao)
    assert "apague antes as transferências de 21/12 e 22/12" in _texto(_linha(site.get("/apagar?mes=2026-12").text, dez))
    for r in con.execute("SELECT id FROM fin_lancamentos WHERE id >= ? AND tipo = 'transferencia'", (lid,)).fetchall():
        fin.excluir(con, r["id"])
    assert "Desfazer" in _linha(site.get("/apagar?mes=2026-12").text, dez)


# ---------------------------------------------------------------- 8 a 15
def test_planilha_com_xml_cortado(site):  # noqa: F811
    from datetime import datetime
    boa = _planilha([[datetime(2026, 11, 1), 100, 12, "Sofá", 5, "", 1, datetime(2026, 11, 1)]])
    for parte in ("xl/worksheets/sheet1.xml", "xl/workbook.xml", "[Content_Types].xml"):
        b = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(boa)) as a, zipfile.ZipFile(b, "w") as z:
            for nome in a.namelist():
                z.writestr(nome, a.read(nome)[:-30] if nome == parte else a.read(nome))
        r = _enviar_planilha(site, b.getvalue())
        assert "abrir" in _erro(site.get(r.headers["location"])), parte


def test_valor_do_mes_recusa_o_que_nao_muda_nada(site, con, corrente):  # noqa: F811
    fixas.salvar(con, "Luz", 80_00, 28, corrente, "Outros", "2026-12", "2027-03")
    apagar.pagar(con, "fixa:1:2026-12", corrente, "2026-12-20")
    url = "/apagar/fixas/1"
    for mes, diz in [("2026-12", "já está paga"), ("2026-11", "começa em 12/2026"), ("2027-04", "termina em 03/2027")]:
        assert diz in _erro(enviar(site, url, url + "/valor", mes=mes, valor="99")), mes
    enviar(site, url, url + "/valor", mes="2027-01", valor="99")
    assert apagar.do_mes(con, "2027-01")["falta"] == 99_00


def test_conselho_de_arquivo_grande(site, corrente):  # noqa: F811
    grande = b"x" * (envios.LIMITE + 1)
    assert "período menor" in _erro(site.get(_enviar(site, corrente, grande).headers["location"]))
    erro = _erro(site.get(_enviar_planilha(site, grande).headers["location"]))
    assert "5 MB" in erro and "período" not in erro


@pytest.mark.parametrize("base", ["/gastos/lancamentos/", "/gastos/contas/", "/apagar/dividas/", "/apagar/fixas/"])
def test_numero_enorme_no_endereco_da_404(site, base):  # noqa: F811
    for n in ("9" * 25, "9" * 5000, "abc"):
        assert site.get(base + n).status_code == 404
        assert site.post(base + n, data={}).status_code == 404
    assert site.post("/gastos/regras/" + "9" * 25 + "/excluir").status_code == 404


def test_nome_do_cartao_sem_repetir(site, con, corrente, cartao):  # noqa: F811
    fin.lancar(con, "2026-11-20", "Loja", 80_00, "despesa", cartao)
    html = site.get(_enviar(site, corrente, _csv("05/12/2026,-80.00,a1,PAGAMENTO FATURA")).headers["location"]).text
    assert "Pagamento do Cartão Azul" in _texto(html)
    fin.salvar_conta(con, "Roxinho", "cartao", 0)
    assert "O cartão Roxinho ainda não tem" in _texto(site.get("/apagar").text)


def test_conferencia_separa_o_que_vai_pagar(site, con, corrente):  # noqa: F811
    fixas.salvar(con, "Luz", 80_00, 10, corrente, "Outros", "2026-12")
    fin.lancar(con, "2026-12-09", "Mercado Bom", 50_00, "despesa", corrente)
    html = site.get(_enviar(site, corrente, _csv("10/12/2026,-80.00,a1,LUZ SA", "10/12/2026,-50.00,a2,MERCADO BOM")).headers["location"]).text
    blocos = {h: _texto(b) for h, b in re.findall(r"<h2>([^<]*)</h2>(.*?)</section>", html, re.S)}
    assert "Mercado Bom" in blocos["Já está no site"] and "Luz" not in blocos["Já está no site"]
    assert "Paga Luz" in blocos["Paga uma conta em aberto"]


def test_apagar_vazio_tem_o_botao_no_bloco(site):  # noqa: F811
    bloco = re.search(r'id="contas".*?</section>', site.get("/apagar").text, re.S)[0]
    assert "/apagar/fixas/nova" in bloco and "/apagar/dividas/nova" in bloco
