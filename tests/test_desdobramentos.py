"""Desdobramento, bonificação e grupamento lançados sozinhos: conferência, conta, repetição, aviso e desfazer.

Empresas, preços e quantidades inventados. Nada sai para a internet."""

import asyncio
import base64
import json
import threading
import time
from datetime import datetime
from types import SimpleNamespace

import openpyxl
import pytest
from telegram.ext import CommandHandler

from cerebro import rotina_pessoal
from cerebro.coleta import b3_dividendos, cotahist
from cerebro.coleta.b3_dividendos import ErroB3, EventoCotas
from cerebro.financas import banco as fin
from cerebro.investimentos import banco, carteira, cotacoes, desdobramentos, dividendos, evolucao, historico
from cerebro.investimentos.importar_b3 import importar_b3
from cerebro.investimentos.importar_planilha import importar_planilha
from cerebro.longo_prazo import metas
from cerebro.relatorios import pessoal
from cerebro.telegram import bot, cmd_investimentos as cmd
from comum import pessoal_db
from comum.estado import EstadoRobo
from comum.rede import ErroDownload

CONFERIR = desdobramentos.conferir_agora        # a de verdade: nos testes ela é trocada por uma que não faz nada
DIA = "2025-12-10"          # quarta-feira
VESPERA = "2025-12-09"


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    c = pessoal_db.conectar()
    banco.criar_tabelas(c)
    yield c
    c.close()


def _op(con, data, op, q, preco=2000, ticker="ABCD3", corretora=None, no_dia=True):
    """`no_dia`: lançada no próprio dia, e por isso na quantidade da época. Sem isso, é lançada agora."""
    id_ = banco.registrar_operacao(con, data, ticker, op, q, preco, corretora=corretora)
    if no_dia:
        con.execute("UPDATE inv_operacoes SET criado_em = ? WHERE id = ?", (data + " 12:00:00", id_))
        con.commit()
    return id_


def _precos(con, *linhas, ticker="ABCD3"):
    con.executemany("INSERT OR REPLACE INTO inv_precos_dia VALUES (?, ?, ?)", [(ticker, d, v) for d, v in linhas])
    con.commit()


def _yahoo(con, fator, dia=DIA, ticker="ABCD3"):
    con.execute("INSERT OR REPLACE INTO inv_eventos_cota VALUES (?, ?, 'desdobramento', ?)", (ticker, dia, fator))
    con.commit()


def _b3(fator, com=VESPERA, especie=None, classe="ACNOR"):
    especie = especie or ("grupamento" if fator < 1 else "desdobramento")
    return lambda raiz: [EventoCotas(classe, com, fator, especie)]


def _sem_b3(raiz):
    raise ErroDownload("fora do ar")


def _nada(*_):
    return []


def _lancar(con, b3=_sem_b3, precos=None):
    return desdobramentos.lancar(con, b3, lambda ticker, anos: precos or {})


def _pos(con, ticker="ABCD3"):
    return next((p for p in carteira.calcular(con, incluir_zeradas=True) if p.ticker == ticker), None)


def _cotas(con, ticker="ABCD3"):
    return _pos(con, ticker).quantidade


def _motivos(con):
    return [d["motivo"] for d in carteira.desdobramentos_pendentes(con)]


# ---------------------------------------------------------------- a conta
def test_desdobramento_confirmado_pela_b3(con):
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    assert _lancar(con, _b3(2)) == {"lancados": 1, "pendentes": 0}
    p = _pos(con)
    assert (p.quantidade, p.custo, p.preco_medio) == (60, 60000, 1000)
    assert (p.quantidade_em(VESPERA), p.quantidade_em(DIA)) == (30, 60)
    assert carteira.calcular(con, ate=VESPERA)[0].quantidade == 30
    assert carteira.desdobramentos_pendentes(con) == [] and len(banco.operacoes(con)) == 1


def test_operacoes_do_dia_ja_sao_na_cota_nova(con):
    _op(con, VESPERA, "compra", 30)
    _op(con, DIA, "compra", 5, 1000)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    assert _cotas(con) == 65


def test_grupamento_e_fracao_por_corretora(con):
    _op(con, "2025-01-10", "compra", 25, 100, corretora="XP")
    _op(con, "2025-01-10", "compra", 17, 100, corretora="Rico")
    _yahoo(con, 0.1)
    _lancar(con, _b3(0.1))
    p = _pos(con)
    assert (p.quantidade, p.custo) == (3, 4200)         # 2 + 1: juntas dariam 4
    (a,) = carteira.automaticos(con)
    assert a["fracao"] == pytest.approx(1.2)


def test_bonificacao_arredonda_para_baixo_em_cada_corretora(con):
    _op(con, "2025-01-10", "compra", 15, corretora="XP")
    _op(con, "2025-01-10", "compra", 15, corretora="Rico")
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    assert _cotas(con) == 32 and _pos(con).custo == 60000
    _op(con, "2026-01-12", "venda", 32, corretora="XP")         # vendeu numa só: a conta continua fechando
    assert _cotas(con) == 0


def test_corretora_que_ficou_negativa_junta_tudo(con):
    _op(con, "2025-01-10", "compra", 30)
    _op(con, "2025-02-10", "venda", 5, corretora="XP")
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1))
    assert _cotas(con) == 27


def test_fator_periodico_nao_perde_cota(con):
    _op(con, "2025-01-10", "compra", 3000)
    _yahoo(con, 0.333333)
    _lancar(con, _b3(0.33333333333))
    assert _cotas(con) == 1000


def test_menos_de_uma_cota_fica_no_aviso(con):
    _op(con, "2025-01-10", "compra", 5)
    _yahoo(con, 0.1)
    _lancar(con, _b3(0.1))
    assert _cotas(con) == 5 and "fração" in _motivos(con)[0]


def test_vendeu_depois_do_desdobramento_sem_ele_lancado(con):
    """Pelo arquivo da B3 a venda de 20 entra mesmo com 10 cotas no site: a carteira parecia vazia."""
    _op(con, "2025-01-10", "compra", 15)
    banco.registrar_operacao(con, "2026-01-12", "ABCD3", "venda", 20, 1100, chave="b3|1")
    _yahoo(con, 2)
    assert _cotas(con) == 0
    _lancar(con, _b3(2))
    p = _pos(con)
    assert p.quantidade == 10 and p.lucro_realizado == 2000 and p.custo == 10000


# ---------------------------------------------------------------- recalcula
def test_operacao_antiga_muda_e_a_quantidade_acompanha(con):
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    nova = _op(con, "2025-03-10", "compra", 10)
    assert _cotas(con) == 80
    _op(con, "2025-04-10", "venda", 5)
    assert _cotas(con) == 70
    assert banco.apagar_operacao(con, nova) and _cotas(con) == 50


def test_venda_conferida_na_cota_do_dia(con):
    compra = _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    with pytest.raises(banco.ErroCampo, match="tinha 30"):
        _op(con, VESPERA, "venda", 31)
    _op(con, "2026-01-12", "venda", 50, 1000)
    with pytest.raises(banco.ErroCampo, match="no máximo 5 cotas"):
        _op(con, "2025-06-10", "venda", 10)             # 10 antigas são 20 das novas, e só sobraram 10
    _op(con, "2025-06-10", "venda", 5)
    assert _cotas(con) == 0
    with pytest.raises(ValueError, match="Não apaguei"):
        banco.apagar_operacao(con, compra)


# ---------------------------------------------------------------- conferência
def test_sem_segunda_prova_fica_o_aviso_com_o_motivo(con):
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 1.05)
    assert "20h" in _motivos(con)[0]                    # ainda não conferido
    precos = {VESPERA: 21.0, DIA: 20.0}                 # 5% cabe num dia comum: não prova
    assert _lancar(con, precos=precos) == {"lancados": 0, "pendentes": 1}
    assert _cotas(con) == 30 and "não respondeu" in _motivos(con)[0]
    _lancar(con, _nada, precos)
    assert "não mostra" in _motivos(con)[0]
    _lancar(con, _b3(1.02), precos)
    assert "número diferente" in _motivos(con)[0]
    assert carteira.automaticos(con) == []
    _lancar(con, _b3(1.05, especie="bonificacao"))      # no dia seguinte a B3 mostra
    assert _cotas(con) == 31


@pytest.mark.parametrize("fator, antes, depois, vale", [
    (2, 40.0, 20.6, True), (2, 40.0, 19.0, True), (2, 40.0, 38.0, False), (2, 40.0, 13.3, False), (10, 100.0, 10.4, True),
    (0.1, 1.0, 9.6, True), (0.1, 1.0, 1.02, False), (1.2, 12.0, 10.0, False), (1.6, 16.0, 10.0, False)])
def test_prova_pelo_salto_do_preco_oficial(con, fator, antes, depois, vale):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, fator)
    precos = {"2025-12-05": antes, "2025-12-08": antes * 1.01, VESPERA: antes, DIA: depois, "2025-12-11": depois}
    assert _lancar(con, precos=precos)["lancados"] == vale
    assert _cotas(con) == (100 * fator if vale else 100)


def test_dia_vem_do_salto_ou_da_b3_e_nao_do_yahoo(con):
    _op(con, "2025-01-10", "compra", 10)
    _op(con, DIA, "compra", 1, 1000)
    _yahoo(con, 2, "2025-12-12")
    _lancar(con, _b3(2))
    assert _cotas(con) == 21
    _op(con, "2025-01-10", "compra", 10, ticker="EFGH3")
    _op(con, DIA, "compra", 1, 1000, ticker="EFGH3")
    _yahoo(con, 2, "2025-12-12", "EFGH3")
    _lancar(con, precos={VESPERA: 20.0, DIA: 10.0, "2025-12-11": 10.1, "2025-12-12": 10.0})
    assert _cotas(con, "EFGH3") == 21


def test_preco_da_epoca_do_yahoo_nao_serve_de_prova(con):
    """O fechamento guardado já foi refeito com o próprio fator do Yahoo: um evento falso criaria o salto."""
    _op(con, "2025-01-10", "compra", 10)
    _yahoo(con, 2)
    con.executemany("INSERT INTO inv_precos_dia VALUES ('ABCD3', ?, ?)", [(VESPERA, 40.0), (DIA, 20.0)])
    con.commit()
    assert _lancar(con)["lancados"] == 0


def test_b3_mostra_outra_mudanca_na_empresa(con):
    _op(con, "2025-01-10", "compra", 10)
    _yahoo(con, 2)
    _lancar(con, _b3(None, especie="outro"), {VESPERA: 40.0, DIA: 20.0})        # cisão: o preço cai, as cotas não mudam
    assert _cotas(con) == 10 and "outro tipo de mudança" in _motivos(con)[0]


def test_b3_de_outra_classe_nao_serve(con):
    _op(con, "2025-01-10", "compra", 10)
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, classe="ACNPR"))
    assert _cotas(con) == 10


def test_dois_eventos_da_b3_no_mesmo_dia(con):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 2.2)
    dois = lambda r: [EventoCotas("ACNOR", VESPERA, 2, "desdobramento"), EventoCotas("ACNOR", VESPERA, 1.1, "bonificacao")]  # noqa: E731
    _lancar(con, dois)
    assert _cotas(con) == 220
    _op(con, "2025-01-10", "compra", 1055, ticker="EFGH3")
    _yahoo(con, 0.2, ticker="EFGH3")
    # grupamento seguido de desdobramento: a fração sai entre um e outro, e não dá para saber quanto sobra
    _lancar(con, lambda r: [EventoCotas("ACNOR", VESPERA, 0.01, "grupamento"), EventoCotas("ACNOR", VESPERA, 20, "desdobramento")])
    assert _cotas(con, "EFGH3") == 1055


def test_b3_fora_do_ar_nao_e_chamada_de_novo(con):
    pedidos = []

    def cai(raiz):
        pedidos.append(raiz)
        raise ErroDownload("tempo esgotado")
    for t in ("AAAA3", "BBBB3", "CCCC3"):
        _op(con, "2025-01-10", "compra", 10, ticker=t)
        _yahoo(con, 2, ticker=t)
    _lancar(con, cai)
    assert pedidos == ["AAAA"]
    pedidos.clear()

    def estranha(raiz):
        pedidos.append(raiz)
        raise ErroB3("mudou")
    _lancar(con, estranha)                              # resposta estranha de uma não impede as outras
    assert len(pedidos) == 3


def test_compras_antigas_ja_corrigidas_a_mao(con):
    _op(con, "2025-01-10", "compra", 60, 1010, no_dia=False)          # foi a 30 cotas de R$ 20,20: ele refez na cota nova
    con.execute("INSERT INTO inv_precos_dia VALUES ('ABCD3', '2025-01-10', 20.1)")
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    assert _cotas(con) == 60 and "já parecem" in _motivos(con)[0]


def test_ainda_vai_valer(con):
    _op(con, "2025-01-10", "compra", 10)
    hoje = banco.agora()[:10]
    _yahoo(con, 2, hoje)
    _lancar(con, _b3(2, com=hoje))
    assert _cotas(con) == 10 and "só vale a partir" in _motivos(con)[0]


# ---------------------------------------------------------------- nunca duas vezes
def test_rodar_de_novo_nao_repete(con):
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    assert _lancar(con, _b3(2)) == {"lancados": 0, "pendentes": 0}
    assert _cotas(con) == 60


@pytest.mark.parametrize("outro", ["2025-12-08", "2025-12-12", "2025-12-17"])
def test_yahoo_muda_a_data_ou_repete(con, outro):
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    _yahoo(con, 2, outro)
    assert len(carteira.desdobramentos_pendentes(con)) == 1
    _lancar(con, _b3(2))
    assert _cotas(con) == 60 and _lancar(con, _b3(2))["lancados"] == 0
    con.execute("DELETE FROM inv_eventos_cota")
    _yahoo(con, 2, outro)
    assert _lancar(con, _b3(2)) == {"lancados": 0, "pendentes": 0} and _cotas(con) == 60


def test_dois_desdobramentos_de_verdade(con):
    _op(con, "2025-01-10", "compra", 10)
    _yahoo(con, 2, "2025-03-12")
    _yahoo(con, 2, DIA)
    _lancar(con, lambda r: [EventoCotas("ACNOR", d, 2, "desdobramento") for d in ("2025-03-11", VESPERA)])
    p = _pos(con)
    assert (p.quantidade_em("2025-03-12"), p.quantidade) == (20, 40)


def test_ja_lancado_a_mao(con):
    _op(con, "2025-01-10", "compra", 30)
    _op(con, "2025-12-15", "compra", 30, 0)
    _yahoo(con, 2)
    assert _lancar(con, _b3(2)) == {"lancados": 0, "pendentes": 0}
    assert _cotas(con) == 60 and carteira.automaticos(con) == []


def test_dispensado_nao_entra(con):
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    banco.dispensar_desdobramento(con, "ABCD3", DIA)
    _yahoo(con, 2, "2025-12-12")                        # o Yahoo mudou a data depois
    _lancar(con, _b3(2))
    assert _cotas(con) == 30 and carteira.desdobramentos_pendentes(con) == []


def test_desfeito_nao_volta_e_pode_refazer(con):
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    (a,) = carteira.automaticos(con)
    assert desdobramentos.desfazer(con, a["ajuste"])["ticker"] == "ABCD3"
    _yahoo(con, 2, "2025-12-12")
    _lancar(con, _b3(2))
    assert _cotas(con) == 30 and carteira.desdobramentos_pendentes(con) == []
    assert desdobramentos.refazer(con, a["ajuste"]) and _cotas(con) == 60
    assert desdobramentos.desfazer(con, 999) is None


def test_desfazer_nao_deixa_venda_sem_cota(con):
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    _op(con, "2026-01-12", "venda", 50, 1000)
    with pytest.raises(ValueError, match="faltariam cotas"):
        desdobramentos.desfazer(con, carteira.automaticos(con)[0]["ajuste"])
    assert _cotas(con) == 10


def _planilha(caminho, *linhas):
    wb = openpyxl.Workbook()
    aba = wb.active
    aba.title = "Operações - B3"
    aba.append(["Operação", "Data", "Código", "Quantidade", "Cotação", "Nome Empresa", "Tipo", "Total"])
    for op, dia, q, preco in linhas:
        aba.append([op, datetime.fromisoformat(dia), "ABCD3", q, preco, "ABCD S.A.", "Ações", q * preco])
    wb.save(caminho)
    return caminho


@pytest.mark.parametrize("dia_planilha", ["2025-12-05", DIA, "2025-12-18"])
@pytest.mark.parametrize("planilha_antes", [False, True])
def test_planilha_traz_a_mesma_bonificacao(con, tmp_path, dia_planilha, planilha_antes):
    arquivo = _planilha(tmp_path / "x.xlsx", ("Compra", "2025-01-10", 100, 20), ("Compra", dia_planilha, 10, 0))
    _precos(con, ("2025-01-10", 20.1))
    if planilha_antes:
        importar_planilha(con, arquivo)
    else:
        importar_planilha(con, _planilha(tmp_path / "y.xlsx", ("Compra", "2025-01-10", 100, 20)))
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    assert _cotas(con) == 110
    for _ in range(2):
        importar_planilha(con, arquivo)
        _lancar(con, _b3(1.1, especie="bonificacao"))
        assert _cotas(con) == 110 and _pos(con).custo == 200000
    bonus = next(o for o in banco.operacoes(con) if o["valor"] == 0)
    banco.apagar_operacao(con, bonus["id"])             # sem a da planilha, vale a automática
    _lancar(con, _b3(1.1, especie="bonificacao"))
    assert _cotas(con) == 110


def test_importada_com_quantidade_diferente_vence_e_avisa(con):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    _op(con, DIA, "compra", 40, 0)                      # só de uma corretora
    assert _cotas(con) == 140 and "sem custo" in _motivos(con)[0]
    _lancar(con, _b3(2))
    assert _cotas(con) == 140
    _op(con, DIA, "compra", 60, 0)
    assert _cotas(con) == 200 and _motivos(con) == []


def test_bonificacao_seguinte_nao_vira_a_anterior(con):
    """30 cotas do desdobramento de março, automático, e 30 da bonificação de dezembro, vinda da planilha."""
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2, "2025-03-12")
    _lancar(con, _b3(2, com="2025-03-11"))
    _yahoo(con, 1.5)
    _op(con, DIA, "compra", 30, 0)
    p = _pos(con)
    assert (p.quantidade_em("2025-03-12"), p.quantidade) == (60, 90)


def test_arquivo_da_b3_nao_repete(con, tmp_path):
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    wb = openpyxl.Workbook()
    wb.active.append(["Entrada/Saída", "Data", "Movimentação", "Produto", "Instituição", "Quantidade", "Preço unitário", "Valor da Operação"])
    wb.active.append(["Credito", "11/12/2025", "Desdobro", "ABCD3 - ABCD S.A.", "XP INVESTIMENTOS", 30, "-", "-"])
    wb.save(tmp_path / "m.xlsx")
    for _ in range(2):
        importar_b3(con, tmp_path / "m.xlsx")
        assert _cotas(con) == 60


def test_duas_rotinas_ao_mesmo_tempo(con):
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    juntas, erros = threading.Barrier(2), []

    def rodar(com):
        def b3(raiz):
            juntas.wait(5)                              # as duas já leram o que estava pendente
            return [EventoCotas("ACNOR", com, 2, "desdobramento")]
        c = pessoal_db.conectar()
        try:
            desdobramentos.lancar(c, b3, lambda *a: {})
        except Exception as e:
            erros.append(e)
        finally:
            c.close()
    linhas = [threading.Thread(target=rodar, args=(d,)) for d in (VESPERA, DIA)]
    [t.start() for t in linhas]
    [t.join() for t in linhas]
    assert not erros and _cotas(con) == 60 and len(carteira.automaticos(con)) == 1


# ---------------------------------------------------------------- dúvida: só o aviso
def _suspenso(con):
    (d,) = carteira.desdobramentos_pendentes(con)
    return d["suspenso"]


@pytest.mark.parametrize("preco, mercado", [(1700, 34.0), (1700, None), (1, 20.0), (1, None)])
def test_bonificacao_lancada_a_mao_com_custo(con, preco, mercado):
    """100 cotas e mais 10 digitadas com preço: não pode virar 120."""
    _op(con, "2025-01-10", "compra", 100)
    if mercado:
        _precos(con, ("2025-12-12", mercado))
    _yahoo(con, 1.1)
    _op(con, "2025-12-12", "compra", 10, preco)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    assert _cotas(con) == 110 and not _suspenso(con) and "lançada com preço" in _motivos(con)[0]
    assert _lancar(con, _b3(1.1, especie="bonificacao"))["lancados"] == 0 and _cotas(con) == 110


def test_linha_da_planilha_sem_preco_e_com_total(con):
    _op(con, "2025-01-10", "compra", 100)
    banco.registrar_operacao(con, DIA, "ABCD3", "compra", 10, 0, chave="op|1", valor=17000, origem="planilha")
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    assert _cotas(con) == 110 and "lançada com preço" in _motivos(con)[0]


def test_bonificacao_com_custo_lancada_antes_da_data(con):
    _op(con, "2025-01-10", "compra", 100)
    _op(con, "2025-12-05", "compra", 10, 1700)
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    assert _cotas(con) == 110 and len(_motivos(con)) == 1


def test_uma_parte_do_desdobramento_a_um_centavo(con):
    _op(con, "2025-01-10", "compra", 60, corretora="XP")
    _op(con, "2025-01-10", "compra", 40, corretora="Rico")
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    _op(con, DIA, "compra", 40, 1, corretora="Rico")
    assert _cotas(con) == 140 and _suspenso(con)


def test_compra_de_verdade_perto_da_data_nao_atrapalha(con):
    _op(con, "2025-01-10", "compra", 100)
    _precos(con, ("2025-12-12", 18.3))
    _op(con, "2025-12-12", "compra", 10, 1800)
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    assert _cotas(con) == 120 and _motivos(con) == []


def test_planilha_ja_corrigida_chega_depois_do_lancamento(con, tmp_path, monkeypatch):
    enviados = []
    monkeypatch.setattr(desdobramentos.avisos, "enviar", lambda t: enviados.append(t) or True)
    _op(con, "2025-01-10", "compra", 10)
    _precos(con, ("2025-01-10", 20.0), ("2025-02-10", 20.2))
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    desdobramentos.avisar(con)
    assert _cotas(con) == 20
    importar_planilha(con, _planilha(tmp_path / "x.xlsx", ("Compra", "2025-02-10", 200, 10)))
    assert _cotas(con) == 210 and _suspenso(con) and "quantidade nova" in _motivos(con)[0]      # e não 420
    for _ in range(2):
        _lancar(con, _b3(2))
        desdobramentos.avisar(con)
    assert len(enviados) == 2 and "Tirei da conta" in enviados[1] and "ABCD3" in enviados[1] and "210" in enviados[1]
    # a linha errada sai: volta a valer, e a mudança é contada de novo
    banco.apagar_operacao(con, max(o["id"] for o in banco.operacoes(con)))
    desdobramentos.avisar(con)
    assert _cotas(con) == 20 and _motivos(con) == [] and len(enviados) == 3 and "agora tem 20" in enviados[2]


def test_suspenso_e_dispensado_nao_volta(con):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    bonus = _op(con, "2025-12-05", "compra", 10, 1700)
    banco.dispensar_desdobramento(con, "ABCD3", DIA)
    assert _motivos(con) == [] and _cotas(con) == 110
    _precos(con, ("2025-12-05", 17.0))              # o preço chegou e a dúvida acabou
    assert _cotas(con) == 110
    banco.apagar_operacao(con, bonus)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    assert _cotas(con) == 100


@pytest.mark.parametrize("fator, preco, fechamento, vale", [
    (2, 2000, 20.5, True), (2, 2000, None, False), (2, 1000, 20.0, False), (2, 1500, 20.0, False), (2, 1800, 20.0, False),
    (1.1, 2000, 20.2, True), (1.1, 1820, 20.0, False), (1.1, 1910, 20.0, False), (1.02, 2000, 20.0, False),
    (0.1, 200, 2.02, True), (0.1, 2000, 2.0, False)])
def test_compra_antiga_lancada_agora_precisa_bater_com_a_epoca(con, fator, preco, fechamento, vale):
    _op(con, "2025-01-10", "compra", 100, preco, no_dia=False)
    if fechamento:
        _precos(con, ("2025-01-10", fechamento))
    _yahoo(con, fator)
    _lancar(con, _b3(fator))
    assert _cotas(con) == (pytest.approx(100 * fator) if vale else 100)
    assert len(_motivos(con)) == (not vale)


def test_arquivo_da_b3_e_lancamento_da_epoca_dispensam_o_preco(con):
    banco.registrar_operacao(con, "2025-01-10", "ABCD3", "compra", 50, 2000, chave="b3|1", origem="b3")
    _op(con, "2025-02-10", "compra", 50)
    _yahoo(con, 1.02)
    _lancar(con, _b3(1.02, especie="bonificacao"))
    assert _cotas(con) == 102


def test_o_que_foi_vendido_antes_nao_traz_duvida(con):
    _op(con, "2025-01-10", "compra", 100, no_dia=False)
    _op(con, "2025-02-10", "venda", 100, no_dia=False)
    _op(con, "2025-03-10", "compra", 30)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    assert _cotas(con) == 60


def test_venda_de_verdade_nao_cancela_o_grupamento(con):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 0.5)
    _lancar(con, _b3(0.5))
    assert _cotas(con) == 50
    _op(con, "2025-12-15", "venda", 50, 4000)
    assert _cotas(con) == 0 and _motivos(con) == []


def test_grupamento_lancado_como_venda_a_um_centavo(con):
    _op(con, "2025-01-10", "compra", 100)
    _op(con, DIA, "venda", 90, 1)
    _yahoo(con, 0.1)
    _lancar(con, _b3(0.1))
    assert _cotas(con) == 10 and "venda" in _motivos(con)[0]


def test_lancamento_que_deixaria_venda_sem_cotas(con):
    _op(con, "2025-01-10", "compra", 100)
    _op(con, "2026-02-10", "venda", 60, 4000)
    _yahoo(con, 0.5)
    _lancar(con, _b3(0.5))
    assert _cotas(con) == 40 and "faltariam cotas" in _motivos(con)[0]
    with pytest.raises(ValueError, match="faltariam cotas"):
        desdobramentos.confirmar(con, "ABCD3", DIA)


@pytest.mark.parametrize("dia, total", [("2025-12-12", 205), ("2025-12-08", 210)])
def test_cotas_sem_custo_de_outra_coisa(con, dia, total):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    _op(con, dia, "compra", 5, 0)
    assert _cotas(con) == total and _motivos(con) == []
    assert "também 5 sem custo" in desdobramentos.texto(carteira.automaticos(con)[0])


def test_parte_que_e_de_uma_corretora_fica_em_duvida(con):
    _op(con, "2025-01-10", "compra", 95, corretora="XP")
    _op(con, "2025-01-10", "compra", 5, corretora="Rico")
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    _op(con, DIA, "compra", 5, 0, corretora="Rico")
    assert _cotas(con) == 105 and _suspenso(con)


def test_refazer_confere_as_vendas(con):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 0.5)
    _lancar(con, _b3(0.5))
    numero = carteira.automaticos(con)[0]["ajuste"]
    desdobramentos.desfazer(con, numero)
    _op(con, "2026-01-12", "venda", 80, 4000)
    with pytest.raises(ValueError, match="Não lancei de novo"):
        desdobramentos.refazer(con, numero)
    assert _cotas(con) == 20


# ---------------------------------------------------------------- a pessoa confirma
@pytest.mark.parametrize("fator, total", [(1.05, 105), (0.1, 10)])
def test_lancar_pelo_aviso(con, monkeypatch, fator, total):
    enviados = []
    monkeypatch.setattr(desdobramentos.avisos, "enviar", lambda t: enviados.append(t) or True)
    _op(con, "2025-01-10", "compra", 100, no_dia=False)         # sem preço: dúvida, que a palavra da pessoa resolve
    _yahoo(con, fator)
    _lancar(con)
    (d,) = carteira.desdobramentos_pendentes(con)
    assert (d["hoje"], d["ficaria"]) == (100, total)
    assert desdobramentos.confirmar(con, "ABCD3", DIA) and _cotas(con) == total and _pos(con).custo == 200000
    assert desdobramentos.confirmar(con, "ABCD3", DIA) is None
    _lancar(con)
    desdobramentos.avisar(con)
    assert _cotas(con) == total and _motivos(con) == [] and enviados == []
    con.execute("DELETE FROM inv_eventos_cota")                 # o Yahoo muda a data
    _yahoo(con, fator, "2025-12-12")
    assert _cotas(con) == total and _motivos(con) == []


def test_confirmado_volta_a_dar_duvida_com_operacao_nova(con):
    _op(con, "2025-01-10", "compra", 100, no_dia=False)
    _yahoo(con, 2)
    desdobramentos.confirmar(con, "ABCD3", DIA)
    assert _cotas(con) == 200
    _op(con, "2025-02-10", "compra", 50, no_dia=False)
    assert _cotas(con) == 150 and _suspenso(con)
    desdobramentos.confirmar(con, "ABCD3", DIA)
    assert _cotas(con) == 300


def test_confirmar_o_que_estava_suspenso(con):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    _op(con, "2025-12-05", "compra", 10, 1700)                  # compra de verdade, sem preço guardado
    assert carteira.desdobramentos_pendentes(con)[0]["ficaria"] == 121
    desdobramentos.confirmar(con, "ABCD3", DIA)
    assert _cotas(con) == 121 and _motivos(con) == []


def test_texto_pede_para_comparar_e_fala_da_corretora(con):
    _op(con, "2025-01-10", "compra", 15, corretora="XP")
    _op(con, "2025-01-10", "compra", 16)
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    (a,) = carteira.automaticos(con)
    assert "Compare com a sua corretora" in desdobramentos.texto(a) and "sem corretora" in desdobramentos.texto(a)
    assert "Compare com a sua corretora" in desdobramentos._mensagem([a, a]) and "sem corretora" in desdobramentos._mensagem([a, a])
    con.execute("UPDATE inv_desdobramentos SET criado_em = '2025-01-01'")       # o site já lançava sozinho
    assert "Compare" not in desdobramentos.texto(carteira.automaticos(con)[0])


# ---------------------------------------------------------------- no dia do evento
def _cotacao(con, dia, preco):
    con.execute("INSERT OR REPLACE INTO inv_cotacoes (ticker, data, preco, fonte) VALUES ('ABCD3', ?, ?, 'yahoo')", (dia, preco))
    con.commit()


def test_preco_que_saltou_sem_explicacao(con):
    _op(con, "2025-01-10", "compra", 30, 4000)
    _precos(con, (VESPERA, 40.0))
    _cotacao(con, DIA, 3500)
    assert desdobramentos.saltos(con) == []
    _cotacao(con, DIA, 2010)
    (s,) = desdobramentos.saltos(con)
    assert "R$ 40,00 para R$ 20,10" in desdobramentos.texto_salto(s) and "menor" in desdobramentos.texto_salto(s)
    _yahoo(con, 2)                                              # já há o aviso do evento
    assert desdobramentos.saltos(con) == []
    _lancar(con, _b3(2))
    assert desdobramentos.saltos(con) == [] and _pos(con).valor_atual == 60 * 2010


@pytest.fixture
def relogio(monkeypatch):
    r = {"agora": "2025-12-10T10:20:00-03:00", "seg": 0.0}
    monkeypatch.setattr(banco, "agora", lambda: r["agora"])
    return r


def _atualizador(relogio):
    a, vezes = cotacoes.Atualizador(), []
    a._segundos, a._eventos = lambda: relogio["seg"], lambda con: vezes.append(relogio["agora"])
    return a, vezes


def test_site_confere_uma_vez_por_dia_de_pregao(con, relogio):
    a, vezes = _atualizador(relogio)

    def rodar(quando, seg):
        relogio.update(agora=quando, seg=seg)
        a._conferir_desdobramentos(pessoal_db.CAMINHO_PADRAO)
        return len(vezes)
    assert rodar("2025-12-10T09:00:00-03:00", 0) == 0           # antes de abrir
    assert rodar("2025-12-10T10:20:00-03:00", 100) == 1
    assert rodar("2025-12-10T15:00:00-03:00", 20000) == 1
    _op(con, "2025-01-10", "compra", 30, 4000)
    _precos(con, (VESPERA, 40.0))
    _cotacao(con, DIA, 2010)
    assert rodar("2025-12-10T15:10:00-03:00", 20100) == 2       # saltou: tenta de novo, de hora em hora
    assert rodar("2025-12-10T15:20:00-03:00", 20700) == 2
    assert rodar("2025-12-13T12:00:00-03:00", 300000) == 2      # sábado
    a._rever = True                                             # importou uma planilha
    assert rodar("2025-12-13T12:01:00-03:00", 300060) == 3
    assert rodar("2025-12-13T12:02:00-03:00", 300120) == 3


def test_conferencia_do_site_nao_segura_a_busca_dos_precos(con, relogio):
    a, solta, entrou = cotacoes.Atualizador(), threading.Event(), threading.Event()
    a._eventos = lambda con: (entrou.set(), solta.wait(5))
    pronta, _ = a.pedir()
    assert pronta.wait(5) and entrou.wait(5) and not a.buscando
    solta.set()


def test_conferir_agora_faz_o_que_a_noite_faz(con, monkeypatch):
    monkeypatch.setattr(b3_dividendos, "eventos_de_cotas", _b3(2))
    monkeypatch.setattr(historico, "buscar_yahoo", lambda t, d: {
        "precos": [(VESPERA, 20.0), (DIA, 20.0)], "dividendos": [], "desdobramentos": [(DIA, 2.0)]})
    enviados = []
    monkeypatch.setattr(desdobramentos.avisos, "enviar", lambda t: enviados.append(t) or True)
    _op(con, "2025-01-10", "compra", 30, 4000)
    CONFERIR(con)
    CONFERIR(con)
    assert _cotas(con) == 60 and len(enviados) == 1


@pytest.mark.parametrize("quantidade, por_cota", [(10, 50), (20, 50), (None, 50)])
def test_provento_anotado_com_a_quantidade_de_antes(con, quantidade, por_cota):
    """Data-com antes do desdobramento, pagamento depois: 10 cotas antigas receberam R$ 10,00."""
    _op(con, "2025-01-10", "compra", 10)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    banco.registrar_provento(con, "2025-12-18", "ABCD3", "Dividendo", 1000, quantidade=quantidade)
    assert [p["valor"] for p in dividendos.previstos(con, "2026-01-20") if p["mes"] == "2026-12"] == [20 * por_cota]


# ---------------------------------------------------------------- segunda revisão
def test_refazer_com_as_cotas_ja_lancadas_a_mao(con):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    numero = carteira.automaticos(con)[0]["ajuste"]
    desdobramentos.desfazer(con, numero)
    (d,) = desdobramentos.desfeitos(con)
    assert (d["hoje"], d["ficaria"], d["na_lista"], d["suspenso"]) == (100, 200, False, False)
    partes = [_op(con, DIA, "compra", 60, 0), _op(con, DIA, "compra", 40, 0)]
    assert desdobramentos.desfeitos(con)[0]["na_lista"]
    with pytest.raises(ValueError, match="já estão na sua lista"):
        desdobramentos.refazer(con, numero)
    assert _cotas(con) == 200
    banco.apagar_operacao(con, partes[0])               # sobrou uma parte: dúvida, com aviso
    assert desdobramentos.refazer(con, numero)["suspenso"] and _cotas(con) == 140 and _suspenso(con)
    banco.apagar_operacao(con, partes[1])
    assert _cotas(con) == 200 and _motivos(con) == []


def test_pagina_velha_nao_confirma_outra_quantidade(con):
    _op(con, "2025-01-10", "compra", 10)
    _yahoo(con, 2)
    (d,) = carteira.desdobramentos_pendentes(con)
    visto = str(d["hoje"]), str(d["ficaria"])
    _op(con, "2025-02-10", "compra", 200)
    with pytest.raises(ValueError, match="de 210 para 420"):
        desdobramentos.confirmar(con, "ABCD3", DIA, visto)
    assert _cotas(con) == 210
    assert desdobramentos.confirmar(con, "ABCD3", DIA, ("210.0", "420.0")) and _cotas(con) == 420
    numero = carteira.automaticos(con)[0]["ajuste"]
    desdobramentos.desfazer(con, numero)
    with pytest.raises(ValueError, match="mudaram"):
        desdobramentos.refazer(con, numero, visto)


@pytest.mark.parametrize("mercado", [None, 18.3, 34.0])
def test_compra_nova_nunca_poe_em_duvida_o_ja_lancado(con, mercado):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    if mercado:
        _precos(con, ("2025-12-12", mercado))
    _op(con, "2025-12-12", "compra", 10, 1800)
    assert _cotas(con) == 120 and _motivos(con) == []
    (a,) = carteira.automaticos(con)                    # mas o aviso cita a compra
    assert "uma compra de 10 em 12/12" in desdobramentos.texto(a) and "for a bonificação, toque em Desfazer" in desdobramentos.texto(a)
    assert "uma compra de 10 em 12/12" in desdobramentos._mensagem([a, a])
    _op(con, "2025-12-15", "compra", 37, 1800)          # outra quantidade: nem cita
    assert len(carteira.automaticos(con)[0]["parecidas"]) == 1


def test_arquivo_da_b3_nao_e_citado(con):
    _op(con, "2025-01-10", "compra", 100)
    banco.registrar_operacao(con, "2025-12-12", "ABCD3", "compra", 10, 1800, chave="b3|1", origem="b3")
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    assert _cotas(con) == 120 and "compra de" not in desdobramentos.texto(carteira.automaticos(con)[0])


@pytest.fixture
def de_verdade(monkeypatch):
    monkeypatch.setattr(desdobramentos, "conferir_agora", CONFERIR)
    monkeypatch.setattr(b3_dividendos, "eventos_de_cotas", _b3(2))
    monkeypatch.setattr(desdobramentos.avisos, "enviar", lambda t: True)
    pedidos = []

    def yahoo(ticker, desde):
        pedidos.append(ticker)
        return {"precos": [("2025-01-10", 10.0), (VESPERA, 10.0), (DIA, 10.0)], "dividendos": [], "desdobramentos": [(DIA, 2.0)]}
    monkeypatch.setattr(historico, "buscar_yahoo", yahoo)
    return pedidos


def test_preco_que_falta_e_buscado_na_hora(con, de_verdade):
    _op(con, "2025-02-10", "compra", 100)
    _op(con, "2025-02-10", "compra", 100, ticker="EFGH3")
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    _op(con, "2025-01-10", "compra", 50, 2000, no_dia=False)
    assert _cotas(con) == 150
    desdobramentos.rever(con, "ABCD3")
    assert _cotas(con) == 300 and _motivos(con) == [] and de_verdade == ["ABCD3"]
    desdobramentos.rever(con, "ABCD3")                  # nada em aberto: não busca
    assert de_verdade == ["ABCD3"]


def test_rever_nao_segura_a_resposta(con, monkeypatch):
    solta = threading.Event()
    monkeypatch.setattr(desdobramentos, "conferir_agora", lambda con, so=None: solta.wait(5))
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 2)
    antes = datetime.now()
    desdobramentos.rever(con, "ABCD3", espera=.1)
    assert (datetime.now() - antes).total_seconds() < 3
    solta.set()


def test_telegram_avisa_da_quantidade(con, monkeypatch):
    revistos = []
    monkeypatch.setattr(desdobramentos, "conferir_agora", lambda con, so=None: revistos.append(so))
    hoje = banco.agora()[:10]
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 2, hoje)
    assert "ABCD3 pode estar errada" in cmd.texto_carteira()
    desdobramentos.confirmar(con, "ABCD3", hoje)
    assert "pode estar errada" not in cmd.texto_carteira() and revistos == []
    t = cmd.texto_compra(["ABCD3", "100", "20"])
    assert "Posição: 300 cotas" in t and "uma compra de 100 em" in t and "Desfazer" in t
    assert "ABCD3 pode estar errada" in cmd.texto_compra(["ABCD3", "7", "20"]) and revistos == []      # ainda sem resposta
    (a,) = carteira.automaticos(con)
    assert desdobramentos.sao_outras_cotas(con, a["ajuste"], a["parecidas"][0]["id"])
    assert "pode estar errada" not in cmd.texto_carteira()
    _op(con, "2025-02-10", "compra", 50, no_dia=False)  # sem preço da época
    t = cmd.texto_compra(["ABCD3", "1", "20"])
    limite = time.monotonic() + 5
    while not revistos and time.monotonic() < limite:           # a conferência corre à parte
        time.sleep(.01)
    assert "ABCD3 pode estar errada" in t and revistos == [{"ABCD3"}]
    antiga = max(o["id"] for o in banco.operacoes(con) if o["data"] == "2025-02-10")
    assert "pode estar errada" not in cmd.texto_desfazer([str(antiga)])


def test_relatorio_diz_que_falta_conferir(con):
    fin.criar_tabelas(con)
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 2)
    assert any("ABCD3 pode estar errada" in n for n in pessoal.montar(con, "2025-12-01", "2025-12-31")["notas"])
    assert not any("errada" in n for n in pessoal.montar(con, "2025-11-01", "2025-11-30")["notas"])     # antes do evento


def test_dispensar_tem_volta(con):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 2)
    banco.dispensar_desdobramento(con, "ABCD3", DIA)
    (d,) = desdobramentos.desfeitos(con)
    assert d["situacao"] == "dispensado" and _motivos(con) == []
    assert banco.mostrar_desdobramento(con, "ABCD3", carteira.dispensados(con)[0]["datas"])
    assert len(_motivos(con)) == 1 and desdobramentos.desfeitos(con) == []
    _lancar(con, _b3(2))
    antiga = _op(con, "2025-02-10", "compra", 50, no_dia=False)
    assert _suspenso(con)
    banco.dispensar_desdobramento(con, "ABCD3", DIA)
    (d,) = desdobramentos.desfeitos(con)
    assert desdobramentos.refazer(con, d["ajuste"])["suspenso"] and _suspenso(con)      # o aviso volta
    banco.apagar_operacao(con, antiga)
    assert _cotas(con) == 200


@pytest.mark.parametrize("outra", [False, True])
def test_bonificacao_digitada_em_duas_partes(con, outra):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    _precos(con, ("2025-12-12", 36.0), ("2025-12-15", 36.0))
    partes = [_op(con, d, "compra", 5, 3200) for d in ("2025-12-12", "2025-12-15")]
    if outra:                                           # uma compra comum no meio não esconde as duas
        _op(con, "2025-12-15", "compra", 40, 3600)
    (a,) = carteira.automaticos(con)
    assert [o["id"] for o in a["parecidas"]] == partes and "uma compra de 5 em 12/12" in desdobramentos.texto(a)
    assert "ABCD3 pode estar errada" in desdobramentos.em_aberto(con)
    assert desdobramentos.sao_outras_cotas(con, a["ajuste"], partes[0]) and desdobramentos.em_aberto(con) == ""


def test_duas_partes_antes_de_lancar_seguram(con):
    _op(con, "2025-01-10", "compra", 100)
    _precos(con, ("2025-12-12", 36.0))
    for _ in range(2):
        _op(con, "2025-12-12", "compra", 5, 3200)
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    assert _cotas(con) == 110 and "lançada com preço" in _motivos(con)[0]


def test_so_a_resposta_encerra_a_pergunta(con):
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    _op(con, "2025-12-12", "compra", 100, 1000)
    (a,) = carteira.automaticos(con)
    desdobramentos.marcar_vistos(con, [a["ajuste"]])
    assert desdobramentos.em_aberto(con)
    nova = _op(con, "2025-12-15", "compra", 100, 1000)          # chegou depois de a tela abrir
    desdobramentos.sao_outras_cotas(con, a["ajuste"], a["parecidas"][0]["id"])
    assert [o["id"] for o in carteira.automaticos(con)[0]["parecidas"]] == [nova]
    assert desdobramentos.sao_outras_cotas(con, a["ajuste"], a["parecidas"][0]["id"]) is None
    desdobramentos.sao_outras_cotas(con, a["ajuste"], nova)
    _lancar(con, _b3(2))
    assert desdobramentos.em_aberto(con) == "" and _cotas(con) == 400


def test_parar_responde_na_hora_com_o_yahoo_travado(con, monkeypatch):
    """O bot atende um comando de cada vez: o /parar vem logo atrás da /compra."""
    solta, buscando = threading.Event(), threading.Event()
    monkeypatch.setattr(desdobramentos, "conferir_agora", CONFERIR)
    monkeypatch.setattr(historico, "buscar_yahoo", lambda t, d: (buscando.set(), solta.wait(20)) and {"precos": []})
    monkeypatch.setattr(b3_dividendos, "eventos_de_cotas", _sem_b3)
    _op(con, "2025-01-10", "compra", 100)
    _yahoo(con, 2)
    app, respostas = bot.criar_app("1:x", "7"), []
    acoes = {c: h.callback for h in app.handlers[0] if isinstance(h, CommandHandler) for c in h.commands}

    async def responder(texto, **_):
        respostas.append(texto)

    async def conversa():
        for texto in ("/compra ABCD3 1 20", "/desfazerinv 2", "/carteira", "/parar"):
            comando, *args = texto.split()
            mensagem = SimpleNamespace(text=texto, reply_text=responder)
            await acoes[comando[1:]](SimpleNamespace(effective_chat=SimpleNamespace(id=7), message=mensagem), SimpleNamespace(args=args))
    antes = time.monotonic()
    try:
        asyncio.run(conversa())
        demorou = time.monotonic() - antes
        assert buscando.wait(5) and not solta.is_set()          # o Yahoo continua travado
        assert demorou < 2 and len(respostas) == 4 and not EstadoRobo().ligado()
    finally:
        solta.set()


# ---------------------------------------------------------------- aviso
def test_texto_do_aviso(con, monkeypatch):
    enviados = []
    monkeypatch.setattr(desdobramentos.avisos, "enviar", lambda t: enviados.append(t) or True)
    ano = banco.agora()[:4]
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    desdobramentos.avisar(con)
    desdobramentos.avisar(con)
    quando = "10/12" if ano == "2025" else "10/12/2025"
    assert len(enviados) == 1
    assert enviados[0].startswith(
        f"Desdobramento de ABCD3 em {quando}: cada cota virou 2. Você tinha 30, agora tem 60. "
        "O preço médio foi de R$ 20,00 para R$ 10,00. O total investido não mudou.")
    assert "Investimentos" in enviados[0] and "imposto" not in enviados[0]


def test_bonificacao_avisa_do_imposto_e_da_fracao(con):
    _op(con, "2025-01-10", "compra", 57)
    _yahoo(con, 1.1)
    _lancar(con, _b3(1.1, especie="bonificacao"))
    _op(con, "2026-01-12", "venda", 10)
    t = desdobramentos.texto(carteira.automaticos(con)[0])
    assert t.startswith("Bonificação de ABCD3") and "cada 100 cotas viraram 110" in t and "passou a ter 62" in t
    assert "custo zero" in t and "imposto de renda" in t and "fração" in t and "dinheiro" in t


def test_grupamento_no_texto(con):
    _op(con, "2025-01-10", "compra", 100, 100)
    _yahoo(con, 0.1)
    _lancar(con, _b3(0.1))
    t = desdobramentos.texto(carteira.automaticos(con)[0])
    assert "Grupamento de ABCD3" in t and "cada 10 cotas viraram 1." in t and "tinha 100, agora tem 10" in t and "fração" not in t


def test_primeira_rodada_manda_um_resumo_so(con, monkeypatch):
    enviados = []
    monkeypatch.setattr(desdobramentos.avisos, "enviar", lambda t: enviados.append(t) or True)
    for n in range(45):
        t = f"A{chr(65 + n // 26)}{chr(65 + n % 26)}A3"
        _op(con, "2025-01-10", "compra", 30, ticker=t)
        _yahoo(con, 1.1 if n == 0 else 2, ticker=t)
    _lancar(con, lambda raiz: [EventoCotas("ACNOR", VESPERA, 1.1, "bonificacao")] if raiz == "AAAA" else _b3(2)(raiz))
    desdobramentos.avisar(con)
    (t,) = enviados
    assert "45" in t and "AAAA3" in t and "30 → 60" in t and "e mais" in t and len(t) < 4000 and "imposto de renda" in t


def test_telegram_fora_do_ar_tenta_na_proxima(con, monkeypatch):
    enviados = []
    monkeypatch.setattr(desdobramentos.avisos, "enviar", lambda t: enviados.append(t) or len(enviados) > 1)
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    for _ in range(3):
        desdobramentos.avisar(con)
    assert len(enviados) == 2


def test_rotina_da_noite_lanca_avisa_e_fotografa(con, monkeypatch):
    fin.criar_tabelas(con)
    enviados = []
    monkeypatch.setattr(rotina_pessoal.avisos, "enviar", lambda t: enviados.append(t) or True)
    monkeypatch.setattr(rotina_pessoal, "configurar_logs", lambda *a: None)
    monkeypatch.setattr(rotina_pessoal, "carregar_env", lambda: None)
    monkeypatch.setattr(b3_dividendos, "eventos_de_cotas", _b3(2))
    monkeypatch.setattr(historico, "buscar_yahoo", lambda t, d: {
        "precos": [(VESPERA, 20.0), (DIA, 20.0)], "dividendos": [], "desdobramentos": [(DIA, 2.0)]})
    _op(con, "2025-01-10", "compra", 30, 4000)
    for _ in range(2):
        assert rotina_pessoal.main(lambda c: {"parcelas": 0, "cartoes": 0, "total": 0}) == 0
    assert len(enviados) == 1
    assert con.execute("SELECT investido FROM pat_diario").fetchone()[0] == 120000


# ---------------------------------------------------------------- todo mundo lê o mesmo número
def test_todos_os_leitores_concordam(con):
    conta = fin.salvar_conta(con, "Corretora Um", "carteira", 500000) if not fin.criar_tabelas(con) else None
    banco.registrar_operacao(con, "2025-06-10", "ABCD3", "compra", 30, 4000, conta_id=conta)
    con.execute("UPDATE inv_operacoes SET criado_em = data")
    saldos = [c["saldo"] for c in fin.contas(con)]
    con.executemany("INSERT INTO inv_precos_dia VALUES ('ABCD3', ?, ?)", [("2025-06-10", 40.0), (VESPERA, 40.0), (DIA, 20.0)])
    _yahoo(con, 2)
    con.execute("INSERT INTO inv_eventos_cota VALUES ('ABCD3', '2026-02-10', 'dividendo', 0.5)")
    con.commit()
    _lancar(con, _b3(2))
    s = {x["data"]: x for x in evolucao.serie(con, "2025-12-08", "2025-12-11")}
    assert {(x["valor"], x["colocado"]) for x in s.values()} == {(120000, 120000)} and len(s) == 4
    assert evolucao.rendimento(con, "2025-12-01", "2025-12-31")["valor"] == 0
    assert carteira.totais(carteira.calcular(con))["valor_atual"] == 120000
    assert carteira.calcular(con, ate="2025-12-20")[0].valor_atual == 120000
    assert [p["valor"] for p in dividendos.previstos(con, "2026-12-24") if p["mes"] == "2027-02"] == [3000]
    assert "ABCD3: R$ 1.200,00" in cmd.texto_carteira()
    r = pessoal.montar(con, "2025-12-01", "2025-12-31")
    assert r["carteira"]["posicoes"][0].quantidade == 60
    (item,) = r["operacoes"]["itens"]
    assert item["operacao"] == "desdobramento" and item["quantidade"] == 30 and r["operacoes"]["compras"] == 0
    assert pessoal.excel(r) and pessoal.pdf(r)
    assert [c["saldo"] for c in fin.contas(con)] == saldos
    assert not any("esdobramento" in f for f in metas.medir(con, "2026-06-10")["faltam"])


def test_provento_antigo_vira_na_cota_de_hoje(con):
    _op(con, "2025-01-10", "compra", 10)
    banco.registrar_provento(con, "2025-11-20", "ABCD3", "Dividendo", 1000)
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    # R$ 1,00 por cota antiga é R$ 0,50 na de hoje; tem 20
    assert [p["valor"] for p in dividendos.previstos(con, "2025-12-20") if p["ticker"] == "ABCD3"] == [1000]


def test_preco_de_antes_nao_dobra_o_valor(con):
    """Sem negócio desde o desdobramento, o último preço conhecido é o da cota velha."""
    _op(con, "2025-06-10", "compra", 30, 4000)
    con.execute("INSERT INTO inv_precos_dia VALUES ('ABCD3', ?, 40.0)", (VESPERA,))
    con.execute("INSERT INTO inv_cotacoes (ticker, data, preco) VALUES ('ABCD3', ?, 4000)", (VESPERA,))
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    assert _pos(con).valor_atual == 120000 and _pos(con).cotacao == 2000
    assert carteira.calcular(con, ate="2025-12-20")[0].valor_atual == 120000
    assert {x["valor"] for x in evolucao.serie(con, "2025-12-08", "2025-12-12")} == {120000}


def test_sem_preco_nenhum_vale_o_pago_na_cota_nova(con):
    _op(con, "2025-06-10", "compra", 30, 4000)
    con.execute("INSERT INTO inv_precos_dia VALUES ('ABCD3', '2025-12-20', 20.0)")
    _yahoo(con, 2)
    _lancar(con, _b3(2))
    assert {x["valor"] for x in evolucao.serie(con, "2025-12-08", "2025-12-12")} == {120000}
    assert carteira.calcular(con, ate="2025-12-12")[0].valor_atual == 120000


# ---------------------------------------------------------------- lista oficial da B3 e preço oficial
def _linha(fator, rotulo, com="09/12/2025", isin="BRABCDACNOR1", emitido=None):
    return {"assetIssued": isin if emitido is None else emitido, "factor": fator, "approvedOn": "01/12/2025", "isinCode": isin,
            "label": rotulo, "lastDatePrior": com, "remarks": ""}


def _responde(*linhas):
    def baixar(url):
        assert "GetListedSupplementCompany" in url
        assert json.loads(base64.b64decode(url.rsplit("/", 1)[1]))["issuingCompany"] == "ABCD"
        return json.dumps([{"tradingName": "ABCD", "stockDividends": list(linhas)}]).encode()
    return baixar


def test_le_a_lista_oficial():
    r = b3_dividendos.eventos_de_cotas("ABCD", _responde(
        _linha("100,00000000000", "DESDOBRAMENTO"), _linha("1.900,00000000000", "DESDOBRAMENTO", "02/06/2025", "BRABCDBDR002"),
        _linha("5,00000000000", "BONIFICACAO", "03/06/2025", "BRABCDACNPR8"), _linha("0,10000000000", "GRUPAMENTO", "04/06/2025"),
        _linha("0,10000000000", "GRUPAMENTO", "04/06/2025"), _linha("100,00000000000", "CIS RED CAP", "05/06/2025"),
        _linha("10,00000000000", "BONIFICACAO", "06/06/2025", emitido="BRABCDACNPR8")), 0)
    assert r == [EventoCotas("ACNOR", VESPERA, 2.0, "desdobramento"), EventoCotas("BDR00", "2025-06-02", 20.0, "desdobramento"),
                 EventoCotas("ACNPR", "2025-06-03", 1.05, "bonificacao"), EventoCotas("ACNOR", "2025-06-04", 0.1, "grupamento"),
                 EventoCotas("ACNOR", "2025-06-05", None, "outro"),
                 EventoCotas("ACNOR", "2025-06-06", None, "outro")]      # quem tem ON recebeu PN


@pytest.mark.parametrize("corpo", [b"", b"{}", b"[]", b"<html>", b'[{"tradingName": "X"}]', b'[{"stockDividends": [{"label": "GRUPAMENTO"}]}]'])
def test_resposta_estranha_da_b3_e_erro(corpo):
    with pytest.raises(ErroB3):
        b3_dividendos.eventos_de_cotas("ABCD", lambda url: corpo, 0)


def test_fechamento_oficial_guardado(tmp_path, monkeypatch, con):
    import pandas as pd
    monkeypatch.setattr(cotahist, "PASTA_PRECOS", tmp_path / "a")
    monkeypatch.setattr(cotahist, "PASTA_FIIS", tmp_path / "f")
    df = pd.DataFrame({"data": pd.to_datetime([VESPERA, DIA]), "ticker": "ABCD3", "fechamento": [40.0, 20.5]})
    cotahist.salvar_ano(df, 2025, cotahist.PASTA_PRECOS)
    assert cotahist.fechamentos("ABCD3", [2025, 2026]) == {VESPERA: 40.0, DIA: 20.5} and cotahist.fechamentos("XXXX3", [2025]) == {}
    _op(con, "2025-01-10", "compra", 30)
    _yahoo(con, 2)
    assert desdobramentos.lancar(con, _sem_b3)["lancados"] == 1
