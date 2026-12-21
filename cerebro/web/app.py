"""Site pessoal: visão geral, finanças e dívidas, investimentos e robô trader.

FastAPI + páginas montadas no servidor (Jinja2), sem JavaScript pesado: abre
rápido no celular. No servidor só escuta em 127.0.0.1:8502; o Caddy cuida do
HTTPS e do login e senha.

Rodar localmente:  uvicorn cerebro.web.app:app --port 8502 --reload
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from cerebro.web.base import PASTA
from cerebro.web.rotas import financas, geral, investimentos, robo

app = FastAPI(title="Patrimônio", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=str(PASTA / "static")), name="static")
for modulo in (geral, financas, investimentos, robo):
    app.include_router(modulo.router)
