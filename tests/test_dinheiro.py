import pytest

from comum.dinheiro import brl, centavos


def test_brl():
    assert brl(123456) == "R$ 1.234,56"
    assert brl(-5) == "−R$ 0,05"
    assert brl(100, sinal=True) == "+R$ 1,00"
    assert brl(None) == "—"


@pytest.mark.parametrize("txt,esperado", [
    ("1.234,56", 123456), ("1234.56", 123456), ("50", 5000), ("R$ 12,30", 1230),
    ("-8,5", -850), ("1.234", 123400), ("0,99", 99), (12.3, 1230), (7, 700),
])
def test_centavos(txt, esperado):
    assert centavos(txt) == esperado


@pytest.mark.parametrize("ruim", ["", "abc", "1,2,3x", "R$"])
def test_centavos_invalido(ruim):
    with pytest.raises(ValueError):
        centavos(ruim)
