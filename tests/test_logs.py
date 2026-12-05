import logging

from comum.logs import FiltroSegredos


def test_segredo_nunca_aparece_no_log():
    registro = logging.LogRecord("t", logging.INFO, __file__, 1,
                                 "conectando com token %s", ("123:ABC-segredo",), None)
    FiltroSegredos(["123:ABC-segredo"]).filter(registro)
    assert "segredo" not in registro.getMessage()
    assert "***" in registro.getMessage()
