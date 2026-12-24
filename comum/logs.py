"""Registro (log) de tudo o que o robô faz, com data e hora.

Os valores secretos do .env são trocados por '***' antes de gravar,
para nunca aparecerem em arquivo ou tela.
"""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from comum.config import RAIZ

NOMES_SECRETOS = ("TELEGRAM_TOKEN", "MT5_SENHA", "MT5_LOGIN", "ANTHROPIC_API_KEY")
FORMATO = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


class FiltroSegredos(logging.Filter):
    def __init__(self, segredos: list[str] | None = None):
        super().__init__()
        self._segredos = segredos

    def _valores(self) -> list[str]:
        if self._segredos is not None:
            return self._segredos
        return [os.environ[n] for n in NOMES_SECRETOS if os.environ.get(n, "").strip()]

    def filter(self, record: logging.LogRecord) -> bool:
        mensagem = record.getMessage()
        for valor in self._valores():
            if valor and valor in mensagem:
                mensagem = mensagem.replace(valor, "***")
        record.msg, record.args = mensagem, None
        return True


def configurar_logs(nome_arquivo: str = "robo.log", pasta: Path | None = None) -> None:
    pasta = pasta or RAIZ / "logs"
    pasta.mkdir(parents=True, exist_ok=True)
    formato = logging.Formatter(FORMATO, datefmt="%Y-%m-%d %H:%M:%S")
    filtro = FiltroSegredos()

    arquivo = RotatingFileHandler(pasta / nome_arquivo, maxBytes=5_000_000,
                                  backupCount=5, encoding="utf-8")
    tela = logging.StreamHandler()
    for h in (arquivo, tela):
        h.setFormatter(formato)
        h.addFilter(filtro)

    raiz = logging.getLogger()
    raiz.handlers.clear()
    raiz.setLevel(logging.INFO)
    raiz.addHandler(arquivo)
    raiz.addHandler(tela)
    # a biblioteca HTTP registra a URL com o token do Telegram; silenciar
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)       # a mesma, usada pela biblioteca da IA
