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


def test_posicao_sem_foto_e_com_posicoes(tmp_path):
    e = EstadoRobo(tmp_path / "robo.db")
    assert "Ainda não chegou" in comandos.texto_posicao(e)
    e.salvar_carteira_real(749.98, 600.0, [
        {"ativo": "ITUB4", "qtd": 4, "preco_medio": 35.0, "preco_atual": 36.5, "stop": 33.0, "alvo": 38.0},
        {"ativo": "BBAS3", "qtd": 2, "preco_medio": 25.0, "preco_atual": 24.0, "stop": None, "alvo": None}])
    t = comandos.texto_posicao(e)
    assert "R$ 749,98" in t and "ITUB4: 4 a R$ 35,00" in t and "+R$ 6,00" in t
    assert "BBAS3" in t and "−R$ 2,00" in t and "SEM STOP" in t
    e.salvar_carteira_real(750.0, 750.0, [])
    assert "Nenhuma posição aberta" in comandos.texto_posicao(e)
    assert "/posicao" in comandos.AJUDA
