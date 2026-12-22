"""Pagar e desfazer: parcela, conta fixa e fatura, sem contar duas vezes e sem deixar resto."""

import random
import threading
from datetime import date

import pytest

from cerebro.financas import apagar, banco, dividas, fixas, resumo
from cerebro.telegram import cmd_financas as tg
from comum.dinheiro import brl

HOJE = date(2026, 12, 22)
CARTAO = dict(dia_fechamento=28, dia_vencimento=5)


@pytest.fixture
def caminho(tmp_path, monkeypatch):
    monkeypatch.setattr(banco, "hoje", lambda: HOJE)
    return tmp_path / "p.db"


@pytest.fixture
def con(caminho):
    c = banco.abrir(caminho)
    yield c
    c.close()


@pytest.fixture
def corrente(con):
    return banco.achar_conta(con, "bradesco")["id"]


@pytest.fixture
def cartao(con):
    return banco.salvar_conta(con, "Cartão", "cartao", 0, fatura_desde="2026-12", **CARTAO)


@pytest.fixture
def fatura(con, cartao):
    """Fatura de janeiro: compra de 100,00 e uma parcela de 528,00 ainda sem despesa."""
    banco.lancar(con, "2026-12-10", "Loja", 100_00, "despesa", cartao)
    dividas.salvar(con, "Geladeira", "2027-01-01", 528_00, 6, 5, cartao)
    return f"fatura:{cartao}:2027-01"


def _item(con, item_id):
    return next(i for i in apagar.do_mes(con, item_id[-7:])["itens"] if i["id"] == item_id)


def _saldo(con, conta_id):
    return next(c["saldo"] for c in banco.contas(con) if c["id"] == conta_id)


def _foto(con):
    """Tudo o que está gravado: serve para provar que o desfazer volta ao ponto de partida."""
    return {t: [tuple(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY 1, 2")]
            for t in ("fin_lancamentos", "fin_pagamentos", "fin_pagamento_criados")}


def _lanc_do_pagamento(con, pid):
    return banco.lancamento(con, con.execute(
        "SELECT lancamento_id FROM fin_pagamentos WHERE id = ?", (pid,)).fetchone()[0])


def _transferir(con, de, para, valor, data="2026-12-22", **k):
    return banco.lancar(con, data, "", valor, "transferencia", de, conta_destino_id=para, **k)


# ---------------------------------------------------------------- fatura
def test_pagar_fatura_nao_vira_gasto_de_novo(con, corrente, cartao, fatura):
    pid = apagar.pagar(con, fatura)
    assert banco.totais_mes(con, "2026-12")["despesas"] == 100_00 + 528_00
    assert (_saldo(con, cartao), _saldo(con, corrente)) == (0, -628_00)
    item = _item(con, fatura)
    assert (item["valor"], item["pago"], item["falta"], item["situacao"]) == (628_00, 628_00, 0, "paga")
    assert dividas.obter(con, 1)["pagas"] == 1
    assert apagar.divida_total(con) == {"parcelas": 5 * 528_00, "cartoes": 0, "total": 5 * 528_00}
    lanc = _lanc_do_pagamento(con, pid)
    assert (lanc["tipo"], lanc["valor"], lanc["conta_id"], lanc["conta_destino_id"], lanc["ref_mes"]) == \
        ("transferencia", 628_00, corrente, cartao, "2027-01")


def test_parcela_da_fatura_fica_dentro_do_periodo_das_compras(con, corrente, cartao, fatura):
    apagar.pagar(con, fatura, data="2027-01-05")
    parcela = next(dict(r) for r in con.execute("SELECT * FROM fin_lancamentos WHERE divida_id = 1"))
    assert (parcela["data"], parcela["ref_mes"], parcela["conta_id"]) == ("2026-12-27", "2027-01", cartao)
    assert parcela["categoria"] == "Dívidas e parcelas"


def test_parcela_ja_lancada_nao_e_criada_de_novo(con, corrente, cartao, fatura):
    banco.lancar(con, "2026-12-12", "Geladeira 1/6", 528_00, "despesa", cartao, divida_id=1, ref_mes="2027-01")
    apagar.pagar(con, fatura)
    assert con.execute("SELECT COUNT(*) FROM fin_lancamentos").fetchone()[0] == 3
    assert _saldo(con, cartao) == 0


def test_compra_nova_em_fatura_paga_reabre_a_diferenca(con, corrente, cartao, fatura):
    primeiro = apagar.pagar(con, fatura)
    banco.lancar(con, "2026-12-15", "Outra", 40_00, "despesa", cartao)
    assert _item(con, fatura)["falta"] == 40_00
    segundo = apagar.pagar(con, fatura)
    assert _lanc_do_pagamento(con, segundo)["valor"] == 40_00
    assert (_item(con, fatura)["falta"], _saldo(con, cartao)) == (0, 0)
    apagar.desfazer(con, primeiro)                     # o segundo pagamento continua valendo
    assert (_item(con, fatura)["pago"], _item(con, fatura)["falta"]) == (40_00, 628_00)


def test_fatura_nao_se_paga_com_cartao(con, cartao, fatura):
    outro = banco.salvar_conta(con, "Outro", "cartao", 0)
    for conta_id in (cartao, outro):
        with pytest.raises(ValueError, match="corrente ou carteira"):
            apagar.pagar(con, fatura, conta_id=conta_id)


# ---------------------------------------------------------------- parcela e conta fixa
def test_pagar_parcela(con, corrente):
    itau = banco.achar_conta(con, "itau")["id"]
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, corrente)
    pid = apagar.pagar(con, f"parcela:{did}:2026-12", conta_id=itau, data="2026-12-20")
    lanc = _lanc_do_pagamento(con, pid)
    assert (lanc["tipo"], lanc["valor"], lanc["data"], lanc["conta_id"], lanc["divida_id"], lanc["ref_mes"]) == \
        ("despesa", 100_00, "2026-12-20", itau, did, "2026-12")
    assert _item(con, f"parcela:{did}:2026-12")["situacao"] == "paga"


def test_pagar_conta_fixa_usa_o_valor_do_mes(con, corrente):
    fid = fixas.salvar(con, "Luz", 188_00, 20, corrente, "Contas da casa", "2026-12")
    fixas.valor_do_mes(con, fid, "2027-01", 250_00)
    lanc = _lanc_do_pagamento(con, apagar.pagar(con, f"fixa:{fid}:2027-01"))
    assert (lanc["valor"], lanc["fixa_id"], lanc["ref_mes"], lanc["categoria"], lanc["data"]) == \
        (250_00, fid, "2027-01", "Contas da casa", "2026-12-22")
    assert _item(con, f"fixa:{fid}:2027-01")["falta"] == 0
    assert _item(con, f"fixa:{fid}:2026-12")["falta"] == 188_00


def test_conta_fixa_paga_com_cartao_vai_para_a_fatura(con, cartao):
    fid = fixas.salvar(con, "Luz", 188_00, 20, cartao, "Contas da casa", "2026-12")
    apagar.pagar(con, f"fixa:{fid}:2026-12")
    assert apagar.do_mes(con, "2026-12")["itens"] == []
    assert _item(con, f"fatura:{cartao}:2027-01")["falta"] == 188_00
    with pytest.raises(ValueError, match="já .*fatura"):
        apagar.pagar(con, f"fixa:{fid}:2026-12")


def test_parcela_do_cartao_so_se_paga_pela_fatura(con, corrente, cartao, fatura):
    with pytest.raises(ValueError, match="fatura"):
        apagar.pagar(con, "parcela:1:2027-01")
    with pytest.raises(ValueError, match="fatura"):
        dividas.pagar(con, 1)
    with pytest.raises(ValueError, match="fatura"):
        dividas.pagar(con, 1, conta_id=corrente)
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, corrente)
    with pytest.raises(ValueError, match="corrente ou carteira"):
        apagar.pagar(con, f"parcela:{did}:2026-12", conta_id=cartao)


def test_parcela_de_cartao_sem_fatura_sai_da_conta_padrao(con, corrente):
    """Cartão ainda sem os dias: a parcela é um item próprio e o dinheiro sai da conta corrente."""
    sem_dias = banco.salvar_conta(con, "Sem dias", "cartao", 0)
    did = dividas.salvar(con, "Sofá", "2026-12-01", 100_00, 2, 10, sem_dias)
    lanc = _lanc_do_pagamento(con, apagar.pagar(con, f"parcela:{did}:2026-12"))
    assert lanc["conta_id"] == corrente
    assert apagar.divida_total(con)["total"] == 100_00


# ---------------------------------------------------------------- erros
def test_pagar_duas_vezes_da_erro(con, corrente, fatura):
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, corrente)
    fid = fixas.salvar(con, "Luz", 30_00, 20, corrente, "Contas da casa", "2026-12")
    for item_id in (fatura, f"parcela:{did}:2026-12", f"fixa:{fid}:2026-12"):
        apagar.pagar(con, item_id)
        antes = _foto(con)
        with pytest.raises(ValueError, match="já está paga"):
            apagar.pagar(con, item_id)
        assert _foto(con) == antes


def test_parcela_fora_de_ordem_da_erro(con, corrente):
    did = dividas.salvar(con, "Carro", "2026-11-01", 100_00, 3, 10, corrente)
    with pytest.raises(ValueError, match="11/2026"):
        apagar.pagar(con, f"parcela:{did}:2026-12")
    apagar.pagar(con, f"parcela:{did}:2026-11")
    apagar.pagar(con, f"parcela:{did}:2026-12")
    assert dividas.obter(con, did)["pagas"] == 2


@pytest.mark.parametrize("item_id", ["", None, "lixo", "parcela:1", "outra:1:2026-12", "parcela:x:2026-12",
                                     "fixa:1:2026-13", "parcela:99:2026-12", "fatura:1:2026-12"])
def test_item_que_nao_existe(con, item_id):
    with pytest.raises(ValueError):
        apagar.pagar(con, item_id)
    assert _foto(con)["fin_lancamentos"] == []


def test_erro_no_meio_nao_deixa_nada_gravado(con, fatura, monkeypatch):
    antes = _foto(con)
    original = banco.lancar

    def falha_na_parcela(*a, **k):
        if k.get("divida_id"):
            raise RuntimeError("caiu")
        return original(*a, **k)
    monkeypatch.setattr(banco, "lancar", falha_na_parcela)
    with pytest.raises(RuntimeError):
        apagar.pagar(con, fatura)
    con.commit()
    assert _foto(con) == antes


def test_dois_cliques_juntos_pagam_uma_vez(con, caminho, fatura):
    erros, largada = [], threading.Barrier(2)

    def clicar():
        with banco.sessao(caminho) as c:
            largada.wait()
            try:
                apagar.pagar(c, fatura)
            except ValueError as e:
                erros.append(str(e))
    linhas = [threading.Thread(target=clicar) for _ in range(2)]
    for t in linhas:
        t.start()
    for t in linhas:
        t.join()
    assert len(erros) == 1
    assert con.execute("SELECT COUNT(*) FROM fin_pagamentos").fetchone()[0] == 1


# ---------------------------------------------------------------- desfazer
def test_desfazer_remove_so_o_que_criou(con, corrente, cartao, fatura):
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, corrente)
    fid = fixas.salvar(con, "Luz", 30_00, 20, corrente, "Contas da casa", "2026-12")
    antes = _foto(con)
    for item_id in (fatura, f"parcela:{did}:2026-12", f"fixa:{fid}:2026-12"):
        pid = apagar.pagar(con, item_id)
        assert _foto(con) != antes
        apagar.desfazer(con, pid)
        assert _foto(con) == antes
    with pytest.raises(ValueError):
        apagar.desfazer(con, 99)


@pytest.mark.parametrize("tipo", ["transferencia", "despesa"])
def test_excluir_lancamento_desfaz_pagamento(con, fatura, tipo):
    """Apagar a transferência, ou a parcela que o pagamento criou, desfaz tudo."""
    antes = _foto(con)
    apagar.pagar(con, fatura)
    lid = con.execute("SELECT l.id FROM fin_pagamento_criados c JOIN fin_lancamentos l "
                      "ON l.id = c.lancamento_id WHERE l.tipo = ?", (tipo,)).fetchone()[0]
    assert banco.excluir(con, lid)["id"] == lid
    assert _foto(con) == antes


# ---------------------------------------------------------------- transferência digitada à mão
def test_transferencia_a_mao_paga_a_fatura_mais_antiga(con, corrente, cartao, fatura):
    banco.lancar(con, "2026-11-10", "Antiga", 50_00, "despesa", cartao)       # fatura de dezembro
    dezembro = f"fatura:{cartao}:2026-12"
    _transferir(con, corrente, cartao, 30_00)
    assert (_item(con, dezembro)["falta"], _item(con, fatura)["falta"]) == (20_00, 628_00)
    _transferir(con, corrente, cartao, 20_00, origem="telegram")
    assert _item(con, dezembro)["situacao"] == "paga"
    _transferir(con, corrente, cartao, 100_00)
    assert _item(con, fatura)["falta"] == 528_00


def test_transferencia_a_mao_que_quita_lanca_as_parcelas(con, corrente, cartao, fatura):
    antes = _foto(con)
    _transferir(con, corrente, cartao, 100_00)
    assert dividas.obter(con, 1)["pagas"] == 0         # pagou só uma parte
    lid = _transferir(con, corrente, cartao, 528_00)
    assert (dividas.obter(con, 1)["pagas"], _saldo(con, cartao)) == (1, 0)
    banco.excluir(con, lid)
    assert (dividas.obter(con, 1)["pagas"], _item(con, fatura)["falta"]) == (0, 528_00)
    banco.excluir(con, 2)
    assert _foto(con) == antes


@pytest.mark.parametrize("como", ["desfazer", "excluir a parcela"])
def test_dinheiro_que_ficou_no_cartao_continua_pagando(con, corrente, cartao, fatura, como):
    antes = _foto(con)
    lid = _transferir(con, corrente, cartao, 628_00)
    if como == "desfazer":
        apagar.desfazer(con, 1)
    else:
        banco.excluir(con, con.execute("SELECT id FROM fin_lancamentos WHERE divida_id = 1").fetchone()[0])
    assert banco.lancamento(con, lid)["valor"] == 628_00
    assert dividas.obter(con, 1)["pagas"] == 0
    assert _item(con, fatura)["situacao"] == "paga"
    with pytest.raises(ValueError, match="já está paga"):
        apagar.pagar(con, fatura)
    banco.excluir(con, lid)
    assert _item(con, fatura)["falta"] == 628_00
    assert _foto(con) == antes


def test_transferencia_antes_das_compras(con, corrente, cartao):
    _transferir(con, corrente, cartao, 500_00)
    banco.lancar(con, "2026-12-23", "Loja", 500_00, "despesa", cartao)
    item = _item(con, f"fatura:{cartao}:2027-01")
    assert (item["pago"], item["falta"]) == (500_00, 0)
    assert apagar.divida_total(con)["total"] == 0


def test_uma_transferencia_paga_varias_faturas_e_lanca_as_parcelas(con, corrente, cartao):
    banco.lancar(con, "2026-11-10", "Loja", 50_00, "despesa", cartao)
    dividas.salvar(con, "Sofá", "2027-01-01", 200_00, 3, 5, cartao)
    lid = _transferir(con, corrente, cartao, 450_00)
    assert [_item(con, f"fatura:{cartao}:{m}")["falta"] for m in ("2026-12", "2027-01", "2027-02", "2027-03")] == \
        [0, 0, 0, 200_00]
    # a sobra já paga fevereiro, mas o período dele só começa em 28/12: a parcela ainda não é lançada
    assert dividas.obter(con, 1)["pagas"] == 1
    linhas = apagar.proximos(con, "2026-12", 4)
    assert [x["falta"] for x in linhas] == [0, 0, 0, 200_00]
    banco.excluir(con, lid)
    assert (dividas.obter(con, 1)["pagas"], apagar.divida_total(con)["total"]) == (0, 650_00)
    assert _foto(con)["fin_pagamentos"] == []


def test_credito_de_estorno_passa_para_a_proxima(con, cartao):
    banco.lancar(con, "2026-12-10", "Devolução", 50_00, "receita", cartao)
    banco.lancar(con, "2026-12-29", "Loja", 80_00, "despesa", cartao)
    assert _item(con, f"fatura:{cartao}:2027-01")["valor"] == 0
    assert _item(con, f"fatura:{cartao}:2027-02")["falta"] == 30_00
    assert apagar.divida_total(con)["cartoes"] == 30_00


def test_transferencia_da_fatura_antes_do_mes_inicial_nao_conta(con, corrente, cartao):
    banco.lancar(con, "2026-11-10", "Loja", 100_00, "despesa", cartao)
    dezembro = f"fatura:{cartao}:2026-12"
    _transferir(con, corrente, cartao, 100_00, data="2026-11-05")      # vencimento de novembro
    assert _item(con, dezembro)["falta"] == 100_00
    _transferir(con, corrente, cartao, 30_00, data="2026-11-06")
    assert _item(con, dezembro)["falta"] == 70_00
    apagar.pagar(con, dezembro, data="2026-11-01")     # "Paguei" vale com qualquer data
    assert _item(con, dezembro)["falta"] == 0


def test_saldo_inicial_do_cartao(con, corrente):
    c = banco.salvar_conta(con, "Deve", "cartao", -70_00, fatura_desde="2026-12", **CARTAO)
    item = _item(con, f"fatura:{c}:2026-12")
    assert [(p["descricao"], p["valor"]) for p in item["partes"]] == [("Saldo anterior", 70_00)]
    assert apagar.divida_total(con) == {"parcelas": 0, "cartoes": 70_00, "total": 70_00}
    apagar.pagar(con, item["id"])
    assert (apagar.divida_total(con)["total"], _saldo(con, c)) == (0, 0)
    c = banco.salvar_conta(con, "Tem crédito", "cartao", 30_00, fatura_desde="2026-12", **CARTAO)
    banco.lancar(con, "2026-12-10", "Loja", 100_00, "despesa", c)
    assert _item(con, f"fatura:{c}:2027-01")["falta"] == 70_00


def _mudar_inicio(con, cartao, mes):
    c = banco.conta(con, cartao)
    banco.salvar_conta(con, c["nome"], "cartao", c["saldo_inicial"], cartao, fatura_desde=mes)


@pytest.mark.parametrize("data", ["2026-12-22", "2027-01-20"])
def test_pagamento_de_fatura_que_deixou_de_ser_controlada_nao_conta(con, corrente, cartao, data):
    banco.lancar(con, "2026-11-10", "Loja", 500_00, "despesa", cartao)
    apagar.pagar(con, f"fatura:{cartao}:2026-12", data=data)
    banco.lancar(con, "2026-12-29", "Outra", 500_00, "despesa", cartao)
    _mudar_inicio(con, cartao, "2027-02")
    assert _item(con, f"fatura:{cartao}:2027-02")["falta"] == 500_00
    assert apagar.divida_total(con)["total"] == 500_00


@pytest.mark.parametrize("inicial,compra,estorno,pago,esperado", [
    (-300_00, 50_00, 0, 350_00, 0), (-300_00, 50_00, 0, 100_00, 250_00), (-300_00, 50_00, 0, 0, 300_00),
    (-300_00, 0, 80_00, 0, 220_00), (-300_00, 0, 0, 400_00, 0)])
def test_saldo_anterior_e_so_o_que_ainda_devia(con, corrente, inicial, compra, estorno, pago, esperado):
    c = banco.salvar_conta(con, "C", "cartao", inicial, fatura_desde="2026-12", **CARTAO)
    for valor, tipo in ((compra, "despesa"), (estorno, "receita")):
        if valor:
            banco.lancar(con, "2026-10-10", "x", valor, tipo, c)
    if pago:
        _transferir(con, corrente, c, pago, data="2026-11-05")
    assert apagar.divida_total(con)["total"] == esperado
    assert apagar.do_mes(con, "2026-12")["falta"] == esperado


@pytest.mark.parametrize("compra,pago,falta", [(80_00, 0, 80_00), (130_00, 0, 100_00), (80_00, 80_00, 0), (0, 50_00, 0)])
def test_saldo_inicial_positivo_ja_gasto_nao_vira_credito(con, corrente, compra, pago, falta):
    c = banco.salvar_conta(con, "C", "cartao", 100_00, fatura_desde="2026-12", **CARTAO)
    if compra:
        banco.lancar(con, "2026-10-10", "x", compra, "despesa", c)
    if pago:
        _transferir(con, corrente, c, pago, data="2026-11-05")
    banco.lancar(con, "2026-12-10", "Loja", 100_00, "despesa", c)
    assert _item(con, f"fatura:{c}:2027-01")["falta"] == falta


def test_dinheiro_que_sai_do_cartao_entra_na_fatura(con, corrente, cartao):
    outro = banco.salvar_conta(con, "Outro", "cartao", 0, fatura_desde="2026-12", **CARTAO)
    banco.lancar(con, "2026-12-10", "Loja", 70_00, "despesa", outro)
    lid = _transferir(con, cartao, corrente, 200_00, data="2026-12-10")
    _transferir(con, cartao, outro, 70_00, data="2026-12-29")
    item = _item(con, f"fatura:{cartao}:2027-01")
    assert [(p["tipo"], p["descricao"], p["valor"], p["lancamento_id"]) for p in item["partes"]] == \
        [("transferencia", "Transferência para Bradesco", 200_00, lid)]
    assert _item(con, f"fatura:{cartao}:2027-02")["falta"] == 70_00
    assert _item(con, f"fatura:{outro}:2027-01")["falta"] == 0
    assert apagar.divida_total(con)["cartoes"] == 270_00
    assert banco.totais_mes(con, "2026-12")["despesas"] == 70_00
    apagar.pagar(con, item["id"])
    assert _item(con, item["id"])["falta"] == 0


def test_sobra_nao_lanca_parcela_de_periodo_futuro(con, corrente, cartao):
    dividas.salvar(con, "Sofá", "2027-01-01", 100_00, 4, 5, cartao)
    _transferir(con, corrente, cartao, 1000_00, data="2026-12-27")
    assert dividas.obter(con, 1)["pagas"] == 1
    _transferir(con, corrente, cartao, 1_00, data="2026-12-28")        # começou o período de fevereiro
    assert dividas.obter(con, 1)["pagas"] == 2
    assert apagar.divida_total(con)["total"] == 0


def test_transferencia_importada_tambem_paga(con, corrente, cartao):
    banco.lancar(con, "2026-12-10", "Loja", 100_00, "despesa", cartao)
    _transferir(con, corrente, cartao, 100_00, origem="importacao")
    assert _item(con, f"fatura:{cartao}:2027-01")["falta"] == 0
    assert _foto(con)["fin_pagamentos"] == []


def test_paguei_comeca_pela_fatura_mais_antiga(con, corrente, cartao, fatura):
    banco.lancar(con, "2026-11-10", "Antiga", 50_00, "despesa", cartao)
    with pytest.raises(ValueError, match="12/2026"):
        apagar.pagar(con, fatura)
    apagar.pagar(con, f"fatura:{cartao}:2026-12")
    apagar.pagar(con, fatura)
    assert _saldo(con, cartao) == 0


# ---------------------------------------------------------------- contas inativas e cartão sem fatura
def test_conta_inativa_nao_paga(con, corrente):
    itau = banco.achar_conta(con, "itau")["id"]
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, itau)
    fid = fixas.salvar(con, "Luz", 30_00, 20, itau, "Contas da casa", "2026-12")
    banco.salvar_conta(con, "Itaú", "corrente", 0, itau, ativa=False)
    for item_id in (f"parcela:{did}:2026-12", f"fixa:{fid}:2026-12"):
        with pytest.raises(ValueError, match="inativa"):
            apagar.pagar(con, item_id, conta_id=itau)
        assert _lanc_do_pagamento(con, apagar.pagar(con, item_id))["conta_id"] == corrente


def test_dividas_pagar_so_recusa_parcela_que_esta_na_fatura(con, corrente, cartao):
    sem_dias = banco.salvar_conta(con, "Sem dias", "cartao", 0)
    livre = dividas.salvar(con, "Sofá", "2026-12-01", 100_00, 2, 10, sem_dias)
    assert dividas.pagar(con, livre)[1]["pagas"] == 1
    did = dividas.salvar(con, "TV", "2026-11-01", 100_00, 3, 10, cartao)       # novembro: antes da fatura
    lid, d = dividas.pagar(con, did)
    assert (banco.lancamento(con, lid)["ref_mes"], d["pagas"]) == ("2026-11", 1)
    with pytest.raises(ValueError, match="fatura"):
        dividas.pagar(con, did)


# ---------------------------------------------------------------- pagamento_id
def test_item_traz_o_pagamento_para_desfazer(con, corrente, cartao, fatura):
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, corrente)
    fid = fixas.salvar(con, "Luz", 30_00, 20, corrente, "Contas da casa", "2026-12")
    for item_id in (fatura, f"parcela:{did}:2026-12", f"fixa:{fid}:2026-12"):
        assert _item(con, item_id)["pagamento_id"] is None
        pid = apagar.pagar(con, item_id)
        assert _item(con, item_id)["pagamento_id"] == pid
    banco.lancar(con, "2026-12-15", "Outra", 40_00, "despesa", cartao)
    assert _item(con, fatura)["pagamento_id"] == 1
    segundo = apagar.pagar(con, fatura)
    assert _item(con, fatura)["pagamento_id"] == segundo
    banco.lancar(con, "2027-01-10", "velho", 100_00, "despesa", corrente, divida_id=did)
    assert _item(con, f"parcela:{did}:2027-01")["pagamento_id"] is None


def test_pagamento_digitado_nao_tem_id_para_desfazer(con, corrente, cartao, fatura):
    """Desfazer não reabriria a fatura: o dinheiro está no cartão. O caminho é apagar a transferência."""
    _transferir(con, corrente, cartao, 628_00)
    assert _item(con, fatura)["pagamento_id"] is None


def test_id_de_divida_reaproveitado_nao_herda_pagamento(con, corrente):
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, corrente)
    lid = _lanc_do_pagamento(con, apagar.pagar(con, f"parcela:{did}:2026-12"))["id"]
    dividas.excluir(con, did)
    assert (_foto(con)["fin_pagamentos"], banco.lancamento(con, lid)["valor"]) == ([], 100_00)
    assert dividas.salvar(con, "Moto", "2026-12-01", 100_00, 3, 10, corrente) == did
    assert _item(con, f"parcela:{did}:2026-12")["pagamento_id"] is None


def test_parcela_criada_nao_fica_antes_do_periodo(con, corrente, cartao):
    dividas.salvar(con, "Sofá", "2027-03-01", 200_00, 1, 5, cartao)
    apagar.pagar(con, f"fatura:{cartao}:2027-03")      # paga em 22/12, período de 28/01 a 27/02
    assert con.execute("SELECT data FROM fin_lancamentos WHERE divida_id = 1").fetchone()[0] == "2027-01-28"


# ---------------------------------------------------------------- muitas ações em ordem qualquer
def _deve_por_fora(con, cartao):
    """A mesma conta feita de outro jeito, só para o cartão que fecha dia 28 e vence dia 5."""
    c = banco.conta(con, cartao)
    desde = c["fatura_desde"]
    pago_ate = banco.somar_meses(desde, -1) + "-05"
    do_paguei = {x["lancamento_id"]: x["mes"] for x in con.execute(
        "SELECT p.* FROM fin_pagamentos p JOIN fin_pagamento_criados k "
        "ON k.pagamento_id = p.id AND k.lancamento_id = p.lancamento_id")}
    antes, depois, lancadas = c["saldo_inicial"], 0, set()
    for x in con.execute("SELECT * FROM fin_lancamentos"):
        if x["divida_id"]:
            lancadas.add((x["divida_id"], x["ref_mes"]))
        if x["conta_destino_id"] == cartao:
            conta = do_paguei[x["id"]] >= desde if x["id"] in do_paguei else x["data"] > pago_ate
            sinal = 1
        elif x["conta_id"] == cartao:
            mes = x["ref_mes"] or banco.somar_meses(x["data"][:7], 2 if int(x["data"][8:]) >= 28 else 1)
            conta, sinal = mes >= desde, 1 if x["tipo"] == "receita" else -1
        else:
            continue
        if conta:
            depois += sinal * x["valor"]
        else:
            antes += sinal * x["valor"]
    inicial = c["saldo_inicial"]
    depois += max(inicial, min(antes, 0)) if inicial < 0 else min(inicial, max(antes, 0))
    soltas = 0
    for d in con.execute("SELECT * FROM fin_dividas"):
        for n in range(d["qtd_parcelas"]):
            mes = banco.somar_meses(d["data_inicio"][:7], n)
            if (d["id"], mes) in lancadas:
                continue
            if mes >= desde:
                depois -= d["valor_parcela"]
            else:
                soltas += d["valor_parcela"]
    return max(0, -depois) + soltas


@pytest.mark.parametrize("semente", range(12))
def test_ordem_qualquer_a_conta_sempre_fecha(con, corrente, semente):
    """O que falta é sempre igual à conta feita por fora, e desfazer sempre volta ao ponto de partida."""
    r = random.Random(semente)
    cartao = banco.salvar_conta(con, "Cartão", "cartao", r.choice([0, 0, 90_00, -90_00]),
                                fatura_desde="2026-12", **CARTAO)
    dividas.salvar(con, "Sofá", "2026-12-01", 60_00, 4, 5, cartao)
    dividas.salvar(con, "TV", "2027-02-01", 45_00, 3, 5, cartao)
    dia = lambda: date.fromordinal(date(2026, 10, 10).toordinal() + r.randrange(137)).isoformat()
    feitos = set()

    def aberta():
        meses = [x["mes"] for x in apagar.proximos(con, "2026-12", 8, conta_id=cartao, origem="fatura")
                 if apagar.do_mes(con, x["mes"], conta_id=cartao, origem="fatura")["itens"]
                 and _item(con, f"fatura:{cartao}:{x['mes']}")["falta"]]
        return f"fatura:{cartao}:{meses[0]}" if meses else None

    for _ in range(45):
        acao = r.choice(["compra", "compra", "estorno", "transferir", "transferir", "paguei", "paguei",
                         "desfazer", "excluir", "editar", "saque", "mudar inicio"])
        lids = [x[0] for x in con.execute("SELECT id FROM fin_lancamentos")]
        pids = [x[0] for x in con.execute("SELECT id FROM fin_pagamentos")]
        if acao in ("compra", "estorno"):
            banco.lancar(con, dia(), "x", r.randrange(1, 150_00), "despesa" if acao == "compra" else "receita", cartao)
        elif acao == "transferir":
            antes = _foto(con)
            lid = _transferir(con, corrente, cartao, r.randrange(1, 300_00), data=dia())
            banco.excluir(con, lid)
            assert _foto(con) == antes
            _transferir(con, corrente, cartao, r.randrange(1, 300_00), data=dia())
        elif acao == "paguei" and aberta():
            antes, item_id = _foto(con), aberta()
            apagar.desfazer(con, apagar.pagar(con, item_id, data=dia()))
            assert _foto(con) == antes
            pid = apagar.pagar(con, item_id)
            assert (_item(con, item_id)["falta"], _item(con, item_id)["pagamento_id"]) == (0, pid)
        elif acao == "saque":
            _transferir(con, cartao, corrente, r.randrange(1, 100_00), data=dia())
        elif acao == "mudar inicio":
            _mudar_inicio(con, cartao, r.choice(["2026-12", "2027-01", "2027-02"]))
        elif acao == "desfazer" and pids:
            apagar.desfazer(con, r.choice(pids))
        elif acao == "excluir" and lids:
            banco.excluir(con, r.choice(lids))
        elif acao == "editar" and lids:
            try:
                _editar(con, r.choice(lids), valor=r.randrange(1, 200_00), data=dia())
            except ValueError:
                pass
        feitos.add(acao)
        deve = _deve_por_fora(con, cartao)
        total = apagar.divida_total(con)
        assert total["total"] == total["cartoes"] + total["parcelas"] == deve
        # do_mes e proximos dizem o mesmo que a dívida total
        assert sum(x["falta"] for x in apagar.proximos(con, "2027-01", 11, hoje=date(2026, 1, 1))) + \
            apagar.do_mes(con, "2026-12", hoje=date(2026, 1, 1))["falta"] == deve
        criados = {x[0] for x in con.execute("SELECT lancamento_id FROM fin_pagamento_criados")}
        assert criados <= {x[0] for x in con.execute("SELECT id FROM fin_lancamentos")}
    assert len(feitos) >= 6


# ---------------------------------------------------------------- editar
def _editar(con, lid, **troca):
    atual = banco.lancamento(con, lid)
    novo = {k: atual[k] for k in ("data", "descricao", "valor", "tipo", "conta_id", "categoria",
                                  "conta_destino_id")}
    banco.editar(con, lid, **{**novo, **troca})


def test_editar_data_de_parcela_no_cartao_mantem_a_parcela(con, cartao, fatura):
    lid = banco.lancar(con, "2026-12-10", "Geladeira", 528_00, "despesa", cartao, divida_id=1, ref_mes="2027-01")
    _editar(con, lid, data="2026-12-29")
    assert _item(con, fatura)["valor"] == 628_00
    assert apagar.do_mes(con, "2027-02")["total"] == 528_00


@pytest.mark.parametrize("a_mao", [True, False])
def test_editar_pagamento_de_fatura(con, corrente, cartao, fatura, a_mao):
    if a_mao:
        lid = _transferir(con, corrente, cartao, 628_00)
    else:
        lid = _lanc_do_pagamento(con, apagar.pagar(con, fatura))["id"]
    nu = banco.achar_conta(con, "nubank")["id"]
    parcela = con.execute("SELECT id FROM fin_lancamentos WHERE divida_id = 1").fetchone()[0]
    for alvo, troca in ((lid, {"valor": 1_00}), (lid, {"conta_id": nu}), (lid, {"conta_destino_id": nu}),
                        (lid, {"tipo": "despesa"}), (parcela, {"valor": 1_00}), (parcela, {"conta_id": nu})):
        antes = _foto(con)
        with pytest.raises(ValueError, match="desfaça o pagamento"):
            _editar(con, alvo, **troca)
        assert _foto(con) == antes
    _editar(con, lid, descricao="Paguei o cartão", data="2026-12-21")
    _editar(con, parcela, categoria="Compras")
    assert banco.lancamento(con, lid)["descricao"] == "Paguei o cartão"
    assert banco.lancamento(con, parcela)["categoria"] == "Compras"
    assert _item(con, fatura)["situacao"] == "paga"


def test_editar_valor_da_parcela_paga_continua_valendo(con, corrente):
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, corrente)
    lid = _lanc_do_pagamento(con, apagar.pagar(con, f"parcela:{did}:2026-12"))["id"]
    _editar(con, lid, valor=103_00)                    # veio com juros
    item = _item(con, f"parcela:{did}:2026-12")
    assert (item["valor"], item["falta"]) == (103_00, 0)
    with pytest.raises(ValueError, match="desfaça o pagamento"):
        _editar(con, lid, tipo="receita")


def test_parcela_paga_nao_muda_para_o_cartao(con, corrente, cartao):
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, corrente)
    lid = _lanc_do_pagamento(con, apagar.pagar(con, f"parcela:{did}:2026-12"))["id"]
    with pytest.raises(ValueError, match="cartão"):
        _editar(con, lid, conta_id=cartao)
    _editar(con, lid, conta_id=banco.achar_conta(con, "itau")["id"])
    assert _item(con, f"parcela:{did}:2026-12")["situacao"] == "paga"


def test_editar_transferencia_digitada_recalcula(con, corrente, cartao, fatura):
    lid = _transferir(con, corrente, cartao, 100_00)
    _editar(con, lid, valor=628_00)
    assert (_item(con, fatura)["falta"], dividas.obter(con, 1)["pagas"]) == (0, 1)


@pytest.mark.parametrize("acao", ["lancar", "editar"])
def test_erro_ao_lancar_a_parcela_nao_deixa_a_transferencia(con, corrente, cartao, fatura, monkeypatch, acao):
    lid = banco.lancar(con, "2026-12-22", "x", 628_00, "despesa", corrente)
    antes = _foto(con)

    def cai(*a, **k):
        raise RuntimeError("caiu")
    monkeypatch.setattr(apagar, "registrar_transferencia", cai)
    with pytest.raises(RuntimeError):
        if acao == "lancar":
            _transferir(con, corrente, cartao, 628_00)
        else:
            _editar(con, lid, tipo="transferencia", conta_destino_id=cartao)
    con.commit()
    assert _foto(con) == antes


def test_corrigir_lancamento_para_transferencia_paga_a_fatura(con, corrente, cartao, fatura):
    lid = banco.lancar(con, "2026-12-22", "Pagamento do cartão", 628_00, "despesa", corrente)
    _editar(con, lid, tipo="transferencia", conta_destino_id=cartao)
    assert _item(con, fatura)["situacao"] == "paga"


# ---------------------------------------------------------------- resumo e Telegram
def test_cartao_fora_do_saldo(con, caminho, corrente, cartao, fatura):
    banco.lancar(con, "2026-12-01", "Salário", 1000_00, "receita", corrente)
    velha = banco.salvar_conta(con, "Velha", "corrente", 77_00)
    banco.salvar_conta(con, "Velha", "corrente", 77_00, velha, ativa=False)
    fixas.salvar(con, "Luz", 30_00, 28, corrente, "Contas da casa", "2026-12")
    assert resumo.patrimonio(con) == {"contas": 1000_00, "dividas": 100_00 + 6 * 528_00, "falta_mes": 30_00,
                                      "receitas_mes": 1000_00, "despesas_mes": 100_00}
    texto = tg.texto_saldo([], caminho)
    assert "Total: R$ 1.000,00" in texto and "Cartão: -R$ 100,00" in texto.replace("−", "-")


def test_resumo_le_o_banco_uma_vez(con, caminho, fatura, monkeypatch):
    leituras, original = [], apagar._carregar
    monkeypatch.setattr(apagar, "_carregar", lambda c: leituras.append(1) or original(c))
    resumo.patrimonio(con)
    assert len(leituras) == 1
    tg.texto_dividas([], caminho)
    assert len(leituras) == 2


def test_telegram_dividas_igual_ao_site(con, caminho, corrente, cartao):
    did = dividas.salvar(con, "Carro", "2026-11-01", 100_00, 6, 26, corrente)
    fixas.salvar(con, "Internet", 188_00, 28, corrente, "Contas da casa", "2026-12")
    banco.lancar(con, "2026-11-10", "Loja", 57_00, "despesa", cartao)
    texto = tg.texto_dividas([], caminho)
    r = apagar.do_mes(con, "2026-12")
    assert r["falta"] == 2 * 100_00 + 188_00 + 57_00
    assert brl(r["falta"]) in texto
    assert brl(apagar.divida_total(con)["total"]) in texto
    for trecho in (f"#{did} Carro", "venceu 26/11/2026", "vence 26/12", "Internet", "vence 28/12",
                   "Fatura Cartão", brl(57_00), brl(188_00)):
        assert trecho in texto, trecho


def test_telegram_dividas_do_cartao_e_so_conta_fixa(con, caminho, cartao, fatura):
    texto = tg.texto_dividas([], caminho)
    assert "#1 Geladeira" in texto and "na fatura" in texto
    r = tg.texto_pagar(["1"], caminho)
    assert "fatura" in r
    sem_dias = banco.salvar_conta(con, "Sem dias", "cartao", 0)
    did = dividas.salvar(con, "Sofá", "2026-12-01", 100_00, 2, 10, sem_dias)
    assert "na fatura do cartão Sem dias" not in tg.texto_dividas([], caminho)
    dividas.excluir(con, did)
    dividas.excluir(con, 1)
    banco.excluir(con, 1)
    assert "Nenhuma dívida" in tg.texto_dividas([], caminho)
    fixas.salvar(con, "Internet", 188_00, 28, None, "Contas da casa", "2026-12")
    assert "Internet" in tg.texto_dividas([], caminho)


def test_telegram_pagar_e_desfazer(con, caminho, corrente, cartao, fatura):
    did = dividas.salvar(con, "Carro", "2026-12-01", 100_00, 3, 10, corrente)
    antes = _foto(con)
    r = tg.texto_pagar([f"#{did}"], caminho)
    lid = con.execute("SELECT MAX(id) FROM fin_lancamentos").fetchone()[0]
    assert "parcela 1/3" in r and f"/desfazer {lid}" in r
    tg.texto_desfazer([str(lid)], caminho)
    assert _foto(con) == antes
    lid = _lanc_do_pagamento(con, apagar.pagar(con, fatura))["id"]
    assert "pagamento da fatura" in tg.texto_desfazer([str(lid)], caminho)
    assert _foto(con) == antes


def test_dividas_pagar_depois_de_desfazer_no_meio(con, corrente):
    """Desfeita a 1ª com a 2ª paga, a próxima a pagar é a 1ª, não a 3ª."""
    did = dividas.salvar(con, "Carro", "2026-11-01", 100_00, 3, 10, corrente)
    lid, _ = dividas.pagar(con, did)
    dividas.pagar(con, did)
    banco.excluir(con, lid)
    lid, _ = dividas.pagar(con, did)
    lanc = banco.lancamento(con, lid)
    assert (lanc["ref_mes"], "1/3" in lanc["descricao"]) == ("2026-11", True)


# ---------------------------------------------------------------- o que a tela precisa saber de cada item
def test_item_diz_o_que_pagar_antes(con, corrente, cartao):
    dividas.salvar(con, "Curso", "2026-11-01", 50_00, 6, 10, corrente)
    banco.lancar(con, "2026-11-20", "Loja", 30_00, "despesa", cartao)
    banco.lancar(con, "2026-12-20", "Loja", 40_00, "despesa", cartao)
    itens = {i["id"]: i for m in ("2026-11", "2026-12", "2027-01") for i in apagar.do_mes(con, m)["itens"]}
    assert itens["parcela:1:2026-11"]["pagar_antes"] is None
    assert "11/2026" in itens["parcela:1:2026-12"]["pagar_antes"]
    assert itens[f"fatura:{cartao}:2026-12"]["pagar_antes"] is None
    assert "12/2026" in itens[f"fatura:{cartao}:2027-01"]["pagar_antes"]
    # o texto é o mesmo da recusa, e some quando a anterior é paga
    with pytest.raises(ValueError) as e:
        apagar.pagar(con, "parcela:1:2026-12", corrente)
    assert str(e.value) == itens["parcela:1:2026-12"]["pagar_antes"]
    apagar.pagar(con, "parcela:1:2026-11", corrente)
    assert _item(con, "parcela:1:2026-12")["pagar_antes"] is None


def test_fatura_diz_qual_transferencia_pagou(con, corrente, cartao, fatura):
    dezembro = f"fatura:{cartao}:2026-12"
    banco.lancar(con, "2026-11-20", "Loja", 30_00, "despesa", cartao)
    t1 = _transferir(con, corrente, cartao, 20_00, data="2026-12-05")
    t2 = _transferir(con, corrente, cartao, 15_00, data="2026-12-06")
    assert [x["id"] for x in _item(con, dezembro)["pago_por"]] == [t1, t2]
    assert _item(con, dezembro)["pago_por"][0]["data"] == "2026-12-05"
    assert _item(con, dezembro)["pagamento_id"] is None
    assert [x["id"] for x in _item(con, fatura)["pago_por"]] == [t2]       # a sobra passa adiante
    banco.lancar(con, "2026-11-21", "Devolução", 30_00, "receita", cartao)
    assert _item(con, dezembro)["valor"] == 0 and _item(con, dezembro)["pago_por"] == []


def test_item_pago_traz_o_lancamento(con, corrente):
    dividas.salvar(con, "Curso", "2026-11-01", 50_00, 6, 10, corrente)
    fixas.salvar(con, "Luz", 80_00, 10, corrente, "Contas da casa", "2026-12")
    lid = banco.lancar(con, "2026-11-10", "velho", 50_00, "despesa", corrente, divida_id=1)
    pid = apagar.pagar(con, "fixa:1:2026-12")
    assert _item(con, "parcela:1:2026-11")["lancamento_id"] == lid
    assert _item(con, "parcela:1:2026-12")["lancamento_id"] is None
    assert _item(con, "fixa:1:2026-12")["lancamento_id"] == _lanc_do_pagamento(con, pid)["id"]


def test_desfazer_item_novo_antigo_e_de_transferencia(con, corrente, cartao, fatura):
    fixas.salvar(con, "Luz", 80_00, 10, corrente, "Contas da casa", "2026-12")
    dividas.salvar(con, "Curso", "2026-11-01", 50_00, 6, 10, corrente)
    antes = _foto(con)
    apagar.pagar(con, "fixa:1:2026-12")
    apagar.desfazer_item(con, "fixa:1:2026-12")
    apagar.pagar(con, fatura, corrente)
    apagar.desfazer_item(con, fatura)
    banco.lancar(con, "2026-11-10", "velho", 50_00, "despesa", corrente, divida_id=2)       # sem registro de pagamento
    apagar.desfazer_item(con, "parcela:2:2026-11")
    assert _foto(con) == antes
    with pytest.raises(ValueError, match="não está paga"):
        apagar.desfazer_item(con, "fixa:1:2026-12")
    _transferir(con, corrente, cartao, 628_00)
    with pytest.raises(ValueError, match="transferência"):
        apagar.desfazer_item(con, fatura)


def test_divida_de_cada_cartao_soma_o_total(con, corrente, cartao, fatura):
    outro = banco.salvar_conta(con, "Sem dias", "cartao", -20_00)
    por_cartao = apagar.divida_dos_cartoes(con)
    assert por_cartao == {cartao: 100_00, outro: 20_00}
    assert sum(por_cartao.values()) == apagar.divida_total(con)["cartoes"]


def test_limpar_os_dias_do_cartao(con, cartao):
    banco.salvar_conta(con, "Cartão", "cartao", 0, cartao)
    assert banco.conta(con, cartao)["dia_fechamento"] == 28                 # sem pedir, mantém
    banco.salvar_conta(con, "Cartão", "cartao", 0, cartao, limpar_fatura=True)
    c = banco.conta(con, cartao)
    assert (c["dia_fechamento"], c["dia_vencimento"], c["fatura_desde"]) == (None, None, None)
