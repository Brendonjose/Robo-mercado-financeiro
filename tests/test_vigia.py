"""Vigia do executor: alerta quando o computador não deu sinal no dia útil."""

from datetime import datetime

from cerebro.vigia_executor import verificar
from comum.estado import FUSO, EstadoRobo


def test_sem_contato_hoje_avisa(tmp_path):
    e = EstadoRobo(tmp_path / "r.db")
    seg = datetime(2026, 12, 14, 10, 30, tzinfo=FUSO)
    assert "não deu sinal" in verificar(e, seg)
    assert verificar(e, datetime(2026, 12, 13, 10, 30, tzinfo=FUSO)) is None     # domingo


def test_contato_hoje_ok_e_mt5_desconectado(tmp_path):
    e = EstadoRobo(tmp_path / "r.db")
    e.registrar_contato("executor", True, "Rico-DEMO")
    agora = datetime.now(FUSO)
    if agora.weekday() < 5:
        assert verificar(e, agora) is None
        e.registrar_contato("executor", False, "MT5 fechado")
        assert "DESCONECTADO" in verificar(e, agora)
