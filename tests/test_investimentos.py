"""Carteira de longo prazo: preço médio, lucro realizado, proventos, resumo, cotações e Telegram."""

from datetime import date

import pytest

from cerebro.investimentos import banco, carteira, cotacoes, resumo
from comum import pessoal_db


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    c = pessoal_db.conectar()
    banco.criar_tabelas(c)
    yield c
    c.close()


def _op(con, data, ticker, op, q, preco, taxas=0):
    return banco.registrar_operacao(con, data, ticker, op, q, preco, taxas=taxas)


def test_preco_medio_compras_e_vendas_parciais(con):
    _op(con, "2025-01-10", "BBAS3", "compra", 10, 2000, taxas=100)   # custo 201,00
    _op(con, "2025-02-10", "BBAS3", "compra", 10, 3000)              # custo 501,00 / 20 = 25,05
    _op(con, "2025-03-10", "BBAS3", "venda", 5, 4000, taxas=50)      # PM não muda
    p = carteira.calcular(con)[0]
    assert p.quantidade == 15
    assert round(p.preco_medio) == 2505
    assert p.custo == 50100 - round(2505 * 5)
    # lucro = 200,00 - 0,50 - 5 x 25,05 = 74,25
    assert p.lucro_realizado == 20000 - 50 - 12525
    _op(con, "2025-04-10", "BBAS3", "compra", 5, 2505)
    p = carteira.calcular(con)[0]
    assert p.quantidade == 20 and round(p.preco_medio) == 2505


def test_zerar_posicao_recomeca_preco_medio(con):
    _op(con, "2025-01-10", "WEGE3", "compra", 10, 4000)
    _op(con, "2025-02-10", "WEGE3", "venda", 10, 5000)
    assert carteira.calcular(con) == []
    zeradas = carteira.calcular(con, incluir_zeradas=True)
    assert zeradas[0].lucro_realizado == 10000
    _op(con, "2025-03-10", "WEGE3", "compra", 2, 6000)
    p = carteira.calcular(con)[0]
    assert p.preco_medio == 6000 and p.lucro_realizado == 10000


def test_mesmo_dia_compra_antes_da_venda(con):
    banco.registrar_operacao(con, "2025-01-10", "VALE3", "venda", 5, 7000, chave="b3|venda")   # o arquivo da B3 pode trazer a venda antes    # gravada primeiro, mesmo dia
    _op(con, "2025-01-10", "VALE3", "compra", 10, 6000)
    p = carteira.calcular(con)[0]
    assert p.quantidade == 5 and p.lucro_realizado == 5000


def test_bonificacao_preco_zero_soma_cotas_sem_custo(con):
    _op(con, "2025-01-10", "GGBR3", "compra", 10, 2000)
    _op(con, "2025-02-10", "GGBR3", "compra", 2, 0)
    p = carteira.calcular(con)[0]
    assert p.quantidade == 12 and p.custo == 20000
    with pytest.raises(ValueError):
        _op(con, "2025-02-10", "GGBR3", "venda", 2, 0)


def test_valor_atual_resultado_e_alocacao(con):
    _op(con, "2025-01-10", "BBAS3", "compra", 10, 2000)
    banco.registrar_operacao(con, "2025-01-10", "HGLG11", "compra", 2, 15000, tipo="FII")
    cotacoes.definir_manual(con, "BBAS3", 2500, "2025-06-01")
    pos = carteira.calcular(con)
    t = carteira.totais(pos)
    assert t["investido"] == 20000 + 30000
    assert t["valor_atual"] == 25000 + 30000        # sem cotação vale o custo
    assert t["resultado"] == 5000
    aloc = {a["tipo"]: round(a["pct"]) for a in carteira.alocacao(pos)}
    assert aloc == {"Ações": 45, "FII": 55}
    assert [round(x, 1) for x in carteira.participacao(pos).values()] == [54.5, 45.5]


def test_proventos_12m_e_por_mes(con):
    hoje = date(2026, 12, 21)
    banco.registrar_provento(con, "2026-12-05", "BBAS3", "jcp", 1000)
    banco.registrar_provento(con, "2026-01-15", "BBAS3", "Dividendo", 500)
    banco.registrar_provento(con, "2025-12-20", "HGLG11", "Rendimento", 700)   # fora (antes de jan/2026)
    assert carteira.proventos_12m(con, hoje) == 1500
    meses = carteira.proventos_por_mes(con, 12, hoje)
    assert len(meses) == 12 and meses[-1] == {"mes": "2026-12", "valor": 1000}
    assert meses[0]["mes"] == "2026-01" and meses[0]["valor"] == 500
    assert carteira.proventos_do_mes(con, hoje) == 1000
    por_ativo = {a["ticker"]: a["valor"] for a in carteira.proventos_por_ativo(con)}
    assert por_ativo == {"BBAS3": 1500, "HGLG11": 700}
    assert {a["ano"]: a["valor"] for a in carteira.proventos_por_ano(con)} == {"2026": 1500, "2025": 700}


def test_resumo_patrimonio(con):
    assert resumo.patrimonio(con) == {"investido": 0, "valor_atual": 0, "proventos_12m": 0}
    _op(con, "2025-01-10", "BBAS3", "compra", 10, 2000)
    cotacoes.definir_manual(con, "BBAS3", 2200)
    banco.registrar_provento(con, banco.agora()[:10], "BBAS3", "Dividendo", 300)
    r = resumo.patrimonio(con)
    assert r == {"investido": 20000, "valor_atual": 22000, "proventos_12m": 300}


def test_atualizar_cotacoes_com_falha_mantem_ultima(con):
    _op(con, "2025-01-10", "BBAS3", "compra", 10, 2000)
    _op(con, "2025-01-10", "VALE3", "compra", 1, 6000)
    r = cotacoes.atualizar_cotacoes(con, buscar=lambda ts: {"BBAS3": ("2026-12-18", 21.5),
                                                            "VALE3": ("2026-12-18", 61.0)})
    assert sorted(r["ok"]) == ["BBAS3", "VALE3"]
    r = cotacoes.atualizar_cotacoes(con, buscar=lambda ts: {"BBAS3": ("2026-12-19", 22.0)})
    assert r["falhou"] == ["VALE3"]
    pos = {p.ticker: p for p in carteira.calcular(con)}
    assert pos["BBAS3"].cotacao == 2200 and pos["BBAS3"].data_cotacao == "2026-12-19"
    assert pos["VALE3"].cotacao == 6100 and pos["VALE3"].data_cotacao == "2026-12-18"
    assert pos["VALE3"].erro_cotacao


def test_fechamento_mais_novo_que_a_cotacao(con):
    rf = "TESOURO IPCA+ 2035"
    for t in ("BBAS3", "ITSA4", "VALE3"):
        _op(con, "2026-01-10", t, "compra", 10, 2000)
    banco.registrar_operacao(con, "2026-01-10", rf, "compra", 1, 100000, tipo="Renda fixa")
    con.executemany("INSERT INTO inv_precos_dia VALUES (?, ?, ?)", [
        ("BBAS3", "2026-03-02", 25.0), ("BBAS3", "2026-03-03", 26.555), ("ITSA4", "2026-03-03", 9.0),
        ("VALE3", "2026-03-03", 60.0), (rf, "2026-03-03", 1.0)])
    cotacoes.definir_manual(con, "BBAS3", 2100, "2026-03-02")
    cotacoes.definir_manual(con, "VALE3", 6100, "2026-03-03")       # mesmo dia: vale a cotação
    cotacoes.definir_manual(con, rf, 110000, "2026-02-01")          # valor manual manda
    cotacoes.atualizar_cotacoes(con, buscar=lambda ts: {})          # busca falhou para todos
    pos = {p.ticker: (p.cotacao, p.data_cotacao, bool(p.erro_cotacao)) for p in carteira.calcular(con)}
    assert pos == {"BBAS3": (2656, "2026-03-03", False), "ITSA4": (900, "2026-03-03", False),
                   "VALE3": (6100, "2026-03-03", True), rf: (110000, "2026-02-01", False)}


def test_normalizacoes():
    assert banco.normalizar_ticker("bbas3f") == "BBAS3"
    assert banco.normalizar_ticker("BBAS3 - BANCO DO BRASIL S/A") == "BBAS3"
    assert banco.normalizar_tipo_provento("Juros Sobre Capital Próprio") == "JCP"
    assert banco.normalizar_corretora("XP INVESTIMENTOS CCTVM S/A") == "XP"
    assert banco.classificar("HGLG11", "PATRIA LOG FDO INV IMOB CF", dica="Fii") == "FII"
    assert banco.classificar("WRLD11", "Investo FTSE Global Eq ETF FDI", dica="Fii") == "ETF"
    assert banco.classificar("TAEE11", "TRANSMISSORA ALIANCA UNT", dica="Fii") == "Ações"
    assert banco.classificar("AURA33", "Aura Minerals Inc.", dica="Ações") == "BDR"
    assert banco.classificar("TESOURO IPCA 2035") == "Renda fixa"


# ---------------------------------------------------------------- Telegram
def test_telegram_compra_venda_desfazer(con):
    from cerebro.telegram import cmd_investimentos as cmd
    r = cmd.texto_compra(["bbas3", "10", "25,50", "xp"])
    assert "Compra nº 1" in r and "BBAS3" in r and "R$ 255,00" in r and "(XP)" in r
    r = cmd.texto_venda(["BBAS3", "4", "30"])
    assert "Venda nº 2" in r and "6 cotas" in r and "+R$ 18,00" in r
    assert "Use:" in cmd.texto_compra(["BBAS3"])
    assert "Não entendi" in cmd.texto_compra(["BBAS3", "x", "1"])
    assert "apagado" in cmd.texto_desfazer(["2"])
    assert "não existe" in cmd.texto_desfazer(["2"])
    assert carteira.calcular(con)[0].quantidade == 10


def test_telegram_provento_carteira_proventos(con):
    from cerebro.telegram import cmd_investimentos as cmd
    assert "vazia" in cmd.texto_carteira([])
    cmd.texto_compra(["HGLG11", "2", "150"])
    r = cmd.texto_provento(["HGLG11", "2,20"])
    assert "Rendimento" in r and "R$ 2,20" in r and "p1" in r
    assert "JCP" in cmd.texto_provento(["BBAS3", "1,00", "jcp"])
    c = cmd.texto_carteira([])
    assert "HGLG11" in c and "Total: R$ 300,00" in c and "Proventos 12m: R$ 3,20" in c
    assert "R$ 3,20" in cmd.texto_proventos([])
    assert "apagado" in cmd.texto_desfazer(["p1"])


def test_telegram_registrar_adiciona_comandos():
    from cerebro.telegram import cmd_investimentos as cmd

    class App:
        def __init__(self):
            self.h = []

        def add_handler(self, h):
            self.h.append(h)

    app = App()
    cmd.registrar(app, lambda f, com_args=False: f)
    nomes = {c for h in app.h for c in h.commands}
    assert nomes == {"compra", "venda", "provento", "carteira", "proventos", "desfazerinv"}


# ---------------------------------------------------------------- desdobramento sem lançamento
def _desdobrou(con, ticker, dia, fator):
    con.execute("INSERT INTO inv_eventos_cota VALUES (?, ?, 'desdobramento', ?)", (ticker, dia, fator))
    con.commit()


def _pendentes(con):
    return [(d["ticker"], d["data"], d["cotas_novas"]) for d in carteira.desdobramentos_pendentes(con)]


def test_desdobramento_pendente_ate_ser_lancado(con):
    _op(con, "2025-01-10", "BBAS3", "compra", 15, 2000)
    _desdobrou(con, "BBAS3", "2025-01-10", 2)              # no dia da compra o preço já era o novo
    assert _pendentes(con) == []
    _desdobrou(con, "BBAS3", "2025-04-16", 2)
    _op(con, "2025-06-10", "BBAS3", "compra", 5, 1000)     # compra depois não muda o que faltou lançar
    assert _pendentes(con) == [("BBAS3", "2025-04-16", 15)]
    _op(con, "2025-06-20", "BBAS3", "compra", 3, 0)        # outra bonificação não serve
    assert _pendentes(con) == [("BBAS3", "2025-04-16", 15)]
    _op(con, "2025-12-20", "BBAS3", "compra", 15, 0)       # lançou só meses depois
    assert _pendentes(con) == []


def test_desdobramento_lancado_em_duas_corretoras_e_bonificacao_com_sobra(con):
    _op(con, "2025-01-10", "BBAS3", "compra", 30, 2000)
    _desdobrou(con, "BBAS3", "2025-04-16", 2)
    _op(con, "2025-04-17", "BBAS3", "compra", 20, 0)
    _op(con, "2025-04-18", "BBAS3", "compra", 10, 0)
    assert _pendentes(con) == []
    _op(con, "2025-01-10", "ITSA4", "compra", 57, 1000)
    _desdobrou(con, "ITSA4", "2025-11-20", 1.1)            # 5,7 cotas: entram 5, a sobra vira dinheiro
    assert _pendentes(con) == [("ITSA4", "2025-11-20", 5)]
    _op(con, "2025-11-25", "ITSA4", "compra", 5, 0)
    assert _pendentes(con) == []


def test_cada_lancamento_vale_para_um_desdobramento(con):
    _op(con, "2025-01-10", "BBAS3", "compra", 10, 2000)
    _desdobrou(con, "BBAS3", "2025-03-10", 2)
    _op(con, "2025-03-10", "BBAS3", "compra", 10, 0)
    _desdobrou(con, "BBAS3", "2025-09-10", 1.5)
    assert _pendentes(con) == [("BBAS3", "2025-09-10", 10)]


def test_desdobramento_que_nao_interessa(con):
    _op(con, "2025-01-10", "VEND3", "compra", 10, 2000)
    _op(con, "2025-08-10", "VEND3", "venda", 10, 2000)
    _desdobrou(con, "VEND3", "2025-04-16", 2)              # já vendeu tudo
    _op(con, "2025-01-10", "MINI3", "compra", 3, 2000)
    _desdobrou(con, "MINI3", "2025-04-16", 1.1)            # 0,3 cota: não entra cota nenhuma
    assert _pendentes(con) == []
    _op(con, "2025-01-10", "GRUP3", "compra", 100, 100)
    _desdobrou(con, "GRUP3", "2025-04-16", 0.1)            # grupamento: não há o que lançar, mas avisa
    assert _pendentes(con) == [("GRUP3", "2025-04-16", None)]


def test_total_da_operacao(con):
    _op(con, "2025-01-10", "BBAS3", "compra", 10, 2000, taxas=50)
    _op(con, "2025-01-11", "BBAS3", "venda", 5, 2000, taxas=50)
    assert [carteira.total_da_operacao(o) for o in banco.operacoes(con)] == [9_950, 20_050]
