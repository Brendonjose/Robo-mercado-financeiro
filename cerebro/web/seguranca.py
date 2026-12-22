"""Só o próprio site pode enviar formulário para o site.

O login do Caddy (usuário e senha) vai junto em qualquer pedido do navegador. Sem esta conferência, uma página
de fora aberta em outra aba poderia lançar ou apagar coisas aqui.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse

SEGUROS = ("GET", "HEAD", "OPTIONS")


def mesma_origem(cabecalhos: Headers) -> bool:
    """`Sec-Fetch-Site` é a resposta do próprio navegador. `Origin` só decide na falta dele, porque vem "null"
    quando a página tem Referrer-Policy no-referrer (é o caso no Caddy). Sem nenhum dos dois não é navegador."""
    onde = cabecalhos.get("sec-fetch-site")
    if onde:
        return onde in ("same-origin", "none")
    origem = cabecalhos.get("origin")
    return origem is None or (origem != "null" and urlsplit(origem).netloc == cabecalhos.get("host"))


class SoDoProprioSite:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in SEGUROS and not mesma_origem(Headers(scope=scope)):
            resposta = PlainTextResponse("Nada foi gravado: este envio não veio do seu site. Abra o site de novo e "
                                         "repita por lá.", status_code=403)
            await resposta(scope, receive, send)
            return
        await self.app(scope, receive, send)
