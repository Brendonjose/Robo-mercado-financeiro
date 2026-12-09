"""Walk-forward: o modelo do ano Y nunca treina com dados de Y (nem com rótulos que caem em Y)."""

import numpy as np
import pandas as pd

from cerebro.dados.variaveis import COLUNAS_MODELO
from cerebro.modelos import ml


class Espiao:
    vistos: list = []

    def fit(self, x, y):
        Espiao.vistos.append(x.index)
        return self

    def predict_proba(self, x):
        return np.tile([0.5, 0.5], (len(x), 1))


def test_walk_forward_sem_dados_do_ano_testado():
    datas = pd.bdate_range("2016-01-01", "2019-12-31")
    v = pd.DataFrame({"data": datas, "ativo": "AAA", "no_universo": True})
    for c in COLUNAS_MODELO:
        v[c] = 0.0
    rotulo = pd.Series(np.arange(len(v)) % 2, index=v.index, dtype=float)
    Espiao.vistos = []
    prob, resumo = ml.walk_forward(v, rotulo, Espiao, range(2018, 2020), horizonte=10)
    for ano, idx in zip([2018, 2019], Espiao.vistos):
        ultimo = v.loc[idx, "data"].max()
        antes_do_ano = v.loc[v["data"] < f"{ano}-01-01", "data"]
        assert ultimo < pd.Timestamp(f"{ano}-01-01")
        assert (antes_do_ano > ultimo).sum() >= 11      # purga do horizonte
    assert prob[v["data"] < "2018-01-01"].isna().all()
    assert prob[v["data"] >= "2018-01-01"].notna().all()


def test_sinais_ml_exige_probabilidade_acima_da_base():
    v = pd.DataFrame({"data": pd.to_datetime(["2018-01-02"] * 3), "ativo": ["A", "B", "C"],
                      "no_universo": [True, True, False]})
    prob = pd.Series([0.30, 0.10, 0.90])
    resumo = pd.DataFrame({"ano": [2018], "taxa_base": [0.15]})
    s, p = ml.sinais_ml(v, prob, resumo, lift=1.5)
    assert s["ativo"].tolist() == ["A"]          # B abaixo de 1,5 x 15%; C fora do universo
    assert p.alvo_atr == ml.ALVO_ATR


def test_walk_forward_trimestral_sem_futuro():
    datas = pd.bdate_range("2016-01-01", "2018-12-31")
    v = pd.DataFrame({"data": datas, "ativo": "AAA", "no_universo": True})
    for c in COLUNAS_MODELO:
        v[c] = 0.0
    rotulo = pd.Series(np.arange(len(v)) % 2, index=v.index, dtype=float)
    Espiao.vistos = []
    prob, resumo = ml.walk_forward(v, rotulo, Espiao, range(2018, 2019), horizonte=10, meses=3)
    assert len(resumo) == 4 and len(Espiao.vistos) == 4
    for inicio, idx in zip(resumo["inicio"], Espiao.vistos):
        ultimo = v.loc[idx, "data"].max()
        assert (v.loc[v["data"] < inicio, "data"] > ultimo).sum() >= 11
    # régua trocada a cada trimestre
    resumo["taxa_base"] = [0.1, 0.2, 0.3, 0.4]
    s, _ = ml.sinais_ml(v, pd.Series(0.35, index=v.index), resumo, lift=1.0)
    assert s["data"].min() >= pd.Timestamp("2018-01-01") and s["data"].max() < pd.Timestamp("2018-10-01")
