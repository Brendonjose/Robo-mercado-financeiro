"""Finanças pessoais: saldos, dívidas, resumo, importação, Telegram e páginas."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from cerebro.financas import banco, dividas, importar, resumo
from cerebro.telegram import cmd_financas as tg


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(banco, "hoje", lambda: date(2026, 12, 21))
    c = banco.abrir(tmp_path / "p.db")
    yield c
    c.close()


def _id(con, nome):
    return banco.achar_conta(con, nome)["id"]


# ---------------------------------------------------------------- contas e saldos
def test_contas_padrao_criadas_uma_vez(con):
    nomes = [c["nome"] for c in banco.contas(con)]
    assert nomes == ["Bradesco", "Nubank", "Itaú", "Rico", "XP", "Mercado Pago"]
    banco.criar_tabelas(con)
    assert len(banco.contas(con)) == 6


def test_saldo_com_receita_despesa_e_transferencia(con):
    nu, itau = _id(con, "nubank"), _id(con, "itau")
    banco.salvar_conta(con, "Nubank", "corrente", 100_00, nu)
    banco.lancar(con, "2026-12-05", "Salário", 3000_00, "receita", itau)
    banco.lancar(con, "2026-12-06", "Supermercado", 250_50, "despesa", nu)
    banco.lancar(con, "2026-12-07", "", 500_00, "transferencia", itau, conta_destino_id=nu)
    saldos = {c["nome"]: c["saldo"] for c in banco.contas(con)}
    assert saldos["Nubank"] == 100_00 - 250_50 + 500_00
    assert saldos["Itaú"] == 3000_00 - 500_00
    t = banco.totais_mes(con, "2026-12")
    assert t == {"receitas": 3000_00, "despesas": 250_50, "sobra": 3000_00 - 250_50}


def test_lancamento_invalido(con):
    nu = _id(con, "nubank")
    with pytest.raises(ValueError):
        banco.lancar(con, "2026-12-01", "x", 0, "despesa", nu)
    with pytest.raises(ValueError):
        banco.lancar(con, "2026-12-01", "x", 10, "transferencia", nu, conta_destino_id=nu)


def test_categorizar_por_palavra(con):
    assert banco.categorizar(con, "SUPERMERCADO BOM PRECO") == "Mercado"
    assert banco.categorizar(con, "Uber *trip") == "Transporte"
    assert banco.categorizar(con, "iFood restaurante") == "Alimentação fora"
    assert banco.categorizar(con, "Drogaria São Paulo") == "Saúde"
    assert banco.categorizar(con, "coisa estranha") == "Outros"
    assert banco.categorizar(con, "Salário dezembro", "receita") == "Salário"
    banco.salvar_regra(con, "Academia", "Saúde")
    assert banco.categorizar(con, "academia smart fit") == "Saúde"


def test_editar_e_excluir(con):
    nu = _id(con, "nubank")
    lid = banco.lancar(con, "2026-12-01", "Padaria", 10_00, "despesa", nu)
    banco.editar(con, lid, "2026-12-02", "Padaria do Zé", 12_00, "despesa", nu, "Alimentação fora")
    l = banco.lancamento(con, lid)
    assert (l["valor"], l["data"], l["categoria"]) == (12_00, "2026-12-02", "Alimentação fora")
    assert banco.excluir(con, lid)["id"] == lid
    assert banco.excluir(con, lid) is None


def test_por_categoria(con):
    nu = _id(con, "nubank")
    banco.lancar(con, "2026-12-01", "a", 75_00, "despesa", nu, categoria="Mercado")
    banco.lancar(con, "2026-12-02", "b", 25_00, "despesa", nu, categoria="Lazer")
    banco.lancar(con, "2026-11-02", "c", 99_00, "despesa", nu, categoria="Lazer")
    cats = banco.por_categoria(con, "2026-12")
    assert [(c["categoria"], c["total"], round(c["pct"])) for c in cats] == [("Mercado", 75_00, 75), ("Lazer", 25_00, 25)]


# ---------------------------------------------------------------- dívidas
def test_divida_parcelas_e_pagamento(con):
    br = _id(con, "bradesco")
    did = dividas.salvar(con, "Geladeira", "2026-10-01", 250_00, 10, 15, br, pagas_inicio=2)
    d = dividas.obter(con, did)
    assert (d["pagas"], d["restantes"], d["total_restante"]) == (2, 8, 2000_00)
    assert d["mes_final"] == "2027-07"
    assert d["status"] == "PAGAR"                 # parcela 3 = dezembro
    assert d["proximo_vencimento"] == "2026-12-15"
    assert dividas.total_restante(con) == 2000_00
    assert [x["id"] for x in dividas.do_mes(con)] == [did]

    lid, d = dividas.pagar(con, did)
    l = banco.lancamento(con, lid)
    assert (l["tipo"], l["valor"], l["conta_id"], l["categoria"]) == ("despesa", 250_00, br, "Dívidas e parcelas")
    assert "3/10" in l["descricao"]
    assert (d["pagas"], d["total_restante"], d["status"]) == (3, 1750_00, "PAGO")
    assert dividas.do_mes(con) == []
    # desfazer o lançamento devolve a parcela
    banco.excluir(con, lid)
    assert dividas.obter(con, did)["pagas"] == 2


def test_divida_atrasada_e_quitada(con):
    did = dividas.salvar(con, "Celular", "2026-09-01", 100_00, 3, 5, None)
    assert dividas.obter(con, did)["status"] == "ATRASADA"
    for _ in range(3):
        dividas.pagar(con, did)
    d = dividas.obter(con, did)
    assert (d["status"], d["total_restante"]) == ("QUITADA", 0)
    with pytest.raises(ValueError):
        dividas.pagar(con, did)


def test_vencimento_dia_31_em_fevereiro(con):
    did = dividas.salvar(con, "X", "2027-02-01", 10_00, 2, 31, None)
    assert dividas.obter(con, did)["proximo_vencimento"] == "2027-02-28"


# ---------------------------------------------------------------- resumo (contrato)
def test_resumo_patrimonio(con):
    nu, itau = _id(con, "nubank"), _id(con, "itau")
    banco.lancar(con, "2026-12-05", "Salário", 5000_00, "receita", itau)
    banco.lancar(con, "2026-12-06", "Mercado", 400_00, "despesa", nu)
    banco.lancar(con, "2026-11-06", "Mercado antigo", 100_00, "despesa", nu)
    banco.lancar(con, "2026-12-07", "", 50_00, "transferencia", itau, conta_destino_id=nu)
    dividas.salvar(con, "Carro", "2026-12-01", 1000_00, 12, 10, itau)
    p = resumo.patrimonio(con)
    assert p == {"contas": 5000_00 - 400_00 - 100_00, "dividas": 12000_00, "falta_mes": 1000_00,
                 "receitas_mes": 5000_00, "despesas_mes": 400_00}


def test_resumo_banco_vazio(tmp_path):
    from comum import pessoal_db
    c = pessoal_db.conectar(tmp_path / "v.db")
    assert resumo.patrimonio(c) == {"contas": 0, "dividas": 0, "falta_mes": 0,
                                    "receitas_mes": 0, "despesas_mes": 0}


# ---------------------------------------------------------------- importação
OFX_SGML = b"""OFXHEADER:100
DATA:OFXSGML
VERSION:102
CHARSET:1252

<OFX>
<BANKMSGSRSV1><STMTTRNRS><STMTRS>
<CURDEF>BRL
<BANKTRANLIST>
<DTSTART>20261201
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20261203120000[-3:BRT]
<TRNAMT>-52.30
<FITID>A001
<MEMO>SUPERMERCADO BOM PRECO
</STMTTRN>
<STMTTRN>
<TRNTYPE>CREDIT
<DTPOSTED>20261205
<TRNAMT>3500,00
<FITID>A002
<MEMO>SAL\xc1RIO EMPRESA
</STMTTRN>
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20261206
<TRNAMT>-19.90
<FITID>A003
<NAME>NETFLIX.COM
</STMTTRN>
</BANKTRANLIST>
</STMTRS></STMTTRNRS></BANKMSGSRSV1>
</OFX>
"""

OFX_XML = """<?xml version="1.0" encoding="UTF-8"?>
<?OFX OFXHEADER="200" VERSION="220"?>
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261210</DTPOSTED><TRNAMT>-8.50</TRNAMT><FITID>X1</FITID><MEMO>Padaria</MEMO></STMTTRN>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261211</DTPOSTED><TRNAMT>-30.00</TRNAMT><FITID>X2</FITID><MEMO>Uber</MEMO></STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""

# contadores da conferência com o que já estava lançado (tests/test_conciliar.py)
SEM_PARES = {"ligados": 0, "pagamentos_ignorados": 0}
CSV_CARTAO = "date,title,amount\n2026-12-01,Ifood,45.90\n2026-12-02,Pagamento recebido,-300.00\n2026-12-02,Ifood,45.90\n"
CSV_CONTA = ("Data,Valor,Identificador,Descrição\n"
             "01/12/2026,-120.00,id-1,Compra no débito - Posto Shell\n"
             "02/12/2026,2500.00,id-2,Transferência recebida - Salario\n")


def test_ofx_sgml():
    t = importar.ler_ofx(OFX_SGML)
    assert [(x["data"], x["valor"], x["fitid"]) for x in t] == [
        ("2026-12-03", -5230, "A001"), ("2026-12-05", 350000, "A002"), ("2026-12-06", -1990, "A003")]
    assert t[1]["descricao"] == "SALÁRIO EMPRESA"     # cp1252
    assert t[2]["descricao"] == "NETFLIX.COM"


def test_ofx_xml():
    t = importar.ler_ofx(OFX_XML)
    assert [(x["data"], x["valor"], x["descricao"]) for x in t] == [
        ("2026-12-10", -850, "Padaria"), ("2026-12-11", -3000, "Uber")]


def test_ofx_invalido():
    with pytest.raises(importar.ErroImportacao):
        importar.ler_ofx("isto não é um ofx")


def test_csv_nubank_cartao_e_conta():
    cartao = importar.ler_csv_nubank(CSV_CARTAO)
    assert [x["valor"] for x in cartao] == [-4590, 30000, -4590]
    conta = importar.ler_csv_nubank(CSV_CONTA.encode("utf-8"))
    assert [(x["data"], x["valor"], x["fitid"]) for x in conta] == [
        ("2026-12-01", -12000, "id-1"), ("2026-12-02", 250000, "id-2")]
    with pytest.raises(importar.ErroImportacao):
        importar.ler_csv_nubank("a,b\n1,2\n")


def test_importar_evita_duplicados_e_categoriza(con):
    nu = _id(con, "nubank")
    r = importar.importar(con, nu, importar.ler_arquivo("extrato.ofx", OFX_SGML))
    assert r == {"novos": 3, "duplicados": 0, "ignorados": 0, **SEM_PARES}
    r = importar.importar(con, nu, importar.ler_arquivo("extrato.ofx", OFX_SGML))
    assert r == {"novos": 0, "duplicados": 3, "ignorados": 0, **SEM_PARES}
    cats = {l["descricao"]: (l["tipo"], l["categoria"]) for l in banco.lancamentos_mes(con, "2026-12")}
    assert cats["SUPERMERCADO BOM PRECO"] == ("despesa", "Mercado")
    assert cats["SALÁRIO EMPRESA"] == ("receita", "Salário")
    assert cats["NETFLIX.COM"][1] == "Assinaturas"


def test_importar_csv_sem_fitid_mantem_iguais_do_mesmo_arquivo(con):
    nu = _id(con, "nubank")
    t = importar.ler_arquivo("fatura.csv", CSV_CARTAO.encode())
    assert importar.importar(con, nu, t)["novos"] == 3          # dois Ifood iguais no mesmo arquivo
    assert importar.importar(con, nu, t) == {"novos": 0, "duplicados": 3, "ignorados": 0, **SEM_PARES}
    # o mesmo arquivo em outra conta não é duplicado
    assert importar.importar(con, _id(con, "itau"), t)["novos"] == 3


# ---------------------------------------------------------------- Telegram
@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(banco, "hoje", lambda: date(2026, 12, 21))
    return tmp_path / "tg.db"


def test_tg_gasto_com_conta_e_categoria(db):
    r = tg.texto_gasto(["50", "mercado", "nubank"], db)
    assert "R$ 50,00" in r and "Mercado" in r and "Nubank" in r and "/desfazer 1" in r
    r = tg.texto_gasto(["1.234,56", "uber", "para", "o", "aeroporto"], db)
    assert "R$ 1.234,56" in r and "Transporte" in r and "Bradesco" in r     # conta padrão
    r = tg.texto_gasto(["50,90", "almoço", "mercado", "pago"], db)
    assert "Mercado Pago" in r and "R$ 50,90" in r
    with banco.sessao(db) as con:
        l = banco.lancamento(con, 3)
        assert (l["valor"], l["tipo"], l["origem"], l["data"]) == (5090, "despesa", "telegram", "2026-12-21")


def test_tg_receita_saldo_e_desfazer(db):
    assert "Salário" in tg.texto_receita(["3000", "salario", "itau"], db)
    tg.texto_gasto(["100", "farmacia", "itau"], db)
    s = tg.texto_saldo([], db)
    assert "Itaú: R$ 2.900,00" in s and "Receitas: R$ 3.000,00" in s and "Sobra: +R$ 2.900,00" in s
    assert "Apagado #2" in tg.texto_desfazer(["2"], db)
    assert "não existe" in tg.texto_desfazer(["2"], db)
    assert "Itaú: R$ 3.000,00" in tg.texto_saldo([], db)


def test_tg_erros_de_uso(db):
    assert "Use assim" in tg.texto_gasto([], db)
    assert "Não entendi o valor" in tg.texto_gasto(["abc"], db)
    assert "Use assim" in tg.texto_pagar(["x"], db)
    assert "Use assim" in tg.texto_desfazer([], db)
    assert "não encontrada" in tg.texto_pagar(["99"], db)
    tg.texto_gasto(["7"], db)
    with banco.sessao(db) as con:
        assert banco.lancamento(con, 1)["categoria"] == "Outros"


def test_tg_dividas_e_pagar(db):
    assert "Nenhuma dívida" in tg.texto_dividas([], db)
    with banco.sessao(db) as con:
        did = dividas.salvar(con, "Notebook", "2026-12-01", 300_00, 4, 10, _id(con, "nubank"))
    r = tg.texto_dividas([], db)
    assert "#1 Notebook" in r and "vence 10/12" in r and "Total restante: R$ 1.200,00" in r
    r = tg.texto_pagar([str(did)], db)
    assert "Faltam 3 parcelas (R$ 900,00)" in r and "03/2027" in r and "Nubank" in r
    assert "mês pago" in tg.texto_dividas([], db)


def test_tg_registrar_adiciona_comandos():
    class App:
        def __init__(self):
            self.h = []

        def add_handler(self, h):
            self.h.append(h)
    app = App()
    tg.registrar(app, lambda f, com_args=False: (lambda u, c: None))
    nomes = {n for h in app.h for n in h.commands}
    assert nomes == {"gasto", "receita", "saldo", "dividas", "pagar", "desfazer"}


# ---------------------------------------------------------------- páginas
@pytest.fixture
def cliente(tmp_path, monkeypatch):
    from cerebro.web.app import app
    from comum import pessoal_db
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    monkeypatch.setattr(banco, "hoje", lambda: date(2026, 12, 21))
    return TestClient(app), tmp_path / "p.db"


def test_paginas_abrem(cliente):
    c, _ = cliente
    for url in ["/financas", "/financas?mes=2026-01", "/financas?mes=lixo", "/financas/contas",
                "/financas/importar", "/static/financas.css"]:
        assert c.get(url).status_code == 200, url


def test_fluxo_lancamento_pelo_site(cliente):
    c, caminho = cliente
    with banco.sessao(caminho) as con:
        nu = _id(con, "nubank")
    r = c.post("/financas/lancamentos", data={"data": "2026-12-10", "descricao": "Supermercado", "valor": "1.234,56",
                                             "tipo": "despesa", "categoria": "", "conta_id": str(nu)},
               follow_redirects=False)
    assert r.status_code == 303 and "gravado" in r.headers["location"]
    pagina = c.get("/financas?mes=2026-12").text
    assert "Supermercado" in pagina and "R$ 1.234,56" in pagina and "Mercado" in pagina
    assert c.get("/financas/lancamentos/1").status_code == 200
    r = c.post("/financas/lancamentos/1", data={"data": "2026-12-11", "descricao": "Feira", "valor": "20",
                                               "tipo": "despesa", "categoria": "Mercado", "conta_id": str(nu)},
               follow_redirects=False)
    assert r.status_code == 303
    with banco.sessao(caminho) as con:
        assert banco.lancamento(con, 1)["valor"] == 2000
    r = c.post("/financas/lancamentos", data={"data": "2026-12-10", "valor": "abc", "tipo": "despesa",
                                             "conta_id": str(nu)}, follow_redirects=False)
    assert "erro=1" in r.headers["location"]
    c.post("/financas/lancamentos/1/excluir", data={"mes": "2026-12"})
    with banco.sessao(caminho) as con:
        assert banco.lancamento(con, 1) is None


def test_fluxo_divida_pelo_site(cliente):
    c, caminho = cliente
    r = c.post("/financas/dividas", data={"descricao": "Sofá", "data_inicio": "2026-12", "valor_parcela": "199,90",
                                         "qtd_parcelas": "5", "dia_vencimento": "5", "conta_id": "1",
                                         "pagas_inicio": "0"}, follow_redirects=False)
    assert r.status_code == 303
    assert "Sofá" in c.get("/financas").text
    assert c.get("/financas/dividas/1").status_code == 200
    c.post("/financas/dividas/1/pagar")
    with banco.sessao(caminho) as con:
        assert dividas.obter(con, 1)["pagas"] == 1
    r = c.post("/financas/dividas/1/excluir", data={}, follow_redirects=False)
    assert "erro=1" in r.headers["location"]
    c.post("/financas/dividas/1/excluir", data={"confirmo": "sim"})
    with banco.sessao(caminho) as con:
        assert dividas.obter(con, 1) is None


def test_upload_extrato_e_regras(cliente):
    c, caminho = cliente
    r = c.post("/financas/importar", data={"conta_id": "2"},
               files={"arquivo": ("extrato.ofx", OFX_SGML, "application/octet-stream")}, follow_redirects=False)
    assert r.status_code == 303 and "3+novos" in r.headers["location"]
    r = c.post("/financas/importar", data={"conta_id": "2"},
               files={"arquivo": ("extrato.ofx", OFX_SGML, "application/octet-stream")}, follow_redirects=False)
    assert "3+j" in r.headers["location"]          # "3 já existiam"
    r = c.post("/financas/importar", data={"conta_id": "2"},
               files={"arquivo": ("x.txt", b"qualquer coisa", "text/plain")}, follow_redirects=False)
    assert "erro=1" in r.headers["location"]
    c.post("/financas/regras", data={"palavra": "Academia", "categoria": "Saúde"})
    assert "academia" in c.get("/financas/importar").text


def test_contas_pelo_site(cliente):
    c, caminho = cliente
    c.post("/financas/contas", data={"nome": "Inter", "tipo": "corrente", "saldo_inicial": "1.000,00"})
    c.post("/financas/contas/1", data={"nome": "Bradesco", "tipo": "corrente", "saldo_inicial": "-50,00", "ativa": "sim"})
    with banco.sessao(caminho) as con:
        saldos = {x["nome"]: x["saldo"] for x in banco.contas(con)}
    assert saldos["Inter"] == 1000_00 and saldos["Bradesco"] == -50_00
    r = c.post("/financas/contas", data={"nome": "Inter", "tipo": "corrente"}, follow_redirects=False)
    assert "erro=1" in r.headers["location"]
