"""Confere os saltos de preço sem mostrar preço nem rendimento: só papel, dia e fator do evento.

    python -m cerebro.longo_prazo.estudo.saltos --baixado PASTA --publico PASTA_DATA --ate DIA [--abrir-cofre]

Um salto grande que sobra depois dos desdobramentos e do dinheiro recebido é uma alta ou queda de verdade, ou um evento
que falta. Quando o salto é perto de uma razão redonda e a quantidade negociada muda junto, parece evento.
"""

from __future__ import annotations

import argparse
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from cerebro.longo_prazo.estudo import cofre, mercado_total, rodar

SALTO = np.log(1.35)
RAZOES = (1.1, 1.2, 1.25, 1.5, 2, 3, 4, 5, 6, 8, 10, 15, 20, 25, 30, 40, 50, 75, 100, 150, 200, 250, 500, 1000)
PERTO = 0.15                    # do logaritmo da razão
PREGOES_DA_QUANTIDADE = 10


def _parece(salto: float, quantidade: np.ndarray, d: int) -> float | None:
    """A razão redonda (papéis novos por antigo) que explicaria o salto, se a quantidade negociada concorda."""
    razao = min((r for k in RAZOES for r in (k, 1 / k)), key=lambda r: abs(np.log(r) + salto))
    antes, depois = (np.nanmedian(q) if np.isfinite(q).any() else np.nan for q in (
        quantidade[max(0, d - PREGOES_DA_QUANTIDADE):d], quantidade[d:d + PREGOES_DA_QUANTIDADE]))
    if abs(np.log(razao) + salto) > PERTO or not antes > 0 or not depois > 0:
        return None
    return razao if abs(np.log(depois / antes) - np.log(razao)) < max(np.log(1.6), abs(np.log(razao)) / 2) else None


def conferir(banco: Path, precos: pd.DataFrame, desde: date, ate: date, abrir_cofre: bool = False) -> pd.DataFrame:
    """[papel, dia, eventos anotados perto do dia, fator que parece faltar]."""
    tab = mercado_total.montar(banco, precos, ate, abrir_cofre)
    con = sqlite3.connect(f"file:{banco}?mode=ro", uri=True)
    mapa = dict(con.execute("SELECT ticker, ativo FROM ativos"))
    eventos = con.execute("SELECT ativo, data, fator, origem FROM desdobramentos UNION ALL "
                          "SELECT ativo, data, fator, 'recusado ' || origem FROM recusados UNION ALL "
                          "SELECT ativo, data, por_papel, 'recebeu ' || tipo FROM em_acoes").fetchall()
    con.close()
    q = precos[precos["ticker"].isin(mapa)].assign(ativo=lambda x: x["ticker"].map(mapa)).drop_duplicates(["data", "ativo"], keep="last")
    q = q.pivot(index="data", columns="ativo", values="quantidade").reindex(pd.DatetimeIndex(tab.dias))
    linhas = []
    for ativo, j in tab.ativos.items():
        salto = np.log((tab.preco[1:, j] + tab.pago[1:, j]) / tab.preco[:-1, j])
        for d in np.flatnonzero(np.abs(np.nan_to_num(salto)) > SALTO) + 1:
            if tab.dias[d] < desde:
                continue
            perto = [f"{o} {f:.6g} em {quando}" for a, quando, f, o in eventos
                     if a == ativo and abs(date.fromisoformat(quando) - tab.dias[d]) <= timedelta(days=10)]
            linhas.append({"papel": ativo, "dia": tab.dias[d], "eventos": "; ".join(perto),
                           "parece faltar": _parece(salto[d - 1], q[ativo].to_numpy(float), d)})
    return pd.DataFrame(linhas, columns=["papel", "dia", "eventos", "parece faltar"])


def main(argumentos: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Saltos de preço: papel, dia e fator, sem preço")
    a.add_argument("--parte", choices=tuple(rodar.PARTES), default="principal")
    a.add_argument("--baixado", type=Path, required=True)
    a.add_argument("--publico", type=Path, required=True)
    a.add_argument("--ate", type=date.fromisoformat, default=cofre.ABERTO_ATE)
    a.add_argument("--abrir-cofre", action="store_true")
    a = a.parse_args(argumentos)
    p, parte = rodar.Pastas(a.baixado, a.publico, a.abrir_cofre, a.ate), rodar.PARTES[a.parte]
    rodar.conferir_datas(p, parte)
    achados = conferir(p.saida / parte.banco, parte.precos_todos(p), cofre.INICIO_DO_COFRE if a.abrir_cofre else parte.inicio,
                       p.ate, a.abrir_cofre)
    print(achados.to_string(index=False, na_rep="-"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
