"""Séries diárias para o estudo de tendência.

Duas cestas:
- **ETFs (opção B)**: BOVA11, IVVB11, GOLD11, HASH11, DOLX11 e SMAL11. Antes de cada ETF
  existir, usamos uma série "sintética" feita do ativo que ele segue convertido para reais
  (ex.: ouro em dólar x dólar), descontando a taxa de administração. Do lançamento em
  diante, vale o preço real do ETF.
- **Futuros (opção A)**: WIN (Ibovespa), WDO (dólar), WSP (S&P 500) e BIT (bitcoin),
  montados a partir do ativo à vista com o "custo de carregar" (juros) descontado, porque
  o preço do futuro embute os juros até o vencimento.

Fonte: Yahoo (não oficial) e CDI do Banco Central. Tudo alinhado ao calendário da B3
(dias em que o BOVA11 negociou); feriados lá fora repetem o último preço.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from comum.config import RAIZ

PASTA_YAHOO = RAIZ / "data" / "tendencia" / "yahoo"
ARQ_CDI = RAIZ / "data" / "macro" / "cdi_diario.parquet"
DIAS_ANO = 252


def _yahoo(nome: str, pasta: Path = PASTA_YAHOO) -> pd.Series:
    arq = pasta / f"{nome.replace('^', '_').replace('=', '_')}.parquet"
    d = pd.read_parquet(arq)
    s = d.set_index("Date")["Close"].astype(float)
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s[s > 0]


def calendario(pasta: Path = PASTA_YAHOO) -> pd.DatetimeIndex:
    """Dias de pregão da B3 (os dias em que o BOVA11 negociou)."""
    return _yahoo("BOVA11.SA", pasta).index


def cdi_diario(cal: pd.DatetimeIndex, arq: Path = ARQ_CDI) -> pd.Series:
    """CDI do dia em decimal (0,0004 = 0,04% no dia). Antes de 2010 repete o primeiro valor."""
    d = pd.read_parquet(arq).set_index("data")["valor"] / 100
    return d.reindex(cal).ffill().bfill()


def juros_eua_diario(cal: pd.DatetimeIndex, pasta: Path = PASTA_YAHOO) -> pd.Series:
    """Juros de curto prazo dos EUA (T-bill 13 semanas), em decimal por dia."""
    s = _yahoo("^IRX", pasta) / 100
    s = s.reindex(cal.union(s.index)).ffill().reindex(cal).bfill()
    return s / DIAS_ANO


def _alinhar(s: pd.Series, cal: pd.DatetimeIndex) -> pd.Series:
    return s.reindex(cal.union(s.index)).ffill().reindex(cal)


def emendar(sintetica: pd.Series, real: pd.Series | None, taxa_adm_ano: float) -> pd.Series:
    """Série sintética (com a taxa de administração descontada) até o ETF existir;
    do 1º dia do ETF em diante, o preço real. A parte sintética é reescalada para
    encostar no preço real no dia da emenda."""
    ret = sintetica.pct_change() - taxa_adm_ano / DIAS_ANO
    sint = (1 + ret.fillna(0)).cumprod()
    sint = sint[sintetica.notna()]
    if real is None or real.dropna().empty:
        return sint * 100
    real = real.dropna()
    ini = real.index[0]
    if ini not in sint.index:
        return real
    escala = real.iloc[0] / sint.loc[ini]
    return pd.concat([sint[sint.index < ini] * escala, real]).sort_index()


@dataclass(frozen=True)
class Ativo:
    nome: str
    tipo: str                 # "etf" ou "futuro"
    multiplicador: float = 1  # R$ por ponto do preço (futuro) ou 1 (ETF: preço da cota)
    tick: float = 0.01        # variação mínima de preço
    rolagem_dias: int = 0     # a cada quantos pregões troca de contrato (0 = não troca)
    taxa_b3: float = 0.0      # R$ por contrato por lado (futuro)


ETFS = {
    "BOVA11": Ativo("BOVA11", "etf"),
    "SMAL11": Ativo("SMAL11", "etf"),
    "IVVB11": Ativo("IVVB11", "etf"),
    "GOLD11": Ativo("GOLD11", "etf"),
    "HASH11": Ativo("HASH11", "etf"),
    "DOLX11": Ativo("DOLX11", "etf"),
}

FUTUROS = {
    # mini índice: R$ 0,20 por ponto; troca de contrato a cada 2 meses
    "WIN": Ativo("WIN", "futuro", 0.20, 5, 42, 0.30),
    # mini dólar: US$ 10 mil; preço em R$ por US$ 1.000 → R$ 10 por ponto; troca todo mês
    "WDO": Ativo("WDO", "futuro", 10.0, 0.5, 21, 0.60),
    # micro S&P 500: US$ 2,50 por ponto; aqui o preço já está em R$ (S&P x dólar)
    "WSP": Ativo("WSP", "futuro", 2.5, 0.25 * 5.5, 63, 0.30),
    # bitcoin: 0,01 BTC; preço em R$ por bitcoin; troca todo mês
    "BIT": Ativo("BIT", "futuro", 0.01, 5.0, 21, 0.30),
}


def series_etfs(pasta: Path = PASTA_YAHOO) -> pd.DataFrame:
    """Preço de fechamento (R$) de cada ETF, emendado com a série sintética."""
    cal = calendario(pasta)
    dolar = _alinhar(_yahoo("BRL=X", pasta), cal)
    r = lambda n: _alinhar(_yahoo(n, pasta), cal)   # noqa: E731
    real = lambda n: _yahoo(n, pasta).reindex(cal)   # noqa: E731
    out = {
        "BOVA11": r("BOVA11.SA"),
        "SMAL11": r("SMAL11.SA"),
        "IVVB11": emendar(r("^GSPC") * dolar, real("IVVB11.SA"), 0.0023),
        "GOLD11": emendar(r("GC=F") * dolar, real("GOLD11.SA"), 0.0030),
        "HASH11": emendar(r("BTC-USD") * dolar, real("HASH11.SA"), 0.0130),
        "DOLX11": emendar(dolar, real("DOLX11.SA"), 0.0020),
    }
    df = pd.DataFrame(out).reindex(cal)
    return df.ffill(limit=5)


def series_futuros(pasta: Path = PASTA_YAHOO, arq_cdi: Path = ARQ_CDI) -> pd.DataFrame:
    """Preço "contínuo" (R$ por ponto do contrato) de cada futuro, já descontado o custo
    de carregar: retorno do futuro ≈ retorno à vista − (juros daqui − juros de lá)."""
    cal = calendario(pasta)
    cdi = cdi_diario(cal, arq_cdi)
    eua = juros_eua_diario(cal, pasta)
    dolar = _alinhar(_yahoo("BRL=X", pasta), cal)

    def continuo(avista: pd.Series, carrego: pd.Series) -> pd.Series:
        ret = avista.pct_change() - carrego
        nivel = (1 + ret.fillna(0)).cumprod()
        primeiro = avista.first_valid_index()
        nivel = nivel / nivel.loc[primeiro] * avista.loc[primeiro]
        return nivel.where(avista.notna())

    ibov = _alinhar(_yahoo("^BVSP", pasta), cal)
    sp = _alinhar(_yahoo("^GSPC", pasta), cal)
    btc = _alinhar(_yahoo("BTC-USD", pasta), cal) * dolar
    out = {
        "WIN": continuo(ibov, cdi - 0.04 / DIAS_ANO),        # dividendos do índice ~4%/ano
        "WDO": continuo(dolar * 1000, cdi - eua),
        "WSP": continuo(sp, eua - 0.015 / DIAS_ANO) * dolar,  # S&P: dividendos ~1,5%/ano
        "BIT": continuo(btc, cdi),
    }
    return pd.DataFrame(out).reindex(cal)


def valor_contrato(pasta: Path = PASTA_YAHOO) -> pd.DataFrame:
    """Valor de 1 contrato em R$ (preço à vista x multiplicador), para dimensionar a posição."""
    cal = calendario(pasta)
    dolar = _alinhar(_yahoo("BRL=X", pasta), cal)
    avista = {
        "WIN": _alinhar(_yahoo("^BVSP", pasta), cal),
        "WDO": dolar * 1000,
        "WSP": _alinhar(_yahoo("^GSPC", pasta), cal) * dolar,
        "BIT": _alinhar(_yahoo("BTC-USD", pasta), cal) * dolar,
    }
    return pd.DataFrame({k: v * FUTUROS[k].multiplicador for k, v in avista.items()}).reindex(cal)


def comparar_com_real(pasta: Path = PASTA_YAHOO) -> pd.DataFrame:
    """Confere a série sintética contra o ETF real no período em que os dois existem:
    correlação dos retornos diários e diferença de retorno anual."""
    cal = calendario(pasta)
    dolar = _alinhar(_yahoo("BRL=X", pasta), cal)
    pares = {"IVVB11": ("^GSPC", True), "GOLD11": ("GC=F", True),
             "HASH11": ("BTC-USD", True), "DOLX11": ("BRL=X", False)}
    linhas = []
    for etf, (base, converter) in pares.items():
        real = _yahoo(f"{etf}.SA", pasta).reindex(cal)
        sint = _alinhar(_yahoo(base, pasta), cal) * (dolar if converter else 1)
        df = pd.DataFrame({"real": real, "sint": sint}).dropna()
        r = np.log(df).diff().dropna()
        anos = len(r) / DIAS_ANO
        linhas.append({"etf": etf, "desde": df.index[0].date(), "corr_diaria": round(r.corr().iloc[0, 1], 3),
                       "corr_semanal": round(np.log(df.resample("W").last()).diff().corr().iloc[0, 1], 3),
                       "ret_ano_real_pct": round(100 * (np.exp(r.real.sum() / anos) - 1), 1),
                       "ret_ano_sint_pct": round(100 * (np.exp(r.sint.sum() / anos) - 1), 1)})
    return pd.DataFrame(linhas)
