"""Vigia do executor: em dia útil, se o computador com o MT5 não deu sinal de vida até a hora
marcada (10h30), avisa no Telegram. Disparado pelo robo-vigia.timer (seg a sex).

Uso:  python -m cerebro.vigia_executor
"""

from __future__ import annotations

import sys
from datetime import datetime

from comum import avisos
from comum.config import carregar_env
from comum.estado import FUSO, EstadoRobo


def verificar(estado: EstadoRobo, agora: datetime | None = None) -> str | None:
    """Devolve o texto do alerta, ou None se está tudo certo."""
    agora = agora or datetime.now(FUSO)
    if agora.weekday() >= 5:
        return None
    c = estado.ultimo_contato("executor")
    hoje = agora.strftime("%Y-%m-%d")
    if c is None or not c["data_hora"].startswith(hoje):
        quando = f"último contato em {c['data_hora']}" if c else "nenhum contato registrado ainda"
        return (f"⚠️ O executor (computador com o MT5) não deu sinal hoje ({quando}). "
                "O computador está ligado e o MT5 logado? Sem ele, o robô não abre posições hoje "
                "(os stops continuam na corretora). Se hoje for feriado na B3, ignore.")
    if not c["mt5_conectado"]:
        return f"⚠️ O executor deu sinal às {c['data_hora'][11:16]}, mas o MT5 estava DESCONECTADO: {c['detalhe']}"
    return None


def main() -> int:
    carregar_env()
    texto = verificar(EstadoRobo())
    if texto:
        avisos.enviar(texto)
        print(texto)
    else:
        print("Executor em dia.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
