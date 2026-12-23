"""Peças comuns dos importadores de Excel (planilha do dono e arquivos da B3)."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime

from cerebro.investimentos.banco import sem_acento
from comum.dinheiro import centavos

RE_TICKER = re.compile(r"[A-Z]{4}\d{1,2}")


def chave_coluna(texto) -> str:
    """'Código de \\nNegociação' -> 'codigo de negociacao'."""
    return " ".join(sem_acento(texto).split())


def achar_cabecalho(linhas: list[tuple], obrigatorias: list[str], max_linhas: int = 15):
    """Procura, nas primeiras linhas, a que tem todas as colunas obrigatórias.

    Devolve (índice da linha, {nome normalizado: posição}) ou (None, {})."""
    for i, linha in enumerate(linhas[:max_linhas]):
        mapa = {}
        for j, v in enumerate(linha):
            if v is not None and str(v).strip():
                mapa.setdefault(chave_coluna(v), j)
        if all(any(k.startswith(o) for k in mapa) for o in obrigatorias):
            return i, mapa
    return None, {}


def coluna(mapa: dict, *prefixos: str) -> int | None:
    """Posição da primeira coluna cujo nome começa com algum dos prefixos (na ordem dada)."""
    for p in prefixos:
        for k, j in mapa.items():
            if k == p:
                return j
    for p in prefixos:
        for k, j in mapa.items():
            if k.startswith(p):
                return j
    return None


def valor_em(linha: tuple, j: int | None):
    if j is None or j >= len(linha):
        return None
    return linha[j]


def ler_data(v) -> str | None:
    """datetime, date, 'dd/mm/aaaa' ou 'aaaa-mm-dd' -> 'aaaa-mm-dd'."""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v or "").strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        try:
            return date(int(m[3]), int(m[2]), int(m[1])).isoformat()
        except ValueError:
            return None
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return s[:10]
    return None


def contagem(assunto: str, novo: str, novos: int, ja_existiam: int) -> str:
    """'Operações: 1 nova, 3 já existiam.' (`novo`: "novo" ou "nova")."""
    return (f"{assunto}: {novos} {novo}{'' if novos == 1 else 's'}, "
            f"{ja_existiam} já {'existia' if ja_existiam == 1 else 'existiam'}.")


def ler_numero(v) -> float | None:
    """Número de célula: 10, 25.5, '52', '1.234,56', 'R$ 2,33'. '-' ou vazio -> None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not re.search(r"\d", s) or s.startswith("#"):
        return None
    try:
        return centavos(s) / 100
    except ValueError:
        return None


def ler_centavos(v) -> int | None:
    n = ler_numero(v)
    return None if n is None else round(n * 100)


def ticker_valido(v) -> str | None:
    s = str(v or "").strip().upper()
    s = s.split(" ")[0]
    if RE_TICKER.fullmatch(s):
        return s
    if re.fullmatch(r"[A-Z]{4}\d{1,2}F", s):          # fracionário
        return s[:-1]
    return None


class Ocorrencias:
    """Numera repetições da mesma chave dentro de um arquivo: 2 compras iguais no mesmo dia
    viram ...|1 e ...|2. Assim, importar o arquivo de novo gera as mesmas chaves."""

    def __init__(self) -> None:
        self.cont: Counter = Counter()

    def chave(self, base: str) -> str:
        self.cont[base] += 1
        return f"{base}|{self.cont[base]}"


def chave_operacao(data: str, ticker: str, operacao: str, quantidade: float, preco: int) -> str:
    return f"op|{data}|{ticker}|{operacao}|{quantidade:g}|{preco}"


def chave_provento(data: str, tipo: str, valor: int) -> str:
    return f"prov|{data}|{tipo}|{valor}"
