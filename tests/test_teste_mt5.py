"""Teste do script do MT5 com um MT5 falso (o real só roda no Windows)."""

from types import SimpleNamespace

import numpy as np

from executor.corretoras import teste_mt5


class MT5Falso:
    TIMEFRAME_M1, TIMEFRAME_M5, TIMEFRAME_M15, TIMEFRAME_H1, TIMEFRAME_D1 = 1, 5, 15, 60, 1440

    def __init__(self, conecta=True):
        self.conecta, self.args, self.desligou = conecta, None, False

    def initialize(self, **args):
        self.args = args
        return self.conecta

    def last_error(self):
        return (-6, "Authorization failed")

    def account_info(self):
        return SimpleNamespace(server="Rico-Demo", trade_mode=0, currency="BRL", login=12345678)

    def terminal_info(self):
        return SimpleNamespace(connected=True, maxbars=100000)

    def symbol_select(self, s, _):
        return s in {"PETR4", "VALE3", "WIN$N"}

    def copy_rates_from_pos(self, s, tf, inicio, n):
        return np.array([(1700000000,), (1700000060,)], dtype=[("time", "i8")])

    def shutdown(self):
        self.desligou = True


def test_resumo_sem_segredos(monkeypatch):
    monkeypatch.setenv("MT5_LOGIN", "12345678")
    monkeypatch.setenv("MT5_SENHA", "senha-secreta")
    monkeypatch.setenv("MT5_SERVIDOR", "Rico-Demo")
    mt5 = MT5Falso()
    texto = "\n".join(teste_mt5.rodar(mt5))
    assert "Rico-Demo" in texto and "DEMO" in texto
    assert "12345678" not in texto and "senha-secreta" not in texto
    assert "✅ PETR4" in texto and "❌ ITUB4" in texto and "✅ WIN$N" in texto
    assert "M5" in texto and "Ilimitado" in texto
    assert mt5.args["login"] == 12345678 and mt5.desligou


def test_sem_login_no_env_usa_terminal_aberto(monkeypatch):
    for n in ("MT5_LOGIN", "MT5_SENHA", "MT5_SERVIDOR", "MT5_CAMINHO"):
        monkeypatch.setenv(n, "")
    mt5 = MT5Falso()
    teste_mt5.rodar(mt5)
    assert mt5.args == {}


def test_falha_de_conexao_explica(monkeypatch):
    monkeypatch.setenv("MT5_LOGIN", "")
    texto = "\n".join(teste_mt5.rodar(MT5Falso(conecta=False)))
    assert "Não conectou" in texto and "aberto e logado" in texto
