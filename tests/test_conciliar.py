"""Extrato x o que já está no sistema: nada conta duas vezes. Contas e valores inventados."""

from datetime import date

import pytest

from cerebro.financas import apagar, banco, conciliar, dividas, fixas, importar
from cerebro.investimentos import banco as inv

HOJE = date(2026, 12, 22)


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
    """Fecha dia 28, vence dia 5: a fatura de janeiro tem as compras de 28/11 a 27/12."""
    return banco.salvar_conta(con, "Cartão Azul", "cartao", 0, dia_fechamento=28, dia_vencimento=5,
                              fatura_desde="2026-12")


def _t(data, valor, descricao, fitid=None):
    return {"data": data, "valor": valor, "descricao": descricao, "fitid": fitid}


def _confirmar(con, conta_id, transacoes):
    """O que a tela faz quando a pessoa aceita todos os pares."""
    pares = conciliar.propor(con, conta_id, transacoes)
    return importar.importar(con, conta_id, transacoes, {p["i"]: (p["acao"], p["alvo"]) for p in pares})


def _lancs(con):
    return [dict(r) for r in con.execute("SELECT * FROM fin_lancamentos ORDER BY id")]


def _saldo(con, conta_id):
    return next(c["saldo"] for c in banco.contas(con) if c["id"] == conta_id)


def _item(con, item_id):
    return next(i for i in apagar.do_mes(con, item_id[-7:])["itens"] if i["id"] == item_id)


def _pares(con, conta_id, transacoes):
    return [(p["i"], p["acao"], p["alvo"]) for p in conciliar.propor(con, conta_id, transacoes)]


# ---------------------------------------------------------------- conta corrente
def test_mesmo_extrato_duas_vezes(con, corrente):
    fid = fixas.salvar(con, "Luz", 150_00, 10, corrente, "Contas da casa", "2026-12")
    linhas = [_t("2026-12-10", -150_00, "ENEL"), _t("2026-12-11", -20_00, "Padaria"),
              _t("2026-12-11", -20_00, "Padaria")]
    r = _confirmar(con, corrente, linhas)
    assert (r["novos"], r["ligados"], r["duplicados"]) == (2, 1, 0)
    antes = _lancs(con)
    assert conciliar.propor(con, corrente, linhas) == []
    # nem confirmando de novo (clique duplo na tela)
    r = importar.importar(con, corrente, linhas, {0: ("item", f"fixa:{fid}:2026-12")})
    assert (r["novos"], r["ligados"], r["duplicados"]) == (0, 0, 3)
    assert _lancs(con) == antes


def test_extrato_depois_do_paguei_nao_duplica(con, corrente):
    did = dividas.salvar(con, "Geladeira", "2026-12-01", 300_00, 3, 10, corrente)
    apagar.pagar(con, f"parcela:{did}:2026-12", corrente, "2026-12-09")
    lid = _lancs(con)[0]["id"]
    linhas = [_t("2026-12-10", -300_00, "PAGTO BOLETO", "F1")]
    par = conciliar.propor(con, corrente, linhas)
    assert [(p["i"], p["acao"], p["alvo"], p["transacao"]) for p in par] == [(0, "lancamento", str(lid), linhas[0])]
    assert "Geladeira" in par[0]["texto"]
    r = _confirmar(con, corrente, linhas)
    assert (r["novos"], r["ligados"]) == (0, 1)
    assert [(l["id"], l["chave_importacao"]) for l in _lancs(con)] == [(lid, f"{corrente}|fitid|F1")]
    assert importar.importar(con, corrente, linhas)["duplicados"] == 1


def test_extrato_antes_marca_item_como_pago(con, corrente):
    did = dividas.salvar(con, "Geladeira", "2026-11-01", 300_00, 3, 10, corrente)
    fid = fixas.salvar(con, "Luz", 150_00, 12, None, "Contas da casa", "2026-12")
    # fora de ordem no arquivo: a parcela de novembro tem de ser paga antes da de dezembro
    linhas = [_t("2026-12-10", -300_00, "Boleto"), _t("2026-11-11", -300_00, "Boleto"),
              _t("2026-12-14", -150_00, "ENEL")]
    assert _pares(con, corrente, linhas) == [(0, "item", f"parcela:{did}:2026-12"),
                                             (1, "item", f"parcela:{did}:2026-11"),
                                             (2, "item", f"fixa:{fid}:2026-12")]
    assert _confirmar(con, corrente, linhas)["ligados"] == 3
    itens = [_item(con, i) for i in (f"parcela:{did}:2026-11", f"parcela:{did}:2026-12", f"fixa:{fid}:2026-12")]
    assert {i["situacao"] for i in itens} == {"paga"}
    assert _saldo(con, corrente) == -750_00
    assert dividas.obter(con, did)["pagas"] == 2
    # desfazer pela tela tira o pagamento, e o extrato pode ser importado de novo
    apagar.desfazer(con, itens[2]["pagamento_id"])
    assert _pares(con, corrente, linhas) == [(2, "item", f"fixa:{fid}:2026-12")]


def test_parcela_mais_antiga_em_aberto_avisa_e_nao_grava_nada(con, corrente):
    did = dividas.salvar(con, "Geladeira", "2026-11-01", 300_00, 3, 10, corrente)
    linhas = [_t("2026-12-01", -10_00, "Café"), _t("2026-12-10", -300_00, "Boleto")]
    par = conciliar.propor(con, corrente, linhas)[0]
    assert par["alvo"] == f"parcela:{did}:2026-12" and "11/2026" in par["texto"]
    with pytest.raises(importar.ErroImportacao, match="Pague primeiro a parcela de 11/2026"):
        _confirmar(con, corrente, linhas)
    assert _lancs(con) == []


def test_sem_confirmacao_importa_normal(con, corrente):
    fixas.salvar(con, "Luz", 150_00, 10, corrente, "Contas da casa", "2026-12")
    linhas = [_t("2026-12-10", -150_00, "ENEL"), _t("2026-12-11", 500_00, "Pix recebido"), _t("2026-12-11", 0, "x")]
    assert importar.importar(con, corrente, linhas) == {
        "novos": 2, "duplicados": 0, "ignorados": 1, "ligados": 0, "pagamentos_ignorados": 0}
    assert [(l["tipo"], l["valor"], l["fixa_id"]) for l in _lancs(con)] == [
        ("despesa", 150_00, None), ("receita", 500_00, None)]


def test_so_propoe_mesma_conta_mesmo_valor_ate_5_dias(con, corrente):
    outra = banco.achar_conta(con, "itau")["id"]
    fixas.salvar(con, "Luz", 150_00, 10, corrente, "Contas da casa", "2026-12", "2026-12")
    assert _pares(con, outra, [_t("2026-12-10", -150_00, "Luz")]) == []
    assert _pares(con, corrente, [_t("2026-12-10", -150_01, "Luz")]) == []
    assert _pares(con, corrente, [_t("2026-12-10", 150_00, "Luz")]) == []
    assert _pares(con, corrente, [_t("2026-12-16", -150_00, "Luz")]) == []
    assert len(_pares(con, corrente, [_t("2026-12-15", -150_00, "Luz")])) == 1
    assert len(_pares(con, corrente, [_t("2026-12-05", -150_00, "Luz")])) == 1


def test_vencimento_do_mes_seguinte_perto_da_virada_do_ano(con, corrente):
    fid = fixas.salvar(con, "Aluguel", 900_00, 2, corrente, "Moradia", "2027-01")
    assert _pares(con, corrente, [_t("2026-12-30", -900_00, "Pix")]) == [(0, "item", f"fixa:{fid}:2027-01")]


def test_dois_iguais_fica_com_a_data_mais_proxima(con, corrente):
    fid = fixas.salvar(con, "Internet", 100_00, 10, corrente, "Contas da casa", "2026-12", "2026-12")
    linhas = [_t("2026-12-07", -100_00, "Pix"), _t("2026-12-11", -100_00, "Pix")]
    assert _pares(con, corrente, linhas) == [(1, "item", f"fixa:{fid}:2026-12")]
    assert _confirmar(con, corrente, linhas)["novos"] == 1
    # um lançamento já ligado a uma linha não serve para outra
    assert _pares(con, corrente, [_t("2026-12-12", -100_00, "Outro Pix")]) == []


def test_mesmo_alvo_confirmado_duas_vezes_e_recusado(con, corrente):
    lid = banco.lancar(con, "2026-12-10", "Feira", 50_00, "despesa", corrente)
    linhas = [_t("2026-12-10", -50_00, "a"), _t("2026-12-10", -50_00, "b")]
    alvo = ("lancamento", str(lid))
    with pytest.raises(importar.ErroImportacao):
        importar.importar(con, corrente, linhas, {0: alvo, 1: alvo})
    assert _lancs(con)[0]["chave_importacao"] is None


@pytest.mark.parametrize("confirmado", [
    {0: ("lancamento", "999")}, {0: ("lancamento", "x")}, {0: ("item", "fatura:1:2026-12")}, {0: ("item", "")},
    {0: ("parcela", "parcela:1:2026-12")}, {0: ("fatura", "1")}, {0: ("nada", "1")}, {7: ("lancamento", "1")},
    {0: None}, {0: ()}, {0: "item"}, {0: ("item", "fixa:²:2026-12")}, {0: ("item", None)}])
def test_confirmacao_invalida_nao_grava_nada(con, corrente, confirmado):
    with pytest.raises(importar.ErroImportacao):
        importar.importar(con, corrente, [_t("2026-12-10", -50_00, "a")], confirmado)
    assert _lancs(con) == []


def test_valor_do_item_mudou_depois_da_proposta(con, corrente):
    fid = fixas.salvar(con, "Luz", 150_00, 10, corrente, "Contas da casa", "2026-12")
    linhas = [_t("2026-12-10", -150_00, "ENEL")]
    fixas.valor_do_mes(con, fid, "2026-12", 170_00)
    with pytest.raises(importar.ErroImportacao):
        importar.importar(con, corrente, linhas, {0: ("item", f"fixa:{fid}:2026-12")})
    assert _lancs(con) == []


def test_transferencia_entre_contas_ja_lancada(con, corrente):
    itau = banco.achar_conta(con, "itau")["id"]
    lid = banco.lancar(con, "2026-12-10", "", 80_00, "transferencia", corrente, conta_destino_id=itau)
    saida, entrada = [_t("2026-12-10", -80_00, "Pix enviado")], [_t("2026-12-11", 80_00, "Pix recebido")]
    for conta_id, linhas in ((corrente, saida), (itau, entrada)):
        assert _pares(con, conta_id, linhas) == [(0, "lancamento", str(lid))]
        _confirmar(con, conta_id, linhas)
    for conta_id, linhas in ((corrente, saida), (itau, entrada)):
        assert importar.importar(con, conta_id, linhas)["duplicados"] == 1
    assert len(_lancs(con)) == 1
    # apagado o lançamento, os dois extratos podem voltar
    banco.excluir(con, lid)
    assert importar.importar(con, itau, entrada)["novos"] == 1


# ---------------------------------------------------------------- fatura do cartão
PAGA = [_t("2026-12-20", -300_00, "Pagamento de fatura")]
CREDITO = [_t("2026-12-21", 300_00, "Pagamento recebido")]
COMPRA = [_t("2026-12-10", -300_00, "Loja")]


def _conferir_fatura_paga(con, corrente, cartao):
    ls = _lancs(con)
    assert [(l["valor"], l["conta_id"], l["conta_destino_id"]) for l in ls if l["tipo"] == "transferencia"] == [
        (300_00, corrente, cartao)]
    assert banco.totais_mes(con, "2026-12") == {"receitas": 0, "despesas": 300_00, "sobra": -300_00}
    assert (_saldo(con, corrente), _saldo(con, cartao)) == (-300_00, 0)
    assert _item(con, f"fatura:{cartao}:2027-01")["situacao"] == "paga"


@pytest.mark.parametrize("descricao", ["Pagamento de fatura", "PIX ENVIADO", "BOLETO PAGO", "INT PAG TIT 123",
                                       "PAGTO ELETRON COBRANCA NU PAGAMENTOS"])
@pytest.mark.parametrize("ordem", ["conta primeiro", "cartao primeiro"])
def test_pagamento_de_fatura_vira_transferencia_nas_duas_pontas(con, corrente, cartao, ordem, descricao):
    paga = [_t("2026-12-20", -300_00, descricao)]
    arquivos = [(corrente, paga), (cartao, COMPRA + CREDITO)]
    if ordem == "cartao primeiro":
        arquivos.reverse()
    for conta_id, linhas in arquivos:
        _confirmar(con, conta_id, linhas)
    _conferir_fatura_paga(con, corrente, cartao)
    for conta_id, linhas in arquivos:                   # de novo: nada muda
        assert conciliar.propor(con, conta_id, linhas) == []
        assert importar.importar(con, conta_id, linhas)["duplicados"] == len(linhas)
    _conferir_fatura_paga(con, corrente, cartao)


def test_so_o_cartao_guarda_o_credito_e_avisa(con, corrente, cartao):
    r = importar.importar(con, cartao, COMPRA + CREDITO)
    assert (r["novos"], r["pagamentos_ignorados"], r["ligados"]) == (1, 1, 0)
    assert importar.importar(con, cartao, COMPRA + CREDITO)["duplicados"] == 2
    # a linha da conta corrente é reconhecida pelo crédito, mesmo sem a palavra fatura
    assert _pares(con, corrente, [_t("2026-12-20", -300_00, "PIX ENVIADO")]) == [(0, "fatura", str(cartao))]


def test_paguei_e_depois_os_dois_extratos(con, corrente, cartao):
    importar.importar(con, cartao, COMPRA)
    apagar.pagar(con, f"fatura:{cartao}:2027-01", corrente, "2026-12-20")
    lid = _lancs(con)[-1]["id"]
    # o crédito se liga sozinho à transferência que já existe: não mexe em dinheiro
    r = importar.importar(con, cartao, COMPRA + CREDITO)
    assert (r["duplicados"], r["ligados"], r["pagamentos_ignorados"]) == (1, 1, 0)
    assert _pares(con, corrente, PAGA) == [(0, "lancamento", str(lid))]
    _confirmar(con, corrente, PAGA)
    _conferir_fatura_paga(con, corrente, cartao)
    assert importar.importar(con, corrente, PAGA)["duplicados"] == 1


def test_fatura_aberta_do_mesmo_valor_sem_palavra_na_descricao(con, corrente, cartao):
    importar.importar(con, cartao, COMPRA)
    assert _pares(con, corrente, [_t("2027-01-04", -300_00, "BOLETO 123")]) == [(0, "fatura", str(cartao))]
    assert _pares(con, corrente, [_t("2026-12-30", -300_00, "BOLETO 123")]) == []


def test_pagamento_importado_como_despesa_vira_transferencia(con, corrente, cartao):
    importar.importar(con, corrente, PAGA)              # sem conferir: entrou como despesa
    lid = _lancs(con)[0]["id"]
    linhas = COMPRA + CREDITO
    assert _pares(con, cartao, linhas) == [(1, "lancamento", str(lid))]
    _confirmar(con, cartao, linhas)
    _conferir_fatura_paga(con, corrente, cartao)
    assert importar.importar(con, corrente, PAGA)["duplicados"] == 1


def test_credito_de_pagamento_no_cartao_nao_e_estorno(con, cartao):
    linhas = [_t("2026-12-05", 40_00, "PAGTO. POR DEB EM C/C"), _t("2026-12-06", 30_00, "Pagamento recebido"),
              _t("2026-12-07", 20_00, "Estorno Loja"), _t("2026-12-08", 10_00, "Estorno de pagamento Loja")]
    r = importar.importar(con, cartao, linhas)
    assert (r["novos"], r["pagamentos_ignorados"]) == (2, 2)
    assert [(l["tipo"], l["valor"]) for l in _lancs(con)] == [("receita", 20_00), ("receita", 10_00)]


def test_salario_na_conta_corrente_continua_receita(con, corrente):
    assert importar.importar(con, corrente, [_t("2026-12-05", 5000_00, "Pagamento de salário")])["novos"] == 1
    assert _lancs(con)[0]["tipo"] == "receita"


def test_dois_creditos_iguais_uma_transferencia(con, corrente, cartao):
    banco.lancar(con, "2026-12-20", "", 300_00, "transferencia", corrente, conta_destino_id=cartao)
    r = importar.importar(con, cartao, [_t("2026-12-17", 300_00, "Pagamento recebido"), *CREDITO])
    assert (r["ligados"], r["pagamentos_ignorados"]) == (1, 1)
    ligada = con.execute("SELECT chave_importacao FROM fin_lancamentos").fetchone()[0]
    assert "2026-12-21" in ligada


def test_dois_cartoes_escolhe_pelo_nome(con, corrente, cartao):
    verde = banco.salvar_conta(con, "Cartão Verde", "cartao", 0)
    assert _pares(con, corrente, [_t("2026-12-20", -70_00, "PAGTO FATURA CARTAO VERDE")]) == [
        (0, "fatura", str(verde))]
    assert _pares(con, corrente, [_t("2026-12-20", -70_00, "PAGTO FATURA CARTAO")]) == []


def test_fatura_importada_lanca_as_parcelas_dela(con, corrente, cartao):
    did = dividas.salvar(con, "Geladeira", "2027-01-01", 300_00, 6, 5, cartao)
    _confirmar(con, corrente, PAGA)
    assert dividas.obter(con, did)["pagas"] == 1
    _conferir_fatura_paga(con, corrente, cartao)
    # a compra da parcela no extrato do cartão é a despesa que o pagamento já criou
    linhas = [_t("2026-12-02", -300_00, "GELADEIRAS SA 1/6"), *CREDITO]
    assert _confirmar(con, cartao, linhas)["ligados"] == 2
    _conferir_fatura_paga(con, corrente, cartao)
    assert importar.importar(con, cartao, linhas)["duplicados"] == 2


def test_transferencia_lancada_ganha_do_credito_mais_proximo(con, corrente, cartao):
    """Crédito visto dia 21, "Paguei" com data de 18 e extrato da conta dia 20: não pode criar outra."""
    importar.importar(con, cartao, COMPRA + CREDITO)
    apagar.pagar(con, f"fatura:{cartao}:2027-01", corrente, "2026-12-18")
    lid = _lancs(con)[-1]["id"]
    assert _pares(con, corrente, PAGA) == [(0, "lancamento", str(lid))]
    _confirmar(con, corrente, PAGA)
    _conferir_fatura_paga(con, corrente, cartao)
    assert con.execute("SELECT lancamento_id FROM fin_extrato_visto").fetchone()[0] == lid


def test_credito_prefere_a_transferencia_a_uma_despesa_mais_proxima(con, corrente, cartao):
    importar.importar(con, corrente, [_t("2026-12-21", -300_00, "Fatura do dentista")])
    lid = banco.lancar(con, "2026-12-19", "", 300_00, "transferencia", corrente, conta_destino_id=cartao)
    assert _pares(con, cartao, CREDITO) == [(0, "lancamento", str(lid))]
    assert importar.importar(con, cartao, CREDITO)["ligados"] == 1


def test_descricoes_que_nao_se_parecem_nao_viram_parcela(con, cartao):
    dividas.salvar(con, "Notebook", "2027-01-01", 120_00, 10, 5, cartao)
    for outra in ("NETBOOTS SA", "Compra parcelada 1/10", ""):
        assert _pares(con, cartao, [_t("2026-12-03", -120_00, outra)]) == []


def test_pagamento_com_palavra_de_desconto_depois_nao_vira_receita(con, cartao):
    linhas = [_t("2026-12-05", 40_00, "Pagamento recebido com desconto"),
              _t("2026-12-06", 1_00, "Desconto por pagamento antecipado")]
    r = importar.importar(con, cartao, linhas)
    assert (r["novos"], r["pagamentos_ignorados"]) == (1, 1)


@pytest.mark.parametrize("descricao", [
    "PAG*PADARIASUL", "PAG*Loja - estorno", "PAGTO ESTORNADO LOJA", "PAGAMENTO LOJA X ESTORNO",
    "PAGAMENTO CANCELADO LOJA X", "Cancelamento pagamento loja", "Pagamento devolução Loja",
    "Pagamento reembolsado", "Desconto por pagamento antecipado"])
def test_devolucao_no_cartao_continua_receita(con, cartao, descricao):
    r = importar.importar(con, cartao, [_t("2026-12-05", 40_00, descricao)])
    assert (r["novos"], r["pagamentos_ignorados"]) == (1, 0)
    assert _lancs(con)[0]["tipo"] == "receita"


def test_credito_so_troca_despesa_comum_com_confirmacao(con, corrente, cartao):
    importar.importar(con, corrente, [_t("2026-12-20", -300_00, "PIX ENVIADO")])
    did = dividas.salvar(con, "Sofá", "2026-12-01", 300_00, 2, 20, corrente)
    apagar.pagar(con, f"parcela:{did}:2026-12", corrente, "2026-12-21")     # parcela paga não é candidata
    par = conciliar.propor(con, cartao, CREDITO)[0]
    assert par["alvo"] == str(_lancs(con)[0]["id"]) and "PIX ENVIADO" in par["texto"]
    assert importar.importar(con, cartao, CREDITO)["pagamentos_ignorados"] == 1
    assert {x["tipo"] for x in _lancs(con)} == {"despesa"}


@pytest.mark.parametrize("descricao", ["Pagamento de fatura", "BOLETO PAGO"])
@pytest.mark.parametrize("com_credito", [False, True])
def test_paguei_dias_depois_do_pagamento_de_verdade(con, corrente, cartao, descricao, com_credito):
    """Pagou dia 12, clicou em "Paguei" dia 22: é a mesma transferência."""
    credito = [_t("2026-12-12", 300_00, "Pagamento recebido")] if com_credito else []
    importar.importar(con, cartao, COMPRA + credito)
    apagar.pagar(con, f"fatura:{cartao}:2027-01", corrente, "2026-12-22")
    lid = _lancs(con)[-1]["id"]
    linhas = [_t("2026-12-12", -300_00, descricao)]
    par = conciliar.propor(con, corrente, linhas)[0]
    assert (par["acao"], par["alvo"]) == ("lancamento", str(lid))
    assert "10 dias" in par["texto"]
    _confirmar(con, corrente, linhas)
    _conferir_fatura_paga(con, corrente, cartao)
    # o crédito do cartão também ficou resolvido: outra saída igual não vira segundo pagamento
    assert _pares(con, corrente, [_t("2026-12-13", -300_00, "Pix")]) == []


def test_transferencia_de_outra_fatura_nao_serve(con, corrente, cartao):
    """A de janeiro (paga em 22/12) não é o pagamento feito até o vencimento de dezembro, nem um de fevereiro."""
    importar.importar(con, cartao, COMPRA)
    apagar.pagar(con, f"fatura:{cartao}:2027-01", corrente, "2026-12-22")
    for data in ("2026-12-04", "2027-01-20"):
        assert _pares(con, corrente, [_t(data, -300_00, "Pagamento de fatura")]) == [(0, "fatura", str(cartao))]
        assert _pares(con, corrente, [_t(data, -300_00, "Pix")]) == []


def test_credito_longe_da_transferencia_e_proposto_mas_nao_ligado_sozinho(con, corrente, cartao):
    importar.importar(con, cartao, COMPRA)
    apagar.pagar(con, f"fatura:{cartao}:2027-01", corrente, "2026-12-22")
    lid = str(_lancs(con)[-1]["id"])
    importar.importar(con, corrente, [_t("2026-12-12", -300_00, "BOLETO PAGO")])
    credito = [_t("2026-12-12", 300_00, "Pagamento recebido")]
    assert _pares(con, cartao, credito) == [(0, "lancamento", lid)]         # e não a despesa do mesmo dia
    assert importar.importar(con, cartao, credito)["pagamentos_ignorados"] == 1


def test_dois_pagamentos_iguais_no_mesmo_dia(con, corrente, cartao):
    importar.importar(con, cartao, COMPRA + COMPRA + CREDITO + CREDITO)
    linhas = [_t("2026-12-20", -300_00, "PIX ENVIADO")] * 2
    assert _pares(con, corrente, linhas) == [(0, "fatura", str(cartao)), (1, "fatura", str(cartao))]
    _confirmar(con, corrente, linhas)
    assert (_saldo(con, corrente), _saldo(con, cartao)) == (-600_00, 0)
    assert _pares(con, corrente, [_t("2026-12-21", -300_00, "Outro Pix")]) == []


def test_uma_transferencia_e_dois_creditos_iguais(con, corrente, cartao):
    """Um dos créditos é a outra ponta da transferência; o outro ainda pede a saída dele."""
    importar.importar(con, cartao, COMPRA + COMPRA + CREDITO + CREDITO)
    lid = banco.lancar(con, "2026-12-20", "", 300_00, "transferencia", corrente, conta_destino_id=cartao)
    linhas = [_t("2026-12-20", -300_00, "PIX ENVIADO")] * 2
    assert sorted(p[1:] for p in _pares(con, corrente, linhas)) == [("fatura", str(cartao)), ("lancamento", str(lid))]
    _confirmar(con, corrente, linhas)
    assert (_saldo(con, corrente), _saldo(con, cartao)) == (-600_00, 0)


def test_cartao_debito_nao_e_fatura(con, corrente, cartao):
    for texto in ("PAGTO CARTAO DEBITO POSTO", "Pagamento cartão de débito posto"):
        assert _pares(con, corrente, [_t("2026-12-20", -70_00, texto)]) == []


def test_par_valido_mas_nao_proposto_e_recusado(con, corrente):
    """O alvo existe e tem o mesmo valor, mas está longe demais: a tela não ofereceu esse par."""
    lid = banco.lancar(con, "2026-10-10", "Feira", 50_00, "despesa", corrente)
    with pytest.raises(importar.ErroImportacao, match="Envie o extrato de novo"):
        importar.importar(con, corrente, [_t("2026-12-10", -50_00, "a")], {0: ("lancamento", str(lid))})


@pytest.mark.parametrize("dias", [3, 5, 6, 7, 8, 10, 14])
@pytest.mark.parametrize("lancado", ["primeiro", "segundo"])
def test_dois_pagamentos_iguais_e_um_ja_lancado(con, corrente, cartao, dias, lancado):
    """A transferência lançada responde pelo crédito da data dela, e não pelo mais perto da linha conferida."""
    datas = ["2026-12-08", f"2026-12-{8 + dias:02d}"]
    importar.importar(con, cartao, [_t("2026-12-01", -200_00, "Loja"),
                                    *(_t(d, 100_00, "Pagamento recebido") for d in datas)])
    ja = 0 if lancado == "primeiro" else 1
    lid = banco.lancar(con, datas[ja], "", 100_00, "transferencia", corrente, conta_destino_id=cartao)
    linhas = [_t(d, -100_00, "PIX ENVIADO") for d in datas]
    esperado = [(0, "fatura", str(cartao)), (1, "fatura", str(cartao))]
    esperado[ja] = (ja, "lancamento", str(lid))
    assert _pares(con, corrente, linhas) == esperado
    assert _pares(con, corrente, [linhas[1 - ja]]) == [(0, "fatura", str(cartao))]    # sozinha no arquivo também
    _confirmar(con, corrente, linhas)
    assert banco.totais_mes(con, "2026-12")["despesas"] == 200_00
    assert (_saldo(con, corrente), _saldo(con, cartao)) == (-200_00, 0)
    assert con.execute("SELECT COUNT(*) FROM fin_extrato_visto WHERE lancamento_id IS NULL").fetchone()[0] == 0


def test_paguei_atrasado_com_outro_pagamento_igual(con, corrente, cartao):
    """Pagou dias 8 e 16 e lançou só um, no dia 22: as duas saídas viram pagamento, sem criar uma terceira."""
    importar.importar(con, cartao, [_t("2026-12-01", -200_00, "Loja"), _t("2026-12-08", 100_00, "Pagamento recebido"),
                                    _t("2026-12-16", 100_00, "Pagamento recebido")])
    banco.lancar(con, "2026-12-22", "", 100_00, "transferencia", corrente, conta_destino_id=cartao)
    _confirmar(con, corrente, [_t("2026-12-08", -100_00, "PIX ENVIADO"), _t("2026-12-16", -100_00, "PIX ENVIADO")])
    assert (_saldo(con, corrente), _saldo(con, cartao)) == (-200_00, 0)
    assert banco.totais_mes(con, "2026-12")["despesas"] == 200_00


def test_transferencia_antiga_nao_responde_por_credito_de_outra_fatura(con, corrente, cartao):
    banco.lancar(con, "2026-10-20", "", 300_00, "transferencia", corrente, conta_destino_id=cartao)
    importar.importar(con, cartao, COMPRA + CREDITO)
    assert _pares(con, corrente, [_t("2026-12-20", -300_00, "PIX ENVIADO")]) == [(0, "fatura", str(cartao))]


# ---------------------------------------------------------------- par incerto: a tela começa desmarcado
def _incertos(con, conta_id, transacoes):
    return [(p["acao"], p["incerto"]) for p in conciliar.propor(con, conta_id, transacoes)]


def test_incerto_quando_so_o_valor_diz_que_e_pagamento_do_cartao(con, corrente, cartao):
    pix, fatura = _t("2026-12-20", -300_00, "PIX ENVIADO"), PAGA[0]
    assert _incertos(con, corrente, [fatura]) == [("fatura", False)]            # a descrição diz
    importar.importar(con, cartao, COMPRA + CREDITO)
    assert _incertos(con, corrente, [pix]) == [("fatura", True)]
    assert _incertos(con, corrente, [fatura]) == [("fatura", False)]


def test_incerto_na_fatura_aberta_do_mesmo_valor(con, corrente, cartao):
    importar.importar(con, cartao, COMPRA)
    assert _incertos(con, corrente, [_t("2027-01-04", -300_00, "BOLETO 123")]) == [("fatura", True)]
    assert _incertos(con, corrente, [_t("2027-01-04", -300_00, "Pagamento de fatura")]) == [("fatura", False)]


@pytest.mark.parametrize("descricao, incerto", [("PIX ENVIADO", True), ("Pagamento de fatura", False)])
def test_incerto_na_despesa_que_vira_pagamento(con, corrente, cartao, descricao, incerto):
    importar.importar(con, corrente, [_t("2026-12-20", -300_00, descricao)])
    assert _incertos(con, cartao, CREDITO) == [("lancamento", incerto)]


def test_incerto_quando_passa_de_5_dias(con, corrente, cartao):
    banco.lancar(con, "2026-12-20", "", 300_00, "transferencia", corrente, conta_destino_id=cartao)
    assert _incertos(con, corrente, [_t("2026-12-15", -300_00, "Pagamento de fatura")]) == [("lancamento", False)]
    assert _incertos(con, corrente, [_t("2026-12-14", -300_00, "Pagamento de fatura")]) == [("lancamento", True)]


def test_conta_a_pagar_e_parcela_do_cartao_nao_sao_incertas(con, corrente, cartao):
    fixas.salvar(con, "Luz", 150_00, 10, corrente, "Contas da casa", "2026-12")
    assert _incertos(con, corrente, [_t("2026-12-14", -150_00, "ENEL")]) == [("item", False)]
    did = dividas.salvar(con, "Celular Loja Sul", "2027-01-01", 120_00, 10, 5, cartao)
    linha = [_t("2026-12-03", -120_00, "LOJA SUL 1/10")]
    assert _incertos(con, cartao, linha) == [("parcela", False)]
    # despesa criada pelo "Paguei": a data é a do clique, quem diz que é ela são a fatura e a descrição
    apagar.pagar(con, f"fatura:{cartao}:2027-01", corrente, "2026-12-20")
    assert dividas.obter(con, did)["pagas"] == 1
    assert _incertos(con, cartao, linha) == [("lancamento", False)]


# ---------------------------------------------------------------- parcela no cartão
def test_parcela_no_extrato_do_cartao(con, cartao):
    did = dividas.salvar(con, "Celular Loja Sul", "2027-01-01", 120_00, 10, 5, cartao)
    linha = _t("2026-12-03", -120_00, "LOJA SUL 1/10")
    assert _pares(con, cartao, [_t("2026-12-03", -120_00, "Farmácia Central")]) == []
    assert _pares(con, cartao, [_t("2026-11-03", -120_00, "LOJA SUL")]) == []        # outro ciclo
    assert _pares(con, cartao, [linha]) == [(0, "parcela", f"parcela:{did}:2027-01")]
    _confirmar(con, cartao, [linha])
    fat = _item(con, f"fatura:{cartao}:2027-01")
    assert fat["valor"] == 120_00 and len(fat["partes"]) == 1
    assert dividas.obter(con, did)["pagas"] == 1
    assert _lancs(con)[0]["categoria"] == dividas.CATEGORIA
    assert importar.importar(con, cartao, [linha])["duplicados"] == 1


def test_parcela_em_cartao_sem_fatura_configurada(con):
    cartao = banco.salvar_conta(con, "Cartão", "cartao", 0)
    did = dividas.salvar(con, "Celular Loja Sul", "2026-12-01", 120_00, 10, 5, cartao)
    linha = [_t("2026-12-03", -120_00, "LOJA SUL 1/10")]
    assert _pares(con, cartao, linha) == [(0, "parcela", f"parcela:{did}:2026-12")]
    _confirmar(con, cartao, linha)
    assert dividas.obter(con, did)["pagas"] == 1
    assert apagar.divida_total(con)["total"] == 120_00 * 10


def test_conta_fixa_no_cartao(con, cartao):
    fid = fixas.salvar(con, "Streaming", 40_00, 10, cartao, "Assinaturas", "2026-12", "2026-12")
    linha = [_t("2026-12-10", -40_00, "STREAM.COM")]
    assert _pares(con, cartao, linha) == [(0, "item", f"fixa:{fid}:2026-12")]
    _confirmar(con, cartao, linha)
    assert apagar.do_mes(con, "2026-12")["itens"] == []
    assert _item(con, f"fatura:{cartao}:2027-01")["valor"] == 40_00


# ---------------------------------------------------------------- corretora
def test_compra_de_acao_no_extrato_da_corretora(con):
    rico = banco.achar_conta(con, "rico")["id"]
    inv.registrar_operacao(con, "2026-12-10", "BBAS3", "compra", 10, 20_00, conta_id=rico)
    lid = _lancs(con)[0]["id"]
    linhas = [_t("2026-12-12", -200_00, "Liquidação Bovespa")]
    assert _pares(con, rico, linhas) == [(0, "lancamento", str(lid))]
    assert _confirmar(con, rico, linhas)["novos"] == 0
    assert _saldo(con, rico) == -200_00
    assert _lancs(con)[0]["origem"] == "investimento"


def test_situacao_de_cada_linha_do_arquivo(con, corrente, cartao):
    linhas = [{"data": "2026-12-10", "valor": -50_00, "descricao": "Mercado Bom", "fitid": "1"},
              {"data": "2026-12-11", "valor": -70_00, "descricao": "Farmácia", "fitid": "2"},
              {"data": "2026-12-12", "valor": 0, "descricao": "Saldo", "fitid": "3"},
              {"data": "2026-12-13", "valor": 90_00, "descricao": "Salário", "fitid": "4"}]
    importar.importar(con, corrente, linhas[1:2])
    banco.lancar(con, "2026-12-09", "Mercado", 50_00, "despesa", corrente)
    r = conciliar.situacoes(con, corrente, linhas)
    assert [x["situacao"] for x in r] == ["par", "repetida", "zero", "nova"]
    assert r[0]["par"]["acao"] == "lancamento" and r[3]["categoria"] == "Salário"
    r = conciliar.situacoes(con, cartao, [{"data": "2026-12-10", "valor": 51_00, "descricao": "Pagamento recebido",
                                           "fitid": None}])
    assert r[0]["situacao"] == "pagamento"


# ---------------------------------------------------------------- o que já está lançado ganha do que está em aberto
def test_conta_fixa_ja_lancada_ganha_do_item_em_aberto(con, corrente):
    """/gasto da luz no dia seguinte ao vencimento: a linha do dia do vencimento é esse gasto, e não outro pagamento."""
    fixas.salvar(con, "Luz", 150_00, 20, corrente, "Contas da casa", "2026-12")
    lid = banco.lancar(con, "2026-12-22", "luz", 150_00, "despesa", corrente)
    extrato = [_t("2026-12-20", -150_00, "ENEL DISTRIBUICAO", "1")]
    assert _pares(con, corrente, extrato) == [(0, "lancamento", str(lid))]
    _confirmar(con, corrente, extrato)
    assert len(_lancs(con)) == 1 and _saldo(con, corrente) == -150_00

    # um segundo pagamento de verdade ainda encontra a conta
    extrato.append(_t("2026-12-21", -150_00, "ENEL DISTRIBUICAO", "2"))
    assert [(p[0], p[1]) for p in _pares(con, corrente, extrato)] == [(1, "item")]


def test_duas_linhas_iguais_uma_lancada_e_uma_em_aberto(con, corrente):
    fixas.salvar(con, "Luz", 150_00, 20, corrente, "Contas da casa", "2026-12")
    lid = banco.lancar(con, "2026-12-17", "conserto", 150_00, "despesa", corrente)
    extrato = [_t("2026-12-17", -150_00, "PIX JOAO", "1"), _t("2026-12-20", -150_00, "ENEL", "2")]
    assert [(p[1], p[2].split(":")[0]) for p in _pares(con, corrente, extrato)] == [("lancamento", str(lid)), ("item", "fixa")]


def test_fatura_ja_paga_ganha_da_fatura_anterior_em_aberto(con, corrente):
    cartao = banco.salvar_conta(con, "Cartão Roxo", "cartao", 0, dia_fechamento=3, dia_vencimento=10, fatura_desde="2026-10")
    banco.lancar(con, "2026-09-20", "compra", 900_00, "despesa", cartao)
    banco.lancar(con, "2026-10-20", "compra", 800_00, "despesa", cartao)
    lid = banco.lancar(con, "2026-11-09", "Paguei o cartão", 800_00, "transferencia", corrente, conta_destino_id=cartao)
    extrato = [_t("2026-11-10", -800_00, "Pagamento cartao Roxo", "2")]
    assert _pares(con, corrente, extrato) == [(0, "lancamento", str(lid))]
    _confirmar(con, corrente, extrato)
    assert _saldo(con, corrente) == -800_00
