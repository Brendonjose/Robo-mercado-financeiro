"""Site pessoal: contas a pagar, gastos, investimentos, relatórios e robô trader.

FastAPI + páginas montadas no servidor (Jinja2). Os gráficos pedem JSON em /dados/* e trocam com os
filtros sem recarregar a página. Fonte e biblioteca de gráficos saem de /static: nada vem de fora.
No servidor só escuta em 127.0.0.1:8502; o Caddy cuida do HTTPS, da compressão e do login e senha.

Rodar localmente:  uvicorn cerebro.web.app:app --port 8502 --reload
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException

from cerebro.web.base import PASTA, Estaticos, templates
from cerebro.web.rotas import apagar, dados, dividendos, gastos, geral, investimentos, longo_prazo, relatorios, robo
from cerebro.web.seguranca import SoDoProprioSite
from comum.config import carregar_env

carregar_env()                      # a chave da IA, só para dizer se ela está ligada
app = FastAPI(title="Meu patrimônio", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SoDoProprioSite)
app.mount("/static", Estaticos(directory=str(PASTA / "static")), name="static")
MODULOS = (geral, dados, apagar, gastos, investimentos, longo_prazo, dividendos, relatorios, robo)
for modulo in MODULOS:
    app.include_router(modulo.router)
# páginas que existem: o menu e os links só apontam para elas (lido em base._contexto)
app.state.rotas = {r.path for m in MODULOS for r in m.router.routes if "GET" in (getattr(r, "methods", None) or ())}


@app.exception_handler(HTTPException)
async def endereco_errado(request: Request, erro: HTTPException):
    """Endereço que não existe, ou que só recebe formulário, digitado no navegador. Gráficos e arquivos ficam como eram."""
    if erro.status_code not in (404, 405) or request.url.path.startswith(("/dados/", "/static/")):
        return await http_exception_handler(request, erro)
    return templates.TemplateResponse(request, "nao_achei.html", status_code=erro.status_code, headers=erro.headers)
