"""Verificação de ETFs/futuros e histórico diário do MT5, com um MT5 falso (o real só roda no Windows)."""

import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from executor.corretoras import tendencia_mt5 as t

TIPOS = [("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"),
         ("tick_volume", "i8"), ("spread", "i4"), ("real_volume", "i8")]
DIA = 86_400
T0 = 1_700_000_000 // DIA * DIA


def barras(inicio, n, preco=10.0, real=100):
    return np.array([(inicio + i * DIA, preco, preco + 1, preco - 1, preco, 7, 1, real)
                     for i in range(n)], dtype=TIPOS)


def info(**kw):
    base = dict(trade_mode=4, volume_min=1.0, volume_step=1.0, trade_contract_size=1.0,
                trade_tick_size=0.01, trade_tick_value=0.01, last=0.0, ask=0.0, bid=0.0,
                session_close=0.0, basis="")
    base.update(kw)
    return SimpleNamespace(**base)


class MT5Falso:
    TIMEFRAME_D1 = 16408
    ORDER_TYPE_BUY = 0
    ACCOUNT_TRADE_MODE_DEMO = 0

    def __init__(self, margem=1234.5, modo_conta=0, faixa_vazia=False):
        self.margem, self.modo_conta, self.faixa_vazia = margem, modo_conta, faixa_vazia
        self.desligou = False
        self.margens_pedidas = []
        venc = int(time.time()) + 30 * DIA
        self.ativos = {
            "BOVA11": info(trade_mode=4, volume_min=1, volume_step=1, last=130.5),
            "BOVA11F": info(trade_mode=4, volume_min=1, volume_step=1, last=130.5),
            "WIN$": info(trade_mode=0, volume_min=1, trade_contract_size=0.2,
                         trade_tick_size=5, trade_tick_value=1.0, last=160000),
            "WINZ26": info(trade_mode=4, last=160100, expiration_time=venc),
            "WINV26": info(trade_mode=0, last=150000, expiration_time=int(time.time()) - DIA),
            "WING27": info(trade_mode=4, last=161000, expiration_time=venc + 60 * DIA),
        }

    # --- conexão e conta
    def initialize(self, **_):
        return True

    def last_error(self):
        return (0, "")

    def shutdown(self):
        self.desligou = True

    def account_info(self):
        return SimpleNamespace(server="Rico-DEMO", trade_mode=self.modo_conta, currency="BRL",
                               login=987654321, password="segredo")

    # --- ativos
    def symbol_select(self, s, _):
        return s in self.ativos

    def symbol_info(self, s):
        return self.ativos.get(s)

    def symbol_info_tick(self, s):
        i = self.ativos.get(s)
        return SimpleNamespace(last=i.last, ask=i.ask, bid=i.bid) if i else None

    def symbols_get(self, group="*"):
        prefixo = group.rstrip("*")
        return [SimpleNamespace(name=n, expiration_time=getattr(i, "expiration_time", 0))
                for n, i in self.ativos.items() if n.startswith(prefixo)]

    def order_calc_margin(self, tipo, s, vol, preco):
        self.margens_pedidas.append((tipo, s, vol, preco))
        return self.margem

    # --- histórico
    def copy_rates_range(self, s, tf, de, ate):
        if self.faixa_vazia:
            return None
        return barras(T0, 30, preco=11.0)

    def copy_rates_from_pos(self, s, tf, pos, n):
        if pos > 0:
            return None
        return barras(T0, 25)

    # --- proibido
    def order_send(self, *a, **k):
        raise AssertionError("order_send NUNCA pode ser chamado")

    def order_check(self, *a, **k):
        raise AssertionError("order_check não deveria ser chamado")


@pytest.fixture(autouse=True)
def sem_login(monkeypatch):
    for n in ("MT5_LOGIN", "MT5_SENHA", "MT5_SERVIDOR", "MT5_CAMINHO"):
        monkeypatch.setenv(n, "")


def test_etf_existente_e_ausente():
    mt5 = MT5Falso()
    linhas, existe = t.verificar_etf(mt5, "BOVA11")
    assert existe and "✅ BOVA11" in linhas[0]
    assert "completo" in linhas[0] and "lote mín. 1" in linhas[0] and "R$ 130,50" in linhas[0]
    linhas, existe = t.verificar_etf(mt5, "HASH11")
    assert not existe and "não encontrado" in linhas[0]


def test_futuro_usa_segundo_nome_e_acha_contrato_vigente():
    mt5 = MT5Falso()
    linhas, cont = t.verificar_futuro(mt5, "WIN")
    assert cont == "WIN$"                       # WIN$N não existe nesta corretora falsa
    texto = "\n".join(linhas)
    assert "contínuo: WIN$" in texto and "desabilitado" in texto
    assert "tamanho do contrato 0.2" in texto and "tick 5" in texto
    assert "contrato vigente: WINZ26" in texto  # o vencido (WINV26) e o mais longe ficam de fora
    assert "margem para 1 contrato: R$ 1.234,50" in texto
    assert mt5.margens_pedidas == [(0, "WINZ26", 1.0, 160100.0)]


def test_margem_nao_informada():
    mt5 = MT5Falso(margem=None)
    linhas, _ = t.verificar_futuro(mt5, "WIN")
    assert "margem para 1 contrato: não informada" in "\n".join(linhas)


def test_futuro_ausente():
    linhas, cont = t.verificar_futuro(MT5Falso(), "CCM")
    assert cont is None and "não encontrado" in linhas[0] and "CCM$N" in linhas[0]


def test_conta_demo_e_real_sem_login():
    texto, demo = t.linha_conta(MT5Falso())
    assert demo and "Conta demo: sim" in texto and "Rico-DEMO" in texto and "BRL" in texto
    assert "987654321" not in texto and "segredo" not in texto
    texto, demo = t.linha_conta(MT5Falso(modo_conta=2))
    assert not demo and "Conta demo: NÃO" in texto


def test_historico_gravado_e_mesclado(tmp_path):
    mt5 = MT5Falso()
    pd.DataFrame({"data": pd.to_datetime(T0 - 2 * DIA, unit="s").normalize() + pd.to_timedelta([0, 1, 2], "D"),
                  "abertura": 9.0, "maxima": 9.0, "minima": 9.0, "fechamento": 9.0,
                  "volume": 1.0, "simbolo": "BOVA11"}).to_parquet(tmp_path / "BOVA11.parquet")
    r = t.gravar_historico(mt5, "BOVA11", "BOVA11", tmp_path)
    df = pd.read_parquet(tmp_path / "BOVA11.parquet")
    assert r["linhas"] == len(df) == 32         # 2 dias antigos + 30 novos (1 repetido: fica o novo)
    assert df["data"].is_unique and df["data"].is_monotonic_increasing
    assert list(df.columns) == t.COLUNAS
    assert df["fechamento"].iloc[2] == 11.0 and df["fechamento"].iloc[0] == 9.0
    assert (df["data"] == df["data"].dt.normalize()).all()
    assert df["volume"].iloc[-1] == 100.0 and df["simbolo"].iloc[-1] == "BOVA11"


def test_historico_plano_b_em_blocos_e_volume_por_ticks(tmp_path, monkeypatch):
    mt5 = MT5Falso(faixa_vazia=True)
    monkeypatch.setattr(mt5, "copy_rates_from_pos",
                        lambda s, tf, pos, n: barras(T0, 25, real=0) if pos == 0 else None)
    r = t.gravar_historico(mt5, "WIN", "WIN$", tmp_path)
    df = pd.read_parquet(tmp_path / "WIN.parquet")
    assert r["linhas"] == 25 and (df["volume"] == 7.0).all() and (df["simbolo"] == "WIN$").all()


def test_rodar_completo_sem_enviar_ordem(tmp_path):
    mt5 = MT5Falso()
    texto = "\n".join(t.rodar(mt5, pasta=tmp_path, mostrar=lambda *_: None))
    assert "nenhuma ordem" in texto and "Conta demo: sim" in texto
    assert "✅ BOVA11F" in texto and "❌ HASH11" in texto
    assert (tmp_path / "BOVA11.parquet").exists() and (tmp_path / "WIN.parquet").exists()
    assert not (tmp_path / "BOVA11F.parquet").exists()
    assert "WIN      (WIN$):    30 dias" in texto
    assert "987654321" not in texto and "segredo" not in texto
    assert mt5.desligou


def test_sem_historico_e_filtro_de_ativos(tmp_path):
    mt5 = MT5Falso()
    texto = "\n".join(t.rodar(mt5, ["bova11"], pasta=tmp_path, baixar=False))
    assert "BOVA11" in texto and "IVVB11" not in texto and "WIN" not in texto
    assert "Histórico diário" not in texto and not list(tmp_path.iterdir())


def test_sem_conexao_explica(tmp_path):
    mt5 = MT5Falso()
    mt5.initialize = lambda **a: False
    texto = "\n".join(t.rodar(mt5, pasta=tmp_path))
    assert "Não conectou" in texto


def test_codigo_nao_menciona_order_send():
    import inspect
    assert "order_send" not in inspect.getsource(t)
