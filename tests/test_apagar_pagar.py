"""Pagar e desfazer: parcela, conta fixa e fatura, sem contar duas vezes e sem deixar resto."""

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


def test_desfazer_mantem_a_transferencia_digitada(con, corrente, cartao, fatura):
    lid = _transferir(con, corrente, cartao, 628_00)
    apagar.desfazer(con, 1)
    assert banco.lancamento(con, lid)["valor"] == 628_00
    assert (_item(con, fatura)["falta"], dividas.obter(con, 1)["pagas"]) == (628_00, 0)


def test_transferencia_que_nao_paga_fatura(con, corrente, cartao):
    nu = banco.achar_conta(con, "nubank")["id"]
    sem_dias = banco.salvar_conta(con, "Sem dias", "cartao", 0)
    _transferir(con, corrente, cartao, 10_00)          # nenhuma fatura aberta
    banco.lancar(con, "2026-12-10", "Loja", 100_00, "despesa", cartao)
    _transferir(con, corrente, nu, 10_00)
    _transferir(con, corrente, sem_dias, 10_00)
    _transferir(con, sem_dias, cartao, 10_00)
    _transferir(con, corrente, cartao, 10_00, origem="importacao")
    assert _foto(con)["fin_pagamentos"] == []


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
