"""Adaptador do MT5 com um MT5 falso: lotes, stop conferido, preenchimento, zerar, só posições do robô."""

from types import SimpleNamespace as NS

import pytest

from executor.corretoras import mt5 as M


class MT5Falso:
    TRADE_ACTION_DEAL, TRADE_ACTION_SLTP, TRADE_ACTION_REMOVE = 1, 6, 8
    ORDER_TYPE_BUY, ORDER_TYPE_SELL = 0, 1
    ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 1, 2
    ORDER_TIME_DAY = 1
    DEAL_ENTRY_OUT = 1

    def __init__(self, aceita_sl=True, aceita_sltp_depois=False, return_ok=True, filling_mode=2):
        self.aceita_sl, self.sltp_depois, self.return_ok = aceita_sl, aceita_sltp_depois, return_ok
        self.filling_mode = filling_mode
        self.pedidos, self.pos, self.ticket = [], [], 100
        self.pos.append(NS(symbol="ABEV3", volume=50.0, price_open=12.0, price_current=12.5, sl=11.0, tp=0.0,
                           magic=0, time=1765900000, ticket=1))      # posição MANUAL: o robô ignora

    def symbol_select(self, s, _):
        return s.rstrip("F") in {"PETR4", "ABEV3"}

    def symbol_info(self, s):
        if s.rstrip("F") not in {"PETR4", "ABEV3"}:
            return None
        return NS(filling_mode=self.filling_mode, trade_tick_size=0.01, digits=2)

    def symbol_info_tick(self, s):
        return NS(bid=29.99, ask=30.0)

    def positions_get(self, symbol=None):
        return [p for p in self.pos if symbol is None or p.symbol == symbol]

    def orders_get(self, symbol=None):
        return []

    def order_send(self, r):
        self.pedidos.append(r)
        if r["action"] == self.TRADE_ACTION_SLTP:
            if self.sltp_depois:
                next(p for p in self.pos if p.ticket == r["position"]).sl = r["sl"]
                return NS(retcode=10009, comment="ok", price=0.0)
            return NS(retcode=10016, comment="stops inválidos", price=0.0)
        if r.get("type_filling") == self.ORDER_FILLING_RETURN and not self.return_ok:
            return NS(retcode=10030, comment="filling", price=0.0)
        if r["action"] == self.TRADE_ACTION_REMOVE:
            return NS(retcode=10009, comment="ok", price=0.0)
        if r["type"] == self.ORDER_TYPE_BUY:
            self.ticket += 1
            self.pos.append(NS(symbol=r["symbol"], volume=r["volume"], price_open=r["price"], price_current=r["price"],
                               sl=r["sl"] if self.aceita_sl else 0.0, tp=r["tp"], magic=r["magic"],
                               time=1766000000, ticket=self.ticket))
        else:
            self.pos = [p for p in self.pos if p.ticket != r["position"]]
        return NS(retcode=10009, comment="ok", price=r["price"])

    def last_error(self):
        return (1, "ok")


def _corr(**kw):
    m = MT5Falso(**kw)
    return M.MT5(mt5=m, espera_confirmacao=0), m


def test_divide_lote_padrao_e_fracionario():
    assert M.dividir_lotes(135) == [("", 100), ("F", 35)]
    assert M.dividir_lotes(7) == [("F", 7)] and M.dividir_lotes(200) == [("", 200)]
    assert M.base("PETR4F") == "PETR4" and M.base("TAEE11") == "TAEE11"


def test_compra_com_stop_na_ordem_e_posicao_somada():
    c, m = _corr()
    ex = c.comprar("PETR4", 135, 28.004, 33.0, "teste")
    assert ex.ok and ex.qtd == 135
    deals = [p for p in m.pedidos if p["action"] == m.TRADE_ACTION_DEAL]
    assert [d["symbol"] for d in deals] == ["PETR4", "PETR4F"] and deals[0]["sl"] == 28.0
    assert all(d["type_filling"] == m.ORDER_FILLING_RETURN and d["magic"] == M.MAGICO for d in deals)
    pos = c.posicoes()
    assert [(p.ativo, p.qtd, p.stop) for p in pos] == [("PETR4", 135, 28.0)]     # ABEV3 manual fica de fora


def test_stop_recusado_registra_depois():
    c, m = _corr(aceita_sl=False, aceita_sltp_depois=True)
    ex = c.comprar("PETR4", 10, 28.0, 33.0, "teste")
    assert ex.ok and c.posicoes()[0].stop == 28.0


def test_stop_recusado_de_vez_vende_na_hora():
    c, m = _corr(aceita_sl=False, aceita_sltp_depois=False)
    ex = c.comprar("PETR4", 10, 28.0, 33.0, "teste")
    assert not ex.ok and "vendida na hora" in ex.mensagem
    assert c.posicoes() == []


def test_preenchimento_return_recusado_tenta_ioc():
    c, m = _corr(return_ok=False, filling_mode=2)
    assert c.comprar("PETR4", 10, 28.0, 33.0, "teste").ok
    fills = [p["type_filling"] for p in m.pedidos if p["action"] == m.TRADE_ACTION_DEAL]
    assert fills == [m.ORDER_FILLING_RETURN, m.ORDER_FILLING_IOC]


def test_zerar_vende_tudo_do_robo_e_nada_manual():
    c, m = _corr()
    c.comprar("PETR4", 135, 28.0, 33.0, "teste")
    ex = c.zerar("PETR4", "prazo")
    assert ex.ok and ex.qtd == 135 and c.posicoes() == []
    assert any(p.symbol == "ABEV3" for p in m.pos)


def test_ativo_inexistente():
    c, _ = _corr()
    ex = c.comprar("XPTO3", 10, 9.0, 12.0, "teste")
    assert not ex.ok and "não encontrado" in ex.mensagem


def test_script_de_teste_compra_confere_stop_e_zera(monkeypatch):
    from executor.corretoras import teste_ordem_mt5 as T
    for n in ("MT5_LOGIN", "MT5_CAMINHO"):
        monkeypatch.setenv(n, "")
    m = MT5Falso()
    m.initialize = lambda **a: True
    m.terminal_info = lambda: NS(connected=True, trade_allowed=True)
    m.account_info = lambda: NS(server="Rico-DEMO", trade_mode=0, balance=1e5, equity=1e5, trade_allowed=True)
    m.shutdown = lambda: None
    info = NS(filling_mode=2, trade_tick_size=0.01, digits=2, trade_exemode=3, volume_min=1.0,
              volume_step=1.0, trade_stops_level=0)
    m.symbol_info = lambda s: info
    c = M.MT5(mt5=m, espera_confirmacao=0)
    linhas = T.rodar(c, "PETR4", confirmar=lambda _: "sim", pausa=0)
    texto = "\n".join(linhas)
    assert "Stop registrado na corretora: ✅" in texto and "Posição zerada: ✅" in texto
    m.account_info = lambda: NS(server="Rico-PRD", trade_mode=2, balance=1e5, equity=1e5, trade_allowed=True)
    assert "REAL" in "\n".join(T.rodar(c, "PETR4", confirmar=lambda _: "sim", pausa=0))


def test_ordem_colocada_que_nao_executa_e_cancelada():
    c, m = _corr()
    original = m.order_send

    def so_coloca(r):
        if r["action"] == m.TRADE_ACTION_DEAL and r.get("type") == m.ORDER_TYPE_BUY:
            m.pedidos.append(r)
            return NS(retcode=10008, comment="colocada", price=0.0)    # fica no livro, não executa
        return original(r)
    m.order_send = so_coloca
    m.orders_get = lambda symbol=None: [NS(ticket=77, magic=M.MAGICO)]
    ex = c.comprar("PETR4", 10, 28.0, 33.0, "teste")
    assert not ex.ok and "não executada" in ex.mensagem
    assert any(p["action"] == m.TRADE_ACTION_REMOVE and p["order"] == 77 for p in m.pedidos)


def test_stop_diferente_do_pedido_e_corrigido():
    c, m = _corr(aceita_sltp_depois=True)
    original = m.order_send

    def stop_errado(r):
        res = original(r)
        if r["action"] == m.TRADE_ACTION_DEAL and r.get("type") == m.ORDER_TYPE_BUY:
            m.pos[-1].sl = 20.0                                         # corretora gravou outro stop
        return res
    m.order_send = stop_errado
    assert c.comprar("PETR4", 10, 28.0, 33.0, "teste").ok
    assert c.posicoes()[0].stop == 28.0


def test_resultado_conta_saida_pelo_stop_da_corretora(monkeypatch):
    monkeypatch.setenv("EXECUTOR_INICIO", "2026-12-01")
    c, m = _corr()
    m.history_deals_get = lambda de, ate: [
        NS(magic=M.MAGICO, entry=0, position_id=5, profit=0.0, commission=0.0, swap=0.0),   # entrada do robô
        NS(magic=0, entry=1, position_id=5, profit=-9.5, commission=0.0, swap=0.0),         # stop da corretora
        NS(magic=0, entry=1, position_id=9, profit=50.0, commission=0.0, swap=0.0)]         # operação manual
    assert c.resultado_realizado() == -9.5


def test_negocios_do_robo_inclui_saida_pelo_stop(monkeypatch):
    monkeypatch.setenv("EXECUTOR_INICIO", "2026-12-01")
    c, m = _corr()
    t = 1765447503          # 11/12/2025 10:05:03 (hora do servidor)
    m.history_deals_get = lambda de, ate: [
        NS(ticket=1, time=t, symbol="ITUB4F", type=0, magic=M.MAGICO, entry=0, position_id=5, volume=5.0,
           price=35.1, profit=0.0, commission=0.0, swap=0.0, fee=0.0),
        NS(ticket=2, time=t + 3600, symbol="ITUB4F", type=1, magic=0, entry=1, position_id=5, volume=5.0,
           price=33.0, profit=-10.5, commission=-0.2, swap=0.0, fee=0.0),
        NS(ticket=3, time=t, symbol="PETR4", type=0, magic=0, entry=0, position_id=9, volume=100.0,
           price=30.0, profit=0.0, commission=0.0, swap=0.0, fee=0.0)]          # operação manual
    n = c.negocios()
    assert [x["ticket"] for x in n] == [1, 2]
    assert n[0]["ativo"] == "ITUB4" and n[0]["lado"] == "C" and n[0]["resultado"] is None
    assert n[1]["lado"] == "V" and n[1]["resultado"] == -10.5 and n[1]["custos"] == 0.2
    assert n[0]["data_hora"].endswith("10:05:03")


def test_cotacao_espera_o_primeiro_preco_de_ativo_recem_aberto():
    """Ativo que acabou de entrar na Observação do Mercado: os primeiros pedidos vêm zerados."""
    c, m = _corr()
    respostas = iter([None, NS(bid=0.0, ask=0.0), NS(bid=29.99, ask=30.0)])
    m.symbol_info_tick = lambda s: next(respostas)
    assert c.cotacao("PETR4F") == (29.99, 30.0)


def test_cotacao_livro_sem_venda_explica():
    c, m = _corr()
    m.symbol_info_tick = lambda s: NS(bid=29.0, ask=0.0)
    with pytest.raises(M.ErroCorretora, match="sem ofertas de venda"):
        c.cotacao("PETR4F")


def test_cotacao_sem_nada_continua_mercado_fechado():
    c, m = _corr()
    m.symbol_info_tick = lambda s: None
    with pytest.raises(M.ErroCorretora, match="mercado fechado"):
        c.cotacao("PETR4")


def test_lista_cheia_mas_ativo_ja_visivel_segue():
    """Observação do Mercado cheia (5.000): symbol_select falha com 'Out of memory', mas se o
    ativo já está na lista dá para operar."""
    c, m = _corr()
    m.symbol_select = lambda s, _: False
    m.symbol_info = lambda s: NS(visible=s == "PETR4", filling_mode=2, trade_tick_size=0.01, digits=2)
    m.last_error = lambda: (-3, "Terminal: Out of memory")
    assert c.cotacao("PETR4") == (29.99, 30.0)
    with pytest.raises(M.ErroCorretora, match="Ocultar tudo"):
        c.cotacao("PETR4F")
