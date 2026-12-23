"""Envio de avisos para o Telegram do Brendon (texto e arquivos).

Usa direto a API do Telegram, sem precisar do bot estar rodando.
Se o .env não tiver token/chat, não faz nada (só registra no log).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import requests

from comum.config import env

log = logging.getLogger("avisos")
API = "https://api.telegram.org/bot{token}/{metodo}"


def _credenciais() -> tuple[str, str] | None:
    token, chat = env("TELEGRAM_TOKEN"), env("TELEGRAM_CHAT_ID")
    return (token, chat) if token and chat else None


def enviar(texto: str, arquivo: Path | None = None, botoes: list[list[tuple[str, str]]] | None = None) -> bool:
    """`botoes`: linhas de (nome, dado que volta para o bot no toque), só na mensagem de texto."""
    cred = _credenciais()
    if cred is None:
        log.info("Telegram não configurado; aviso não enviado: %s", texto[:80])
        return False
    token, chat = cred
    try:
        if arquivo is None:
            dados = {"chat_id": chat, "text": texto[:4000]}
            if botoes:
                dados["reply_markup"] = json.dumps({"inline_keyboard": [
                    [{"text": nome, "callback_data": dado} for nome, dado in linha] for linha in botoes]})
            r = requests.post(API.format(token=token, metodo="sendMessage"), data=dados, timeout=30)
        else:
            with open(arquivo, "rb") as f:
                r = requests.post(API.format(token=token, metodo="sendDocument"),
                                  data={"chat_id": chat, "caption": texto[:1000]},
                                  files={"document": (arquivo.name, f)}, timeout=120)
        r.raise_for_status()
        return True
    except Exception as e:  # aviso nunca pode derrubar o robô
        log.error("Falha ao enviar aviso no Telegram: %s", str(e).replace(token, "***"))   # o erro traz o endereço, com a senha do bot
        return False
