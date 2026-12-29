"""Importadores: planilha no formato da do dono (dados sintéticos) e Excel da B3 (sintético)."""

from datetime import datetime

import openpyxl
import pytest
from fastapi.testclient import TestClient

from cerebro.investimentos import banco, carteira
from cerebro.investimentos.importar_b3 import importar_b3
from cerebro.investimentos.importar_planilha import importar_planilha, observacoes
from comum import pessoal_db
from tests.test_web import _texto


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    c = pessoal_db.conectar()
    banco.criar_tabelas(c)
    yield c
    c.close()


def planilha_sintetica(caminho):
    """Mesmo formato da planilha do dono, com empresas e valores inventados."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    wb.create_sheet("DASH FINANCEIRO")
    ops = wb.create_sheet("Operações - B3")
    ops.append([None] * 10)
    ops.append([None, "Operação", "Data", "Código", "Quantidade2", "Cotação na Compra ou Venda",
                "Quantidade Executada", "Nome Empresa", "Tipo", "Total Operação"])
    linhas = [
        ("Compra", datetime(2024, 3, 4), "#VALUE!", 10, 20, 10, "ALFA S.A.", "Ações", 200),
        ("Compra", datetime(2024, 3, 4), "#VALUE!", 10, 20, 10, "ALFA S.A.", "Ações", 200),  # repetida de verdade
        ("Compra", datetime(2024, 4, 1), "#VALUE!", 5, 100, 5, "FDO INV IMOB BETA", "Fii", 500),
        ("Compra", datetime(2024, 5, 1), "#VALUE!", 4, 0, 4, "ALFA S.A.", "Ações", 0),       # bonificação
        ("Venda", datetime(2024, 6, 1), "#VALUE!", 6, 30, -6, "ALFA S.A.", "Ações", -180),
        ("Compra", datetime(2024, 6, 2), "#VALUE!", 1, 50, 1, "EMPRESA SUMIDA S.A.", "Ações", 50),
        (None, None, None, None, None, None, None, None, None),
    ]
    for ln in linhas:
        ops.append([None, *ln])
    prov = wb.create_sheet("Proventos - B3")
    prov.append([None] * 12)
    prov.append([None, None, "Produto", "Pagamento", "Tipo de Evento", "Instituição", "Quantidade",
                 "Preço unitário", "Valor líquido", "Tipo", "mês", "Ano"])
    # bloco 1 (mais novo -> mais velho) e bloco 2 colado repetindo uma linha do bloco 1
    proventos = [
        ("#VALUE!", "15/07/2024", "Rendimento", "XP INVESTIMENTOS CCTVM S/A", "5", 1.0, 5.0, "Fii"),
        ("#VALUE!", "15/07/2024", "Rendimento", "XP INVESTIMENTOS CCTVM S/A", "5", 1.0, 5.0, "Fii"),  # 2 pagos iguais
        ("#VALUE!", datetime(2024, 6, 20), "Juros Sobre Capital Próprio", "XP INVESTIMENTOS CCTVM S/A", 18, 0.1, 1.8, "Ações"),
        ("#VALUE!", "15/08/2024", "Rendimento", "XP INVESTIMENTOS CCTVM S/A", "5", 1.0, 5.0, "Fii"),   # novo bloco
        ("#VALUE!", "15/07/2024", "Rendimento", "XP INVESTIMENTOS CCTVM S/A", "5", 1.0, 5.0, "Fii"),   # colagem repetida
        ("BETA11L", "16/08/2024", "Rendimento", "NU INVEST CORRETORA DE VALORES S.A.", 5, 0.5, 2.5, "#VALUE!"),
        ("#VALUE!", "03/09/2024", "Reembolso", "XP INVESTIMENTOS CCTVM S/A", "-", "-", 0.3, "Ações"),
        ("Total", None, None, None, None, None, 99.0, None),
    ]
    for ln in proventos:
        prov.append([None, None, *ln, 1, 2024])
    cons = wb.create_sheet("Consolidado - B3")
    cons.append([None] * 10)
    cons.append([None] * 10)
    cons.append([None, "ATIVO", "codigo de \nnegociação", "TIPO", "NOME", "SUBSETOR", "COTAS ADQUIRIDAS",
                 "COTAÇÃO ATUAL", "PREÇO MÉDIO", "TOTAL AQUISIÇÃO"])
    cons.append([None, "#VALUE!", "ALFA3", "Ações", "ALFA S.A.", "X", 18, 25, 400 / 24, 400])
    cons.append([None, "#VALUE!", "BETA11", "Fundos mais negociados", "FDO INV IMOB BETA", "X", 5, 100, 99, 500])
    cons.append([None, "Total", None, None, None, None, None, None, None, 900])
    wb.save(caminho)


def test_importar_planilha_sintetica(con, tmp_path):
    arq = tmp_path / "plan.xlsx"
    planilha_sintetica(arq)
    rel = importar_planilha(con, arq)
    assert rel["operacoes_lidas"] == 5 and rel["operacoes_novas"] == 5
    assert rel["operacoes_sem_codigo"] == {"EMPRESA SUMIDA S.A.": 1}
    assert rel["proventos_repetidos_na_planilha"] == 1
    assert rel["proventos_novos"] == 6         # 2 iguais do bloco 1 + JCP + agosto + BETA11L + reembolso
    pos = {p.ticker: p for p in carteira.calcular(con)}
    alfa, beta = pos["ALFA3"], pos["BETA11"]
    assert alfa.quantidade == 18 and beta.quantidade == 5 and beta.tipo == "FII"
    assert alfa.custo == 40000 - round(40000 / 24 * 6)
    # conferência: ALFA bate (18 cotas, PM 16,67); BETA difere no PM (100 calculado x 99 na planilha)
    assert {d["ticker"] for d in rel["conferencia"]} == {"BETA11"}     # PM 100 vs 99
    provs = banco.proventos(con)
    por = {}
    for p in provs:
        por[p["ticker"]] = por.get(p["ticker"], 0) + p["valor"]
    assert por["BETA11"] == 500 + 500 + 500 + 250       # deduzido pela quantidade (5 cotas) + código BETA11L
    assert por["ALFA3"] == 180                          # JCP: 18 cotas na data
    assert por[None] == 30                              # reembolso sem quantidade
    assert any("Sem código" in x for x in observacoes(rel))


def test_importar_planilha_duas_vezes_nao_duplica(con, tmp_path):
    arq = tmp_path / "plan.xlsx"
    planilha_sintetica(arq)
    importar_planilha(con, arq)
    rel = importar_planilha(con, arq)
    assert rel["operacoes_novas"] == 0 and rel["operacoes_ja_existiam"] == 5
    assert rel["proventos_novos"] == 0
    assert con.execute("SELECT COUNT(*) FROM inv_operacoes").fetchone()[0] == 5
    assert con.execute("SELECT COUNT(*) FROM inv_proventos").fetchone()[0] == 6


def test_importar_arquivo_invalido(con, tmp_path):
    arq = tmp_path / "x.xlsx"
    arq.write_text("não é excel")
    assert importar_planilha(con, arq)["erros"]
    assert importar_b3(con, arq)["erros"]


def b3_sintetico(caminho):
    wb = openpyxl.Workbook()
    neg = wb.active
    neg.title = "Negociação"
    neg.append(["Data do Negócio", "Tipo de Movimentação", "Mercado", "Prazo/Vencimento", "Instituição",
                "Código de Negociação", "Quantidade", "Preço", "Valor"])
    neg.append(["10/02/2025", "Compra", "Mercado Fracionário", "-", "XP INVESTIMENTOS CCTVM S/A", "BBAS3F", 7, 25.5, 178.5])
    neg.append(["11/02/2025", "Compra", "Mercado à Vista", "-", "RICO INVESTIMENTOS", "BBAS3", 100, 26, 2600])
    neg.append(["11/02/2025", "Compra", "Mercado à Vista", "-", "RICO INVESTIMENTOS", "BBAS3", 100, 26, 2600])
    neg.append(["12/03/2025", "Venda", "Mercado à Vista", "-", "RICO INVESTIMENTOS", "BBAS3", 50, 30, 1500])
    neg.append(["12/03/2025", "Compra", "Opção de Compra", "-", "RICO INVESTIMENTOS", "BBASC300", 100, 0.5, 50])
    mov = wb.create_sheet("Movimentação")
    mov.append(["Entrada/Saída", "Data", "Movimentação", "Produto", "Instituição", "Quantidade",
                "Preço unitário", "Valor da Operação"])
    mov.append(["Credito", "20/03/2025", "Dividendo", "BBAS3 - BANCO DO BRASIL S/A", "XP INVESTIMENTOS", 207, 0.1, 20.7])
    mov.append(["Credito", "21/03/2025", "Juros Sobre Capital Próprio", "BBAS3 - BANCO DO BRASIL S/A", "XP INVESTIMENTOS", 207, 0.05, "10,35"])
    mov.append(["Credito", "14/04/2025", "Rendimento", "HGLG11 - PATRIA LOG FDO INV IMOB", "XP INVESTIMENTOS", 2, 1.1, 2.2])
    mov.append(["Credito", "13/02/2025", "Transferência - Liquidação", "BBAS3 - BANCO DO BRASIL S/A", "RICO", 200, 26, 5200])
    mov.append(["Debito", "11/02/2025", "Dividendo", "BBAS3 - BANCO DO BRASIL S/A", "RICO", 1, "-", "-"])
    wb.save(caminho)


def test_importar_b3(con, tmp_path):
    arq = tmp_path / "b3.xlsx"
    b3_sintetico(arq)
    rel = importar_b3(con, arq)
    assert len(rel["abas"]) == 2 and rel["duvidas"] == []          # a mesma compra nas duas abas conta uma vez
    assert rel["operacoes_novas"] == 4 and rel["proventos_novos"] == 3
    assert rel["linhas_ignoradas"].get("Mercado de opções/termo/futuro") == 1
    pos = {p.ticker: p for p in carteira.calcular(con)}
    assert set(pos) == {"BBAS3"}
    assert pos["BBAS3"].quantidade == 157
    assert pos["BBAS3"].lucro_realizado == 150000 - round(537850 / 207 * 50)   # PM antes da venda
    tipos = sorted(p["tipo"] for p in banco.proventos(con))
    assert tipos == ["Dividendo", "JCP", "Rendimento"]
    assert {p["corretora"] for p in banco.operacoes(con)} == {"XP", "Rico"}
    rel2 = importar_b3(con, arq)
    assert rel2["operacoes_novas"] == 0 and rel2["proventos_novos"] == 0
    assert con.execute("SELECT COUNT(*) FROM inv_operacoes").fetchone()[0] == 4


# ---------------------------------------------------------------- páginas
def test_paginas_investimentos(con, tmp_path):
    from cerebro.web.app import app
    c = TestClient(app)
    r = c.get("/investimentos")
    assert r.status_code == 200 and "Nenhuma operação" in r.text
    r = c.post("/investimentos/operacao", data={"operacao": "compra", "ticker": "bbas3", "quantidade": "10",
                                                "preco": "25,50", "taxas": "", "corretora": "XP",
                                                "tipo": "", "data": "2025-01-10"}, follow_redirects=False)
    assert r.status_code == 303 and "gravada" in r.headers["location"]
    r = c.post("/investimentos/operacao", data={"operacao": "venda", "ticker": "BBAS3", "quantidade": "0",
                                                "preco": "1"}, follow_redirects=False)
    assert r.status_code == 422 and "A quantidade precisa ser maior que zero" in r.text
    r = c.post("/investimentos/provento", data={"ticker": "BBAS3", "valor": "3,21", "tipo": "JCP",
                                                "data": banco.agora()[:10]}, follow_redirects=False)
    assert r.status_code == 303
    r = c.get("/investimentos")
    t = _texto(r.text)
    assert "BBAS3" in t and "R$ 255,00" in t and "R$ 3,21" in t
    r = c.get("/investimentos/lancamentos")
    assert r.status_code == 200 and "BBAS3" in r.text
    r = c.post("/investimentos/operacao/1/apagar", follow_redirects=False)
    assert "apagada" in r.headers["location"]
    assert con.execute("SELECT COUNT(*) FROM inv_operacoes").fetchone()[0] == 0


def test_upload_planilha_e_b3(con, tmp_path):
    from cerebro.web.app import app
    planilha_sintetica(tmp_path / "plan.xlsx")
    b3_sintetico(tmp_path / "b3.xlsx")
    c = TestClient(app)
    with open(tmp_path / "plan.xlsx", "rb") as f:
        r = c.post("/investimentos/importar", files={"arquivo": ("plan.xlsx", f)}, follow_redirects=False)
    assert r.status_code == 303 and "erro" not in r.headers["location"]
    with open(tmp_path / "b3.xlsx", "rb") as f:
        r = c.post("/investimentos/importar", files={"arquivo": ("b3.xlsx", f)}, follow_redirects=False)
    assert r.status_code == 303 and "erro" not in r.headers["location"]
    r = c.get(r.headers["location"])
    assert "4 compras e vendas gravadas" in r.text and "3 dividendos gravados" in r.text
    assert "ALFA3" in c.get("/investimentos").text


def test_botao_cotacoes(con, monkeypatch):
    from cerebro.investimentos import cotacoes
    from cerebro.web.app import app
    banco.registrar_operacao(con, "2025-01-10", "BBAS3", "compra", 10, 2000)
    monkeypatch.setattr(cotacoes, "buscar_yahoo", lambda ts: {"BBAS3": ("2026-12-18", 22.0)})
    r = TestClient(app).post("/investimentos/cotacoes", follow_redirects=False)
    assert "atualizados" in r.headers["location"]
    assert "R$ 220,00" in _texto(TestClient(app).get("/investimentos").text)
