"""O que a revisão final do site achou. Dados inventados."""

import re

import pytest

from cerebro.financas import apagar, banco as fin, fixas
from cerebro.investimentos import banco as inv, carteira
from cerebro.telegram import cmd_financas, cmd_investimentos
from comum import dinheiro
from tests.formulario import formulario
from tests.test_web import _texto, con, site  # noqa: F401
from tests.test_web_apagar import cartao, corrente, pasta  # noqa: F401
from tests.test_web_gastos import _csv, _enviar


def _saldo(con, conta_id):  # noqa: F811
    return next(c["saldo"] for c in fin.contas(con) if c["id"] == conta_id)


# ---------------------------------------------------------------- 3. dinheiro de investimento
def test_desfazer_nao_apaga_so_o_dinheiro_do_investimento(site, con, corrente):  # noqa: F811
    antes = _saldo(con, corrente)
    op = inv.registrar_operacao(con, "2026-12-10", "BBAS3", "compra", 10, 25_50, conta_id=corrente)
    pr = inv.registrar_provento(con, "2026-12-11", "BBAS3", "Dividendo", 5_00, conta_id=corrente)
    compra, provento = (r["id"] for r in con.execute("SELECT id FROM fin_lancamentos ORDER BY id"))
    for lid, comando in ((compra, f"/desfazerinv {op}"), (provento, f"/desfazerinv p{pr}")):
        r = cmd_financas.texto_desfazer([str(lid)])
        assert comando in r and "Apagado" not in r
        with pytest.raises(ValueError):
            fin.excluir(con, lid)
    assert _saldo(con, corrente) == antes - 255_00 + 5_00
    assert "apagad" in cmd_investimentos.texto_desfazer([f"p{pr}"]) and "apagad" in cmd_investimentos.texto_desfazer([str(op)])
    assert _saldo(con, corrente) == antes and not con.execute("SELECT 1 FROM fin_lancamentos").fetchone()


def test_lancamento_de_investimento_sem_a_operacao_pode_sair(site, con, corrente):  # noqa: F811
    """Sobrou só o dinheiro (defeito antigo): sem operação para apontar, ele precisa poder ser apagado."""
    op = inv.registrar_operacao(con, "2026-12-10", "BBAS3", "compra", 10, 25_50, conta_id=corrente)
    con.execute("DELETE FROM inv_operacoes WHERE id = ?", (op,))
    con.commit()
    assert "Apagado" in cmd_financas.texto_desfazer(["1"])


# ---------------------------------------------------------------- 7. compra de que uma venda depende
def test_compra_com_venda_depois_nao_sai(site, con, corrente):  # noqa: F811
    primeira = inv.registrar_operacao(con, "2026-10-05", "BBAS3", "compra", 10, 20_00)
    segunda = inv.registrar_operacao(con, "2026-10-06", "BBAS3", "compra", 5, 20_00, conta_id=corrente)
    venda = inv.registrar_operacao(con, "2026-11-10", "BBAS3", "venda", 12, 30_00)
    saldo = _saldo(con, corrente)
    for op in (primeira, segunda):
        t = _texto(site.post(f"/investimentos/operacao/{op}/apagar").text)
        assert "Não apaguei" in t and f"venda nº {venda}" in t and "10/11/2026" in t
        assert f"venda nº {venda}" in cmd_investimentos.texto_desfazer([str(op)])
    assert _saldo(con, corrente) == saldo and carteira.calcular(con)[0].quantidade == 3
    for op in (venda, segunda, primeira):                       # na ordem certa, sai tudo
        assert "apagad" in cmd_investimentos.texto_desfazer([str(op)])
    assert carteira.calcular(con) == []


def test_compra_que_sobra_sai_mesmo_com_venda_antiga_descoberta(site, con):  # noqa: F811
    """Planilha importada com venda sem a compra: isso já estava assim e não prende as outras."""
    con.execute("INSERT INTO inv_ativos (ticker, tipo) VALUES ('BBAS3', 'Ações')")
    con.execute("INSERT INTO inv_operacoes (data, ticker, operacao, quantidade, preco, valor, criado_em) "
                "VALUES ('2025-01-10', 'BBAS3', 'venda', 7, 100, 700, '')")
    con.commit()
    op = inv.registrar_operacao(con, "2026-10-05", "BBAS3", "compra", 10, 20_00)
    assert inv.apagar_operacao(con, op)


# ---------------------------------------------------------------- 4. saldo do extrato acompanha as respostas
def _respostas(site, url, **mudar):  # noqa: F811
    campos = formulario(site.get(url).text, "/gastos/importar/gravar")["campos"]
    return {**campos, **mudar}


def test_saldo_recalcula_com_as_respostas_sem_gravar(site, con, corrente, cartao):  # noqa: F811
    fin.salvar_conta(con, fin.conta(con, corrente)["nome"], "corrente", 1_000_00, conta_id=corrente)
    fin.lancar(con, "2026-12-09", "Mercado Bom", 50_00, "despesa", corrente)
    fin.lancar(con, "2026-11-20", "Loja", 80_00, "despesa", cartao)
    url = _enviar(site, corrente, _csv("10/12/2026,-50.00,a1,MERCADO BOM", "05/12/2026,-80.00,a2,PIX ENVIADO")).headers["location"]
    foto = list(con.iterdump())
    pagina = _texto(site.get(url).text)
    assert "R$ 870,00" in pagina and "ainda não respondeu" in pagina
    campos = _respostas(site, url)
    r = _texto(site.post("/gastos/importar/saldo", data=campos).text)
    assert "R$ 870,00" in r and "ainda não respondeu" in r
    r = _texto(site.post("/gastos/importar/saldo", data={**campos, "par_1": "outro"}).text)
    assert "R$ 870,00" in r and "ainda não respondeu" not in r
    del campos["par_0"]                                         # desmarcado: entra separado
    assert "R$ 820,00" in _texto(site.post("/gastos/importar/saldo", data={**campos, "par_1": "outro"}).text)
    assert list(con.iterdump()) == foto


def test_saldo_nao_mostra_numero_quando_nao_da(site, con, corrente):  # noqa: F811
    url = _enviar(site, corrente, _csv("10/12/2026,-50.00,a1,MERCADO BOM")).headers["location"]
    campos = _respostas(site, url)
    fin.lancar(con, "2026-12-09", "Mercado Bom", 50_00, "despesa", corrente)         # as sugestões mudaram
    r = site.post("/gastos/importar/saldo", data=campos)
    assert r.status_code == 409 and "R$" not in _texto(r.text)
    assert site.post("/gastos/importar/saldo", data={**campos, "envio": "0" * 32}).status_code == 409
    fora = site.post("/gastos/importar/saldo", data=campos, headers={"sec-fetch-site": "cross-site"})
    assert fora.status_code == 403


# ---------------------------------------------------------------- 13, 14, 17. números que explicam o que somam
def test_categoria_escolhida_esconde_receitas_e_sobra(site, con, corrente):  # noqa: F811
    fin.lancar(con, "2026-12-09", "Feira", 50_00, "despesa", corrente, "Mercado")
    fin.lancar(con, "2026-12-05", "Pagamento", 900_00, "receita", corrente, "Salário")
    sem = site.get("/dados/gastos?p=30d").json()
    assert sem["numeros"] == {"receitas": 900_00, "despesas": 50_00, "sobra": 850_00} and len(sem["series"]) == 2
    r = site.get("/dados/gastos?p=30d&categoria=Mercado").json()
    assert r["numeros"] == {"receitas": None, "despesas": 50_00, "sobra": None}
    assert [s["nome"] for s in r["series"]] == ["Despesas"]
    # uma categoria só de entrada mostra a entrada, e não R$ 0,00 de despesas
    r = site.get("/dados/gastos?p=30d&categoria=Salário").json()
    assert r["numeros"] == {"receitas": 900_00, "despesas": None, "sobra": None}
    html = site.get("/gastos").text
    assert all(f'data-se="{x}"' in html for x in ("receitas", "despesas", "sobra"))


def test_primeiro_mes_partido_tem_explicacao(site, con, corrente):  # noqa: F811
    for dia in ("2026-06-25", "2026-09-10", "2026-12-09"):
        fin.lancar(con, dia, "Feira", 50_00, "despesa", corrente)

    def nota(url):
        return _texto(re.search(r'<p[^>]*id="primeiro-mes".*?</p>', site.get(url).text, re.S)[0])
    assert "Junho só conta a partir do dia 22" in nota("/gastos?p=6m")
    assert nota("/gastos?p=30d").strip() == "" and nota("/gastos?p=tudo").strip() == ""
    assert nota("/gastos?p=datas&de=2026-06-01&ate=2026-12-31").strip() == ""


def test_proximos_doze_meses_dizem_que_somam_as_fixas(site):  # noqa: F811
    t = _texto(site.get("/apagar").text)
    assert re.search(r"Próximos 12 meses.{0,40}De dezembro a novembro de 2027, com as contas fixas", t)


# ---------------------------------------------------------------- 15, 16. endereço errado e botão voltar
def test_endereco_que_nao_existe(site):  # noqa: F811
    for url in ("/nao-existe", "/gastos/lancamentos/abc", "/gastos/lancamentos/99999999999999999999"):
        r = site.get(url)
        t = _texto(r.text)
        assert r.status_code == 404 and "Esta página não existe" in t and re.search(r'<a class="botao" href="/">', r.text), url
    assert "<script>alert" not in site.get("/<script>alert(1)</script>").text
    r = site.get("/dados/nao-existe")
    assert r.status_code == 404 and r.json() == {"detail": "Not Found"}
    assert "Esta página" not in site.get("/static/nao-existe.css").text


def test_voltar_depois_de_salvar_nao_diz_que_nada_foi_gravado(site, con, corrente):  # noqa: F811
    url = _enviar(site, corrente, _csv("10/12/2026,-50.00,a1,MERCADO BOM")).headers["location"]
    r = site.get(url)
    assert "Nada foi gravado ainda" in _texto(r.text) and r.headers["cache-control"] == "no-store"
    site.post("/gastos/importar/gravar", data=_respostas(site, url))
    t = _texto(site.get(url).text)
    assert "Nada foi gravado" not in t and "já foi salvo" in t


# ---------------------------------------------------------------- 12. resumo da importação
def test_resumo_da_planilha_em_lista_com_o_ativo_que_difere():
    from cerebro.investimentos.importar_planilha import texto_relatorio
    rel = {"operacoes_novas": 1, "operacoes_ja_existiam": 2, "proventos_novos": 2, "proventos_ja_existiam": 1,
           "proventos_repetidos_na_planilha": 1, "proventos_sem_ativo": 1, "operacoes_sem_codigo": {"EMPRESA X": 1}, "erros": [],
           "conferencia": [{"ticker": "BBAS3", "cotas_calculadas": 10, "cotas_planilha": 12.5, "pm_calculado": 20.0, "pm_planilha": 20.0},
                           {"ticker": "HGLG11", "cotas_calculadas": 3, "cotas_planilha": 3, "pm_calculado": 160.5, "pm_planilha": 161.0}]}
    linhas = texto_relatorio(rel).split("\n")
    assert linhas[0] == "Operações: 1 nova, 2 já existiam."
    assert linhas[1] == "Proventos: 2 novos, 1 já existia."
    assert any(x.startswith("1 linha de provento repetida") and "foi ignorada" in x for x in linhas)
    assert any(x.startswith("1 provento ficou sem ativo") for x in linhas)
    assert "BBAS3: 10 cotas aqui, 12,5 na planilha." in linhas
    assert "HGLG11: preço médio de R$ 160,50 aqui, R$ 161,00 na planilha." in linhas


def test_aviso_com_varias_linhas_vira_lista(site):  # noqa: F811
    html = site.get("/investimentos/importar", params={"aviso": "Operações: 1 nova.\n<b>x</b>"}).text
    assert re.search(r'<div class="aviso[^>]*role="status"[^>]*>\s*<ul>\s*<li>Operações: 1 nova.</li>\s*<li>&lt;b&gt;x', html)
    assert '<p class="aviso ' in site.get("/investimentos/importar?aviso=uma+linha").text


# ---------------------------------------------------------------- 19. número escrito do jeito americano
def test_ponto_depois_da_virgula_e_recusado(site, con, corrente):  # noqa: F811
    from cerebro.financas import importar
    from cerebro.investimentos.importar_comum import ler_centavos
    for ruim in ("4,500.00", "1,234,567.89", "R$ 4,500.00"):
        with pytest.raises(ValueError):
            dinheiro.centavos(ruim)
        assert ler_centavos(ruim) is None
        with pytest.raises(ValueError):
            importar._valor(ruim)
    with pytest.raises(ValueError):
        dinheiro.quantidade("4,500.00")
    for certo, valor in (("4.500,00", 450_000), ("4500", 450_000), ("4500,5", 450_050), ("4500.50", 450_050), ("1.234.567,89", 123_456_789)):
        assert dinheiro.centavos(certo) == valor and ler_centavos(certo) == valor and importar._valor(certo) == valor
    assert dinheiro.quantidade("0,500") == 0.5
    r = site.post("/gastos/lancamentos", data={"tipo": "despesa", "valor": "4,500.00", "descricao": "x", "conta_id": str(corrente),
                                               "data": "2026-12-10"})
    assert "não é um valor em reais" in _texto(r.text) and not con.execute("SELECT 1 FROM fin_lancamentos").fetchone()
    r = cmd_financas.texto_gasto(["4,500.00", "mercado"])
    assert "lançad" not in r.lower() and not con.execute("SELECT 1 FROM fin_lancamentos").fetchone()
    assert "Não" in cmd_investimentos.texto_compra(["BBAS3", "10", "4,500.00"]) or "não" in cmd_investimentos.texto_compra(["BBAS3", "10", "4,500.00"])
    assert not con.execute("SELECT 1 FROM inv_operacoes").fetchone()


# ---------------------------------------------------------------- guias
def test_guias_descrevem_o_que_existe():
    from pathlib import Path
    pasta = Path(__file__).parents[1]
    g14 = (pasta / "docs/guias/14-site-pessoal.md").read_text(encoding="utf-8")
    assert "Ver os números" not in g14 and "Os números aparecem na hora, no quadro azul" in g14
    g10 = (pasta / "docs/guias/10-api-e-backup.md").read_text(encoding="utf-8")
    unidades = set(re.findall(r"robo-[a-z]+(?:\.timer|\.service)?", " ".join(re.findall(r"sudo systemctl [^\n`]+", g10))))
    assert {"robo-telegram", "robo-painel", "robo-api", "robo-patrimonio.timer"} <= unidades
    for u in unidades:
        assert (pasta / "deploy" / (u if "." in u else u + ".service")).exists(), u
