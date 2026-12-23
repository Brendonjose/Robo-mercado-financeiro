"""O endereço do Telegram leva a senha do bot: ela nunca pode sair no registro de erros."""

import logging

import requests

from comum import avisos


def test_falha_no_envio_nao_mostra_a_senha_do_bot(monkeypatch, caplog):
    monkeypatch.setattr(avisos, "_credenciais", lambda: ("123:INVENTADO", "1"))

    def cai(url, **_):
        raise requests.ConnectionError(f"sem rede para {url}")
    monkeypatch.setattr(avisos.requests, "post", cai)
    with caplog.at_level(logging.INFO):
        assert avisos.enviar("oi") is False
    assert "Falha ao enviar" in caplog.text and "INVENTADO" not in caplog.text
