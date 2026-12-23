"""Operação e provento com conta escolhida mexem no saldo dela, sem virar gasto nem receita."""

import sqlite3

import pytest

from cerebro.financas import banco as fin
from cerebro.investimentos import banco
from comum import pessoal_db

DIA = "2026-06-10"


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    monkeypatch.setattr(banco, "agora", lambda: f"{DIA}T12:00:00-03:00")
    c = pessoal_db.conectar()
    fin.criar_tabelas(c)
    c.execute("UPDATE fin_contas SET saldo_inicial = 100000 WHERE nome = 'Rico'")
    c.commit()
    yield c
    c.close()


def _rico(con):
    return fin.achar_conta(con, "Rico")


def test_compra_tira_da_corretora_sem_virar_gasto(con):
    conta = _rico(con)["id"]
    banco.registrar_operacao(con, DIA, "BBAS3", "compra", 10, 2000, taxas=50, conta_id=conta)
    assert _rico(con)["saldo"] == 100000 - 20050
    banco.registrar_operacao(con, DIA, "BBAS3", "venda", 5, 3000, taxas=50, conta_id=conta)
    assert _rico(con)["saldo"] == 79950 + 14950
    banco.registrar_provento(con, DIA, "BBAS3", "Dividendo", 1234, conta_id=conta)
    assert _rico(con)["saldo"] == 94900 + 1234
    assert fin.totais_mes(con, "2026-06") == {"receitas": 0, "despesas": 0, "sobra": 0}
    assert fin.por_categoria(con, "2026-06") == []
    assert {l["origem"] for l in fin.lancamentos_mes(con, "2026-06")} == {"investimento"}
    # gasto de verdade continua contando
    fin.lancar(con, DIA, "mercado", 700, "despesa", conta)
    assert fin.totais_mes(con, "2026-06")["despesas"] == 700
    assert [c["total"] for c in fin.por_categoria(con, "2026-06")] == [700]


def test_bonificacao_nao_mexe_no_saldo(con):
    banco.registrar_operacao(con, DIA, "BBAS3", "compra", 10, 0, conta_id=_rico(con)["id"])
    assert _rico(con)["saldo"] == 100000 and fin.lancamentos_mes(con, "2026-06") == []


def test_apagar_operacao_devolve(con):
    conta = _rico(con)["id"]
    op = banco.registrar_operacao(con, DIA, "BBAS3", "compra", 10, 2000, conta_id=conta)
    pr = banco.registrar_provento(con, DIA, "BBAS3", "Dividendo", 500, conta_id=conta)
    assert op == pr == 1          # números iguais não podem se confundir
    assert banco.apagar_operacao(con, op)
    assert _rico(con)["saldo"] == 100500
    assert banco.apagar_provento(con, pr)
    assert _rico(con)["saldo"] == 100000
    assert fin.lancamentos_mes(con, "2026-06") == []


def test_apagar_nao_leva_lancamento_alheio(con):
    """O lançamento foi apagado em Gastos e o número dele foi reaproveitado por outro."""
    conta = _rico(con)["id"]
    op = banco.registrar_operacao(con, DIA, "BBAS3", "compra", 10, 2000, conta_id=conta)
    lid = fin.lancamentos_mes(con, "2026-06")[0]["id"]
    con.execute("DELETE FROM fin_lancamentos WHERE id = ?", (lid,))      # hoje a tela e o /desfazer recusam
    con.commit()
    assert fin.lancar(con, DIA, "mercado", 700, "despesa", conta) == lid
    assert banco.apagar_operacao(con, op)
    assert _rico(con)["saldo"] == 99300


def test_apagar_sem_financas_criadas(tmp_path):
    c = pessoal_db.conectar(tmp_path / "so_inv.db")
    op = banco.registrar_operacao(c, DIA, "BBAS3", "compra", 10, 2000)
    assert banco.apagar_operacao(c, op) and not banco.apagar_operacao(c, op)
    c.close()


def test_conta_invalida_nao_grava_nada(con):
    cartao = fin.salvar_conta(con, "Meu cartão", "cartao", 0)
    for conta in (999, cartao):
        with pytest.raises(ValueError):
            banco.registrar_operacao(con, DIA, "BBAS3", "compra", 10, 2000, conta_id=conta)
        with pytest.raises(ValueError):
            banco.registrar_provento(con, DIA, "BBAS3", "Dividendo", 100, conta_id=conta)
    assert banco.operacoes(con) == [] and banco.proventos(con) == []


def test_falha_no_saldo_desfaz_a_operacao(con, monkeypatch):
    def quebra(*a, **k):
        raise sqlite3.OperationalError("disco cheio")
    monkeypatch.setattr(fin, "lancar", quebra)
    with pytest.raises(sqlite3.OperationalError):
        banco.registrar_operacao(con, DIA, "BBAS3", "compra", 10, 2000, conta_id=_rico(con)["id"])
    assert banco.operacoes(con) == []


def test_importacao_nao_mexe_no_saldo(con, tmp_path):
    """Arquivo da B3 com a corretora Rico (que é uma conta): grava a operação, não o movimento."""
    import openpyxl

    from cerebro.investimentos.importar_b3 import importar_b3
    wb = openpyxl.Workbook()
    wb.active.append(["Data do Negócio", "Tipo de Movimentação", "Mercado", "Instituição",
                      "Código de Negociação", "Quantidade", "Preço", "Valor"])
    wb.active.append(["10/06/2026", "Compra", "Mercado à Vista", "RICO INVESTIMENTOS", "BBAS3", 10, 20.0, 200.0])
    mov = wb.create_sheet("Movimentação")
    mov.append(["Entrada/Saída", "Data", "Movimentação", "Produto", "Instituição", "Quantidade",
                "Preço unitário", "Valor da Operação"])
    mov.append(["Credito", "10/06/2026", "Dividendo", "BBAS3 - BANCO DO BRASIL S/A", "RICO INVESTIMENTOS",
                10, 0.5, 5.0])
    wb.save(tmp_path / "b3.xlsx")
    r = importar_b3(con, tmp_path / "b3.xlsx")
    assert (r["operacoes_novas"], r["proventos_novos"], r["erros"]) == (1, 1, [])
    assert _rico(con)["saldo"] == 100000 and fin.lancamentos_mes(con, "2026-06") == []


def test_operacao_repetida_nao_movimenta_de_novo(con):
    for esperado in (1, None):
        assert banco.registrar_operacao(con, DIA, "BBAS3", "compra", 10, 2000, chave="k1",
                                        conta_id=_rico(con)["id"]) == esperado
    assert _rico(con)["saldo"] == 80000


def test_banco_antigo_ganha_a_coluna_sem_perder_nada(con):
    fin.lancar(con, DIA, "mercado", 700, "despesa", _rico(con)["id"])
    antes = [dict(r) for r in con.execute("SELECT id, valor, descricao FROM fin_lancamentos")]
    assert "inv_operacao_id" not in {r[1] for r in con.execute("PRAGMA table_info(fin_lancamentos)")}
    banco.registrar_operacao(con, DIA, "BBAS3", "compra", 1, 100, conta_id=_rico(con)["id"])
    assert [dict(r) for r in con.execute("SELECT id, valor, descricao FROM fin_lancamentos LIMIT 1")] == antes


# ---------------------------------------------------------------- Telegram
def test_telegram_corretora_movimenta_e_desfaz(con):
    from cerebro.telegram import cmd_investimentos as cmd
    r = cmd.texto_compra(["BBAS3", "10", "20,00", "rico"])
    assert "Rico" in r and "R$ 800,00" in r           # saldo depois da compra
    assert _rico(con)["saldo"] == 80000
    cmd.texto_provento(["BBAS3", "5,00", "jcp", "rico"])
    cmd.texto_provento(["BBAS3", "1,00", "rico"])
    assert _rico(con)["saldo"] == 80600
    assert [p["tipo"] for p in banco.proventos(con)] == ["Dividendo", "JCP"]
    cmd.texto_desfazer(["1"])
    assert _rico(con)["saldo"] == 100600


def test_telegram_sem_conta_reconhecida_nao_movimenta(con):
    from cerebro.telegram import cmd_investimentos as cmd
    fin.salvar_conta(con, "Inter", "corrente", 5000)
    for corretora in ([], ["btg"], ["inter"], ["me"]):       # "me" não é o Mercado Pago
        assert "Saldo" not in cmd.texto_compra(["BBAS3", "1", "20,00", *corretora])
    assert fin.lancamentos_mes(con, "2026-06") == []
