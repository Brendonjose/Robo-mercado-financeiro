"""Medidas e incerteza. Meses vizinhos se parecem: o sorteio repete blocos de meses seguidos, não meses soltos."""

from __future__ import annotations

from datetime import date

import numpy as np

DIAS_NO_ANO = 365.25
SORTEIOS = 10_000
CONFIANCA = 0.90


def ao_ano(retorno: np.ndarray, dias: list[date]) -> float:
    """Rendimento por ano sem o efeito dos aportes (como a cota de um fundo)."""
    anos = (dias[-1] - dias[0]).days / DIAS_NO_ANO
    return float(np.prod(1 + retorno) ** (1 / anos) - 1)


def pior_queda(retorno: np.ndarray) -> float:
    cota = np.concatenate([[1.0], np.cumprod(1 + retorno)])
    return float((cota / np.maximum.accumulate(cota) - 1).min())


def ao_ano_do_bolso(aportes: np.ndarray, final: float, dias: list[date]) -> float:
    """Taxa por ano que leva os aportes, cada um no seu dia, ao patrimônio final (TIR)."""
    quando = np.flatnonzero(aportes)
    anos = np.array([(dias[-1] - dias[i]).days / DIAS_NO_ANO for i in quando])
    baixo, alto = -0.95, 5.0
    for _ in range(100):
        meio = (baixo + alto) / 2
        baixo, alto = (meio, alto) if (aportes[quando] * (1 + meio) ** anos).sum() < final else (baixo, meio)
    return baixo


def por_mes(retorno: np.ndarray, dias: list[date]) -> tuple[list[str], np.ndarray]:
    """Rendimento de cada mês do calendário, em logaritmo."""
    meses = np.array([f"{d:%Y-%m}" for d in dias])
    nomes = sorted(set(meses))
    return nomes, np.array([np.log1p(retorno[meses == m]).sum() for m in nomes])


def _blocos(n: int, bloco: int, sorteios: int, semente: int) -> np.ndarray:
    """Índices de `sorteios` séries de tamanho n, feitas de blocos seguidos (o fim emenda no começo)."""
    sorte = np.random.default_rng(semente)
    inicios = sorte.integers(0, n, (sorteios, -(-n // bloco)))
    return ((inicios[:, :, None] + np.arange(bloco)) % n).reshape(sorteios, -1)[:, :n]


def intervalo_da_media(serie: np.ndarray, bloco: int, sorteios: int = SORTEIOS, semente: int = 1) -> tuple[float, float]:
    """Faixa de 90% da média. `serie`: um valor por mês, na ordem; NaN = mês sem medida.
    Com menos de 2 blocos não há o que sortear: devolve NaN em vez de uma faixa falsa."""
    serie = np.asarray(serie, float)
    if len(serie) < 2 * bloco:
        return float("nan"), float("nan")
    medias = np.nanmean(serie[_blocos(len(serie), bloco, sorteios, semente)], axis=1)
    fora = (1 - CONFIANCA) / 2
    return tuple(float(x) for x in np.nanquantile(medias, [fora, 1 - fora]))


def diferenca_ao_ano(a: np.ndarray, b: np.ndarray, dias: list[date], bloco: int = 12) -> dict:
    """Quanto `a` rendeu a mais que `b` por ano, com a faixa de 90%."""
    _, xa = por_mes(a, dias)
    _, xb = por_mes(b, dias)
    dif = xa - xb
    faixa = intervalo_da_media(dif, bloco)
    return {"media": float(np.expm1(12 * dif.mean())), "de": float(np.expm1(12 * faixa[0])),
            "ate": float(np.expm1(12 * faixa[1])), "meses": len(dif)}


def posicao(valor: float, sorteios: np.ndarray) -> float:
    """Parte dos sorteios que ficou abaixo do valor (1 = melhor que todos)."""
    return float((np.asarray(sorteios) < valor).mean())
