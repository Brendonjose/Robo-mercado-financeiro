"""Downloads com novas tentativas automáticas.

Se uma fonte falhar, tenta de novo esperando cada vez mais (2 s, 4 s, 8 s...).
Se continuar falhando, levanta ErroDownload: quem chamou decide se avisa.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import requests

log = logging.getLogger("rede")
CABECALHOS = {"User-Agent": "Mozilla/5.0 (compatible; robo-trader/1.0)"}


class ErroDownload(Exception):
    pass


def baixar(url: str, tentativas: int = 4, espera_inicial: float = 2.0,
           timeout: float = 120, aceitar_404: bool = False) -> bytes | None:
    """Baixa uma URL e devolve o conteúdo.

    aceitar_404=True: se o arquivo não existir (ex.: feriado), devolve None sem erro.
    """
    espera = espera_inicial
    for n in range(1, tentativas + 1):
        try:
            r = requests.get(url, headers=CABECALHOS, timeout=timeout)
            if r.status_code == 404 and aceitar_404:
                return None
            r.raise_for_status()
            return r.content
        except requests.RequestException as e:
            if isinstance(e, requests.HTTPError) and e.response is not None \
                    and 400 <= e.response.status_code < 500 and e.response.status_code != 429:
                raise ErroDownload(f"{url}: erro {e.response.status_code}") from e
            log.warning("Falha ao baixar %s (tentativa %d/%d): %s", url, n, tentativas, e)
            if n == tentativas:
                raise ErroDownload(f"{url}: {e}") from e
            time.sleep(espera)
            espera *= 2
    return None


def baixar_para_arquivo(url: str, destino: Path, **kwargs) -> bool:
    """Baixa para um arquivo. Devolve False se não existir (com aceitar_404)."""
    conteudo = baixar(url, **kwargs)
    if conteudo is None:
        return False
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_suffix(destino.suffix + ".parcial")
    temporario.write_bytes(conteudo)
    temporario.replace(destino)
    return True
