"""Simulação de quitação: a conta da taxa, quitar ou antecipar, desfazer e os totais. Dados inventados."""

import sqlite3
from datetime import date

import pytest

from cerebro.financas import apagar, banco, conciliar, dividas, dividas_planilha, fixas, importar, quitacao, resumo
from cerebro.relatorios import pessoal
from cerebro.telegram import cmd_financas as tg, comandos
from comum.dinheiro import brl
from tests.test_apagar import SQL_ANTIGO

HOJE = date(2026, 12, 22)
TABELAS = ("fin_dividas", "fin_lancamentos", "fin_pagamentos", "fin_pagamento_criados", "fin_quitacoes")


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
    return banco.salvar_conta(con, "Cartão", "cartao", 0, dia_fechamento=28, dia_vencimento=5, fatura_desde="2026-12")


def _divida(con, conta_id, juros=("taxa", 1.78, None), nome="Consignado", inicio="2027-01-01", parcela=300_00, qtd=60,
            dia=10, pagas=0, divida_id=None):
    return quitacao.salvar_divida(con, juros, descricao=nome, data_inicio=inicio, valor_parcela=parcela, qtd_parcelas=qtd,
                                  dia_vencimento=dia, conta_id=conta_id, pagas_inicio=pagas, divida_id=divida_id)


def _foto(con):
    return {t: [tuple(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY 1, 2")] for t in TABELAS}


def _numeros(con):
    """Todos os lugares que falam de dívida ou de dinheiro."""
    return {"divida": apagar.divida_total(con), "patrimonio": resumo.patrimonio(con), "restante": dividas.total_restante(con),
            "meses": apagar.proximos(con, "2026-12", 70), "dividas": dividas.listar(con)}


# ---------------------------------------------------------------- a taxa
@pytest.mark.parametrize("qtd, parcela, pct", [(60, 300_00, 1.78), (36, 500_00, 2.95), (96, 187_50, 1.12)])
def test_taxa_das_referencias(qtd, parcela, pct):
    assert round(100 * quitacao.taxa_para(11_000_00, parcela, range(1, qtd + 1)), 2) == pct


def test_taxa_nos_limites():
    assert quitacao.taxa_para(3_000_00, 1_000_00, [1, 2, 3]) == 0
    with pytest.raises(ValueError, match="30% ao mês"):
        quitacao.taxa_para(1_000_00, 1_000_00, [1, 2, 3])


def test_emprestado_vira_taxa_e_acompanha_a_correcao_do_contrato(con, corrente):
    did = _divida(con, corrente, ("emprestado", 11_000_00, None))
    d = dividas.obter(con, did)
    assert round(100 * d["juros_mes"], 2) == 1.78 and d["juros_informado"] == 11_000_00
    _divida(con, corrente, ("emprestado", 11_000_00, None), parcela=500_00, qtd=36, divida_id=did)
    assert round(100 * dividas.obter(con, did)["juros_mes"], 2) == 2.95


def test_valor_do_banco_volta_igual_no_mesmo_dia(con, corrente):
    did = _divida(con, corrente, ("banco", 11_000_00, "2026-12-22"))
    s = quitacao.simular(con, dividas.obter(con, did))
    assert (s["valor"], s["economia"], s["faltava"], s["parcelas"]) == (11_000_00, 7_000_00, 18_000_00, 60)


def test_valor_do_banco_antigo_conta_a_parcela_paga_depois(con, corrente):
    """Viu o valor em 05/12, com 3 em aberto; pagou uma em 10/12 e só depois informou."""
    did = _divida(con, corrente, None, inicio="2026-12-01", qtd=3, parcela=1_000_00)
    dividas.pagar(con, did, "2026-12-10")
    _divida(con, corrente, ("banco", 2_900_00, "2026-12-05"), inicio="2026-12-01", qtd=3, parcela=1_000_00, divida_id=did)
    d = dividas.obter(con, did)
    vence = [5, 36, 67]                                 # dias de 05/12 a 10/12, 10/01 e 10/02
    assert sum(1_000_00 / (1 + d["juros_mes"]) ** (n / 30) for n in vence) == pytest.approx(2_900_00, abs=1)


def test_salvar_sem_mexer_no_valor_do_banco_nao_muda_a_taxa(con, corrente):
    """Aumentar "já estavam pagas" ou trocar o nome não refaz a conta de um valor visto há tempos."""
    juros = ("banco", 11_000_00, "2026-12-22")
    did = _divida(con, corrente, juros)
    antes = dividas.obter(con, did)["juros_mes"]
    _divida(con, corrente, juros, nome="Outro nome", pagas=10, divida_id=did)
    assert dividas.obter(con, did)["juros_mes"] == antes
    _divida(con, corrente, ("banco", 9_000_00, "2026-12-22"), pagas=10, divida_id=did)
    assert dividas.obter(con, did)["juros_mes"] != antes


@pytest.mark.parametrize("juros, diz", [
    (("taxa", -1, None), "negativa"), (("taxa", 30.5, None), "30% ao mês"), (("taxa", float("nan"), None), "juros"),
    (("emprestado", 18_000_01, None), "maior que a soma"), (("emprestado", 500_00, None), "30% ao mês"),
    (("banco", 18_000_01, "2026-12-22"), "maior que o que falta"), (("banco", 11_000_00, "2026-12-23"), "ainda não chegou"),
    (("outra", 1, None), "juros"), (("emprestado", 0, None), "maior que zero")])
def test_recusas_nao_gravam_nada(con, corrente, juros, diz):
    with pytest.raises(ValueError, match=diz):
        _divida(con, corrente, juros)
    assert dividas.listar(con) == []


def test_iguais_e_sem_juros(con, corrente):
    for juros in (("emprestado", 18_000_00, None), ("banco", 18_000_00, "2026-12-22"), ("taxa", 0, None)):
        d = dividas.obter(con, _divida(con, corrente, juros))
        s = quitacao.simular(con, d)
        assert (d["juros_mes"], s["valor"], s["economia"]) == (0, 18_000_00, 0)


# ---------------------------------------------------------------- simular
def test_simular_parcela_vencida_vale_o_valor_cheio(con, corrente):
    did = _divida(con, corrente, ("taxa", 10, None), inicio="2026-11-01", qtd=3, parcela=1_000_00, dia=21)
    s = quitacao.simular(con, dividas.obter(con, did))
    assert s["vencidas"] == 2                           # 21/11 e 21/12; falta 21/01, daqui a 30 dias
    assert s["valor"] == 2_000_00 + round(1_000_00 / 1.1)


def test_simular_as_ultimas_e_em_outra_data(con, corrente):
    d = dividas.obter(con, _divida(con, corrente, ("taxa", 10, None), qtd=4, parcela=1_000_00, dia=21))
    ultima = quitacao.simular(con, d, quantas=1)        # vence em 21/04/2027, daqui a 120 dias
    assert (ultima["valor"], ultima["parcelas"], ultima["maximo"]) == (round(1_000_00 / 1.1 ** 4), 1, 4)
    # em 20/02 já terá pago a de janeiro: sobram 21/02, 21/03 e 21/04
    s = quitacao.simular(con, d, em="2027-02-20")
    assert (s["pagas_ate_la"], s["maximo"], s["faltava"], s["vencidas"]) == (1, 3, 3_000_00, 0)
    assert s["valor"] == round(sum(1_000_00 / 1.1 ** (n / 30) for n in (1, 29, 60)))
    # fora do intervalo, vale a ponta mais próxima
    assert quitacao.simular(con, d, em="2020-01-01")["em"] == "2026-12-22"
    fim = quitacao.simular(con, d, em="2090-01-01", quantas=99)
    assert (fim["em"], fim["parcelas"], fim["valor"]) == ("2027-04-21", 1, 1_000_00)


def test_sem_juros_informados_nao_inventa_numero(con, corrente):
    d = dividas.obter(con, _divida(con, corrente, None))
    assert quitacao.simular(con, d) is None and d["juros_mes"] is None


# ---------------------------------------------------------------- quitar, antecipar e desfazer
def test_quitar_tudo_e_desfazer(con, corrente):
    did = _divida(con, corrente, inicio="2026-10-01", pagas=1)     # novembro e dezembro atrasadas
    dividas.pagar(con, did, "2026-12-01")
    foto, antes = _foto(con), _numeros(con)
    qid = quitacao.quitar(con, did, 58, "2026-12-22", corrente, 11_000_00)
    d = dividas.obter(con, did)
    assert (d["status"], d["restantes"], d["total_restante"], d["pagas"], d["antecipadas"]) == ("QUITADA", 0, 0, 2, 58)
    assert d["mes_final"] == "2026-12"
    assert apagar.divida_total(con)["total"] == 0 and dividas.total_restante(con) == 0
    assert all(m["falta"] == 0 for m in apagar.proximos(con, "2026-12", 70))
    p = resumo.patrimonio(con)
    assert p["contas"] == antes["patrimonio"]["contas"] - 11_000_00 and p["dividas"] == p["falta_mes"] == 0
    assert p["despesas_mes"] == antes["patrimonio"]["despesas_mes"] + 11_000_00
    r = pessoal.resumo(con, "2026-12-01", "2026-12-31")["resumo"]
    assert (r["divida"], r["falta"], r["gastou"]) == (0, 0, p["despesas_mes"])
    novos = [r for r in con.execute("SELECT * FROM fin_lancamentos WHERE origem = 'quitacao'")]
    assert [(r["valor"], r["tipo"], r["categoria"], r["divida_id"]) for r in novos] == [
        (11_000_00, "despesa", dividas.CATEGORIA, None)]
    assert d["quitacoes"][0]["faltava"] - d["quitacoes"][0]["valor"] == 58 * 300_00 - 11_000_00
    with pytest.raises(ValueError, match="já está quitada"):
        quitacao.quitar(con, did, 1, "2026-12-22", corrente, 1_00)
    quitacao.desfazer(con, did, qid)
    assert _foto(con) == foto and _numeros(con) == antes


def test_antecipar_as_ultimas_encurta_a_divida(con, corrente):
    did = _divida(con, corrente)
    foto, antes = _foto(con), _numeros(con)
    um = quitacao.quitar(con, did, 10, "2026-12-20", corrente, 1_200_00)
    d = dividas.obter(con, did)
    assert (d["restantes"], d["mes_final"], d["proxima_mes"]) == (50, "2031-02", "2027-01")
    assert apagar.divida_total(con)["parcelas"] == 50 * 300_00 == d["total_restante"]
    itens = lambda mes: [i["id"] for i in apagar.do_mes(con, mes)["itens"]]  # noqa: E731
    assert itens("2031-02") and not itens("2031-03") and itens("2027-01")
    dois = quitacao.quitar(con, did, 5, "2026-12-21", corrente, 700_00)
    assert dividas.obter(con, did)["mes_final"] == "2030-09"
    # as outras seguem sendo pagas uma a uma, da mais antiga
    dividas.pagar(con, did)
    assert dividas.obter(con, did)["pagas"] == 1 and dividas.obter(con, did)["restantes"] == 44
    apagar.desfazer_item(con, f"parcela:{did}:2027-01")
    quitacao.desfazer(con, did, um)                     # fora de ordem também volta
    assert dividas.obter(con, did)["restantes"] == 55
    quitacao.desfazer(con, did, dois)
    assert _foto(con) == foto and _numeros(con) == antes


def test_desfazer_uma_parcela_paga_antes_da_quitacao_reabre_so_ela(con, corrente):
    did = _divida(con, corrente, inicio="2026-12-01", qtd=6)
    dividas.pagar(con, did, "2026-12-10")
    quitacao.quitar(con, did, 5, "2026-12-22", corrente, 1_300_00)
    apagar.desfazer_item(con, f"parcela:{did}:2026-12")
    assert dividas.obter(con, did)["restantes"] == 1 and apagar.divida_total(con)["total"] == 300_00
    assert apagar.proxima_parcela(con, did) == f"parcela:{did}:2026-12"


def test_quitar_recusa_o_que_nao_faz_sentido(con, corrente, cartao):
    did, no_cartao = _divida(con, corrente), _divida(con, cartao, nome="Geladeira")
    foto = _foto(con)
    certo = dict(divida_id=did, parcelas=60, data="2026-12-22", conta_id=corrente, valor=11_000_00)
    for muda, diz in [(dict(divida_id=99), "não existe"), (dict(parcelas=0), "de 1 a 60"), (dict(parcelas=61), "de 1 a 60"),
                      (dict(data="2026-12-23"), "ainda não chegou"), (dict(conta_id=cartao), "conta corrente"),
                      (dict(conta_id=99), "conta"), (dict(valor=0), "maior que zero"), (dict(faltavam=59), "mudou"),
                      (dict(divida_id=no_cartao), "fatura")]:
        with pytest.raises(ValueError, match=diz):
            quitacao.quitar(con, **{**certo, **muda})
    assert _foto(con) == foto


def test_apagar_o_gasto_desfaz_a_quitacao(con, corrente, caminho):
    did = _divida(con, corrente)
    foto, antes = _foto(con), _numeros(con)
    for apaga in (lambda lid: banco.excluir(con, lid)["pagamento"], lambda lid: tg.texto_desfazer([str(lid)], caminho)):
        quitacao.quitar(con, did, 60, "2026-12-22", corrente, 11_000_00)
        assert "quita" in apaga(dividas.obter(con, did)["quitacoes"][0]["lancamento_id"])
        assert _foto(con) == foto and _numeros(con) == antes


def test_editar_o_gasto_da_quitacao(con, corrente, cartao):
    did = _divida(con, corrente)
    quitacao.quitar(con, did, 60, "2026-12-22", corrente, 11_000_00)
    lid = dividas.obter(con, did)["quitacoes"][0]["lancamento_id"]
    banco.editar(con, lid, "2026-12-21", "Quitei", 10_900_00, "despesa", corrente, "Outros")
    q = dividas.obter(con, did)["quitacoes"][0]
    assert (q["valor"], q["data"], q["faltava"]) == (10_900_00, "2026-12-21", 18_000_00)
    with pytest.raises(ValueError, match="quitação"):
        banco.editar(con, lid, "2026-12-21", "x", 10_900_00, "receita", corrente, "Outros")
    with pytest.raises(ValueError, match="cartão"):
        banco.editar(con, lid, "2026-12-21", "x", 10_900_00, "despesa", cartao, "Outros")


def test_editar_a_divida_nao_atropela_as_parcelas_antecipadas(con, corrente):
    did = _divida(con, corrente)
    quitacao.quitar(con, did, 50, "2026-12-22", corrente, 9_000_00)
    with pytest.raises(ValueError, match="hora: 50"):
        _divida(con, corrente, pagas=11, divida_id=did)
    with pytest.raises(ValueError, match="hora: 50"):
        _divida(con, corrente, qtd=49, divida_id=did)
    _divida(con, corrente, pagas=10, divida_id=did)
    assert dividas.obter(con, did)["restantes"] == 0


def test_excluir_a_divida_deixa_o_gasto_e_nao_passa_para_outra(con, corrente):
    did = _divida(con, corrente)
    quitacao.quitar(con, did, 60, "2026-12-22", corrente, 11_000_00)
    dividas.excluir(con, did)
    assert con.execute("SELECT COUNT(*) FROM fin_quitacoes").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM fin_lancamentos").fetchone()[0] == 1
    assert dividas.obter(con, _divida(con, corrente, nome="Nova"))["restantes"] == 60


def test_no_cartao_a_simulacao_nao_mexe_na_fatura(con, cartao):
    did = _divida(con, cartao, inicio="2027-01-01", qtd=6)
    assert quitacao.simular(con, dividas.obter(con, did))["economia"] > 0
    assert apagar.divida_total(con)["parcelas"] == 6 * 300_00


# ---------------------------------------------------------------- extrato
def _extrato(data, valor, descricao="PIX ENVIADO BANCO X"):
    return [{"data": data, "valor": valor, "descricao": descricao, "fitid": ""}]


def test_extrato_reconhece_o_debito_da_quitacao(con, corrente):
    did = _divida(con, corrente)
    quitacao.quitar(con, did, 60, "2026-12-20", corrente, 11_000_00)
    t, saldo = _extrato("2026-12-21", -11_000_00), banco.saldo_ate_hoje(con, corrente)
    par = conciliar.propor(con, corrente, t)[0]
    assert par["acao"] == "lancamento" and not par["incerto"]
    importar.importar(con, corrente, t, {0: (par["acao"], par["alvo"])})
    assert banco.saldo_ate_hoje(con, corrente) == saldo and dividas.obter(con, did)["restantes"] == 0


def test_extrato_do_cartao_nao_transforma_a_quitacao_em_fatura(con, corrente, cartao):
    quitacao.quitar(con, _divida(con, corrente), 60, "2026-12-20", corrente, 11_000_00)
    assert conciliar.propor(con, cartao, _extrato("2026-12-20", 11_000_00, "Pagamento recebido")) == []


def test_gasto_que_ja_veio_do_extrato_nao_conta_duas_vezes(con, corrente):
    did = _divida(con, corrente)
    importar.importar(con, corrente, _extrato("2026-12-19", -11_000_00), {})
    lid = con.execute("SELECT id FROM fin_lancamentos").fetchone()[0]
    foto, saldo = _foto(con), banco.saldo_ate_hoje(con, corrente)
    with pytest.raises(ValueError, match="mesmo pagamento"):
        quitacao.quitar(con, did, 60, "2026-12-21", corrente, 11_000_00)
    assert _foto(con) == foto
    qid = quitacao.quitar(con, did, 60, "2026-12-21", corrente, 11_000_00, mesmo=lid)
    assert banco.saldo_ate_hoje(con, corrente) == saldo and dividas.obter(con, did)["restantes"] == 0
    quitacao.desfazer(con, did, qid)                    # o gasto não nasceu da quitação: fica
    assert _foto(con) == foto
    quitacao.quitar(con, did, 60, "2026-12-21", corrente, 11_000_00, mesmo=0)      # é outro gasto
    assert banco.saldo_ate_hoje(con, corrente) == saldo - 11_000_00


@pytest.mark.parametrize("no_extrato, propoe", [(11_003_27, True), (10_670_00, True), (11_340_20, True), (10_669_99, False),
                                                (11_340_21, False)])
def test_extrato_com_valor_parecido_pergunta_e_vale_o_do_extrato(con, corrente, no_extrato, propoe):
    did = _divida(con, corrente)
    quitacao.quitar(con, did, 60, "2026-12-20", corrente, 11_000_00)
    t = _extrato("2026-12-22", -no_extrato)
    pares = conciliar.propor(con, corrente, t)
    assert bool(pares) == propoe
    if propoe:
        assert pares[0]["incerto"]
        importar.importar(con, corrente, t, {0: (pares[0]["acao"], pares[0]["alvo"])})
        assert dividas.obter(con, did)["quitacoes"][0]["valor"] == no_extrato
        assert banco.saldo_ate_hoje(con, corrente) == -no_extrato and conciliar.propor(con, corrente, t) == []


def test_valor_parecido_so_na_mesma_conta_perto_do_dia_e_sem_par(con, corrente):
    outra = banco.achar_conta(con, "itau")["id"]
    quitacao.quitar(con, _divida(con, corrente), 60, "2026-12-15", corrente, 11_000_00)
    assert conciliar.propor(con, outra, _extrato("2026-12-15", -11_003_27)) == []
    assert conciliar.propor(con, corrente, _extrato("2026-12-21", -11_003_27)) == []
    # o débito exato no mesmo arquivo fica com a quitação; o parecido é outro gasto
    dois = [{**_extrato("2026-12-15", -11_003_27)[0], "fitid": "a"}, {**_extrato("2026-12-16", -11_000_00)[0], "fitid": "b"}]
    assert [(p["i"], p["incerto"]) for p in conciliar.propor(con, corrente, dois)] == [(1, False)]
    importar.importar(con, corrente, dois[1:], {0: ("lancamento", "1")})
    assert conciliar.propor(con, corrente, dois[:1]) == []


# cada preparo deixa pronto o par certo de um débito de R$ 1.010 em 21/12, com uma quitação de R$ 1.000 em 20/12 por perto
def _gasto_igual(con, conta, cartao):
    return "lancamento", str(banco.lancar(con, "2026-12-16", "Oficina", 1_010_00, "despesa", conta))


def _conta_do_mes(con, conta, cartao):
    return "item", f"fixa:{fixas.salvar(con, 'Aluguel', 1_010_00, 25, conta, 'Moradia', '2026-12')}:2026-12"


def _parcela_do_mes(con, conta, cartao):
    return "item", f"parcela:{dividas.salvar(con, 'Moto', '2026-12-01', 1_010_00, 5, 24, conta)}:2026-12"


def _fatura_aberta(con, conta, cartao):
    banco.lancar(con, "2026-11-30", "Compras", 1_010_00, "despesa", cartao)
    con.execute("UPDATE fin_contas SET dia_vencimento = 23, dia_fechamento = 15 WHERE id = ?", (cartao,))
    con.commit()
    return "fatura", str(cartao)


def _credito_no_cartao(con, conta, cartao):
    importar.importar(con, cartao, _extrato("2026-12-22", 1_010_00, "PAGAMENTO RECEBIDO"))
    return "fatura", str(cartao)


def _so_a_descricao(con, conta, cartao):
    return "fatura", str(cartao)


def _transferencia_de_outro_dia(con, conta, cartao):
    return "lancamento", str(banco.lancar(con, "2026-12-10", "", 1_010_00, "transferencia", conta, conta_destino_id=cartao))


def _transferencia_entre_contas(con, conta, cartao):
    outra = banco.achar_conta(con, "itau")["id"]
    return "lancamento", str(banco.lancar(con, "2026-12-17", "", 1_010_00, "transferencia", conta, conta_destino_id=outra))


@pytest.mark.parametrize("preparar, descricao", [
    (_gasto_igual, "DEBITO"), (_conta_do_mes, "DEBITO"), (_parcela_do_mes, "DEBITO"), (_fatura_aberta, "PAGTO TITULO"),
    (_credito_no_cartao, "PAGTO TITULO"), (_so_a_descricao, "PAGAMENTO FATURA CARTAO"),
    (_transferencia_de_outro_dia, "PAGTO TITULO"), (_transferencia_entre_contas, "TED")])
def test_quitacao_parecida_nunca_esconde_o_par_certo(con, corrente, cartao, preparar, descricao):
    did = _divida(con, corrente, qtd=12)
    quitacao.quitar(con, did, 4, "2026-12-20", corrente, 1_000_00)
    t = _extrato("2026-12-21", -1_010_00, descricao)
    da_quitacao = ("lancamento", str(dividas.obter(con, did)["quitacoes"][0]["lancamento_id"]))
    antes = conciliar.propor(con, corrente, t) if preparar is not _so_a_descricao else []
    assert [(p["acao"], p["alvo"], p["incerto"]) for p in antes] in ([], [(*da_quitacao, True)])
    assert antes or preparar is _so_a_descricao                  # sem outro par, a quitação aparece
    certo = preparar(con, corrente, cartao)
    assert [(p["acao"], p["alvo"]) for p in conciliar.propor(con, corrente, t)] == [certo]


def test_desfazer_depois_do_extrato_deixa_o_gasto(con, corrente):
    did = _divida(con, corrente)
    qid = quitacao.quitar(con, did, 60, "2026-12-20", corrente, 11_000_00)
    t = _extrato("2026-12-21", -11_000_00)
    importar.importar(con, corrente, t, {0: ("lancamento", "1")})
    assert quitacao.desfazer(con, did, qid)["gasto_ficou"]
    assert dividas.obter(con, did)["restantes"] == 60 and banco.saldo_ate_hoje(con, corrente) == -11_000_00
    assert conciliar.situacoes(con, corrente, t)[0]["situacao"] == "repetida"


def test_numero_da_quitacao_nao_e_reaproveitado(con, corrente):
    did = _divida(con, corrente)
    um = quitacao.quitar(con, did, 5, "2026-12-22", corrente, 1_000_00)
    quitacao.desfazer(con, did, um)
    assert quitacao.quitar(con, did, 7, "2026-12-22", corrente, 1_300_00) > um


def test_dia_da_quitacao_antes_da_divida_ou_no_futuro(con, corrente):
    did = _divida(con, corrente)                        # primeira parcela em 10/01/2027
    con.execute("UPDATE fin_dividas SET criado_em = '2026-12-20 12:00:00'")
    with pytest.raises(ValueError, match="ainda não existia"):
        quitacao.quitar(con, did, 60, "2026-12-09", corrente, 11_000_00)
    # quitar antes da primeira parcela é normal: vale desde um mês antes dela, ou desde o cadastro
    quitacao.quitar(con, did, 60, "2026-12-10", corrente, 11_000_00)
    lid = dividas.obter(con, did)["quitacoes"][0]["lancamento_id"]
    for data, diz in (("2026-12-09", "ainda não existia"), ("2026-12-23", "ainda não chegou")):
        with pytest.raises(ValueError, match=diz):
            banco.editar(con, lid, data, "x", 11_000_00, "despesa", corrente, "Outros")
    banco.editar(con, lid, "2026-12-11", "x", 11_000_00, "despesa", corrente, "Outros")


def test_com_carencia_da_para_quitar_no_dia_do_cadastro(con, corrente):
    """Recusar tudo que é antes do mês da primeira parcela impediria quitar um empréstimo ainda na carência."""
    did = _divida(con, corrente, inicio="2027-04-01")
    con.execute("UPDATE fin_dividas SET criado_em = '2026-12-23 01:30:00'")        # 22/12 às 22h30 no Brasil
    quitacao.quitar(con, did, 60, "2026-12-22", corrente, 11_000_00)
    assert dividas.obter(con, did)["restantes"] == 0


def test_valor_do_banco_no_dia_da_quitacao_deixa_editar(con, corrente):
    juros = ("banco", 11_000_00, "2026-12-22")
    did = _divida(con, corrente, juros)
    quitacao.quitar(con, did, 60, "2026-12-22", corrente, 11_000_00)
    _divida(con, corrente, juros, dia=12, divida_id=did)
    assert dividas.obter(con, did)["juros_mes"] == pytest.approx(0.0178, abs=0.001)


def test_valor_do_banco_no_dia_em_que_antecipou_uma_parte(con, corrente):
    """O valor visto antes de antecipar é das 60; o visto depois, no mesmo dia, é das 50 que sobraram."""
    antes = ("banco", 11_000_00, "2026-12-22")
    did = _divida(con, corrente, antes)
    taxa = dividas.obter(con, did)["juros_mes"]
    quitacao.quitar(con, did, 10, "2026-12-22", corrente, 1_200_00)
    _divida(con, corrente, antes, dia=11, divida_id=did)
    assert dividas.obter(con, did)["juros_mes"] == pytest.approx(taxa, abs=0.0003)
    _divida(con, corrente, ("banco", 10_000_00, "2026-12-22"), dia=11, divida_id=did)
    assert quitacao.simular(con, dividas.obter(con, did))["valor"] == 10_000_00


def test_valor_do_banco_menor_que_as_vencidas_diz_o_motivo(con, corrente):
    for qtd in (3, 5):                                  # todas vencidas; ou duas ainda por vencer
        with pytest.raises(ValueError, match="já vencidas") as e:
            _divida(con, corrente, ("banco", 800_00, "2026-12-22"), inicio="2026-10-01", qtd=qtd, parcela=300_00)
        assert "30%" not in str(e.value)


def test_planilha_de_novo_nao_reabre_a_quitada(con, corrente):
    linha = {"chave": "k", "descricao": "Moto", "inicio": "2027-01-01", "valor_parcela": 100_00, "qtd_parcelas": 5,
             "dia_vencimento": 5, "conta_id": corrente, "pagas": 0}
    dividas_planilha.gravar(con, [linha])
    did = dividas.listar(con)[0]["id"]
    quitacao.quitar(con, did, 5, "2026-12-22", corrente, 450_00)
    assert dividas_planilha.gravar(con, [linha]) == {"novas": 0, "ja_existiam": 1}
    assert [d["restantes"] for d in dividas.listar(con)] == [0]


# ---------------------------------------------------------------- banco antigo
def test_banco_antigo_abre_com_as_dividas_e_os_totais_iguais(tmp_path, monkeypatch):
    monkeypatch.setattr(banco, "hoje", lambda: HOJE)
    velho = sqlite3.connect(tmp_path / "antigo.db")
    velho.executescript(SQL_ANTIGO)
    velho.execute("INSERT INTO fin_contas (id, nome, saldo_inicial) VALUES (1, 'Banco A', 500000)")
    velho.executemany("INSERT INTO fin_dividas (id, descricao, data_inicio, valor_parcela, qtd_parcelas, pagas_inicio, "
                      "dia_vencimento, conta_id) VALUES (?,?,?,?,?,?,?,?)",
                      [(1, "Empréstimo", "2026-10-01", 30_000, 60, 1, 10, 1), (2, "Sofá", "2026-12-01", 19_990, 5, 0, 28, None),
                       (3, "Paga", "2026-01-01", 100, 3, 3, 5, 1)])
    velho.execute("INSERT INTO fin_lancamentos (data, descricao, valor, tipo, conta_id, divida_id) "
                  "VALUES ('2026-11-10', 'Empréstimo (parcela 2/60)', 30000, 'despesa', 1, 1)")
    velho.commit()
    antes = velho.execute("SELECT * FROM fin_dividas").fetchall()
    velho.close()
    for _ in range(2):
        con = banco.abrir(tmp_path / "antigo.db")
        depois = [tuple(r) for r in con.execute("SELECT * FROM fin_dividas")]
        assert [r[:len(antes[0])] for r in depois] == antes and all(v is None for r in depois for v in r[len(antes[0]):])
        # contas de cabeça, com a regra de antes: 60 - 1 - 1 = 58 parcelas e 5 do sofá
        assert {d["id"]: (d["pagas"], d["restantes"], d["total_restante"], d["mes_final"], d["status"])
                for d in dividas.listar(con)} == {
            1: (2, 58, 58 * 30_000, "2031-09", "PAGAR"), 2: (0, 5, 5 * 19_990, "2027-04", "PAGAR"),
            3: (3, 0, 0, "2026-03", "QUITADA")}
        total = 58 * 30_000 + 5 * 19_990
        assert apagar.divida_total(con) == {"parcelas": total, "cartoes": 0, "total": total}
        assert apagar.do_mes(con, "2026-12")["falta"] == 30_000 + 19_990
        assert resumo.saldo_contas(con) == 500_000 - 30_000
        con.close()


# ---------------------------------------------------------------- Telegram
def test_telegram_quitar_so_consulta(con, corrente, caminho):
    assert "Nenhuma dívida" in tg.texto_quitar([], caminho)
    um = _divida(con, corrente, ("banco", 11_000_00, "2026-12-22"), nome="Empréstimo consignado")
    _divida(con, corrente, None, nome="Carro", parcela=900_00)
    _divida(con, corrente, ("taxa", 0, None), nome="Sofá", parcela=200_00, qtd=5)
    foto = _foto(con)
    t = tg.texto_quitar(["CONSIGNADO"], caminho)
    assert brl(11_000_00) in t and brl(7_000_00) in t and "estimativa" in t.lower() and "Carro" not in t
    assert tg.texto_quitar([f"#{um}"], caminho) == t == tg.texto_quitar(["emprestimo", "consignado"], caminho)
    todas = tg.texto_quitar([], caminho)
    assert all(x in todas for x in ("Empréstimo consignado", "Carro", "Sofá", brl(11_000_00)))
    assert "juros" in tg.texto_quitar(["carro"], caminho) and "R$" not in tg.texto_quitar(["carro"], caminho)
    assert "não economiza" in tg.texto_quitar(["sofa"], caminho)
    assert "Não achei" in tg.texto_quitar(["barco"], caminho)
    assert _foto(con) == foto


def test_telegram_acha_pelas_palavras_em_qualquer_ordem(con, corrente, caminho):
    for nome in ("Empréstimo Itaú", "Empréstimo Caixa", "🚗"):
        _divida(con, corrente, nome=nome)
    t = tg.texto_quitar(["caixa", "emprestimo"], caminho)
    assert "Caixa" in t and "Itaú" not in t
    t = tg.texto_quitar(["🚗"], caminho)
    assert "🚗" in t and "Empréstimo" not in t
    assert "Não achei" in tg.texto_quitar(["🏠"], caminho)


def test_telegram_resposta_longa_vai_em_partes(con, corrente, caminho):
    for i in range(60):
        _divida(con, corrente, nome=f"Parcelamento da loja número {i}")
    t = tg.texto_quitar([], caminho)
    partes = comandos.em_partes(t)
    assert len(partes) > 1 and all(len(p) <= 4000 for p in partes) and "estimativa" in partes[0].lower()
    assert "\n\n".join(partes) == t
    assert comandos.em_partes("oi") == ["oi"] and "".join(comandos.em_partes("x" * 9000)) == "x" * 9000


@pytest.mark.parametrize("texto", ["", "\n\n", "x" * 4000 + "\n\n", "\n\n" + "x" * 5000, "\n" * 9000 + "fim", "x" * 3999 + "\n \n" + "y" * 10,
                                   " " * 5000 + "fim"])
def test_telegram_nunca_manda_parte_vazia(texto):
    partes = comandos.em_partes(texto)
    assert all(p.strip() and len(p) <= 4000 for p in partes)
    assert "".join("".join(partes).split()) == "".join(texto.split())
