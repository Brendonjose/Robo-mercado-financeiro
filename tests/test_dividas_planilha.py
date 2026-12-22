"""Dívidas lidas da planilha de controle. Planilhas sintéticas, com valores inventados."""

import sqlite3
from datetime import date, datetime

import openpyxl
import pytest

from cerebro.financas import banco, dividas, dividas_planilha
from comum import pessoal_db

CABECALHO = ["Data", "Valor Parcelas", "Qnt. Parcelas", "Descrição", "Vencimento", "Banco", "Parcelas pagas",
             "Parcelas Restantes", "Total Restante ", "Mês Final", "Status", "Primeira Parcela", "Parcela Atual"]


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(banco, "hoje", lambda: date(2026, 12, 22))
    c = banco.abrir(tmp_path / "p.db")
    yield c
    c.close()


def _linha(data, valor, qtd, descricao, vence=10, nome_banco="Bradesco", pagas=0, primeira=None):
    return [data, valor, qtd, descricao, vence, nome_banco, pagas, None, None, None, "PAGAR", primeira, None]


def _planilha(tmp_path, linhas, aba="Controle Financeiro", cabecalho=CABECALHO):
    wb = openpyxl.Workbook()
    wb.active.title = "DASH"
    ws = wb.create_sheet(aba)
    ws.append([None])
    ws.append([None, "Controle"])
    ws.append([None, *cabecalho])
    for linha in linhas:
        ws.append([None, *linha])
    ws.append([None] * 5)
    ws.append([None] * 20 + [99])                       # total solto, longe da tabela
    caminho = tmp_path / "plan.xlsx"
    wb.save(caminho)
    return caminho


def _conferida(con, linha, **trocas):
    return {**linha, "conta_id": dividas_planilha.sugerir_conta(con, linha["banco"]),
            "pagas": linha["pagas_sugeridas"], **trocas}


def test_ler_dez_colunas_com_primeira_parcela_vazia(con, tmp_path):
    caminho = _planilha(tmp_path, [
        _linha(datetime(2026, 9, 15), 123.45, 10, "Geladeira", 10, "Bradesco", 2, datetime(2026, 10, 1)),
        _linha(datetime(2026, 9, 15), 50, 2, "Curso", 31, "Nubank", 2),
        _linha(datetime(2027, 2, 1), 80, 5, "Viagem", 5, "Itaú", 0),
    ])
    a, b, c = dividas_planilha.ler(caminho)
    assert {k: a[k] for k in a if k not in ("chave", "avisos")} == {
        "descricao": "Geladeira", "valor_parcela": 123_45, "qtd_parcelas": 10, "inicio": "2026-10-01",
        "dia_vencimento": 10, "banco": "Bradesco", "pagas_planilha": 2, "pagas_sugeridas": 2}
    assert a["avisos"] == []
    assert (b["inicio"], b["pagas_sugeridas"], b["dia_vencimento"]) == ("2026-09-15", 2, 31)
    assert any("Primeira Parcela" in x for x in b["avisos"])
    assert c["pagas_sugeridas"] == 0
    assert len({x["chave"] for x in (a, b, c)}) == 3


def test_avisa_quando_as_pagas_da_planilha_nao_batem(con, tmp_path):
    caminho = _planilha(tmp_path, [_linha(None, 10, 10, "A", pagas=7, primeira=datetime(2026, 10, 1))])
    linha = dividas_planilha.ler(caminho)[0]
    assert (linha["pagas_planilha"], linha["pagas_sugeridas"]) == (7, 2)
    assert any("7" in x and "2" in x for x in linha["avisos"])


def test_linha_incompleta_aparece_com_aviso_e_nao_grava(con, tmp_path):
    boa = _linha(datetime(2026, 12, 1), 10, 3, "Boa")
    caminho = _planilha(tmp_path, [boa, _linha(None, "#REF!", None, "Sem valor", None, None, None)])
    linhas = dividas_planilha.ler(caminho)
    ruim = linhas[1]
    assert ruim["valor_parcela"] is None and ruim["qtd_parcelas"] is None and ruim["inicio"] is None
    assert len(ruim["avisos"]) >= 4
    with pytest.raises(ValueError, match="Sem valor"):
        dividas_planilha.gravar(con, [_conferida(con, x) for x in linhas])
    assert dividas.listar(con) == []                    # tudo ou nada


def test_linha_repetida_na_planilha_avisa(con, tmp_path):
    linha = _linha(datetime(2026, 12, 1), 10, 3, "Tênis")
    a, b = dividas_planilha.ler(_planilha(tmp_path, [linha, linha]))
    assert a["chave"] == b["chave"] and not a["avisos"][1:] and any("repetida" in x for x in b["avisos"])


def test_gravar_de_novo_nao_duplica_nem_desfaz_edicao(con, tmp_path):
    caminho = _planilha(tmp_path, [_linha(datetime(2026, 10, 1), 100, 10, "Geladeira"),
                                   _linha(datetime(2026, 11, 1), 50, 4, "Curso")])
    linhas = [_conferida(con, x) for x in dividas_planilha.ler(caminho)]
    # o que ele corrige na conferência vale, e a linha continua sendo reconhecida
    linhas[0].update(descricao="Geladeira nova", pagas=1)
    assert dividas_planilha.gravar(con, linhas) == {"novas": 2, "ja_existiam": 0}
    d = {x["descricao"]: x for x in dividas.listar(con)}["Geladeira nova"]
    assert (d["pagas"], d["valor_parcela"], d["data_inicio"], d["conta"]) == (1, 100_00, "2026-10-01", "Bradesco")
    dividas.salvar(con, "Geladeira editada", "2026-10-01", 110_00, 10, 15, None, 2, divida_id=d["id"])
    de_novo = [_conferida(con, x) for x in dividas_planilha.ler(caminho)]
    assert dividas_planilha.gravar(con, de_novo) == {"novas": 0, "ja_existiam": 2}
    d = dividas.obter(con, d["id"])
    assert (d["descricao"], d["valor_parcela"], d["dia_vencimento"], d["pagas"]) == ("Geladeira editada", 110_00, 15, 2)
    assert len(dividas.listar(con)) == 2


def test_banco_desconhecido_fica_sem_conta(con, tmp_path):
    linhas = dividas_planilha.ler(_planilha(tmp_path, [
        _linha(datetime(2026, 12, 1), 10, 3, "A", nome_banco="Banco Inventado"),
        _linha(datetime(2026, 12, 1), 10, 3, "B", nome_banco="itau"),
        _linha(datetime(2026, 12, 1), 10, 3, "C", nome_banco=None)]))
    dividas_planilha.gravar(con, [_conferida(con, x) for x in linhas])
    assert {d["descricao"]: d["conta"] for d in dividas.listar(con)} == {"A": None, "B": "Itaú", "C": None}


def test_conta_que_nao_existe_e_recusada(con, tmp_path):
    linhas = dividas_planilha.ler(_planilha(tmp_path, [_linha(datetime(2026, 12, 1), 10, 3, "A")]))
    with pytest.raises(ValueError, match="Conta"):
        dividas_planilha.gravar(con, [_conferida(con, linhas[0], conta_id=999)])


def test_arquivo_errado_explica(con, tmp_path):
    ruim = tmp_path / "x.xlsx"
    ruim.write_text("não é excel")
    with pytest.raises(ValueError, match="Excel"):
        dividas_planilha.ler(ruim)
    with pytest.raises(ValueError, match="Controle Financeiro"):
        dividas_planilha.ler(_planilha(tmp_path, [], aba="Outra"))
    with pytest.raises(ValueError, match="cabeçalho"):
        dividas_planilha.ler(_planilha(tmp_path, [], cabecalho=["a", "b"]))


def test_banco_antigo_ganha_a_coluna_sem_perder_divida(tmp_path):
    caminho = tmp_path / "antigo.db"
    velho = sqlite3.connect(caminho)
    velho.execute("""CREATE TABLE fin_dividas (id INTEGER PRIMARY KEY, descricao TEXT NOT NULL,
        data_inicio TEXT NOT NULL, valor_parcela INTEGER NOT NULL, qtd_parcelas INTEGER NOT NULL,
        pagas_inicio INTEGER NOT NULL DEFAULT 0, dia_vencimento INTEGER NOT NULL DEFAULT 10,
        conta_id INTEGER, criado_em TEXT NOT NULL DEFAULT (datetime('now')))""")
    velho.execute("INSERT INTO fin_dividas (descricao, data_inicio, valor_parcela, qtd_parcelas) "
                  "VALUES ('Velha', '2026-12-01', 1000, 3), ('Outra', '2026-12-01', 1000, 3)")
    velho.commit()
    velho.close()
    for _ in range(2):
        con = pessoal_db.conectar(caminho)
        banco.criar_tabelas(con)
        assert [r["chave_importacao"] for r in con.execute("SELECT * FROM fin_dividas")] == [None, None]
        con.execute("UPDATE fin_dividas SET chave_importacao = 'k' WHERE id = 1")
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("UPDATE fin_dividas SET chave_importacao = 'k' WHERE id = 2")
        con.rollback()
        con.close()
