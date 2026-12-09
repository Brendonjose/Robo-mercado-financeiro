"""Baixador de histórico intradiário com um MT5 falso (o real só roda no Windows)."""

import numpy as np
import pandas as pd

from executor.corretoras import historico_mt5 as h

TIPOS = [("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"),
         ("tick_volume", "i8"), ("spread", "i4"), ("real_volume", "i8")]
T0 = 1_765_000_000


def barras(inicio, n, preco=10.0, passo=60):
    return np.array([(inicio + i * passo, preco, preco + .1, preco - .1, preco, 5, 1, 100)
                     for i in range(n)], dtype=TIPOS)


class MT5Falso:
    TIMEFRAME_M1, TIMEFRAME_M5, TIMEFRAME_M15 = 1, 5, 15

    def __init__(self):
        self.args, self.desligou, self.intervalos = None, False, []

    def initialize(self, **args):
        self.args = args
        return True

    def last_error(self):
        return (0, "")

    def symbol_select(self, s, _):
        return s in {"PETR4", "VALE3", "WIN$N"}

    def copy_rates_from_pos(self, s, tf, inicio, n):
        return barras(T0, 100)

    def copy_rates_range(self, s, tf, de, ate):
        self.intervalos.append(de)
        return barras(T0 + 90 * 60, 20, preco=11.0)     # 10 barras repetidas + 10 novas

    def shutdown(self):
        self.desligou = True


def test_mesclar_sem_duplicar_e_fica_a_mais_recente():
    a = h.para_tabela(barras(T0, 5, preco=10.0))
    b = h.para_tabela(barras(T0 + 3 * 60, 4, preco=12.0))
    m = h.mesclar(a, b)
    assert len(m) == 7 and m["time"].is_monotonic_increasing
    assert m["close"].iloc[3] == 12.0 and m["close"].iloc[0] == 10.0


def test_primeira_vez_baixa_tudo_depois_so_o_novo(tmp_path):
    mt5 = MT5Falso()
    r1 = h.atualizar_ativo(mt5, "PETR4", "M5", tmp_path)
    assert r1["novas"] == 100 and r1["total"] == 100 and not mt5.intervalos
    r2 = h.atualizar_ativo(mt5, "PETR4", "M5", tmp_path)
    assert r2["novas"] == 10 and r2["total"] == 110
    # pede a partir de 1 dia antes da última barra gravada (cobre barra incompleta)
    ultima = pd.to_datetime(T0 + 99 * 60, unit="s")
    assert mt5.intervalos[0].replace(tzinfo=None) == ultima - pd.Timedelta(days=1)
    df = pd.read_parquet(tmp_path / "M5" / "PETR4.parquet")
    assert len(df) == 110 and df["time"].is_unique


def test_rodar_grava_acoes_e_futuro_e_resume(monkeypatch, tmp_path):
    for n in ("MT5_LOGIN", "MT5_SENHA", "MT5_SERVIDOR", "MT5_CAMINHO"):
        monkeypatch.setenv(n, "")
    mt5 = MT5Falso()
    texto = "\n".join(h.rodar(mt5, ["PETR4", "VALE3", "XPTO3"], tmp_path, mostrar=lambda *_: None))
    assert (tmp_path / "M1" / "WIN_N.parquet").exists()
    assert (tmp_path / "M15" / "VALE3.parquet").exists()
    assert "Ativos gravados: 3" in texto and "XPTO3" in texto and "Espaço usado" in texto
    assert mt5.desligou


def test_sem_mt5_conectado_explica(monkeypatch, tmp_path):
    monkeypatch.setenv("MT5_LOGIN", "")
    mt5 = MT5Falso()
    mt5.initialize = lambda **a: False
    texto = "\n".join(h.rodar(mt5, ["PETR4"], tmp_path))
    assert "Não conectou" in texto
