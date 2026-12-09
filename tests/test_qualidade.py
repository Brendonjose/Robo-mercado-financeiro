import pandas as pd

from cerebro.dados import precos
from cerebro.dados import relatorio_qualidade as rq


def test_limpeza_remove_zerados_e_alarga_faixa():
    b = pd.DataFrame({"data": pd.to_datetime(["2021-05-18", "2011-02-16", "2011-02-17"]),
                      "ticker": ["BGIP4", "GOLL4", "PETR4"],
                      "abertura": [0.0, 23.20, 10.0], "maxima": [0.0, 23.38, 11.0],
                      "minima": [0.0, 23.38, 9.0], "fechamento": [0.0, 23.46, 10.5]})
    limpo, info = precos.limpar(b)
    assert info == {"linhas_preco_zero_removidas": 1, "linhas_faixa_corrigida": 1}
    gol = limpo[limpo["ticker"] == "GOLL4"].iloc[0]
    assert gol["maxima"] == 23.46 and gol["minima"] == 23.20
    assert limpo[limpo["ticker"] == "PETR4"].iloc[0]["maxima"] == 11.0   # linha boa intacta


def test_dia_repetido_do_indice_nao_conta_como_pregao():
    i = pd.DataFrame({"data": pd.to_datetime(["2017-12-27", "2017-12-28", "2017-12-29", "2018-01-02"]),
                      "ibovespa": [76073.0, 76402.0, 76402.0, 77891.0]})
    datas = rq.datas_reais_do_indice(i)
    assert pd.Timestamp("2017-12-29") not in set(datas)
    b3 = pd.Series(pd.to_datetime(["2017-12-27", "2017-12-28", "2018-01-02"]))
    assert rq.pregoes_faltando(b3, datas) == []


def test_pregao_faltando_e_detectado():
    b3 = pd.Series(pd.to_datetime(["2020-01-02", "2020-01-06"]))
    indice = pd.Series(pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06"]))
    assert rq.pregoes_faltando(b3, indice) == ["2020-01-03"]
