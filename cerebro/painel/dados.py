"""Leitura dos dados que o painel mostra (só leitura do banco e das pastas).

Fica separado do app do Streamlit para poder ser testado sem abrir o navegador.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from comum.config import RAIZ
from comum.estado import CAMINHO_PADRAO

PASTA_MODELOS = RAIZ / "models"
PASTA_RELATORIOS = RAIZ / "data" / "relatorios"


@dataclass
class Painel:
    patrimonio: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    operacoes: pd.DataFrame = field(default_factory=pd.DataFrame)
    posicoes: pd.DataFrame = field(default_factory=pd.DataFrame)
    candidatos: pd.DataFrame = field(default_factory=pd.DataFrame)
    regras: dict = field(default_factory=dict)            # max_dias, stop_atr, alvo_atr
    decisao: dict | None = None          # última decisão: data, gerado_em, modelo, sinais, ligado


def _tabela(c: sqlite3.Connection, nome: str) -> pd.DataFrame:
    existe = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone()
    return pd.read_sql(f"SELECT * FROM {nome}", c) if existe else pd.DataFrame()


def ler(caminho: Path = CAMINHO_PADRAO) -> Painel:
    if not caminho.exists():
        return Painel()
    with sqlite3.connect(caminho) as c:
        pat = _tabela(c, "patrimonio")
        dec = _tabela(c, "decisoes")
        regras = _tabela(c, "regras")
        p = Painel(operacoes=_tabela(c, "operacoes"), posicoes=_tabela(c, "posicoes"),
                   candidatos=_tabela(c, "candidatos"),
                   regras=regras.iloc[0].to_dict() if len(regras) else {})
    if len(pat):
        p.patrimonio = pd.Series(pat["valor"].values, index=pd.to_datetime(pat["data"]), name="patrimonio")
    if len(dec):
        p.decisao = dec.sort_values("data").iloc[-1].to_dict()
    return p


def resultado_periodos(pat: pd.Series) -> dict[str, tuple[float, float]]:
    """Resultado em R$ e em % no último pregão, na semana, no mês e desde o início."""
    if len(pat) == 0:
        return {}
    ultimo, fim = float(pat.iloc[-1]), pat.index[-1]

    def desde(base: float) -> tuple[float, float]:
        return ultimo - base, (100 * (ultimo / base - 1) if base else 0.0)

    def antes_de(limite: pd.Timestamp) -> float:
        anteriores = pat[pat.index < limite]
        return float(anteriores.iloc[-1]) if len(anteriores) else float(pat.iloc[0])

    segunda = (fim - pd.Timedelta(days=fim.weekday())).normalize()
    return {
        "Último pregão": desde(float(pat.iloc[-2]) if len(pat) > 1 else ultimo),
        "Semana": desde(antes_de(segunda)),
        "Mês": desde(antes_de(fim.replace(day=1).normalize())),
        "Desde o início": desde(float(pat.iloc[0])),
    }


def modelo_info(pasta: Path = PASTA_MODELOS) -> dict | None:
    """Versão do modelo em uso (o mais novo salvo)."""
    metas = sorted(pasta.glob("logistica_*.json"))
    return json.loads(metas[-1].read_text(encoding="utf-8")) if metas else None


def proximo_retreino(trimestre: str) -> str:
    """'2026T4' -> 'jan/2027' (o retreino é no 1º pregão do trimestre seguinte)."""
    ano, t = int(trimestre[:4]), int(trimestre[-1])
    ano, t = (ano + 1, 1) if t == 4 else (ano, t + 1)
    return f"{['jan', 'abr', 'jul', 'out'][t - 1]}/{ano}"


def relatorio_mais_recente(pasta: Path = PASTA_RELATORIOS) -> Path | None:
    arquivos = sorted(pasta.glob("backtest_*.html"))
    return arquivos[-1] if arquivos else None


def rs(x: float, sinal: bool = False) -> str:
    """Formata em reais no padrão brasileiro: R$ 1.234,56."""
    texto = f"{x:+,.2f}" if sinal else f"{x:,.2f}"
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")
