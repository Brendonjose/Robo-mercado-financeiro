"""Monta a tabela final de preços ajustados das ações do universo.

Passos:
1. histórico bruto da B3 -> liga tickers antigos e novos (coluna 'ativo')
2. universo mensal (100 mais negociadas do mês anterior)
3. eventos de proventos do Yahoo para cada ativo que já esteve no universo
4. preços ajustados + diagnóstico de qualidade por ativo
5. à parte, os papéis que passaram pela lista separada da B3 (recuperação judicial etc.):
   só para acompanhar posições já abertas, nunca para treinar ou comprar
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from cerebro.coleta import cotahist, yahoo
from cerebro.dados import ajuste, encadeamento, universo
from comum.config import RAIZ

log = logging.getLogger("dados.precos")

PASTA = RAIZ / "data" / "precos"
ARQ_AJUSTADOS = PASTA / "acoes_ajustadas.parquet"
ARQ_LISTA = PASTA / "acoes_lista_separada.parquet"
ARQ_DIAGNOSTICO = PASTA / "ajuste_diagnostico.parquet"
ARQ_TROCAS = PASTA / "trocas_ticker.parquet"
LIMITE_DIA_MERCADO = 0.10   # mediana do mercado variando mais de 10% no dia


def dias_de_mercado_extremo(bruto: pd.DataFrame) -> set[str]:
    """Datas em que a ação mediana variou mais de 10% (crise geral, não erro de dado)."""
    b = bruto.sort_values("data")
    ret = b.groupby("ticker")["fechamento"].pct_change()
    mediana = ret.groupby(b["data"]).median()
    return {str(d.date()) for d in mediana[mediana.abs() > LIMITE_DIA_MERCADO].index}


def limpar(bruto: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Corrige defeitos raros do arquivo oficial da B3.

    - linhas com preço zero ou negativo: descartadas
    - fechamento fora da faixa mínima/máxima do dia: a faixa é alargada
    """
    precos_cols = ["abertura", "maxima", "minima", "fechamento"]
    zerados = (bruto[precos_cols] <= 0).any(axis=1)
    b = bruto[~zerados].copy()
    fora = (b["fechamento"] > b["maxima"]) | (b["fechamento"] < b["minima"])
    b["maxima"] = b[["maxima", "fechamento", "abertura"]].max(axis=1)
    b["minima"] = b[["minima", "fechamento", "abertura"]].min(axis=1)
    return b, {"linhas_preco_zero_removidas": int(zerados.sum()),
               "linhas_faixa_corrigida": int(fora.sum())}


def processar(yahoo_modo: str = "recentes", n_universo: int = 100) -> dict:
    """yahoo_modo: 'todos' (todas as empresas que já estiveram no universo),
    'recentes' (universo dos últimos 2 meses + as que ainda não têm arquivo)
    ou 'nenhum' (usa só o que já está no disco)."""
    bruto, limpeza = limpar(cotahist.carregar())
    trocas = encadeamento.encontrar_trocas(bruto)
    bruto = encadeamento.adicionar_ativo(bruto, trocas)
    PASTA.mkdir(parents=True, exist_ok=True)
    trocas.to_parquet(ARQ_TROCAS, index=False)

    uni = universo.calcular(bruto, n=n_universo)
    uni["ativo"] = uni["ticker"].map(dict(zip(bruto["ticker"], bruto["ativo"])))
    universo.salvar(uni)
    ativos = sorted(uni["ativo"].unique())
    log.info("Universo: %d meses, %d ativos distintos", uni["mes"].nunique(), len(ativos))

    if yahoo_modo == "todos":
        alvo = ativos
    elif yahoo_modo == "recentes":
        ultimos_meses = sorted(uni["mes"].unique())[-2:]
        recentes = set(uni[uni["mes"].isin(ultimos_meses)]["ativo"])
        sem_arquivo = {a for a in ativos if yahoo.carregar_acao(a) is None}
        # quem já foi tentado e não existe no Yahoo fica registrado para não insistir todo dia
        tentados = set(_sem_yahoo_conhecidos())
        alvo = sorted(recentes | (sem_arquivo - tentados))
    else:
        alvo = []
    resumo_yahoo = yahoo.atualizar_acoes(alvo) if alvo else {}
    if resumo_yahoo.get("sem_dados"):
        _registrar_sem_yahoo(resumo_yahoo["sem_dados"])
    dias_mercado = dias_de_mercado_extremo(bruto)

    partes, diagnosticos = [], []
    for ativo in ativos:
        precos_ativo = bruto[bruto["ativo"] == ativo].sort_values("data")
        fatores, diag = ajuste.calcular_fatores(precos_ativo, yahoo.carregar_acao(ativo))
        individuais = [d for d in diag["saltos_suspeitos"] if d not in dias_mercado]
        diag.update(ativo=ativo, saltos_mercado=len(diag["saltos_suspeitos"]) - len(individuais),
                    saltos_individuais=individuais,
                    status="ok" if not individuais else "verificar",
                    tickers=", ".join(precos_ativo["ticker"].unique()),
                    inicio=str(precos_ativo["data"].min().date()),
                    fim=str(precos_ativo["data"].max().date()))
        diag.pop("saltos_suspeitos")
        diagnosticos.append(diag)
        partes.append(ajuste.aplicar(precos_ativo, fatores))

    tabela = pd.concat(partes, ignore_index=True)
    colunas = ["data", "ativo", "ticker", "abertura", "maxima", "minima", "media", "fechamento",
               "fechamento_bruto", "fator", "negocios", "quantidade", "volume"]
    tabela[colunas].sort_values(["data", "ativo"]).to_parquet(ARQ_AJUSTADOS, index=False)

    erro_lista = None
    try:      # a lista separada é só um complemento: um erro aqui nunca pode impedir a decisão do dia
        especial = limpar(cotahist.carregar(pasta=cotahist.PASTA_ESPECIAL))[0]
        temporario = ARQ_LISTA.with_suffix(".parcial")
        montar_lista_separada(bruto, especial, trocas, ativos).to_parquet(temporario, index=False)
        temporario.replace(ARQ_LISTA)
    except Exception as e:
        erro_lista = f"{type(e).__name__}: {e}"
        log.exception("lista separada falhou; fica valendo a última que deu certo")

    diag_df = pd.DataFrame(diagnosticos)
    diag_df["saltos_individuais"] = diag_df["saltos_individuais"].map(", ".join)
    diag_df.to_parquet(ARQ_DIAGNOSTICO, index=False)

    return {"ativos": len(ativos), "linhas": len(tabela), "trocas_ticker": len(trocas),
            "limpeza": limpeza,
            "status": diag_df["status"].value_counts().to_dict(),
            "fonte_eventos": diag_df["fonte_eventos"].value_counts().to_dict(),
            "dias_mercado_extremo": sorted(dias_mercado), "yahoo": resumo_yahoo, "erro_lista": erro_lista}


COLUNAS_LISTA = ["data", "ativo", "abertura", "maxima", "minima", "fechamento", "fator", "volume", "especial"]


def montar_lista_separada(bruto: pd.DataFrame, especial: pd.DataFrame, trocas: pd.DataFrame,
                          ativos: list[str]) -> pd.DataFrame:
    """Série completa e ajustada (lote padrão + lista separada) dos ativos que passaram pela
    lista. A coluna 'especial' marca os pregões em que o papel estava lá."""
    especial = encadeamento.adicionar_ativo(especial, trocas)
    partes = []
    for ativo in sorted(set(especial["ativo"]) & set(ativos)):
        junto = pd.concat([bruto[bruto["ativo"] == ativo].assign(especial=False),
                           especial[especial["ativo"] == ativo].assign(especial=True)])
        junto = junto.drop_duplicates("data").sort_values("data").reset_index(drop=True)
        fatores, _ = ajuste.calcular_fatores(junto, yahoo.carregar_acao(ativo))
        partes.append(ajuste.aplicar(junto, fatores)[COLUNAS_LISTA])
    return pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(columns=COLUNAS_LISTA)


def carregar_lista_separada() -> pd.DataFrame:
    return pd.read_parquet(ARQ_LISTA) if ARQ_LISTA.exists() else pd.DataFrame(columns=COLUNAS_LISTA)


ARQ_SEM_YAHOO = PASTA / "sem_yahoo.txt"


def _sem_yahoo_conhecidos() -> list[str]:
    return ARQ_SEM_YAHOO.read_text().split() if ARQ_SEM_YAHOO.exists() else []


def _registrar_sem_yahoo(tickers: list[str]) -> None:
    ARQ_SEM_YAHOO.write_text("\n".join(sorted(set(_sem_yahoo_conhecidos()) | set(tickers))))


def carregar_ajustados() -> pd.DataFrame:
    return pd.read_parquet(ARQ_AJUSTADOS)
