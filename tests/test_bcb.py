from datetime import date

from cerebro.coleta import bcb


def test_blocos_cobrem_o_periodo_sem_sobrepor():
    b = bcb.blocos(date(2010, 1, 1), date(2026, 12, 4))
    assert b[0] == (date(2010, 1, 1), date(2014, 12, 31))
    assert b[-1][1] == date(2026, 12, 4)
    for (_, fim), (ini, _) in zip(b, b[1:]):
        assert (ini - fim).days == 1
    assert all((f.year - i.year) < 10 for i, f in b)   # limite da API


def test_converter_trata_formato_brasileiro():
    df = bcb.converter([{"data": "04/12/2026", "valor": "5.6934"},
                        {"data": "03/12/2026", "valor": "5.6065"},
                        {"data": "03/12/2026", "valor": "5.6065"}])
    assert list(df["valor"]) == [5.6065, 5.6934]          # ordenado e sem duplicata
    assert str(df["data"].iloc[-1].date()) == "2026-12-04"
