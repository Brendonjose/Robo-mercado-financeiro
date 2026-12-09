"""Teste de ordem na CONTA DEMO: compra 1 ação (fracionário) com stop e alvo, confere se o stop
ficou registrado na corretora e vende em seguida. Recusa conta real.

Mostra também as configurações da Rico que a pesquisa não conseguiu confirmar
(tipo de execução, preenchimento, lote mínimo do padrão e do fracionário).

Uso (Windows, MT5 aberto e logado na DEMO, em horário de pregão 10h-16h55):
    python -m executor.corretoras.teste_ordem_mt5 --ativo ITSA4
"""

from __future__ import annotations

import argparse
import sys
import time

from comum.config import RAIZ, carregar_env
from executor.corretoras.base import ErroCorretora
from executor.corretoras.mt5 import MT5


def rodar(c: MT5, ativo: str, confirmar=input, pausa: float = 5.0) -> list[str]:
    linhas = []
    c.conectar()
    try:
        conta = c.conta()
        linhas.append(f"Conta: {conta.servidor} | demo: {'sim' if conta.demo else 'NÃO'} | "
                      f"pode operar: {'sim' if conta.pode_operar else 'NÃO'}")
        if not conta.demo:
            return linhas + ["❌ Conta REAL: teste cancelado. Use a conta demo."]
        for s in (ativo, ativo + "F"):
            try:
                i = c._selecionar(s)
                linhas.append(f"{s}: execução={i.trade_exemode} preenchimento={i.filling_mode} "
                              f"lote mín={i.volume_min:g} passo={i.volume_step:g} "
                              f"distância mín. stop={i.trade_stops_level} tick={i.trade_tick_size:g}")
            except ErroCorretora as e:
                linhas.append(f"{s}: {e}")
        if not conta.pode_operar:
            return linhas + ["❌ Ligue o botão 'Algo Trading' no MT5 e rode de novo."]
        bid, ask = c.cotacao(ativo)
        stop, alvo = round(ask * 0.95, 2), round(ask * 1.05, 2)
        print("\n".join(linhas))
        if confirmar(f"\nComprar 1 {ativo}F a ~R$ {ask:.2f} com stop R$ {stop:.2f} e alvo R$ {alvo:.2f} "
                     f"na DEMO? Digite SIM: ").strip().upper() != "SIM":
            return linhas + ["Cancelado."]
        ex = c.comprar(ativo, 1, stop, alvo, "teste fase 5")
        linhas.append(f"Compra: {'✅' if ex.ok else '❌'} {ex.mensagem} (qtd {ex.qtd}, preço {ex.preco:.2f})")
        if not ex.ok:
            return linhas
        pos = [p for p in c.posicoes() if p.ativo == ativo]
        stop_ok = bool(pos) and pos[0].stop is not None
        linhas.append(f"Stop registrado na corretora: {'✅ sim' if stop_ok else '❌ NÃO'}"
                      + (f" (R$ {pos[0].stop:.2f}, alvo R$ {pos[0].alvo or 0:.2f})" if stop_ok else ""))
        time.sleep(pausa)
        z = c.zerar(ativo, "teste fase 5")
        linhas.append(f"Venda: {'✅' if z.ok else '❌'} {z.mensagem} (qtd {z.qtd}, preço {z.preco:.2f})")
        sobrou = [p for p in c.posicoes() if p.ativo == ativo]
        linhas.append("Posição zerada: " + ("✅ sim" if not sobrou else f"❌ NÃO (sobrou {sobrou[0].qtd})"))
    finally:
        c.desconectar()
    return linhas


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--ativo", default="ITSA4")
    a = p.parse_args(argv)
    carregar_env()
    try:
        linhas = rodar(MT5(), a.ativo.upper())
    except ErroCorretora as e:
        linhas = [f"❌ {e}"]
    texto = "\n".join(linhas)
    print("\n" + texto)
    destino = RAIZ / "logs" / "teste_ordem_mt5.txt"
    destino.parent.mkdir(exist_ok=True)
    destino.write_text(texto, encoding="utf-8")
    print(f"\nResumo salvo em {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
