"""Leitura e validação da configuração (pasta config/ e arquivo .env)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
PASTA_CONFIG = RAIZ / "config"


class ErroConfiguracao(Exception):
    """Configuração inválida ou ausente. A mensagem explica o que corrigir."""


@dataclass(frozen=True)
class Risco:
    capital_inicial: float
    risco_por_operacao_pct: float
    stop_diario_pct: float
    max_posicoes_abertas: int
    max_ordens_por_dia: int
    max_valor_por_ordem_pct: float
    stop_obrigatorio: bool


@dataclass(frozen=True)
class Configuracao:
    ativos: dict
    risco: Risco
    horarios: dict

    def futuros_operaveis(self) -> list[str]:
        return [t for t, d in self.ativos.get("futuros", {}).items() if d.get("operar")]

    def futuros_monitorados(self) -> list[str]:
        return [t for t, d in self.ativos.get("futuros", {}).items() if not d.get("operar")]

    def opera_acoes(self) -> bool:
        return bool(self.ativos.get("acoes", {}).get("operar"))


def _ler_yaml(pasta: Path, nome: str) -> dict:
    caminho = pasta / nome
    if not caminho.exists():
        raise ErroConfiguracao(f"Arquivo de configuração não encontrado: {caminho}")
    with caminho.open(encoding="utf-8") as f:
        dados = yaml.safe_load(f) or {}
    if not isinstance(dados, dict):
        raise ErroConfiguracao(f"{nome} precisa ser uma lista de 'chave: valor'.")
    return dados


def validar_risco(dados: dict) -> Risco:
    """Confere se os valores de risco fazem sentido. Erro claro se não fizerem."""
    campos = Risco.__dataclass_fields__.keys()
    faltando = [c for c in campos if c not in dados]
    if faltando:
        raise ErroConfiguracao(f"risco.yaml: faltam os campos {', '.join(faltando)}")

    r = Risco(**{c: dados[c] for c in campos})
    problemas = []
    if r.capital_inicial <= 0:
        problemas.append("capital_inicial precisa ser maior que zero")
    if not 0 < r.risco_por_operacao_pct <= 5:
        problemas.append("risco_por_operacao_pct precisa estar entre 0 e 5")
    if not 0 < r.stop_diario_pct <= 10:
        problemas.append("stop_diario_pct precisa estar entre 0 e 10")
    if r.stop_diario_pct < r.risco_por_operacao_pct:
        problemas.append("stop_diario_pct não pode ser menor que risco_por_operacao_pct")
    if r.max_posicoes_abertas < 1 or r.max_ordens_por_dia < 1:
        problemas.append("limites de posições e ordens precisam ser pelo menos 1")
    if not 0 < r.max_valor_por_ordem_pct <= 100:
        problemas.append("max_valor_por_ordem_pct precisa estar entre 0 e 100")
    if r.stop_obrigatorio is not True:
        problemas.append("stop_obrigatorio não pode ser desligado")
    if problemas:
        raise ErroConfiguracao("risco.yaml inválido: " + "; ".join(problemas))
    return r


def carregar_config(pasta: Path = PASTA_CONFIG) -> Configuracao:
    return Configuracao(
        ativos=_ler_yaml(pasta, "ativos.yaml"),
        risco=validar_risco(_ler_yaml(pasta, "risco.yaml")),
        horarios=_ler_yaml(pasta, "horarios.yaml"),
    )


def carregar_env() -> None:
    """Lê o arquivo .env da raiz do projeto para as variáveis de ambiente."""
    load_dotenv(RAIZ / ".env")


def env(nome: str, padrao: str = "") -> str:
    return os.environ.get(nome, padrao).strip()
