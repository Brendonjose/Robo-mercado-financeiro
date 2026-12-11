"""Modelo de ML do day trade: sem vazamento de futuro, walk-forward honesto e interface de candidatos."""

import numpy as np
import pandas as pd
import pytest

from cerebro.daytrade import ml
from cerebro.daytrade.simulador import COLUNAS_CANDIDATO


def _barras(ativos=("AAAA3", "BBBB4"), inicio="2021-01-04", fim="2022-08-31", semente=1):
    rng = np.random.default_rng(semente)
    dias = pd.bdate_range(inicio, fim)
    minutos = np.arange(600, 1071, 5)
    partes = []
    for k, a in enumerate(ativos):
        n = len(dias) * len(minutos)
        preco = 20 * np.exp(np.cumsum(rng.normal(0, 0.002, n)))
        abertura = preco * (1 + rng.normal(0, 0.0005, n))
        maxima = np.maximum(abertura, preco) * (1 + rng.uniform(0, 0.002, n))
        minima = np.minimum(abertura, preco) * (1 - rng.uniform(0, 0.002, n))
        dia = np.repeat(dias, len(minutos))
        minuto = np.tile(minutos, len(dias))
        partes.append(pd.DataFrame({
            "time": dia + pd.to_timedelta(minuto, unit="min"), "abertura": abertura, "maxima": maxima,
            "minima": minima, "fechamento": preco, "volume": rng.integers(100, 10000, n),
            "dia": dia, "minuto": minuto, "ativo": a, "fator_bruto": 1.0, "fim_pregao": 1070}))
    return pd.concat(partes, ignore_index=True)


def _win(barras):
    t = np.sort(barras["time"].unique())
    rng = np.random.default_rng(7)
    close = 100000 * np.exp(np.cumsum(rng.normal(0, 0.001, len(t))))
    return pd.DataFrame({"time": t, "open": close * 0.9999, "close": close})


@pytest.fixture(scope="module")
def barras():
    return _barras()


def test_variaveis_nao_olham_o_futuro(barras):
    curtas = barras[barras["dia"] <= "2021-03-31"]
    b = ml.preparar_barras(curtas)
    win = _win(curtas)
    f = ml.calcular_variaveis(b, win)
    alvo = f[(f["dia"] == pd.Timestamp("2021-03-15")) & (f["minuto"] == 13 * 60) & (f["ativo"] == "AAAA3")].iloc[0]

    # bagunça tudo da barra de entrada em diante (no ativo e no mini-índice)
    b2 = b.copy()
    futuro = (b2["ativo"] == "AAAA3") & (b2["i_local"] >= alvo["i_entrada"])
    for col in ["abertura", "maxima", "minima", "fechamento"]:
        b2.loc[futuro, col] *= 3.0
    b2.loc[futuro, "volume"] = 1
    win2 = win.copy()
    win2.loc[win2["time"] > alvo["time"], "close"] *= 2
    f2 = ml.calcular_variaveis(b2, win2)
    alvo2 = f2[(f2["dia"] == alvo["dia"]) & (f2["minuto"] == alvo["minuto"]) & (f2["ativo"] == "AAAA3")].iloc[0]
    for col in ml.VARIAVEIS + ["atr", "i_entrada"]:
        assert alvo[col] == pytest.approx(alvo2[col], nan_ok=True), col
    assert not np.isnan(alvo[ml.VARIAVEIS].astype(float)).all()


def test_so_momentos_fixos_e_entrada_na_barra_seguinte(barras):
    b = ml.preparar_barras(barras[barras["dia"] <= "2021-02-15"])
    f = ml.calcular_variaveis(b)
    assert set(f["minuto"]) <= set(ml.MOMENTOS)
    entrada = b.set_index(["ativo", "i_local"]).loc[list(zip(f["ativo"], f["i_entrada"]))]
    assert (entrada["minuto"].to_numpy() == f["minuto"].to_numpy() + 5).all()


class Espiao:
    """Modelo falso que guarda quais linhas viu no treino."""
    vistos: list = []

    def fit(self, x, y):
        Espiao.vistos.append(x.index)
        return self

    def predict_proba(self, x):
        p = np.linspace(0.1, 0.9, len(x))
        return np.column_stack([1 - p, p])


def test_walk_forward_nunca_treina_com_o_trimestre_de_teste(barras):
    base, _ = ml.montar_base(barras, None, data_final="2022-08-31")
    Espiao.vistos = []
    prob, resumo, _ = ml.walk_forward(base, Espiao, data_final="2022-08-31")
    assert len(resumo) == len(Espiao.vistos) >= 2
    for r, idx in zip(resumo.itertuples(), Espiao.vistos):
        assert base.loc[idx, "dia"].max() < r.inicio
        assert r.inicio - pd.DateOffset(months=12) >= base["dia"].min()     # 12 meses de treino no mínimo
    assert prob[base["dia"] < resumo["inicio"].min()].isna().all()          # nada previsto dentro do 1º treino


def test_data_final_guarda_o_cofre(barras):
    base, ops = ml.montar_base(barras, None, data_final="2022-03-31")
    assert base["dia"].max() <= pd.Timestamp("2022-03-31")
    assert ops["hora_saida"].max() < pd.Timestamp("2022-04-01")


@pytest.mark.parametrize("modelo", ["logistica", "lightgbm"])
def test_saida_tem_colunas_da_interface(barras, modelo):
    t, resumo = ml.candidatos_ml(barras, modelo, data_final="2022-08-31", mini_indice=_win(barras),
                                 devolver_resumo=True)
    assert len(t) > 0
    for col in COLUNAS_CANDIDATO + ["preco_entrada", "preco_saida", "motivo", "hora_entrada", "hora_saida",
                                    "fator_bruto"]:
        assert col in t.columns
    assert (t["estrategia"] == f"ml_{modelo}").all()
    assert (t["lado"] == 1).all() and (t["stop"] < t["preco_entrada"]).all() and (t["alvo"] > t["preco_entrada"]).all()
    assert t["pontuacao"].between(0, 1).all()
    assert t["dia"].min() >= resumo["inicio"].min()                         # só trades fora da amostra
