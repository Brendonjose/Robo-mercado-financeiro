"""Relatórios: os mesmos números das telas, Excel de verdade, PDF com acentos e avisos de data. Dados inventados."""

import io
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from urllib.parse import urlencode

import openpyxl
import pytest

from cerebro.financas import apagar, banco as fin, dividas, fixas, resumo as res_fin
from cerebro.investimentos import banco as inv, carteira, dividendos, evolucao
from cerebro.relatorios import pessoal
from comum.dinheiro import brl
from tests.test_web import HOJE, _texto, con, site  # noqa: F401  (con e site são fixtures)

DEZEMBRO = ("2026-12-01", "2026-12-31")
ANO = ("2026-01-01", "2026-12-31")
ABAS = ["Resumo", "Mês a mês", "Categorias", "Contas a pagar", "Carteira", "Operações", "Dividendos", "Lançamentos"]


def _foto(con, dia, contas, parcelas, cartoes, investido):  # noqa: F811
    con.execute("INSERT INTO pat_diario VALUES (?, ?, ?, ?, ?, ?)", (dia, contas, parcelas, cartoes, investido, "x"))
    con.commit()


@pytest.fixture
def cheio(con):  # noqa: F811
    a, b = [c["id"] for c in fin.contas(con)][:2]
    cartao = fin.salvar_conta(con, "Roxinho", "cartao", 0, dia_fechamento=3, dia_vencimento=10, fatura_desde="2026-10")
    dividas.salvar(con, "Carro", "2026-10-01", 900_37, 12, 28, a)
    fixas.salvar(con, "Internet", 119_90, 20, b, "Contas da casa", "2026-10")
    for mes in range(1, 13):
        fin.lancar(con, f"2026-{mes:02d}-05", "Salário", 5_000_00 + mes, "receita", a, "Salário")
        fin.lancar(con, f"2026-{mes:02d}-08", "Feira do bairro", 210_35 + mes, "despesa", a, "Mercado")
    fin.lancar(con, "2026-11-15", "Freela", 700_10, "receita", b, "Renda extra")
    fin.lancar(con, "2026-11-20", "Tênis", 300_00, "despesa", cartao, "Compras")
    fin.lancar(con, "2026-12-09", "Reserva", 400_00, "transferencia", a, conta_destino_id=b)
    fin.lancar(con, "2026-12-28", "Ceia", 250_00, "despesa", a, "Mercado")                      # depois de hoje
    inv.registrar_operacao(con, "2026-03-02", "ALFA3", "compra", 100, 20_00, taxas=1_50, conta_id=b, corretora="Rico")
    inv.registrar_operacao(con, "2026-12-03", "ALFA3", "venda", 40, 26_00, taxas=80, corretora="Rico")
    inv.registrar_operacao(con, "2026-11-10", "CDB BANCO BOM", "compra", 1, 1_000_00, tipo="Renda fixa")
    inv.registrar_operacao(con, "2026-12-10", "BETA4", "compra", 10, 30_00)
    con.executemany("INSERT INTO inv_precos_dia VALUES (?, ?, ?)", [
        ("ALFA3", "2026-03-31", 21.337), ("ALFA3", "2026-11-27", 25.0), ("ALFA3", "2026-12-21", 27.0),
        ("BETA4", "2026-12-15", 31.0)])
    con.execute("INSERT INTO inv_cotacoes (ticker, data, preco, fonte) VALUES ('CDB BANCO BOM', '2026-12-20', 110000, 'manual')")
    for mes in (2, 6, 11, 12):
        inv.registrar_provento(con, f"2026-{mes:02d}-10", "ALFA3", "Dividendo", 40_00 + mes)
        con.execute("INSERT INTO inv_eventos_cota VALUES ('BETA4', ?, 'dividendo', 0.5)", (f"2026-{mes:02d}-04",))
    con.execute("INSERT INTO inv_eventos_cota VALUES ('BETA4', '2025-12-04', 'dividendo', 0.5)")
    inv.registrar_provento(con, "2026-12-15", None, "Rendimento", 7_77)
    con.commit()
    _foto(con, "2026-11-30", 8_000_00, 5_000_00, 300_00, 2_500_00)
    return con


def _abrir(conteudo: bytes):
    return openpyxl.load_workbook(io.BytesIO(conteudo))


# ---------------------------------------------------------------- mesmos números das telas
def test_totais_iguais_as_telas(cheio, site):  # noqa: F811
    d = pessoal.montar(cheio, *DEZEMBRO)
    r, tela = d["resumo"], fin.totais_mes(cheio, "2026-12")
    assert (r["recebeu"], r["gastou"], r["sobrou"]) == (tela["receitas"], tela["despesas"], tela["sobra"])
    na_tela = site.get("/dados/gastos?p=datas&de=2026-12-01&ate=2026-12-31").json()
    assert na_tela["numeros"]["despesas"] == r["gastou"]
    assert [(c["categoria"], c["valor"]) for c in d["categorias"]["despesas"]] == [(i["nome"], i["valor"]) for i in na_tela["itens"]]
    assert sum(c["valor"] for c in d["categorias"]["receitas"]) == r["recebeu"]

    a_pagar = apagar.do_mes(cheio, "2026-12")
    assert a_pagar["atrasadas"] and {k: d["apagar"][k] for k in ("total", "pago", "falta")} == {
        k: a_pagar[k] for k in ("total", "pago", "falta")}
    assert [i["id"] for i in d["apagar"]["itens"]] == [i["id"] for i in a_pagar["itens"]]

    t = carteira.totais(carteira.calcular(cheio))
    assert (r["investido"], r["colocado"]) == (t["valor_atual"], t["investido"])
    assert d["carteira"]["totais"] == t
    mes = next(m for m in dividendos.por_mes(cheio, 2026, HOJE) if m["mes"] == "2026-12")
    assert (r["dividendos"], r["previsto"]) == (mes["recebido"], mes["previsto"]) and mes["previsto"]
    assert r["divida"] == apagar.divida_total(cheio)["total"] and r["saldo"] == res_fin.saldo_contas(cheio)
    assert r["rendimento"] == evolucao.rendimento(cheio, *DEZEMBRO)


def test_ano_soma_os_meses(cheio):
    ano = pessoal.montar(cheio, *ANO)
    meses = [pessoal.montar(cheio, f"2026-{m:02d}-01", fin.dia_no_mes(f"2026-{m:02d}", 31)) for m in range(1, 13)]
    for k in ("recebeu", "gastou", "sobrou", "dividendos", "previsto"):
        assert ano["resumo"][k] == sum(m["resumo"][k] for m in meses), k
    for k in ("lancamentos", "operacoes"):
        assert len(ano[k]["itens"]) == sum(len(m[k]["itens"]) for m in meses), k
    # a conta atrasada de novembro é do ano: aparece uma vez só
    ids = [i["id"] for i in ano["apagar"]["itens"] + ano["apagar"]["atrasadas"]]
    assert ids and len(ids) == len(set(ids)) and not ano["apagar"]["atrasadas"]
    assert ano["apagar"]["pago"] == sum(m["apagar"]["pago"] for m in meses)
    assert ano["apagar"]["falta"] == sum(i["falta"] for m in meses for i in m["apagar"]["itens"])
    do_ano = dividendos.ano(cheio, 2026, HOJE)
    assert (ano["resumo"]["dividendos"], ano["resumo"]["previsto"]) == (do_ano["recebido"], do_ano["previsto"])
    assert [m["mes"] for m in ano["meses"]] == [f"2026-{m:02d}" for m in range(1, 13)]


def test_investimento_e_transferencia_ficam_fora_das_somas(cheio):
    d = pessoal.montar(cheio, "2026-03-01", "2026-03-31")
    compra = next(x for x in d["lancamentos"]["itens"] if x["origem"] == "investimento")
    assert compra["valor"] == 2_001_50 and d["resumo"]["gastou"] == 210_35 + 3
    linhas = list(_abrir(pessoal.excel(d))["Lançamentos"].iter_rows(values_only=True))
    linha = next(x for x in linhas if x[1] == "Compra de ALFA3")
    assert linha[5:] == (None, None, 2001.5)


# ---------------------------------------------------------------- carteira e fotos no passado
def test_carteira_na_data(cheio):
    for dia in ("2026-02-28", "2026-03-02", "2026-03-31", "2026-08-10", "2026-11-30", "2026-12-03", "2026-12-12", "2026-12-20",
                "2026-12-21"):
        ps = carteira.calcular(cheio, ate=dia)
        ponto = next(iter(evolucao.serie(cheio, dia, dia)), {"valor": 0, "colocado": 0})
        t = carteira.totais(ps)
        assert (t["valor_atual"], t["investido"]) == (ponto["valor"], ponto["colocado"]), dia
    em_nov = {p.ticker: p for p in carteira.calcular(cheio, ate="2026-11-30")}
    assert em_nov["ALFA3"].quantidade == 100 and em_nov["ALFA3"].data_cotacao == "2026-11-27"
    assert "BETA4" not in em_nov and em_nov["CDB BANCO BOM"].valor_atual == 1_000_00
    depois = [(p.ticker, p.quantidade, p.valor_atual) for p in carteira.calcular(cheio, ate="2027-05-31")]
    assert depois == [(p.ticker, p.quantidade, p.valor_atual) for p in carteira.calcular(cheio)]


def test_diz_quando_usou_o_preco_pago(cheio):
    d = pessoal.montar(cheio, "2026-12-01", "2026-12-12")               # BETA4 só tem preço no dia 15
    assert d["carteira"]["sem_preco"] == ["BETA4", "CDB BANCO BOM"]
    assert any("BETA4" in n and "preço pago" in n for n in d["notas"])
    assert not pessoal.montar(cheio, *DEZEMBRO)["carteira"]["sem_preco"]


def test_saldo_e_divida_so_com_foto(cheio):
    com = pessoal.montar(cheio, "2026-11-01", "2026-11-30")
    assert (com["resumo"]["saldo"], com["resumo"]["divida"]) == (8_000_00, 5_300_00)
    sem = pessoal.montar(cheio, "2026-10-01", "2026-10-31")
    assert sem["resumo"]["saldo"] is None and sem["resumo"]["divida"] is None
    linhas = {x[0]: x[1] for x in _abrir(pessoal.excel(sem))["Resumo"].iter_rows(values_only=True, max_col=2)}
    assert linhas["Dívida"] == linhas["Saldo nas contas"] == "Sem registro nessa data"


def test_mes_em_andamento_e_mes_futuro(cheio):
    d = pessoal.montar(cheio, *DEZEMBRO)
    assert d["periodo"]["titulo"] == "Dezembro de 2026" and d["periodo"]["subtitulo"] == "Até 22/12/2026"
    assert any("R$ 250,00" in n and "depois de hoje" in n for n in d["notas"])
    f = pessoal.montar(cheio, "2027-02-01", "2027-02-28")
    assert f["periodo"]["titulo"] == "Fevereiro de 2027" and "não começou" in f["periodo"]["subtitulo"]
    assert f["resumo"]["investido"] == d["resumo"]["investido"] and any("hoje" in n for n in f["notas"])
    assert f["resumo"]["dividendos"] == 0 and f["resumo"]["previsto"] == 5_00
    assert f["apagar"]["falta"] == apagar.do_mes(cheio, "2027-02")["falta"]
    passado = pessoal.montar(cheio, "2026-11-01", "2026-11-30")
    assert passado["periodo"]["subtitulo"] == "" and passado["resumo"]["previsto"] == 0
    assert pessoal.montar(cheio, *ANO)["periodo"]["titulo"] == "2026"
    assert pessoal.montar(cheio, "2026-12-02", "2026-12-05")["periodo"]["titulo"] == "De 02/12/2026 a 05/12/2026"


def test_datas_no_meio_do_mes(cheio):
    d = pessoal.montar(cheio, "2026-12-15", "2026-12-22")
    assert [i["descricao"] for i in d["apagar"]["itens"]] == ["Internet"]
    atrasadas = {(i["descricao"], i["mes"]) for i in d["apagar"]["atrasadas"]}
    assert ("Fatura Roxinho", "2026-12") in atrasadas and ("Internet", "2026-11") in atrasadas
    assert not pessoal.montar(cheio, "2026-12-01", "2026-12-12")["apagar"]["atrasadas"]


# ---------------------------------------------------------------- Excel
def test_excel_abre_e_valor_e_numero(cheio):
    d = pessoal.montar(cheio, *DEZEMBRO)
    livro = _abrir(pessoal.excel(d))
    assert livro.sheetnames == ABAS
    aba = livro["Lançamentos"]
    linhas = list(aba.iter_rows())
    assert isinstance(linhas[1][0].value, datetime) and linhas[1][0].number_format == "dd/mm/yyyy"
    salario = next(x for x in linhas if x[1].value == "Salário")
    assert salario[5].value == 5000.12 and "R$" in salario[5].number_format
    total = linhas[-1]
    assert total[0].value == "Total do período"
    assert (round(total[5].value * 100), round(total[6].value * 100)) == (d["resumo"]["recebeu"], d["resumo"]["gastou"])
    for nome in ABAS[1:]:
        aba = livro[nome]
        assert aba.freeze_panes == "A2" and aba.auto_filter.ref and aba.column_dimensions["B"].width > 8, nome
        assert aba.auto_filter.ref.endswith(str(aba.max_row - 1)), nome                    # o total não entra no filtro
        assert str(aba.cell(aba.max_row, 1).value).startswith("Total"), nome
    total_carteira = [c.value for c in list(livro["Carteira"].iter_rows())[-1]]
    assert round(total_carteira[8] * 100) == d["resumo"]["investido"]
    total_apagar = [c.value for c in list(livro["Contas a pagar"].iter_rows())[-1]]
    assert [round(v * 100) for v in total_apagar[6:9]] == [d["apagar"][k] for k in ("total", "pago", "falta")]
    total_div = [c.value for c in list(livro["Dividendos"].iter_rows())[-1]]
    assert [round(v * 100) for v in total_div[4:6]] == [d["resumo"]["dividendos"], d["resumo"]["previsto"]]


def test_excel_nao_executa_formula(cheio):
    conta = fin.contas(cheio)[0]["id"]
    perigosos = ["=HYPERLINK(\"http://x\",\"oi\")", "+1+1", "-2+3", "@SUM(A1)", "#N/A", "\t=1+1", "com \x07 sino"]
    for texto in perigosos:
        cheio.execute("INSERT INTO fin_lancamentos (data, descricao, valor, tipo, categoria, conta_id) "
                      "VALUES ('2026-12-01', ?, 100, 'despesa', ?, ?)", (texto, texto, conta))
    cheio.commit()
    conteudo = pessoal.excel(pessoal.montar(cheio, *DEZEMBRO))
    livro = _abrir(conteudo)
    celulas = [c for aba in livro for linha in aba.iter_rows() for c in linha]
    assert not [c.value for c in celulas if c.data_type in ("f", "e")]
    por_valor = {c.value: c for c in celulas if isinstance(c.value, str)}
    for texto in perigosos[:5]:
        assert por_valor[texto].quotePrefix, texto                          # editar a célula não vira fórmula
    assert "com  sino" in por_valor


def test_excel_corta_texto_pelo_limite_do_excel(cheio):
    conta = fin.contas(cheio)[0]["id"]
    cheio.execute("INSERT INTO fin_lancamentos (data, descricao, valor, tipo, categoria, conta_id) "
                  "VALUES ('2026-12-01', ?, 100, 'despesa', 'x', ?)", ("a" + "🥖" * 20_000, conta))
    livro = _abrir(pessoal.excel(pessoal.montar(cheio, *DEZEMBRO)))
    texto = next(c.value for c in livro["Lançamentos"]["B"] if "🥖" in str(c.value))
    assert 32_000 <= len(texto.encode("utf-16-le")) // 2 <= 32_767 and texto.endswith("🥖")


# ---------------------------------------------------------------- PDF
def _paginas(conteudo: bytes) -> int:
    return len(re.findall(rb"/Type /Page\b", conteudo))


def test_pdf_comeca_certo_e_tem_acentos(cheio):
    from fontTools.ttLib import TTFont
    conteudo = pessoal.pdf(pessoal.montar(cheio, *DEZEMBRO))
    assert conteudo.startswith(b"%PDF-") and b"Figtree" in conteudo and _paginas(conteudo) >= 2
    from cerebro.relatorios.pessoal_pdf import FONTES
    for arquivo in FONTES.values():
        letras = TTFont(arquivo).getBestCmap()
        assert not [c for c in "áàâãéêíóôõúüçÁÉÍÓÚÇÃÕ−ºª–…R$%" if ord(c) not in letras], arquivo
        assert arquivo.stat().st_size < 60_000
    assert b"> <00E7>" in conteudo and b"> <00E3>" in conteudo               # ç e ã dá para copiar e buscar


def test_pdf_com_texto_estranho(cheio):
    conta = fin.contas(cheio)[0]["id"]
    for texto in ("Padaria 🥖 日本", "x" * 5_000, "palavra " * 400, "\x00\x07", "<b>oi</b> **a** {nb}"):
        fin.lancar(cheio, "2026-12-02", texto, 100_00, "despesa", conta, texto[:60] or "Outros")
    fin.lancar(cheio, "2026-12-02", "Prédio", 90_000_000_00, "despesa", conta, "Moradia")
    assert pessoal.pdf(pessoal.montar(cheio, *DEZEMBRO)).startswith(b"%PDF-")


def _textos(monkeypatch, dados) -> list[str]:
    """Tudo o que o PDF escreve, na ordem."""
    from cerebro.relatorios import pessoal_pdf
    saida, escrever, dinheiro = [], pessoal_pdf._Pdf.escrever, pessoal_pdf._Pdf.dinheiro
    with monkeypatch.context() as m:
        m.setattr(pessoal_pdf._Pdf, "escrever", lambda self, x, y, texto, *a, **k: (saida.append(texto), escrever(self, x, y, texto, *a, **k))[1])
        m.setattr(pessoal_pdf._Pdf, "dinheiro", lambda self, x, y, v, *a, **k: (saida.append(brl(v)), dinheiro(self, x, y, v, *a, **k))[1])
        pessoal.pdf(dados)
    return saida


def test_pdf_longo_e_resumido(cheio, monkeypatch):
    conta = fin.contas(cheio)[0]["id"]
    for nome in ("Aluguel", "Escola"):                                      # 24 contas a mais: também saem por mês
        fixas.salvar(cheio, nome, 1_234_00, 6, conta, "Moradia", "2026-01")
    paga = apagar.do_mes(cheio, "2026-01")["itens"][0]
    apagar.pagar(cheio, paga["id"], conta, "2026-01-06")
    for n in range(300):
        dia = f"2026-{n % 11 + 1:02d}-{n % 28 + 1:02d}"
        fin.lancar(cheio, dia, f"Compra {n}", 1_00 + n, "despesa", conta, "Mercado")
        inv.registrar_provento(cheio, dia, "ALFA3", "Dividendo", 1_00 + n)
    d = pessoal.montar(cheio, *ANO)
    textos = _textos(monkeypatch, d)
    assert "A lista completa está no Excel." in textos and "Maiores gastos" in textos and "Compra 5" not in textos
    maiores = sorted((x["valor"] for x in d["lancamentos"]["itens"]
                      if x["tipo"] == "despesa" and x["origem"] != "investimento"), reverse=True)[:10]
    inicio = textos.index("Maiores gastos")
    assert [t for t in textos[inicio:] if t.startswith("R$ ")][:10] == [brl(v) for v in maiores]
    assert _paginas(pessoal.pdf(d)) <= 10
    # os totais são os mesmos do Excel, mês a mês e no fim
    livro = _abrir(pessoal.excel(d))
    linhas = list(livro["Mês a mês"].iter_rows(values_only=True))
    assert linhas[0] == ("Mês", "Recebeu", "Gastou", "Sobrou", "Dividendos")
    r = d["resumo"]
    assert [round(v * 100) for v in linhas[-1][1:]] == [r["recebeu"], r["gastou"], r["sobrou"], r["dividendos"]]
    assert sum(m["dividendos"] for m in d["meses"]) == r["dividendos"]
    for linha in linhas[1:]:
        assert all(brl(round(v * 100)) in textos for v in (linha[1], linha[2], linha[4]) if v), linha
    for v in (d["apagar"]["total"], d["apagar"]["pago"], d["apagar"]["falta"]):
        assert brl(v) in textos

    de_62 = _textos(monkeypatch, pessoal.montar(cheio, "2026-01-01", "2026-03-03"))
    assert "Compra 5" not in de_62 and "Compra 0" in de_62 and "Maiores gastos" not in de_62           # 62 dias: lista tudo
    assert "Maiores gastos" in _textos(monkeypatch, pessoal.montar(cheio, "2026-01-01", "2026-03-04"))


def test_mes_so_com_dividendo_entra_no_mes_a_mes(con):  # noqa: F811
    fin.lancar(con, "2026-05-05", "Feira", 10_00, "despesa", fin.contas(con)[0]["id"])
    inv.registrar_provento(con, "2026-02-10", "ALFA3", "Dividendo", 7_00)
    inv.registrar_provento(con, "2026-07-10", "ALFA3", "Dividendo", 8_00)
    meses = pessoal.montar(con, *ANO)["meses"]
    assert [(m["mes"], m["despesas"], m["dividendos"]) for m in meses] == [
        ("2026-02", 0, 7_00), ("2026-03", 0, 0), ("2026-04", 0, 0), ("2026-05", 10_00, 0), ("2026-06", 0, 0), ("2026-07", 0, 8_00)]
    assert pessoal.pdf(pessoal.montar(con, "2026-02-01", "2026-02-28")).startswith(b"%PDF-")


def test_falta_pagar_na_capa(cheio, monkeypatch):
    dezembro = pessoal.montar(cheio, *DEZEMBRO)
    assert dezembro["resumo"]["falta"] == apagar.do_mes(cheio, "2026-12")["falta"] == pessoal.resumo(cheio, *DEZEMBRO)["resumo"]["falta"]
    textos = _textos(monkeypatch, dezembro)
    assert textos.index("Gastou") < textos.index("Falta pagar") < textos.index("Recebeu")
    assert any(t.startswith("Rendeu ") and t.endswith(" no período") for t in textos)
    futuro = _textos(monkeypatch, pessoal.montar(cheio, "2027-02-01", "2027-02-28"))
    assert futuro.index("Falta pagar") < futuro.index("Gastou")
    assert futuro[futuro.index("Falta pagar") + 1] == brl(apagar.do_mes(cheio, "2027-02")["falta"])
    passado = pessoal.montar(cheio, "2026-11-01", "2026-11-30")
    assert passado["resumo"]["falta"] is None and "Falta pagar" not in _textos(monkeypatch, passado)


def test_mes_nunca_fica_sozinho_no_pe_da_pagina(monkeypatch):
    from cerebro.relatorios import pessoal_pdf
    passos = []
    for nome in ("_separador", "_linha", "add_page"):
        original = getattr(pessoal_pdf._Pdf, nome)
        monkeypatch.setattr(pessoal_pdf._Pdf, nome, lambda self, *a, _n=nome, _f=original, **k: (passos.append(_n), _f(self, *a, **k))[1])
    colunas = [("A", 60, False), ("B", 120, True)]
    for quantas in (30, 250):                                               # as tabelas grandes são medidas aos poucos
        for sobra in range(4, 80, 3):
            pdf = pessoal_pdf._Pdf("x")
            pdf.add_page()
            pdf.set_y(pessoal_pdf.FIM - sobra)
            passos.clear()
            pdf.tabela(colunas, ["Janeiro", ["palavra " * 60, "1"], *[["b", "2"]] * quantas], ["Total", "3"])
            assert "_separador,add_page" not in ",".join(passos), sobra


def test_nota_da_previsao_do_mes_inteiro(cheio):
    aviso = "mês inteiro"
    assert any(aviso in n for n in pessoal.resumo(cheio, "2026-12-15", "2027-01-10")["notas"])
    assert not any(aviso in n for n in pessoal.resumo(cheio, *DEZEMBRO)["notas"])
    assert not any(aviso in n for n in pessoal.resumo(cheio, "2026-11-10", "2026-11-20")["notas"])


def test_periodo_de_um_dia(cheio):
    p = pessoal.montar(cheio, "2024-02-29", "2024-02-29")["periodo"]
    assert (p["titulo"], p["arquivo"]) == ("29/02/2024", "relatorio_2024-02-29")


def test_periodo_vazio_gera_arquivo(con):  # noqa: F811
    for periodo in (DEZEMBRO, ANO, ("2020-03-01", "2020-03-31"), ("2030-01-01", "2030-01-31")):
        d = pessoal.montar(con, *periodo)
        assert d["resumo"]["gastou"] == d["resumo"]["investido"] == 0
        assert _abrir(pessoal.excel(d)).sheetnames == ABAS
        assert pessoal.pdf(d).startswith(b"%PDF-")


# ---------------------------------------------------------------- página e download
def _baixar(site, **q):  # noqa: F811
    return site.get("/relatorios/baixar?" + urlencode(q), follow_redirects=False)


def test_pagina_mostra_os_mesmos_numeros(site, cheio):  # noqa: F811
    r = pessoal.montar(cheio, *DEZEMBRO)["resumo"]
    t = _texto(site.get("/relatorios").text)
    assert "Dezembro de 2026" in t and "Até 22/12/2026" in t
    for k in ("gastou", "recebeu", "sobrou", "investido", "dividendos", "divida"):
        assert brl(r[k]) in t, k
    assert "Mês passado" in t and "Relatórios" in _texto(site.get("/").text)
    t = _texto(site.get("/relatorios?tipo=mes&mes=10&ano=2026").text)
    assert "Outubro de 2026" in t and "Sem registro nessa data" in t
    assert "2026" in _texto(site.get("/relatorios?tipo=ano&ano=2026").text)


def test_baixar(site, cheio):  # noqa: F811
    for q, nome in [(dict(tipo="mes", mes="11", ano="2026"), "relatorio_2026-11"), (dict(tipo="mes", mes="2026-11"), "relatorio_2026-11"),
                    (dict(tipo="ano", ano="2026"), "relatorio_2026"),
                    (dict(tipo="datas", de="2026-12-02", ate="2026-12-05"), "relatorio_2026-12-02_a_2026-12-05")]:
        for formato, tipo in (("xlsx", "spreadsheetml"), ("pdf", "application/pdf")):
            r = _baixar(site, formato=formato, **q)
            assert r.status_code == 200 and tipo in r.headers["content-type"], q
            assert r.headers["content-disposition"] == f'attachment; filename="{nome}.{formato}"'
            assert r.headers["cache-control"] == "no-store"
    novembro = _abrir(_baixar(site, tipo="mes", mes="11", ano="2026", formato="xlsx").content)["Lançamentos"]
    dados = {c.value.month for c in novembro["A"] if isinstance(c.value, datetime)}
    assert dados == {11}


def test_datas_invertidas_da_aviso(site, cheio):  # noqa: F811
    casos = [(dict(de="2026-12-10", ate="2026-12-01"), "A data final vem antes da inicial"),
             (dict(de="0202-12-10", ate="2026-12-01"), "entre 2000 e 2100"),
             (dict(de="2026-12-10", ate="2026-99-01"), "Escolha a data final"),
             (dict(de="2000-01-01", ate="2026-12-01"), "no máximo")]
    for q, motivo in casos:
        pagina = site.get("/relatorios?" + urlencode({"tipo": "datas", **q}))
        assert pagina.status_code == 200
        erro = re.search(r'<p[^>]*id="erro-datas".*?</p>', pagina.text, re.S)[0]
        assert motivo in erro, q
        for v in q.values():
            assert f'value="{v}"' in pagina.text                                 # o que foi escolhido continua lá
        r = _baixar(site, tipo="datas", formato="pdf", **q)
        assert r.status_code == 303 and r.headers["location"].startswith("/relatorios?")
        assert motivo in site.get(r.headers["location"]).text
    for q in (dict(tipo="mes", mes="13", ano="2026"), dict(tipo="mes", mes="x"), dict(tipo="ano", ano="0")):
        assert site.get("/relatorios?" + urlencode(q)).status_code == 200
        assert _baixar(site, formato="pdf", **q).status_code == 303, q               # nunca baixa um mês que não foi pedido
    assert _baixar(site, tipo="mes", mes="11", ano="2026", formato="doc").status_code == 303


def test_datas_em_branco_ficam_neutras(site, cheio):  # noqa: F811
    for q in ({}, dict(de="2026-12-01"), dict(ate="2026-12-01")):
        html = site.get("/relatorios?" + urlencode({"tipo": "datas", **q})).text
        assert not _texto(re.search(r'<p[^>]*id="erro-datas".*?</p>', html, re.S)[0]).strip(), q
        assert "Escolha as duas datas" in _texto(html) and "Corrija" not in _texto(html)
        botoes = re.findall(r"<button[^>]*formaction[^>]*>", html)
        assert len(botoes) == 2 and all("disabled" in b for b in botoes)
        assert _baixar(site, tipo="datas", formato="pdf", **q).status_code == 303
    assert "entre 2000 e 2100" in site.get("/relatorios?tipo=datas&de=0202-12-10").text       # a que já veio é conferida


def test_um_relatorio_por_vez(site, cheio, monkeypatch):  # noqa: F811
    trava, dentro, maximo = threading.Lock(), [0], [0]

    def devagar(fazer):
        def nova(*a):
            with trava:
                dentro[0] += 1
                maximo[0] = max(maximo[0], dentro[0])
            time.sleep(.05)
            try:
                return fazer(*a)
            finally:
                with trava:
                    dentro[0] -= 1
        return nova
    monkeypatch.setattr(pessoal, "montar", devagar(pessoal.montar))
    monkeypatch.setattr(pessoal, "excel", devagar(pessoal.excel))
    with ThreadPoolExecutor(3) as tarefas:
        assert {r.status_code for r in tarefas.map(lambda _: _baixar(site, formato="xlsx"), range(3))} == {200}
    assert maximo[0] == 1


def test_previa_mostra_o_que_falta_pagar(site, cheio):  # noqa: F811
    t = _texto(site.get("/relatorios").text)
    assert "Falta pagar" in t and brl(apagar.do_mes(cheio, "2026-12")["falta"]) in t
    futuro = _texto(site.get("/relatorios?tipo=mes&mes=2&ano=2027").text)
    assert futuro.index("Falta pagar") < futuro.index("Gastou") and brl(apagar.do_mes(cheio, "2027-02")["falta"]) in futuro
    assert "Falta pagar" not in _texto(site.get("/relatorios?tipo=mes&mes=10&ano=2026").text)


def test_pagina_vazia_abre(site):  # noqa: F811
    assert "Ainda não há nada" in _texto(site.get("/relatorios").text)
    for formato in ("xlsx", "pdf"):
        assert _baixar(site, formato=formato).status_code == 200


def test_endereco_com_html_nao_executa(site, cheio):  # noqa: F811
    ruim = '"><script>alert(1)</script>'
    html = site.get("/relatorios?" + urlencode(dict(tipo="datas", de=ruim, ate=ruim, mes=ruim, ano=ruim))).text
    assert "<script>alert(1)" not in html


def test_robo_nao_entra(cheio):
    livro = _abrir(pessoal.excel(pessoal.montar(cheio, *ANO)))
    tudo = " ".join(str(c.value) for aba in livro for linha in aba.iter_rows() for c in linha).lower()
    assert "robô" not in tudo and "demo" not in tudo
    assert date.fromisoformat("2026-12-22") == HOJE


def test_foto_sem_investido_ainda_mostra_saldo_e_divida(con):  # noqa: F811
    evolucao.total(con, None, None)                 # cria as tabelas
    _foto(con, "2026-10-31", 1000, 300, 200, 0)
    con.execute("INSERT INTO pat_diario_faltou (data, parte) VALUES ('2026-10-31', 'investido')")
    con.commit()
    r = pessoal.montar(con, "2026-10-01", "2026-10-31")["resumo"]
    assert (r["saldo"], r["divida"]) == (1000, 500)
