"""Dinheiro em CENTAVOS (número inteiro) para não ter erro de arredondamento.

R$ 1.234,56 é guardado como 123456. Só vira texto na hora de mostrar.
"""

from __future__ import annotations

import re


MAXIMO = 10_000_000_000             # R$ 100 milhões: bem acima de qualquer conta de uma pessoa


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


def centavos(valor: str | float | int) -> int:
    """Lê um valor digitado ('1.234,56', '1234.56', '50', 'R$ 12,30', '-8,5') e devolve centavos."""
    if isinstance(valor, int):
        return valor * 100
    if isinstance(valor, float):
        return round(valor * 100)
    t = str(valor).strip().replace("R$", "").replace(" ", "").replace("−", "-")
    if not re.fullmatch(r"-?[\d.,]+", t) or not re.search(r"\d", t):
        raise ValueError(f"valor inválido: {valor!r}")
    if "," in t:                      # formato brasileiro: ponto separa milhar
        t = t.replace(".", "").replace(",", ".")
    elif t.count(".") > 1:            # 1.234.567
        t = t.replace(".", "")
    elif re.fullmatch(r"-?\d{1,3}\.\d{3}", t):   # 1.234 = mil duzentos e trinta e quatro
        t = t.replace(".", "")
    numero = float(t)
    if numero in (float("inf"), float("-inf")):   # centenas de algarismos
        raise ValorAlto()
    return round(numero * 100)
