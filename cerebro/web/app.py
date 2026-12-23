"""Site pessoal: contas a pagar, gastos, investimentos, relatórios e robô trader.

FastAPI + páginas montadas no servidor (Jinja2). Os gráficos pedem JSON em /dados/* e trocam com os
filtros sem recarregar a página. Fonte e biblioteca de gráficos saem de /static: nada vem de fora.
No servidor só escuta em 127.0.0.1:8502; o Caddy cuida do HTTPS, da compressão e do login e senha.

Rodar localmente:  uvicorn cerebro.web.app:app --port 8502 --reload
"""

from __future__ import annotations

from fastapi import FastAPI

from cerebro.web.base import PASTA, Estaticos
from cerebro.web.rotas import apagar, dados, dividendos, gastos, geral, investimentos, relatorios, robo
from cerebro.web.seguranca import SoDoProprioSite

app = FastAPI(title="Meu patrimônio", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SoDoProprioSite)
app.mount("/static", Estaticos(directory=str(PASTA / "static")), name="static")
MODULOS = (geral, dados, apagar, gastos, investimentos, dividendos, relatorios, robo)
for modulo in MODULOS:
    app.include_router(modulo.router)
# páginas que existem: o menu e os links só apontam para elas (lido em base._contexto)
app.state.rotas = {r.path for m in MODULOS for r in m.router.routes if "GET" in (getattr(r, "methods", None) or ())}
