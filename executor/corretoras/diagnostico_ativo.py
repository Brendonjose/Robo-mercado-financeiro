"""Diagnóstico rápido de um ou mais ativos no MT5 (só LÊ dados, não envia ordem).

Uso (Windows, MT5 aberto):  python -m executor.corretoras.diagnostico_ativo ALUP11 EGIE3
Mostra: se o ativo existe na corretora, se está na Observação do Mercado, se dá para
adicioná-lo, a cotação, e quantos ativos a Observação do Mercado tem hoje.
"""

from __future__ import annotations

import sys
import time

from comum.config import carregar_env
from executor.corretoras.teste_mt5 import conectar


def diagnosticar(mt5, ativos: list[str]) -> list[str]:
    linhas = []
    visiveis = mt5.symbols_get() or []
    total = mt5.symbols_total()
    na_lista = sum(1 for s in visiveis if getattr(s, "visible", False))
    linhas.append(f"Ativos na corretora: {total} · na Observação do Mercado: {na_lista}")
    for a in ativos:
        for simbolo in (a, a + "F"):
            info = mt5.symbol_info(simbolo)
            if info is None:
                linhas.append(f"❌ {simbolo}: não existe nesta corretora — erro do MT5: {mt5.last_error()}")
                continue
            sel = mt5.symbol_select(simbolo, True)
            erro = "" if sel else f" — erro do MT5: {mt5.last_error()}"
            tick = None
            for _ in range(10):
                tick = mt5.symbol_info_tick(simbolo)
                if tick is not None and tick.ask > 0 and tick.bid > 0:
                    break
                time.sleep(0.5)
            cot = f"compra {tick.bid:.2f} / venda {tick.ask:.2f}" if tick is not None else "sem cotação"
            linhas.append(f"{'✅' if sel else '❌'} {simbolo}: estava na lista: {'sim' if info.visible else 'não'} · "
                          f"adicionar: {'ok' if sel else 'FALHOU' + erro} · {cot}")
    return linhas


def main(argv=None) -> int:
    ativos = [a.upper() for a in (argv if argv is not None else sys.argv[1:])] or ["ITSA4"]
    carregar_env()
    import MetaTrader5 as mt5
    ok, msg = conectar(mt5)
    if not ok:
        print(f"❌ {msg}")
        return 1
    try:
        print("\n".join(diagnosticar(mt5, ativos)))
    finally:
        mt5.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
