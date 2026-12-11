"""Estratégias de regra do day trade (estudo): geram CANDIDATOS de entrada para o simulador.

Cada estratégia recebe as barras de 5 min de UM ativo (índice 0..n-1, em ordem de horário) e
devolve uma tabela com as colunas de `simulador.COLUNAS_CANDIDATO`:
ativo, dia, estrategia, lado (+1 compra, -1 venda), i_entrada, stop, alvo, pontuacao.

Regra de ouro (sem "olhar o futuro"): o sinal é decidido com barras JÁ FECHADAS (índice menor que
i_entrada). A entrada é na ABERTURA da barra i_entrada. A única informação dessa barra usada é o
próprio preço de abertura (o preço em que a ordem é executada): com ele se calcula o alvo (que é
registrado logo depois da compra) e se descarta a entrada se o preço já passou do stop ou do alvo.

Estratégias:
1. "rompimento": rompimento da faixa de abertura (10:00–10:25).
2. "volta_media": preço muito abaixo da VWAP (preço médio do dia ponderado pelo volume) com IFR(2) baixo.
3. "gap": abertura bem abaixo do fechamento de ontem e primeira barra positiva: aposta no "fechamento do gap".

Parâmetro comum: `antes_do_fim` (padrão 60 min): nenhuma entrada em barra que começa depois de
fim_pregao − 60 minutos.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from cerebro.daytrade.simulador import COLUNAS_CANDIDATO, resolver_saidas

MINUTO_ABERTURA = 600          # 10:00


def _vazio() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype=t) for c, t in zip(
        COLUNAS_CANDIDATO, ["object", "datetime64[ns]", "object", "int64", "int64", "float64", "float64", "float64"])})


def _montar(b: pd.DataFrame, estrategia: str, lado, i_entrada, stop, alvo, pontuacao) -> pd.DataFrame:
    i_entrada = np.asarray(i_entrada, dtype=np.int64)
    if len(i_entrada) == 0:
        return _vazio()
    return pd.DataFrame({
        "ativo": b["ativo"].to_numpy()[i_entrada],
        "dia": b["dia"].to_numpy()[i_entrada],
        "estrategia": estrategia,
        "lado": np.broadcast_to(np.asarray(lado, dtype=np.int64), i_entrada.shape).copy(),
        "i_entrada": i_entrada,
        "stop": np.asarray(stop, dtype=float),
        "alvo": np.asarray(alvo, dtype=float),
        "pontuacao": np.asarray(pontuacao, dtype=float),
    })[COLUNAS_CANDIDATO]


def _proxima_barra_valida(b: pd.DataFrame, antes_do_fim: int) -> np.ndarray:
    """Para cada barra (do sinal), diz se a barra SEGUINTE existe, é do mesmo dia e ainda está antes
    do limite de entrada (fim_pregao − antes_do_fim)."""
    dia = b["dia"].to_numpy()
    minuto = b["minuto"].to_numpy()
    fim = b["fim_pregao"].to_numpy()
    ok = np.zeros(len(b), dtype=bool)
    if len(b) > 1:
        ok[:-1] = (dia[1:] == dia[:-1]) & (minuto[1:] <= fim[1:] - antes_do_fim)
    return ok


# ---------------------------------------------------------------------------------------------
# 1. Rompimento da faixa de abertura
# ---------------------------------------------------------------------------------------------
def candidatos_rompimento(b: pd.DataFrame, k: float = 2.0, stop_no_meio: bool = False,
                          largura_min_pct: float = 0.3, largura_max_pct: float = 3.0,
                          min_barras_faixa: int = 6, dias_media_volume: int = 20,
                          lados: tuple = (1, -1), antes_do_fim: int = 60) -> pd.DataFrame:
    """Faixa = máxima e mínima das barras 10:00–10:25. Compra quando uma barra (a partir de 10:30)
    FECHA acima da máxima da faixa; vende (lado −1) quando fecha abaixo da mínima. Entrada na
    abertura da barra seguinte. No máximo 1 entrada por LADO por dia (a primeira).

    stop: mínima da faixa (compra) / máxima da faixa (venda); com stop_no_meio=True, o meio da faixa.
    alvo: entrada ± k × (distância entre entrada e stop).
    Filtro: largura da faixa entre largura_min_pct e largura_max_pct do preço (meio da faixa).
    Pontuação: volume da faixa de hoje / média do volume da faixa nos `dias_media_volume` pregões
    ANTERIORES (o dia de hoje não entra na média).
    """
    if b.empty:
        return _vazio()
    minuto = b["minuto"].to_numpy()
    na_faixa = (minuto >= MINUTO_ABERTURA) & (minuto <= MINUTO_ABERTURA + 25)
    f = b[na_faixa].groupby("dia").agg(fmax=("maxima", "max"), fmin=("minima", "min"),
                                        fvol=("volume", "sum"), nfaixa=("minuto", "size"))
    # média do volume da faixa nos dias anteriores (shift(1) tira o dia de hoje)
    f["vol_media"] = f["fvol"].astype(float).shift(1).rolling(dias_media_volume, min_periods=5).mean()
    meio = (f["fmax"] + f["fmin"]) / 2
    largura_pct = 100 * (f["fmax"] - f["fmin"]) / meio
    f["valida"] = (f["nfaixa"] >= min_barras_faixa) & largura_pct.between(largura_min_pct, largura_max_pct) \
        & (f["vol_media"] > 0)

    fmax = b["dia"].map(f["fmax"]).to_numpy(float)
    fmin = b["dia"].map(f["fmin"]).to_numpy(float)
    valida = b["dia"].map(f["valida"]).fillna(False).to_numpy(bool)
    pont = b["dia"].map(f["fvol"] / f["vol_media"]).to_numpy(float)
    fe = b["fechamento"].to_numpy(float)
    ab = b["abertura"].to_numpy(float)
    pode = valida & (minuto >= MINUTO_ABERTURA + 30) & _proxima_barra_valida(b, antes_do_fim)

    partes = []
    for lado in lados:
        rompeu = pode & ((fe > fmax) if lado == 1 else (fe < fmin))
        sinais = pd.Series(np.flatnonzero(rompeu))
        if sinais.empty:
            continue
        # a primeira barra de rompimento de cada dia
        sinais = sinais.groupby(b["dia"].to_numpy()[sinais.to_numpy()]).first().to_numpy()
        ie = sinais + 1
        entrada = ab[ie]
        if stop_no_meio:
            stop = (fmax[sinais] + fmin[sinais]) / 2
        else:
            stop = fmin[sinais] if lado == 1 else fmax[sinais]
        risco = (entrada - stop) * lado
        ok = risco > 0                                  # abriu já além do stop: não entra
        alvo = entrada + lado * k * risco
        partes.append(_montar(b, "rompimento", lado, ie[ok], stop[ok], alvo[ok], pont[sinais][ok]))
    partes = [p for p in partes if not p.empty]
    return pd.concat(partes, ignore_index=True) if partes else _vazio()


# ---------------------------------------------------------------------------------------------
# 2. Volta à média (VWAP)
# ---------------------------------------------------------------------------------------------
def _ifr(fechamento: pd.Series, periodo: int = 2) -> np.ndarray:
    """IFR (índice de força relativa) de Wilder sobre os fechamentos das barras de 5 min."""
    dif = fechamento.diff()
    alta = dif.clip(lower=0).ewm(alpha=1 / periodo, adjust=False).mean()
    baixa = (-dif.clip(upper=0)).ewm(alpha=1 / periodo, adjust=False).mean()
    with np.errstate(divide="ignore", invalid="ignore"):
        ifr = 100 - 100 / (1 + alta / baixa)
    ifr = ifr.where(baixa > 0, 100.0)                   # sem quedas: IFR 100
    return ifr.to_numpy(float)


def _indicadores_intradia(b: pd.DataFrame, janela: int = 12) -> dict:
    """VWAP do dia, ATR intradiário e desvio médio da VWAP, cada um só com barras do próprio dia."""
    dia = b["dia"].to_numpy()
    novo_dia = np.r_[True, dia[1:] != dia[:-1]]
    pos_no_dia = b.groupby("dia").cumcount().to_numpy()          # 0 na primeira barra do dia
    mx, mn, fe = (b[c].to_numpy(float) for c in ["maxima", "minima", "fechamento"])
    vol = b["volume"].to_numpy(float)

    # VWAP: soma(preço típico x volume) / soma(volume), acumulado desde a primeira barra do dia
    tipico = (mx + mn + fe) / 3
    pv = pd.Series(tipico * vol).groupby(dia).cumsum().to_numpy()
    vv = pd.Series(vol).groupby(dia).cumsum().to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        vwap = np.where(vv > 0, pv / vv, np.nan)

    # ATR intradiário: média das "amplitudes verdadeiras" das últimas `janela` barras DO DIA.
    fe_ant = np.r_[np.nan, fe[:-1]]
    fe_ant[novo_dia] = np.nan                                   # não usa o fechamento de ontem
    tr = np.fmax(mx - mn, np.fmax(np.abs(mx - fe_ant), np.abs(mn - fe_ant)))
    tr = np.where(np.isnan(tr), mx - mn, tr)
    atr = pd.Series(tr).rolling(janela).mean().to_numpy(copy=True)
    desvio = pd.Series(np.abs(fe - vwap)).rolling(janela).mean().to_numpy(copy=True)
    poucas = pos_no_dia < janela - 1                            # menos de `janela` barras no dia
    atr[poucas] = np.nan
    desvio[poucas] = np.nan
    return {"vwap": vwap, "atr": atr, "desvio": desvio}


def candidatos_volta_media(b: pd.DataFrame, z: float = 2.0, m: float = 1.5, ifr_max: float = 10.0,
                           janela: int = 12, inicio_min: int = 11 * 60, fim_min: int = 15 * 60 + 30,
                           antes_do_fim_sinal: int = 90, antes_do_fim: int = 60) -> pd.DataFrame:
    """Compra quando a barra fecha abaixo da VWAP do dia por mais de z × desvio e o IFR(2) < ifr_max.

    Desvio escolhido: média das últimas `janela` barras (do mesmo dia) da distância |fechamento − VWAP|.
    Assim "z = 2" quer dizer "o dobro do afastamento normal da VWAP hoje".
    Janela de sinal: de 11:00 até 15:30, e nunca depois de fim_pregao − 90 min.
    alvo = VWAP no momento do sinal; stop = entrada − m × ATR intradiário (12 barras).
    Simplificação: 1 entrada por ativo por dia (a primeira).
    Pontuação: o afastamento em "número de desvios" ((VWAP − fechamento) / desvio).
    """
    if b.empty:
        return _vazio()
    ind = _indicadores_intradia(b, janela)
    fe = b["fechamento"].to_numpy(float)
    ab = b["abertura"].to_numpy(float)
    minuto = b["minuto"].to_numpy()
    fim = b["fim_pregao"].to_numpy()
    ifr = _ifr(b["fechamento"])
    with np.errstate(divide="ignore", invalid="ignore"):
        afast = (ind["vwap"] - fe) / ind["desvio"]
    sinal = ((afast > z) & (ind["desvio"] > 0) & (ifr < ifr_max)
             & (minuto >= inicio_min) & (minuto <= fim_min) & (minuto <= fim - antes_do_fim_sinal)
             & _proxima_barra_valida(b, antes_do_fim))
    idx = pd.Series(np.flatnonzero(sinal))
    if idx.empty:
        return _vazio()
    s = idx.groupby(b["dia"].to_numpy()[idx.to_numpy()]).first().to_numpy()
    ie = s + 1
    entrada = ab[ie]
    alvo = ind["vwap"][s]
    stop = entrada - m * ind["atr"][s]
    ok = (alvo > entrada) & (stop < entrada) & np.isfinite(stop)
    return _montar(b, "volta_media", 1, ie[ok], stop[ok], alvo[ok], afast[s][ok])


# ---------------------------------------------------------------------------------------------
# 3. Gap de baixa que começa a fechar
# ---------------------------------------------------------------------------------------------
def candidatos_gap(b: pd.DataFrame, g: float = 1.5, f: float = 0.5, tick: float = 0.01,
                   primeira_ate: int = MINUTO_ABERTURA, antes_do_fim: int = 60) -> pd.DataFrame:
    """gap = abertura da primeira barra do dia / fechamento da última barra do pregão anterior − 1.

    Se gap ≤ −g% e a primeira barra fecha acima da própria abertura: compra na abertura da barra
    seguinte (10:05 quando a primeira é a das 10:00).
    alvo = abertura do dia + f × (fechamento de ontem − abertura do dia)  (f=1: fecha o gap inteiro).
    stop = mínima da primeira barra − 1 tick (tick em preço do MT5; o ajuste por proventos o deixa
    um pouco menor que 1 centavo do preço negociado: diferença desprezível).
    A primeira barra precisa começar até `primeira_ate` (padrão 10:00) e a barra de entrada tem de
    ser a imediatamente seguinte (5 min depois). ATENÇÃO: nos dias de gap forte o leilão de abertura
    costuma ser prorrogado e a barra das 10:00 não existe; use primeira_ate=615 para aceitar
    aberturas até 10:15. "Ontem" é o pregão anterior em que o ativo teve barras.
    Pontuação: |gap|.
    """
    if b.empty:
        return _vazio()
    dia = b["dia"].to_numpy()
    minuto = b["minuto"].to_numpy()
    ab, mn, fe = (b[c].to_numpy(float) for c in ["abertura", "minima", "fechamento"])
    primeira = np.r_[True, dia[1:] != dia[:-1]]
    ultima = np.r_[dia[1:] != dia[:-1], True]

    fech_ontem = pd.Series(fe[ultima], index=dia[ultima]).shift(1)    # último fechamento do pregão anterior
    i0 = np.flatnonzero(primeira & (minuto <= primeira_ate))
    i0 = i0[i0 + 1 < len(b)]
    i1 = i0 + 1
    ok = (dia[i1] == dia[i0]) & (minuto[i1] == minuto[i0] + 5) & _proxima_barra_valida(b, antes_do_fim)[i0]
    i0, i1 = i0[ok], i1[ok]
    ontem = fech_ontem.reindex(dia[i0]).to_numpy(float)
    gap = ab[i0] / ontem - 1
    sinal = (gap <= -g / 100) & (fe[i0] > ab[i0])
    i0, i1, ontem, gap = i0[sinal], i1[sinal], ontem[sinal], gap[sinal]
    entrada = ab[i1]
    alvo = ab[i0] + f * (ontem - ab[i0])
    stop = mn[i0] - tick
    ok = (alvo > entrada) & (stop < entrada)
    return _montar(b, "gap", 1, i1[ok], stop[ok], alvo[ok], np.abs(gap[ok]))


ESTRATEGIAS = {
    "rompimento": candidatos_rompimento,
    "volta_media": candidatos_volta_media,
    "gap": candidatos_gap,
}


def gerar(barras: pd.DataFrame, estrategia: str, zerar_antes_min: int = 10, **parametros) -> pd.DataFrame:
    """Roda a estratégia em cada ativo e resolve as saídas (stop, alvo ou zeragem) no simulador.

    Devolve os trades de todos os ativos, prontos para `simulador.simular`.
    """
    funcao = ESTRATEGIAS[estrategia]
    partes = []
    for _, b in barras.groupby("ativo", sort=True):
        b = b.sort_values("time").reset_index(drop=True)
        c = funcao(b, **parametros)
        if not c.empty:
            partes.append(resolver_saidas(b, c, zerar_antes_min=zerar_antes_min))
    if not partes:
        return resolver_saidas(barras.iloc[:0], _vazio())
    return pd.concat(partes, ignore_index=True)
