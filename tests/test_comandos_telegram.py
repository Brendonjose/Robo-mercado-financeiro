from cerebro.telegram import comandos
from comum.config import carregar_config
from comum.estado import EstadoRobo


def test_so_chat_autorizado():
    assert comandos.chat_autorizado(123, "123")
    assert comandos.chat_autorizado(-100, " -100 ")
    assert not comandos.chat_autorizado(999, "123")
    assert not comandos.chat_autorizado(123, "")   # sem configuração ninguém manda


def test_mensagem_de_configuracao_mostra_chat_id():
    assert "4242" in comandos.texto_chat_nao_configurado(4242)


def test_parar_retomar(tmp_path):
    e = EstadoRobo(tmp_path / "robo.db")
    assert "já estava PARADO" in comandos.executar_parar(e)
    assert "LIGADO" in comandos.executar_retomar(e)
    assert e.ligado()
    assert "já estava LIGADO" in comandos.executar_retomar(e)
    assert "PARADO" in comandos.executar_parar(e)
    assert not e.ligado()


def test_status_mostra_valores_de_risco(tmp_path):
    texto = comandos.texto_status(EstadoRobo(tmp_path / "robo.db"), carregar_config(), "desenvolvimento")
    assert "PARADO" in texto
    assert "R$ 11.25" in texto      # 1,5% de 750
    assert "R$ 15.00" in texto      # 2% de 750
    assert "WDO" in texto
    assert "Máquina:" in texto      # mostra se respondeu o notebook ou o servidor


def test_resumo_lista_eventos(tmp_path):
    e = EstadoRobo(tmp_path / "robo.db")
    e.retomar("x")
    assert "RETOMAR" in comandos.texto_resumo(e)
