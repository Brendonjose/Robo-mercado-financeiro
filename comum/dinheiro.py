"""Dinheiro em CENTAVOS (número inteiro) para não ter erro de arredondamento.

R$ 1.234,56 é guardado como 123456. Só vira texto na hora de mostrar.
"""

from __future__ import annotations

import re
from decimal import Decimal


MAXIMO = 10_000_000_000             # R$ 100 milhões: bem acima de qualquer conta de uma pessoa


class NumeroGrande(ValueError):
    pass


class ValorAlto(ValueError):
    def __init__(self):
        super().__init__(f"O valor é alto demais: o máximo é {brl(MAXIMO)}. Confira se não colou o código do boleto.")


def limitar(valor: int) -> int:
    """O próprio valor (centavos); ValorAlto se passa do máximo, para mais ou para menos."""
    if abs(valor) > MAXIMO:
        raise ValorAlto()
    return valor


def brl(centavos: int | None, sinal: bool = False) -> str:
    """123456 -> 'R$ 1.234,56'. Com sinal=True: '+R$ 1.234,56' / '−R$ 1.234,56'."""
    if centavos is None:
        return "—"
    c = int(centavos)
    neg = c < 0
    c = abs(c)
    texto = f"{c // 100:,}".replace(",", ".") + f",{c % 100:02d}"
    pre = "−" if neg else ("+" if sinal and c else "")
    return f"{pre}R$ {texto}"


def _nao_entendi(escrito: str) -> str:
    return f'não entendi "{escrito[:30]}", escreva só o número, como 10 ou 1.234,56'


def _numero(texto) -> Decimal:
    """'1.234,56', '1234.56', '50', 'R$ 12,30' ou '-8,5' -> número exato. O erro já sai em português simples."""
    escrito = str(texto).strip()
    t = escrito.replace("R$", "").replace(" ", "").replace("−", "-")
    if not t:
        raise ValueError("falta preencher o número")
    # em 4,500.00 a vírgula separa o milhar: trocar os sinais daria R$ 4,50
    if t.count(",") > 1 or 0 <= t.find(",") < t.rfind("."):
        raise ValueError(_nao_entendi(escrito))
    if "," in t:                      # formato brasileiro: ponto separa milhar
        t = t.replace(".", "").replace(",", ".")
    elif t.count(".") > 1 or re.fullmatch(r"-?[1-9]\d{0,2}\.\d{3}", t):     # 1.234.567; 1.234 = mil duzentos e trinta e quatro
        t = t.replace(".", "")
    if not re.fullmatch(r"-?(\d+\.?\d*|\.\d+)", t, re.ASCII):
        raise ValueError(_nao_entendi(escrito))
    n = Decimal(t)
    if abs(n) >= 10**11:              # nenhum valor de verdade chega aqui, e o banco de dados não guarda
        raise NumeroGrande("o número é grande demais, confira se sobrou algum zero")
    return n


def centavos(valor: str | float | int) -> int:
    """Lê um valor digitado ('1.234,56', '1234.56', '50', 'R$ 12,30', '-8,5') e devolve centavos."""
    if isinstance(valor, int):
        return valor * 100
    if isinstance(valor, float):
        return round(valor * 100)
    try:
        return round(float(_numero(valor)) * 100)
    except NumeroGrande:
        raise ValorAlto() from None


def quantidade(texto: str) -> float:
    """Lê uma quantidade de cotas digitada, com até 8 casas depois da vírgula."""
    n = _numero(texto)
    if n != round(n, 8):
        raise ValueError("a quantidade aceita até 8 casas depois da vírgula")
    return float(n)


def quantidade_br(q: float) -> str:
    """10 -> '10'; 1234567 -> '1.234.567'; 0.5 -> '0,5'. Até 8 casas, sem zeros sobrando."""
    texto = f"{q:,.8f}".rstrip("0").rstrip(".")
    return texto.translate(str.maketrans(",.", ".,"))
