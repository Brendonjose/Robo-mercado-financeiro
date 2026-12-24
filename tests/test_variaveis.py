"""Variáveis sem vazamento de futuro, rótulo de tripla barreira e estratégias de regra."""

import numpy as np
import pandas as pd
import pytest

from cerebro.dados import variaveis as v
from cerebro.modelos import estrategias as e


def precos_falsos(n=300, ativos=("AAA", "BBB"), semente=1):
    rng = np.random.default_rng(semente)
    datas = pd.bdate_range("2020-01-01", periods=n)
    linhas = []
    for a in ativos:
        f = 20 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
        ab = f * (1 + rng.normal(0, 0.005, n))
        for d, o, c in zip(datas, ab, f):
            linhas.append({"data": d, "ativo": a, "abertura": o, "maxima": max(o, c) * 1.01,
                           "minima": min(o, c) * 0.99, "fechamento": c, "fator": 1.0,
                           "volume": 1e6 * rng.uniform(0.5, 1.5)})
    return pd.DataFrame(linhas)


def ibov_falso(n=300):
    datas = pd.bdate_range("2020-01-01", periods=n)
    x = 100000 * np.exp(np.cumsum(np.random.default_rng(9).normal(0, 0.01, n)))
    return pd.DataFrame({"data": datas, "ibovespa": x})


def _ibov_variaveis(ib):
    x = ib["ibovespa"]
    return pd.DataFrame({"data": ib["data"], "ibov_ret_5": x / x.shift(5) - 1, "ibov_ret_20": x / x.shift(20) - 1,
                         "ibov_ret_60": x / x.shift(60) - 1, "ibov_dist_mm200": x / x.rolling(200).mean() - 1})


def test_variaveis_nao_olham_o_futuro():
    p = precos_falsos()
    ib = ibov_falso()
    corte = p["data"].sort_values().unique()[250]
    completo = v.calcular(p, ibov=_ibov_variaveis(ib))
    # bagunça TODO o futuro depois do corte: as variáveis até o corte não podem mudar
    p2 = p.copy()
    futuro = p2["data"] > corte
    p2.loc[futuro, ["abertura", "maxima", "minima", "fechamento"]] *= 3
    p2.loc[futuro, "volume"] *= 10
    ib2 = ib.copy()
    ib2.loc[ib2["data"] > corte, "ibovespa"] *= 0.5
    alterado = v.calcular(p2, ibov=_ibov_variaveis(ib2))
    ate = completo["data"] <= corte
    cols = v.COLUNAS_V2 + ["atr", "mm200"]
    pd.testing.assert_frame_equal(completo.loc[ate, cols], alterado.loc[ate, cols])


def test_universo_do_mes_marca_quem_pode_entrar():
    p = precos_falsos(n=60)
    u = pd.DataFrame({"mes": pd.to_datetime(["2020-02-01"]), "ativo": ["AAA"]})
    df = v.calcular(p, universo=u)
    fev = df["data"].dt.month == 2
    assert df.loc[fev & (df["ativo"] == "AAA"), "no_universo"].all()
    assert not df.loc[fev & (df["ativo"] == "BBB"), "no_universo"].any()
    assert not df.loc[df["data"].dt.month == 1, "no_universo"].any()


def test_ifr_extremos():
    sobe = pd.Series(np.arange(1, 30, dtype=float))
    assert v.ifr(sobe, 2).iloc[-1] == pytest.approx(100)
    cai = pd.Series(np.arange(30, 1, -1, dtype=float))
    assert v.ifr(cai, 2).iloc[-1] == pytest.approx(0)


def _df_rotulo(minimas, maximas, atr=1.0):
    n = len(minimas)
    return pd.DataFrame({"data": pd.bdate_range("2020-01-01", periods=n), "ativo": "AAA",
                         "abertura": 10.0, "maxima": maximas, "minima": minimas, "atr": atr})


def test_rotulo_tripla_barreira():
    # entrada 10 em t+1; alvo 13 e stop 8
    alvo_primeiro = _df_rotulo([10, 9.5, 9.5, 9.5, 9.5], [10, 11, 13.5, 10, 10])
    assert v.rotular(alvo_primeiro, horizonte=3).iloc[0] == 1
    stop_primeiro = _df_rotulo([10, 9.5, 7.5, 9.5, 9.5], [10, 11, 12, 13.5, 10])
    assert v.rotular(stop_primeiro, horizonte=3).iloc[0] == 0
    mesmo_dia = _df_rotulo([10, 7.5, 10, 10, 10], [10, 14, 10, 10, 10])
    assert v.rotular(mesmo_dia, horizonte=3).iloc[0] == 0
    # sem futuro suficiente: rótulo vazio (não pode virar 0 nem 1)
    assert np.isnan(v.rotular(alvo_primeiro, horizonte=3).iloc[-1])


def test_estrategias_geram_sinais_validos():
    df = v.calcular(precos_falsos(n=400))
    for f in (e.cruzamento_medias, e.ifr2):
        s, p = f(df)
        assert set(s.columns) == {"data", "ativo", "entrar", "sair", "pontuacao"}
        assert s["entrar"].any()
        assert not (s["entrar"] & s["sair"]).any()
        assert p.stop_atr > 0


def test_ifr2_so_compra_acima_da_media_200():
    df = v.calcular(precos_falsos(n=400))
    s, _ = e.ifr2(df)
    compras = s[s["entrar"]].merge(df, on=["data", "ativo"])
    assert (compras["fechamento"] > compras["mm200"]).all()
    assert (compras["ifr2"] < 10).all()


def test_lista_separada_completa_o_mercado_sem_mexer_nos_outros():
    p = precos_falsos(60)
    dias = sorted(p["data"].unique())
    fora = (p["ativo"] == "AAA") & (p["data"] >= dias[50])
    m = e.mercado(v.calcular(p[~fora]))
    lista = p[p["ativo"] == "AAA"].assign(especial=fora)
    alheio = p[p["ativo"] == "BBB"].assign(ativo="CCC", especial=True)     # nunca esteve no mercado do robô
    r = e.com_lista_separada(m, pd.concat([lista, alheio]))
    assert set(r["ativo"]) == {"AAA", "BBB"} and r["especial"].sum() == 10
    a = r[(r["ativo"] == "AAA") & r["especial"].astype(bool)]
    assert a["fechamento"].tolist() == p[fora]["fechamento"].tolist() and a["atr"].notna().all()
    cols = e.COLUNAS_MERCADO
    antes = m.sort_values(["ativo", "data"])[cols].reset_index(drop=True)
    depois = r[~r["especial"].astype(bool)].sort_values(["ativo", "data"])[cols].reset_index(drop=True)
    pd.testing.assert_frame_equal(antes, depois)
    vazio = e.com_lista_separada(m, lista.iloc[:0])
    assert not vazio["especial"].any() and len(vazio) == len(m)


def test_lista_separada_atrasada_nao_apaga_pregao_do_mercado():
    p = precos_falsos(60)
    dias = sorted(p["data"].unique())
    m = e.mercado(v.calcular(p[~((p["ativo"] == "AAA") & p["data"].isin(dias[40:50]))]))     # saiu e voltou
    lista = p[(p["ativo"] == "AAA") & (p["data"] < dias[58])].assign(especial=lambda x: x["data"].isin(dias[40:50]))
    r = e.com_lista_separada(m, lista)
    assert not r.duplicated(["data", "ativo"]).any() and (r["ativo"] == "AAA").sum() == 60
