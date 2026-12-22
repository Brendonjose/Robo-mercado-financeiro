"""Contas a pagar: parcelas, contas fixas e fatura do cartão, cada valor contado uma vez só."""

import sqlite3
from datetime import date

import pytest

from cerebro.financas import apagar, banco, dividas, fixas

HOJE = date(2026, 12, 22)
CARTAO = dict(dia_fechamento=28, dia_vencimento=5)

# Tabelas como estão hoje no servidor, antes das colunas novas.
SQL_ANTIGO = """
CREATE TABLE fin_contas (id INTEGER PRIMARY KEY, nome TEXT NOT NULL UNIQUE,
    tipo TEXT NOT NULL DEFAULT 'corrente', saldo_inicial INTEGER NOT NULL DEFAULT 0,
    ativa INTEGER NOT NULL DEFAULT 1);
CREATE TABLE fin_dividas (id INTEGER PRIMARY KEY, descricao TEXT NOT NULL, data_inicio TEXT NOT NULL,
    valor_parcela INTEGER NOT NULL, qtd_parcelas INTEGER NOT NULL, pagas_inicio INTEGER NOT NULL DEFAULT 0,
    dia_vencimento INTEGER NOT NULL DEFAULT 10, conta_id INTEGER REFERENCES fin_contas(id),
    criado_em TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE fin_lancamentos (id INTEGER PRIMARY KEY, data TEXT NOT NULL, descricao TEXT NOT NULL DEFAULT '',
    valor INTEGER NOT NULL CHECK (valor >= 0),
    tipo TEXT NOT NULL CHECK (tipo IN ('receita', 'despesa', 'transferencia')),
    categoria TEXT NOT NULL DEFAULT 'Outros', conta_id INTEGER NOT NULL REFERENCES fin_contas(id),
    conta_destino_id INTEGER REFERENCES fin_contas(id),
    divida_id INTEGER REFERENCES fin_dividas(id) ON DELETE SET NULL,
    origem TEXT NOT NULL DEFAULT 'manual', chave_importacao TEXT UNIQUE,
    criado_em TEXT NOT NULL DEFAULT (datetime('now')));
"""


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(banco, "hoje", lambda: HOJE)
    c = banco.abrir(tmp_path / "p.db")
    yield c
    c.close()


@pytest.fixture
def corrente(con):
    return banco.achar_conta(con, "bradesco")["id"]


@pytest.fixture
def cartao(con):
    return banco.salvar_conta(con, "Cartão", "cartao", 0, fatura_desde="2026-12", **CARTAO)


def _mes(con, mes, **k):
    return apagar.do_mes(con, mes, hoje=HOJE, **k)


def _resumo(r):
    return r["total"], r["pago"], r["falta"]


def _pagar_fatura(con, cartao, mes, valor, corrente):
    lid = banco.lancar(con, "2026-12-20", "Fatura", valor, "transferencia", corrente, conta_destino_id=cartao)
    # a transferência digitada já conta como pagamento da fatura aberta mais antiga
    pagos = con.execute("SELECT ref_id, mes FROM fin_pagamentos WHERE lancamento_id = ?", (lid,)).fetchall()
    assert [tuple(p) for p in pagos] == [(cartao, mes)]
    return lid


# ---------------------------------------------------------------- datas da fatura
def test_ciclo_fecha_no_mes_anterior():
    assert apagar.ciclo(CARTAO, "2027-01") == ("2026-11-28", "2026-12-28")


def test_ciclo_fecha_no_mesmo_mes():
    assert apagar.ciclo(dict(dia_fechamento=3, dia_vencimento=10), "2027-01") == ("2026-12-03", "2027-01-03")


def test_dia_31_em_fevereiro():
    assert apagar.vencimento(dict(dia_fechamento=20, dia_vencimento=31), "2027-02") == "2027-02-28"


def test_fechamento_no_mesmo_dia_do_vencimento_e_no_mes_anterior():
    assert apagar.ciclo(dict(dia_fechamento=10, dia_vencimento=10), "2027-01") == ("2026-11-10", "2026-12-10")


@pytest.mark.parametrize("fecha,vence", [(28, 5), (3, 10), (31, 10), (30, 31), (31, 31), (1, 2), (1, 1)])
def test_todo_dia_cai_em_uma_fatura_so(fecha, vence):
    c = dict(dia_fechamento=fecha, dia_vencimento=vence)
    for ordinal in range(date(2027, 1, 1).toordinal(), date(2028, 4, 1).toordinal()):
        dia = date.fromordinal(ordinal).isoformat()
        meses = [m for m in (banco.somar_meses(dia[:7], i) for i in range(-1, 5))
                 if apagar.ciclo(c, m)[0] <= dia < apagar.ciclo(c, m)[1]]
        assert meses == [apagar.mes_da_fatura(c, dia)]


# ---------------------------------------------------------------- as três origens
def test_soma_tres_origens_sem_repetir(con, corrente, cartao):
    did = dividas.salvar(con, "Carro", "2027-01-01", 890_00, 10, 15, corrente)
    fid = fixas.salvar(con, "Internet", 188_00, 20, corrente, "Contas da casa", "2027-01")
    banco.lancar(con, "2026-12-10", "Mercado", 100_00, "despesa", cartao)
    dividas.salvar(con, "Geladeira", "2027-01-01", 528_00, 6, 5, cartao)
    r = _mes(con, "2027-01")
    assert r["falta"] == 170600
    assert _resumo(r) == (170600, 0, 170600)
    assert [i["id"] for i in r["itens"]] == [f"fatura:{cartao}:2027-01", f"parcela:{did}:2027-01",
                                             f"fixa:{fid}:2027-01"]
    fatura, parcela, fixa = r["itens"]
    assert (fatura["valor"], fatura["vencimento"], fatura["conta"]) == (628_00, "2027-01-05", "Cartão")
    assert sorted((p["tipo"], p["valor"]) for p in fatura["partes"]) == [("compra", 100_00), ("parcela", 528_00)]
    assert (parcela["vencimento"], parcela["situacao"], parcela["conta_id"]) == ("2027-01-15", "a pagar", corrente)
    assert (fixa["ref_id"], fixa["descricao"], fixa["mes"]) == (fid, "Internet", "2027-01")
    assert "partes" not in parcela and "partes" not in fixa


def test_parcela_do_cartao_com_despesa_ligada_conta_uma_vez(con, cartao):
    did = dividas.salvar(con, "Geladeira", "2027-01-01", 528_00, 6, 5, cartao)
    banco.lancar(con, "2026-12-10", "Geladeira 1/6", 528_10, "despesa", cartao, divida_id=did, ref_mes="2027-01")
    r = _mes(con, "2027-01")
    assert [i["origem"] for i in r["itens"]] == ["fatura"]
    assert r["falta"] == 528_10                       # vale o valor do lançamento
    assert _mes(con, "2027-02")["falta"] == 528_00


def test_despesa_antiga_sem_ref_mes_no_cartao_conta_uma_vez(con, cartao):
    """Vínculo antigo: quita a 1ª parcela em aberto e fica na fatura do mês dela."""
    did = dividas.salvar(con, "Geladeira", "2026-12-01", 528_00, 3, 5, cartao)
    banco.lancar(con, "2026-12-10", "Geladeira", 528_00, "despesa", cartao, divida_id=did)
    assert [_mes(con, m)["total"] for m in ("2026-12", "2027-01", "2027-02", "2027-03")] == [528_00] * 3 + [0]
    assert apagar.divida_total(con) == {"parcelas": 2 * 528_00, "cartoes": 528_00, "total": 3 * 528_00}


def test_parcelas_antigas_do_cartao_nao_entram_na_fatura_de_outro_mes(con):
    cid = banco.salvar_conta(con, "C", "cartao", 0, fatura_desde="2027-01", **CARTAO)
    did = dividas.salvar(con, "Fone", "2026-11-01", 50_00, 4, 5, cid)
    for dia in ("2026-11-05", "2026-12-05"):
        banco.lancar(con, dia, "Fone", 50_00, "despesa", cid, divida_id=did)
    assert _resumo(_mes(con, "2026-12")) == (50_00, 50_00, 0)
    assert _resumo(_mes(con, "2027-01")) == (50_00, 0, 50_00)
    assert _resumo(_mes(con, "2027-02")) == (50_00, 0, 50_00)
    assert apagar.divida_total(con)["total"] == 100_00


def test_parcela_antiga_lancada_no_fim_do_mes_fica_no_mes_dela(con, cartao):
    did = dividas.salvar(con, "Fone", "2026-12-01", 50_00, 2, 5, cartao)
    banco.lancar(con, "2026-12-22", "Fone", 50_00, "despesa", cartao, divida_id=did)
    i, = _mes(con, "2026-12")["itens"]
    assert (i["origem"], i["valor"]) == ("fatura", 50_00)
    assert _mes(con, "2027-01")["total"] == 50_00


def test_pagamento_alem_das_parcelas_entra_na_fatura_pela_data(con, cartao):
    did = dividas.salvar(con, "Fone", "2026-12-01", 50_00, 1, 5, cartao, pagas_inicio=1)
    banco.lancar(con, "2026-12-10", "Fone", 50_00, "despesa", cartao, divida_id=did)
    assert _mes(con, "2027-01")["total"] == 50_00


def test_ref_mes_manda_na_fatura(con, cartao):
    banco.lancar(con, "2026-12-10", "Loja", 50_00, "despesa", cartao, ref_mes="2027-03")
    assert _mes(con, "2027-01")["itens"] == []
    assert _mes(con, "2027-03")["falta"] == 50_00


def test_compra_no_dia_do_fechamento_vai_para_a_proxima(con, cartao):
    banco.lancar(con, "2026-12-27", "a", 10_00, "despesa", cartao)
    banco.lancar(con, "2026-12-28", "b", 20_00, "despesa", cartao)
    assert _mes(con, "2027-01")["falta"] == 10_00
    assert _mes(con, "2027-02")["falta"] == 20_00


def test_estorno_diminui_a_fatura(con, cartao):
    banco.lancar(con, "2026-12-10", "Loja", 100_00, "despesa", cartao)
    banco.lancar(con, "2026-12-11", "Estorno loja", 30_00, "receita", cartao)
    i, = _mes(con, "2027-01")["itens"]
    assert (i["valor"], i["falta"]) == (70_00, 70_00)
    assert sum(p["valor"] for p in i["partes"]) == 70_00


def test_estorno_maior_que_as_compras_nao_desconta_das_outras_contas(con, corrente, cartao):
    banco.lancar(con, "2026-12-11", "Estorno loja", 30_00, "receita", cartao)
    fixas.salvar(con, "Luz", 100_00, 20, corrente, "Contas da casa", "2027-01")
    assert _resumo(_mes(con, "2027-01")) == (100_00, 0, 100_00)
    assert apagar.divida_total(con)["total"] == 0


def test_fatura_antes_de_fatura_desde_nao_existe(con, cartao):
    banco.lancar(con, "2026-09-10", "Compra antiga", 999_00, "despesa", cartao)
    assert _mes(con, "2026-10")["itens"] == []
    r = _mes(con, "2026-12")
    assert (r["itens"], r["atrasadas"], r["total"]) == ([], [], 0)
    assert apagar.divida_total(con)["total"] == 0


def test_parcela_aberta_antes_de_fatura_desde_continua_visivel(con, cartao):
    dividas.salvar(con, "Sofá", "2026-11-01", 80_00, 3, 5, cartao)
    r = _mes(con, "2026-12")
    assert [(i["origem"], i["mes"]) for i in r["atrasadas"]] == [("parcela", "2026-11")]
    assert [i["origem"] for i in r["itens"]] == ["fatura"]
    assert apagar.divida_total(con)["total"] == 3 * 80_00


@pytest.mark.parametrize("config", [{}, {"dia_fechamento": 28, "fatura_desde": "2026-12"},
                                    {"dia_vencimento": 5, "fatura_desde": "2026-12"}])
def test_cartao_sem_dias_mostra_parcela_como_item(con, config):
    cid = banco.salvar_conta(con, "Sem dias", "cartao", 0, **config)
    did = dividas.salvar(con, "TV", "2027-01-01", 90_00, 2, 12, cid)
    banco.lancar(con, "2026-12-10", "Compra", 10_00, "despesa", cid)
    r = _mes(con, "2027-01")
    assert [(i["id"], i["falta"]) for i in r["itens"]] == [(f"parcela:{did}:2027-01", 90_00)]
    assert apagar.divida_total(con) == {"parcelas": 180_00, "cartoes": 10_00, "total": 190_00}


def test_cartao_com_dias_e_sem_mes_inicial_nao_tem_fatura(con):
    cid = banco.salvar_conta(con, "C", "cartao", 0)
    con.execute("UPDATE fin_contas SET dia_fechamento = 28, dia_vencimento = 5 WHERE id = ?", (cid,))
    banco.lancar(con, "2025-03-10", "Compra antiga", 999_00, "despesa", cid)
    r = _mes(con, "2026-12")
    assert (r["itens"], r["atrasadas"], r["falta"]) == ([], [], 0)
    assert _mes(con, "2025-04")["itens"] == []


def test_divida_total_usa_o_saldo_do_cartao_nao_configurado(con, corrente):
    cid = banco.salvar_conta(con, "C", "cartao", -20_00)
    did = dividas.salvar(con, "TV", "2026-12-01", 90_00, 3, 12, cid)
    banco.lancar(con, "2026-12-10", "TV", 90_00, "despesa", cid, divida_id=did)     # paga: está no saldo
    banco.lancar(con, "2026-12-10", "Compra", 10_00, "despesa", cid)
    assert apagar.divida_total(con) == {"parcelas": 180_00, "cartoes": 120_00, "total": 300_00}
    banco.lancar(con, "2026-12-11", "Pagamento", 150_00, "transferencia", corrente, conta_destino_id=cid)
    # cartão com crédito não abate as outras dívidas
    assert apagar.divida_total(con) == {"parcelas": 180_00, "cartoes": 0, "total": 180_00}


# ---------------------------------------------------------------- pagamentos
def test_fatura_paga_e_compra_nova_reabre_a_diferenca(con, corrente, cartao):
    banco.lancar(con, "2026-12-10", "Loja", 100_00, "despesa", cartao)
    lid = _pagar_fatura(con, cartao, "2027-01", 100_00, corrente)
    r = _mes(con, "2027-01")
    assert _resumo(r) == (100_00, 100_00, 0)
    assert r["itens"][0]["situacao"] == "paga"
    banco.lancar(con, "2026-12-12", "Outra", 40_00, "despesa", cartao)
    r = _mes(con, "2027-01")
    assert _resumo(r) == (140_00, 100_00, 40_00)
    assert r["itens"][0]["situacao"] == "a pagar"
    assert apagar.divida_total(con)["cartoes"] == 40_00
    banco.excluir(con, lid)                            # apagar a transferência apaga o pagamento
    assert _mes(con, "2027-01")["falta"] == 140_00


def test_parcela_paga_conta_pelo_que_foi_pago(con, corrente):
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, corrente)
    banco.lancar(con, "2026-12-15", "Carro com juros", 103_00, "despesa", corrente, divida_id=did, ref_mes="2026-12")
    r = _mes(con, "2026-12")
    assert _resumo(r) == (103_00, 103_00, 0)
    assert r["itens"][0]["situacao"] == "paga"


def test_pagamento_antigo_sem_ref_mes_quita_na_ordem(con, corrente):
    did = dividas.salvar(con, "Carro", "2026-10-01", 100_00, 5, 10, corrente, pagas_inicio=1)
    dividas.pagar(con, did)                            # 1º pagamento = 2ª parcela (novembro)
    assert _resumo(_mes(con, "2026-10")) == (0, 0, 0)     # paga antes do cadastro: não conta
    assert _resumo(_mes(con, "2026-11")) == (100_00, 100_00, 0)
    r = _mes(con, "2026-12")
    assert (_resumo(r), r["atrasadas"]) == ((100_00, 0, 100_00), [])
    assert r["itens"][0]["detalhe"] == "parcela 3 de 5"
    assert apagar.divida_total(con)["parcelas"] == dividas.total_restante(con) == 300_00


def test_pagamento_com_ref_mes_e_antigo_juntos(con, corrente):
    did = dividas.salvar(con, "Carro", "2026-10-01", 100_00, 5, 10, corrente)
    banco.lancar(con, "2026-12-01", "novo", 100_00, "despesa", corrente, divida_id=did, ref_mes="2026-10")
    banco.lancar(con, "2026-12-02", "antigo", 100_00, "despesa", corrente, divida_id=did)
    pagas = [m for m in ("2026-10", "2026-11", "2026-12", "2027-01", "2027-02") if _mes(con, m)["pago"]]
    assert pagas == ["2026-10", "2026-11"]


def test_ref_mes_fora_do_plano_ainda_quita_uma_parcela(con, corrente):
    """O início da dívida foi editado depois do pagamento: a conta de pagas não pode mudar."""
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, corrente)
    banco.lancar(con, "2026-11-10", "pago", 100_00, "despesa", corrente, divida_id=did, ref_mes="2026-11")
    assert _mes(con, "2026-12")["falta"] == 0
    assert apagar.divida_total(con)["parcelas"] == dividas.total_restante(con) == 200_00


def test_parcela_da_corrente_paga_no_cartao_conta_so_na_fatura(con, corrente, cartao):
    did = dividas.salvar(con, "Curso", "2027-01-01", 60_00, 1, 10, corrente)
    banco.lancar(con, "2026-12-10", "Curso", 60_00, "despesa", cartao, divida_id=did, ref_mes="2027-01")
    r = _mes(con, "2027-01")
    assert ([i["origem"] for i in r["itens"]], r["total"], r["falta"]) == (["fatura"], 60_00, 60_00)
    assert apagar.divida_total(con) == {"parcelas": 0, "cartoes": 60_00, "total": 60_00}


def test_parcela_do_cartao_paga_pela_corrente_nao_fica_na_fatura(con, corrente, cartao):
    did = dividas.salvar(con, "Curso", "2027-01-01", 60_00, 1, 10, cartao)
    banco.lancar(con, "2026-12-10", "Curso", 60_00, "despesa", corrente, divida_id=did, ref_mes="2027-01")
    r = _mes(con, "2027-01")
    assert [(i["origem"], i["situacao"], i["conta_id"]) for i in r["itens"]] == [("parcela", "paga", corrente)]
    assert _resumo(r) == (60_00, 60_00, 0)
    assert apagar.divida_total(con)["total"] == 0


# ---------------------------------------------------------------- contas fixas
def test_valor_da_fixa_so_naquele_mes(con, corrente):
    fid = fixas.salvar(con, "Luz", 188_00, 31, corrente, "Contas da casa", "2027-01")
    fixas.valor_do_mes(con, fid, "2027-02", 210_00)
    assert [_mes(con, m)["falta"] for m in ("2027-01", "2027-02", "2027-03")] == [188_00, 210_00, 188_00]
    fixas.valor_do_mes(con, fid, "2027-02", 205_00)
    i, = _mes(con, "2027-02")["itens"]
    assert (i["falta"], i["vencimento"]) == (205_00, "2027-02-28")


def test_fixa_tem_inicio_e_fim(con, corrente):
    fid = fixas.salvar(con, "Aluguel", 50_00, 5, corrente, "Moradia", "2027-02")
    fixas.encerrar(con, fid, "2027-03")
    assert [len(_mes(con, m)["itens"]) for m in ("2027-01", "2027-02", "2027-03", "2027-04")] == [0, 1, 1, 0]
    assert fixas.salvar(con, "Aluguel novo", 60_00, 6, corrente, "Moradia", "2027-02", fixa_id=fid) == fid
    f, = fixas.listar(con)
    assert (f["descricao"], f["valor"], f["mes_fim"], f["conta"]) == ("Aluguel novo", 60_00, None, "Bradesco")


def test_fixa_paga(con, corrente):
    fid = fixas.salvar(con, "Luz", 188_00, 10, corrente, "Contas da casa", "2026-12")
    banco.lancar(con, "2026-12-09", "Luz", 195_00, "despesa", corrente, fixa_id=fid, ref_mes="2026-12")
    assert _resumo(_mes(con, "2026-12")) == (195_00, 195_00, 0)
    assert _mes(con, "2027-01")["falta"] == 188_00


def test_fixa_paga_no_cartao_passa_para_a_fatura(con, cartao):
    fid = fixas.salvar(con, "Streaming", 40_00, 10, cartao, "Assinaturas", "2027-01", "2027-01")
    assert _resumo(_mes(con, "2027-01")) == (40_00, 0, 40_00)
    banco.lancar(con, "2026-12-10", "Streaming", 40_00, "despesa", cartao, fixa_id=fid, ref_mes="2027-01")
    r = _mes(con, "2027-01")
    assert ([i["origem"] for i in r["itens"]], _resumo(r)) == (["fatura"], (40_00, 0, 40_00))


def test_fixa_no_cartao_entra_na_fatura_pela_data(con, cartao):
    """O ref_mes diz qual mês da conta foi quitado; a fatura é a do dia da compra."""
    fid = fixas.salvar(con, "Streaming", 40_00, 15, cartao, "Assinaturas", "2026-12", "2026-12")
    banco.lancar(con, "2026-12-15", "Streaming", 40_00, "despesa", cartao, fixa_id=fid, ref_mes="2026-12")
    assert _mes(con, "2026-12")["itens"] == []
    r = _mes(con, "2027-01")
    assert ([i["origem"] for i in r["itens"]], _resumo(r)) == (["fatura"], (40_00, 0, 40_00))


@pytest.mark.parametrize("troca", [{"descricao": " "}, {"valor": 0}, {"dia": 0}, {"dia": 32}, {"conta_id": 999},
                                   {"mes_inicio": "2027-13"}, {"mes_fim": "2026-12"}, {"fixa_id": 99}])
def test_fixa_invalida(con, corrente, troca):
    dados = dict(descricao="Luz", valor=1_00, dia=5, conta_id=corrente, categoria="Outros", mes_inicio="2027-01")
    with pytest.raises(ValueError):
        fixas.salvar(con, **{**dados, **troca})
    assert fixas.listar(con) == []


# ---------------------------------------------------------------- atrasadas, filtros, próximos meses
def test_atrasada_so_no_mes_atual_e_somada(con, corrente):
    did = dividas.salvar(con, "Carro", "2026-11-01", 100_00, 3, 10, corrente)
    fixas.salvar(con, "Luz", 30_00, 28, corrente, "Contas da casa", "2026-12")
    r = _mes(con, "2026-12")
    assert [(i["id"], i["situacao"]) for i in r["atrasadas"]] == [(f"parcela:{did}:2026-11", "atrasada")]
    assert [i["situacao"] for i in r["itens"]] == ["atrasada", "a pagar"]   # venceu dia 10; vence dia 28
    assert _resumo(r) == (230_00, 0, 230_00)
    assert _mes(con, "2027-01")["atrasadas"] == []
    assert _mes(con, "2026-11")["atrasadas"] == []
    assert _mes(con, "2026-11")["itens"][0]["situacao"] == "atrasada"


def test_vence_hoje_nao_e_atrasada(con, corrente):
    fixas.salvar(con, "Luz", 30_00, 22, corrente, "Contas da casa", "2026-12")
    assert _mes(con, "2026-12")["itens"][0]["situacao"] == "a pagar"


def test_fatura_atrasada_soma_so_o_que_falta(con, corrente):
    cid = banco.salvar_conta(con, "C", "cartao", 0, fatura_desde="2026-11", **CARTAO)
    banco.lancar(con, "2026-10-20", "Loja", 100_00, "despesa", cid)
    _pagar_fatura(con, cid, "2026-11", 40_00, corrente)
    r = _mes(con, "2026-12")
    assert [i["falta"] for i in r["atrasadas"]] == [60_00]
    assert _resumo(r) == (60_00, 0, 60_00)


def test_filtros(con, corrente, cartao):
    dividas.salvar(con, "Carro", "2026-11-01", 100_00, 3, 10, corrente)
    fid = fixas.salvar(con, "Luz", 30_00, 28, corrente, "Contas da casa", "2026-12")
    banco.lancar(con, "2026-11-10", "Loja", 7_00, "despesa", cartao)
    fixas.salvar(con, "Gás", 5_00, 9, None, "Contas da casa", "2026-12")
    banco.lancar(con, "2026-12-01", "Luz", 30_00, "despesa", corrente, fixa_id=fid, ref_mes="2026-12")
    m = "2026-12"
    assert _resumo(_mes(con, m)) == (242_00, 30_00, 212_00)
    assert _resumo(_mes(con, m, conta_id=cartao)) == (7_00, 0, 7_00)
    assert _resumo(_mes(con, m, conta_id=corrente)) == (230_00, 30_00, 200_00)
    assert _resumo(_mes(con, m, origem="fixa")) == (35_00, 30_00, 5_00)
    assert _resumo(_mes(con, m, situacao="paga")) == (30_00, 30_00, 0)
    assert _resumo(_mes(con, m, situacao="a pagar")) == (0, 0, 0)
    assert _resumo(_mes(con, m, situacao="atrasada", origem="parcela")) == (200_00, 0, 200_00)


def test_proximos_12_meses_iguais_a_do_mes(con, corrente, cartao):
    dividas.salvar(con, "Carro", "2026-11-01", 100_00, 6, 10, corrente)
    dividas.salvar(con, "Geladeira", "2026-12-01", 50_00, 9, 10, cartao)
    fixas.salvar(con, "Luz", 30_00, 28, corrente, "Contas da casa", "2026-12", "2027-06")
    banco.lancar(con, "2026-12-29", "Loja", 7_00, "despesa", cartao)
    for filtro in ({}, {"conta_id": cartao}, {"origem": "parcela"}):
        linhas = apagar.proximos(con, "2026-12", hoje=HOJE, **filtro)
        assert [x["mes"] for x in linhas] == [banco.somar_meses("2026-12", i) for i in range(12)]
        for x in linhas:
            assert (x["total"], x["pago"], x["falta"]) == _resumo(_mes(con, x["mes"], **filtro))
    assert len(apagar.proximos(con, "2026-12", 3)) == 3


# ---------------------------------------------------------------- dívida total
def test_divida_total_conta_uma_vez(con, corrente, cartao):
    dividas.salvar(con, "Carro", "2026-11-01", 100_00, 6, 10, corrente, pagas_inicio=1)
    did = dividas.salvar(con, "Geladeira", "2027-01-01", 50_00, 4, 10, cartao)
    banco.lancar(con, "2026-12-10", "Geladeira 1/4", 50_00, "despesa", cartao, divida_id=did, ref_mes="2027-01")
    banco.lancar(con, "2026-12-10", "Loja", 7_00, "despesa", cartao)
    esperado = {"parcelas": 500_00 + 150_00, "cartoes": 57_00, "total": 707_00}
    assert apagar.divida_total(con) == esperado
    fixas.salvar(con, "Luz", 30_00, 28, corrente, "Contas da casa", "2026-12")
    assert apagar.divida_total(con) == esperado        # conta fixa futura não é dívida
    # e bate com a soma do que falta em todos os meses
    meses = [banco.somar_meses("2026-10", i) for i in range(12)]
    falta = sum(i["falta"] for m in meses for i in _mes(con, m)["itens"] if i["origem"] != "fixa")
    assert falta == 707_00
    _pagar_fatura(con, cartao, "2027-01", 57_00, corrente)
    assert apagar.divida_total(con) == {"parcelas": 650_00, "cartoes": 0, "total": 650_00}


def test_sem_nada_cadastrado(con):
    assert apagar.do_mes(con, "2026-12") == {"itens": [], "atrasadas": [], "total": 0, "pago": 0, "falta": 0}
    assert apagar.divida_total(con) == {"parcelas": 0, "cartoes": 0, "total": 0}


# ---------------------------------------------------------------- banco
def test_banco_antigo_ganha_colunas_sem_perder_dado(tmp_path):
    caminho = tmp_path / "antigo.db"
    velho = sqlite3.connect(caminho)
    velho.executescript(SQL_ANTIGO)
    velho.execute("INSERT INTO fin_contas (id, nome, tipo, saldo_inicial) VALUES (1, 'Banco A', 'corrente', 500)")
    velho.execute("INSERT INTO fin_dividas (id, descricao, data_inicio, valor_parcela, qtd_parcelas, conta_id) "
                  "VALUES (1, 'Carro', '2026-11-01', 1000, 3, 1)")
    velho.execute("INSERT INTO fin_lancamentos (id, data, descricao, valor, tipo, conta_id, divida_id, "
                  "chave_importacao) VALUES (1, '2026-11-10', 'Carro (parcela 1/3)', 1000, 'despesa', 1, 1, 'k')")
    velho.commit()
    tabelas = ("fin_contas", "fin_dividas", "fin_lancamentos")
    antes = {t: velho.execute(f"SELECT * FROM {t}").fetchall() for t in tabelas}
    velho.close()

    con = banco.abrir(caminho)
    banco.criar_tabelas(con)                           # rodar de novo não pode dar erro
    for t in tabelas:
        agora = [tuple(r) for r in con.execute(f"SELECT * FROM {t}")]
        assert [r[:len(a)] for r, a in zip(agora, antes[t])] == antes[t] and len(agora) == len(antes[t])
        assert all(v is None for r, a in zip(agora, antes[t]) for v in r[len(a):])
    assert {"dia_fechamento", "dia_vencimento", "fatura_desde"} <= set(dict(con.execute(
        "SELECT * FROM fin_contas").fetchone()))
    assert {"fixa_id", "ref_mes"} <= set(banco.lancamento(con, 1))
    r = apagar.do_mes(con, "2026-12", hoje=HOJE)
    assert (r["falta"], r["atrasadas"]) == (1000, [])
    con.close()


def test_editar_conta_sem_falar_dos_dias_nao_apaga_a_configuracao(con, cartao):
    banco.salvar_conta(con, "Cartão novo", "cartao", 0, cartao)
    c = banco.conta(con, cartao)
    assert (c["nome"], c["dia_fechamento"], c["dia_vencimento"], c["fatura_desde"]) == ("Cartão novo", 28, 5, "2026-12")


@pytest.mark.parametrize("config", [{"dia_fechamento": 0}, {"dia_vencimento": 32}, {"fatura_desde": "12/2026"}])
def test_configuracao_de_cartao_invalida(con, config):
    with pytest.raises(ValueError):
        banco.salvar_conta(con, "X", "cartao", 0, **config)


def test_dias_do_cartao_exigem_o_mes_inicial(con, cartao):
    with pytest.raises(ValueError, match="mês"):
        banco.salvar_conta(con, "X", "cartao", 0, **CARTAO)
    assert "X" not in [c["nome"] for c in banco.contas(con)]
    sem = banco.salvar_conta(con, "Sem", "cartao", 0)
    with pytest.raises(ValueError, match="mês"):
        banco.salvar_conta(con, "Sem", "cartao", 0, sem, dia_vencimento=5)
    banco.salvar_conta(con, "Cartão", "cartao", 0, cartao, dia_vencimento=8)   # o mês já estava gravado
    assert banco.conta(con, cartao)["dia_vencimento"] == 8
