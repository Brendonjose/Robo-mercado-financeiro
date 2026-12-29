"""Peças comuns dos importadores de Excel (planilha do dono e arquivos da B3)."""

from __future__ import annotations

import re
from datetime import date, datetime

import openpyxl

from cerebro.investimentos.banco import sem_acento
from comum.dinheiro import centavos

RE_TICKER = re.compile(r"[A-Z]{4}\d{1,2}")


class ErroArquivo(ValueError):
    """O arquivo não abre como Excel."""


def ler_abas(caminho, quer=lambda titulo: True, ate: int | None = None) -> list[tuple[str, list[tuple]]]:
    """[(título, linhas)] das abas em que `quer(título)` vale, até a linha `ate`."""
    # arquivo estragado falha de muitos jeitos dentro do openpyxl (zip, XML, tipo), na abertura ou só ao ler as linhas
    try:
        wb = openpyxl.load_workbook(caminho, data_only=True, read_only=True)
        try:
            abas = []
            for ws in wb.worksheets:
                if quer(ws.title):
                    ws.reset_dimensions()       # o arquivo da B3 diz que a aba só tem a célula A1
                    abas.append((ws.title, [tuple(r) for r in ws.iter_rows(max_row=ate, values_only=True)]))
            return abas
        finally:
            wb.close()
    except Exception as e:
        raise ErroArquivo("Não consegui abrir o arquivo como Excel (.xlsx). Ele é de outro tipo ou está incompleto.") from e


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


def dia_br(dia: str) -> str:
    return f"{dia[8:10]}/{dia[5:7]}/{dia[:4]}"


def relatorio() -> dict:
    """O que uma importação conta, para a página de resultado. `duvidas`: {"titulo", "texto", "fazer"}, nada disso foi
    gravado ou precisa de conferência; `outro_dia`: já existiam, com a data diferente em um pregão."""
    return {"operacoes_lidas": 0, "operacoes_novas": 0, "operacoes_ja_existiam": 0, "proventos_lidos": 0, "proventos_novos": 0,
            "proventos_ja_existiam": 0, "proventos_completados": 0, "operacoes": [], "proventos": [], "proventos_iguais": [], "duvidas": [], "outro_dia": [],
            "erros": []}


def duvida(rel: dict, titulo: str, texto: str, fazer: str) -> None:
    rel["duvidas"].append({"titulo": titulo, "texto": texto, "fazer": fazer})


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


def chave_operacao(data: str, ticker: str, operacao: str, quantidade: float, preco: int) -> str:
    return f"op|{data}|{ticker}|{operacao}|{quantidade:g}|{preco}"


def chave_provento(data: str, tipo: str, valor: int) -> str:
    return f"prov|{data}|{tipo}|{valor}"
