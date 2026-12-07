from cerebro.coleta import ibovespa

RESPOSTA = {
    "header": {"date": "07/12/26"},
    "results": [
        {"cod": "ABEV3", "asset": "AMBEV S/A", "type": "ON", "part": "2,762", "theoricalQty": "4.043.349.180"},
        {"cod": "PETR4", "asset": "PETROBRAS", "type": "PN      N2", "part": "7,100", "theoricalQty": "4.500.000.000"},
    ],
}


def test_converte_numeros_brasileiros_e_ordena_por_peso():
    df = ibovespa.converter(RESPOSTA)
    assert list(df["ticker"]) == ["PETR4", "ABEV3"]
    assert df.iloc[1]["participacao_pct"] == 2.762
    assert df.iloc[1]["quantidade_teorica"] == 4_043_349_180
    assert df.iloc[0]["tipo"] == "PN N2"
    assert str(df.iloc[0]["data"].date()) == "2026-12-07"
