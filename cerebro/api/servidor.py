"""API do cérebro: a "porta" por onde o executor (computador com o MT5) conversa com o servidor.

Toda chamada (menos /api/saude) exige o token do .env (API_TOKEN) no cabeçalho
    Authorization: Bearer <token>
No servidor ela só escuta dentro da máquina (127.0.0.1:8000); o Caddy publica em
https://SEU-ENDERECO/api/ com HTTPS.

Rodar localmente:  uvicorn cerebro.api.servidor:app --port 8000
"""

from __future__ import annotations

import secrets

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from cerebro.painel import dados as D
from comum import avisos
from comum.config import carregar_env, env
from comum.estado import EstadoRobo

carregar_env()
app = FastAPI(title="Robô Trader B3 — API do cérebro", docs_url=None, redoc_url=None, openapi_url=None)


def estado() -> EstadoRobo:
    return EstadoRobo()


def autorizado(request: Request) -> None:
    """Confere o token. Sem API_TOKEN no .env, a API recusa tudo (falha segura)."""
    esperado = env("API_TOKEN")
    if len(esperado) < 32:
        raise HTTPException(503, "API sem token configurado no servidor")
    recebido = request.headers.get("authorization", "")
    if not secrets.compare_digest(recebido.encode(), f"Bearer {esperado}".encode()):
        raise HTTPException(401, "token inválido")


def _registros(df) -> list[dict]:
    """Tabela -> lista de dicionários, trocando valores vazios (NaN) por None (o JSON não aceita NaN)."""
    if df is None or len(df) == 0:
        return []
    return df.astype(object).where(df.notna(), None).to_dict("records")


class Contato(BaseModel):
    mt5_conectado: bool
    detalhe: str = Field("", max_length=300)


class Evento(BaseModel):
    tipo: str = Field(..., pattern=r"^[A-Z_]{3,20}$")      # ex.: ORDEM, ERRO, STOP
    detalhe: str = Field(..., max_length=3000)
    avisar: bool = False                                    # True = também manda no Telegram


class PosicaoReal(BaseModel):
    ativo: str = Field(..., pattern=r"^[A-Z0-9]{4,8}$")
    qtd: int
    preco_medio: float
    preco_atual: float
    stop: float | None = None
    alvo: float | None = None


class CarteiraReal(BaseModel):
    capital: float
    caixa: float
    posicoes: list[PosicaoReal] = Field(default_factory=list, max_length=50)


@app.get("/api/saude")
def saude() -> dict:
    """Sem token: só diz que o servidor está no ar."""
    return {"ok": True}


@app.get("/api/status", dependencies=[Depends(autorizado)])
def status(e: EstadoRobo = Depends(estado)) -> dict:
    p = D.ler(e._caminho)
    return {"robo": e.status(),
            "ultima_decisao": {k: p.decisao[k] for k in ("data", "gerado_em", "modelo", "sinais")}
            if p.decisao else None}


@app.get("/api/plano", dependencies=[Depends(autorizado)])
def plano(e: EstadoRobo = Depends(estado)) -> dict:
    """O que o executor deve fazer no próximo pregão: compras previstas e posições da carteira."""
    p = D.ler(e._caminho)
    ligado = e.ligado()
    return {"ligado": ligado,
            "data_decisao": p.decisao["data"] if p.decisao else None,
            "regras": {k: (int(v) if k == "max_dias" else float(v)) for k, v in p.regras.items()
                       if v is not None and v == v},                       # v == v descarta NaN
            "pregoes": [d.strftime("%Y-%m-%d") for d in p.patrimonio.index[-60:]],
            "compras": _registros(p.candidatos) if ligado else [],
            "posicoes": _registros(p.posicoes)}


@app.post("/api/heartbeat", dependencies=[Depends(autorizado)])
def heartbeat(c: Contato, e: EstadoRobo = Depends(estado)) -> dict:
    e.registrar_contato("executor", c.mt5_conectado, c.detalhe)
    return {"ok": True, "ligado": e.ligado()}


@app.post("/api/eventos", dependencies=[Depends(autorizado)])
def evento(ev: Evento, e: EstadoRobo = Depends(estado)) -> dict:
    e.registrar_evento(ev.tipo, f"executor: {ev.detalhe}")
    if ev.avisar:
        avisos.enviar(ev.detalhe)
    return {"ok": True}


class Negocio(BaseModel):
    conta: str = Field(..., min_length=1, max_length=60)      # nome do servidor, ex.: Rico-DEMO
    demo: bool
    ticket: int
    data_hora: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$")
    ativo: str = Field(..., pattern=r"^[A-Z0-9]{4,12}$")
    simbolo: str = Field(..., pattern=r"^[A-Z0-9$]{4,14}$")
    lado: str = Field(..., pattern=r"^[CV]$")
    qtd: int = Field(..., gt=0, le=1_000_000)
    preco: float = Field(..., gt=0, lt=100_000)
    custos: float = Field(0.0, ge=0, lt=10_000)
    posicao: int | None = None
    resultado: float | None = None


class Negocios(BaseModel):
    negocios: list[dict] = Field(..., max_length=5000)      # validados um a um


@app.post("/api/negocios", dependencies=[Depends(autorizado)])
def negocios(n: Negocios, e: EstadoRobo = Depends(estado)) -> dict:
    """Compras e vendas executadas na conta (para o relatório semanal e o de IR).
    Um negócio estranho é recusado sozinho: os outros são gravados."""
    validos, recusados = [], []
    for item in n.negocios:
        try:
            validos.append(Negocio.model_validate(item).model_dump())
        except ValidationError as erro:
            recusados.append({"ticket": item.get("ticket"), "erro": str(erro.errors()[0].get("msg", ""))[:100]})
    return {"ok": not recusados, "recebidos": e.salvar_negocios(validos), "recusados": recusados}


@app.post("/api/carteira", dependencies=[Depends(autorizado)])
def carteira(c: CarteiraReal, e: EstadoRobo = Depends(estado)) -> dict:
    e.salvar_carteira_real(c.capital, c.caixa, [p.model_dump() for p in c.posicoes])
    return {"ok": True}
