"""Cliente da API do cérebro (o servidor), usado pelo executor no computador com o MT5.

Endereço e token vêm do .env: API_URL (ex.: https://meurobo.duckdns.org) e API_TOKEN.
"""

from __future__ import annotations

import time

import requests

from comum.config import env


class ErroAPI(Exception):
    """O servidor não respondeu ou recusou o pedido."""


class CerebroAPI:
    def __init__(self, url: str | None = None, token: str | None = None, tentativas: int = 6,
                 espera: float = 10.0, sessao=None):
        # 6 tentativas com espera crescente (10+20+30+40+50 s ≈ 2,5 min): dá tempo para o
        # Wi-Fi voltar quando o Windows acorda o computador para a tarefa das 10h05.
        self.url = (url if url is not None else env("API_URL")).rstrip("/")
        self.token = token if token is not None else env("API_TOKEN")
        self.tentativas, self.espera = tentativas, espera
        self.sessao = sessao or requests.Session()
        if not self.url or not self.token:
            raise ErroAPI("API_URL ou API_TOKEN vazio no .env (Guia 11, passo 2)")

    def _pedir(self, metodo: str, caminho: str, json: dict | None = None) -> dict:
        ultimo = None
        for n in range(self.tentativas):
            try:
                r = self.sessao.request(metodo, f"{self.url}/api/{caminho}", json=json, timeout=20,
                                        headers={"Authorization": f"Bearer {self.token}"})
                if r.status_code in (401, 403):
                    raise ErroAPI("token da API recusado pelo servidor (confira API_TOKEN no .env)")
                if 400 <= r.status_code < 500:      # pedido recusado: repetir não adianta
                    raise ErroAPI(f"servidor recusou o pedido ({r.status_code}): {r.text[:200]}")
                r.raise_for_status()
                return r.json()
            except ErroAPI:
                raise
            except Exception as e:          # rede fora, servidor reiniciando: tenta de novo
                ultimo = e
                if n + 1 < self.tentativas:
                    time.sleep(self.espera * (n + 1))
        raise ErroAPI(f"servidor não respondeu: {type(ultimo).__name__}: {str(ultimo)[:150]}")

    def heartbeat(self, mt5_conectado: bool, detalhe: str = "") -> dict:
        return self._pedir("POST", "heartbeat", {"mt5_conectado": mt5_conectado, "detalhe": detalhe[:300]})

    def plano(self) -> dict:
        return self._pedir("GET", "plano")

    def evento(self, tipo: str, detalhe: str, avisar: bool = False) -> dict:
        return self._pedir("POST", "eventos", {"tipo": tipo, "detalhe": detalhe[:3000], "avisar": avisar})

    def carteira(self, capital: float, caixa: float, posicoes: list[dict]) -> dict:
        return self._pedir("POST", "carteira", {"capital": capital, "caixa": caixa, "posicoes": posicoes})

    def negocios(self, lista: list[dict]) -> dict:
        return self._pedir("POST", "negocios", {"negocios": lista})
