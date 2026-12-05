from comum.estado import EstadoRobo


def test_comeca_parado_por_seguranca(tmp_path):
    assert EstadoRobo(tmp_path / "robo.db").ligado() is False


def test_parar_e_retomar_sao_gravados(tmp_path):
    caminho = tmp_path / "robo.db"
    e = EstadoRobo(caminho)
    e.retomar("teste")
    assert e.ligado()
    e.parar("emergência")
    # reabrir o banco: o estado precisa persistir
    e2 = EstadoRobo(caminho)
    assert e2.ligado() is False
    assert e2.status()["motivo"] == "emergência"
    tipos = [ev["tipo"] for ev in e2.ultimos_eventos()]
    assert tipos == ["PARAR", "RETOMAR"]
