"""O que os formulários têm em comum: ler os campos, avisar e voltar.

Todo envio termina em redirecionamento (303): atualizar a página não repete o lançamento. Quando algo está
errado, a volta leva o que foi digitado no endereço, e o formulário abre preenchido.
"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlencode

from fastapi import Depends, Request
from fastapi.responses import RedirectResponse
from starlette.convertors import Convertor, register_url_convertor

from cerebro.financas import banco
from comum import dinheiro


class _Numero(Convertor[int]):
    """{id:numero} nas rotas: o que não cabe no banco nem casa com a rota, e a resposta é 404."""
    regex = "[0-9]{1,18}"

    def convert(self, value: str) -> int:
        return int(value)

    def to_string(self, value: int) -> str:
        return str(value)


register_url_convertor("numero", _Numero())


async def _campos(request: Request) -> dict:
    return dict(await request.form())


Campos = Annotated[dict, Depends(_campos)]


def voltar(caminho: str, aviso: str = "", erro: bool = False, **campos) -> RedirectResponse:
    q = {k: v for k, v in campos.items() if isinstance(v, (str, int)) and v != ""}
    if aviso:
        q["aviso"] = aviso
    if erro:
        q["erro"] = "1"
    caminho, cerca, ancora = caminho.partition("#")
    return RedirectResponse(f"{caminho}?{urlencode(q)}{cerca}{ancora}" if q else caminho + cerca + ancora, status_code=303)


def recusar(caminho: str, motivo, campos: dict | None = None) -> RedirectResponse:
    """Volta ao formulário com o motivo e o que foi digitado."""
    digitado = {k: v for k, v in (campos or {}).items() if k not in ("aviso", "erro")}
    return voltar(caminho, str(motivo), erro=True, **digitado)


def aviso(request: Request) -> dict:
    q = request.query_params
    return {"aviso": q.get("aviso", ""), "aviso_tipo": "erro" if q.get("erro") else ""}


def preenchido(request: Request, padrao: dict) -> dict:
    """Valores iniciais do formulário: os do endereço, se houver, no lugar do padrão."""
    q = request.query_params
    if q.get("erro") and any(k in q for k in padrao):       # campo que voltou vazio também é resposta: não repõe o padrão
        return {k: q.get(k, "") for k in padrao}
    return {k: q.get(k, v) for k, v in padrao.items()}


# ---------------------------------------------------------------- leitura dos campos
def texto(campos: dict, nome: str) -> str:
    v = campos.get(nome, "")
    return v.strip() if isinstance(v, str) else ""


def valor(campos: dict, nome: str = "valor", rotulo: str = "o valor") -> int:
    """Centavos do que foi digitado, maior que zero."""
    v = valor_ou_zero(campos, nome, rotulo)
    if not texto(campos, nome):
        raise ValueError(f"Preencha {rotulo}.")
    if v <= 0:
        raise ValueError(f"{rotulo.capitalize()} precisa ser maior que zero.")
    return v


def valor_ou_zero(campos: dict, nome: str, rotulo: str = "o valor") -> int:
    """Centavos; campo vazio vale zero, e negativo é aceito."""
    t = texto(campos, nome)
    try:
        return dinheiro.limitar(dinheiro.centavos(t)) if t else 0
    except dinheiro.ValorAlto:
        raise
    except ValueError:
        raise ValueError(f'"{t}" não é um valor em reais. Escreva como 1.234,56.') from None


def inteiro(campos: dict, nome: str, rotulo: str, padrao: int | None = None) -> int:
    t = texto(campos, nome)
    if not t and padrao is not None:
        return padrao
    if not t.isdecimal():
        raise ValueError(f"Preencha {rotulo} com um número.")
    return int(t) if len(t) <= 7 else 9_999_999        # quem grava diz qual é o limite


def mes(campos: dict, nome: str, rotulo: str) -> str:
    try:
        return banco.validar_mes(texto(campos, nome))
    except banco.ForaDoLimite:
        raise
    except ValueError:
        raise ValueError(f"Escolha {rotulo}.") from None


def data(campos: dict, nome: str = "data") -> str:
    try:
        return banco.validar_data(texto(campos, nome))
    except banco.ForaDoLimite:
        raise
    except ValueError:
        raise ValueError("Escolha uma data válida.") from None


def conta(con, campos: dict, nome: str = "conta_id", obrigatoria: bool = True) -> int | None:
    t = texto(campos, nome)
    if not t and not obrigatoria:
        return None
    if not t.isdecimal() or len(t) > 9 or not banco.conta(con, int(t)):
        raise ValueError("Escolha uma conta da lista.")
    return int(t)
