"""Machine learning do DAY TRADE (estudo; separado do modelo do swing em cerebro/modelos/ml.py).

Ideia: em 4 momentos fixos do dia (barras de 5 min que começam às 10h30, 11h30, 13h00 e 14h30)
o modelo olha cada ação e estima a probabilidade de uma COMPRA padrão dar certo:
- entrada na ABERTURA da barra seguinte ao momento de decisão;
- stop = entrada - 1,5 x ATR intradiário (ATR = amplitude média das últimas 12 barras);
- alvo = entrada + 2 x ATR intradiário;
- zeragem 10 min antes do fim do pregão (regras do simulador).
Rótulo = 1 se o resultado da operação passa de 0,10% (o suficiente para cobrir os custos).

Regras contra "vazamento de futuro" (usar informação que ainda não existia):
- as variáveis usam só barras JÁ FECHADAS até o momento de decisão (nunca a barra de entrada);
- o contexto diário (retornos e volatilidade de dias) usa só dias ANTERIORES;
- walk-forward trimestral: o modelo do trimestre T é treinado só com dias antes do início de T,
  e a régua de entrada (corte de probabilidade) é escolhida com as previsões do PRÓPRIO TREINO;
- a padronização (média/desvio) fica dentro do modelo e é calculada só no treino.

Cofre: 2026 fica guardado. Por padrão nada depois de 2025-12-31 é lido (as barras são cortadas
logo no início), nem para variáveis, nem para treino, nem para teste.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from cerebro.daytrade.simulador import COLUNAS_CANDIDATO, resolver_saidas
from comum.config import RAIZ

log = logging.getLogger(__name__)

MOMENTOS = (10 * 60 + 30, 11 * 60 + 30, 13 * 60, 14 * 60 + 30)   # início da barra de decisão (minutos)
STOP_ATR, ALVO_ATR = 1.5, 2.0
CORTE_ROTULO_PCT = 0.10          # resultado mínimo (%) para contar como acerto
ZERAR_ANTES_MIN = 10
DATA_FINAL_PADRAO = "2025-12-31"  # 2026 = cofre
ARQ_MINI_INDICE = RAIZ / "data" / "intradiario" / "M5" / "WIN_N.parquet"

VARIAVEIS = ["ret_1", "ret_3", "ret_6", "ret_12", "ret_abertura", "gap", "dist_vwap", "pos_faixa",
             "atr_pct", "vol_relativo", "ifr2", "ifr14", "ret_1d", "ret_5d", "vol_20d",
             "win_ret_abertura", "win_ret_6", "hora"]


# ---------------------------------------------------------------- modelos

def regressao_logistica():
    return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                         LogisticRegression(C=0.1, max_iter=1000))


def lightgbm():
    # parâmetros conservadores: árvores pequenas, folhas com muitas amostras, aprendizado lento
    return LGBMClassifier(n_estimators=200, learning_rate=0.03, num_leaves=15, max_depth=5,
                          min_child_samples=1000, subsample=0.8, subsample_freq=1,
                          colsample_bytree=0.8, reg_lambda=5.0, verbose=-1, random_state=42)


FABRICAS = {"logistica": regressao_logistica, "lightgbm": lightgbm}


# ---------------------------------------------------------------- variáveis

def _ifr(fech: pd.Series, n: int) -> pd.Series:
    """IFR (índice de força relativa) de Wilder sobre uma série de fechamentos de UM ativo."""
    d = fech.diff()
    ganho = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    perda = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 * ganho / (ganho + perda)


def carregar_mini_indice(arquivo: Path = ARQ_MINI_INDICE) -> pd.DataFrame | None:
    if not Path(arquivo).exists():
        return None
    return pd.read_parquet(arquivo, columns=["time", "open", "close"])


def _variaveis_mini_indice(win: pd.DataFrame) -> pd.DataFrame:
    """Retorno do mini-índice desde a abertura do dia e nas últimas 6 barras, por horário de barra."""
    w = win.copy()
    w["time"] = pd.to_datetime(w["time"])
    w = w.sort_values("time").drop_duplicates("time", keep="last")
    dia = w["time"].dt.normalize()
    abertura_dia = w.groupby(dia)["open"].transform("first")
    w["win_ret_abertura"] = w["close"] / abertura_dia - 1
    w["win_ret_6"] = w["close"] / w["close"].shift(6) - 1
    return w[["time", "win_ret_abertura", "win_ret_6"]]


def preparar_barras(barras: pd.DataFrame, data_final: str | pd.Timestamp = DATA_FINAL_PADRAO) -> pd.DataFrame:
    """Ordena por ativo e horário, corta no `data_final` (cofre) e numera as barras de cada ativo 0..n-1."""
    b = barras[barras["dia"] <= pd.Timestamp(data_final)]
    b = b.sort_values(["ativo", "time"]).reset_index(drop=True)
    b["i_local"] = b.groupby("ativo").cumcount()
    return b


def calcular_variaveis(b: pd.DataFrame, mini_indice: pd.DataFrame | None = None,
                       momentos=MOMENTOS) -> pd.DataFrame:
    """Uma linha por (ativo, dia, momento de decisão) com as variáveis e o índice da barra de entrada.

    `b` deve vir de `preparar_barras`. Tudo é calculado com barras até a de decisão (inclusive, já
    fechada); a barra de entrada (i_local + 1) e as seguintes não entram em nenhuma conta.
    """
    g_at = b.groupby("ativo", sort=False)
    g_dia = b.groupby(["ativo", "dia"], sort=False)
    c, h, l, v = b["fechamento"], b["maxima"], b["minima"], b["volume"].astype(float)
    f = pd.DataFrame({"ativo": b["ativo"], "dia": b["dia"], "minuto": b["minuto"], "time": b["time"],
                      "i_local": b["i_local"]})
    for n in (1, 3, 6, 12):
        f[f"ret_{n}"] = c / g_at["fechamento"].shift(n) - 1
    f["ret_abertura"] = c / g_dia["abertura"].transform("first") - 1
    # VWAP do dia (preço médio ponderado pelo volume) até a barra
    tp = (h + l + c) / 3
    cum_v = v.groupby([b["ativo"], b["dia"]], sort=False).cumsum()
    vwap = (tp * v).groupby([b["ativo"], b["dia"]], sort=False).cumsum() / cum_v.replace(0, np.nan)
    f["dist_vwap"] = c / vwap - 1
    # posição na faixa do dia até agora (nos momentos da manhã é a faixa da manhã): 0 = mínima, 1 = máxima
    hi, lo = g_dia["maxima"].cummax(), g_dia["minima"].cummin()
    f["pos_faixa"] = ((c - lo) / (hi - lo)).where(hi > lo, 0.5)
    # ATR intradiário de 12 barras (amplitude verdadeira; fechamento anterior só do mesmo dia)
    prev_c = g_dia["fechamento"].shift(1)
    tr = (np.maximum(h, prev_c.fillna(h)) - np.minimum(l, prev_c.fillna(l)))
    atr = tr.groupby(b["ativo"], sort=False).transform(lambda s: s.rolling(12, min_periods=12).mean())
    f["atr"] = atr
    f["atr_pct"] = atr / c
    f["vol_acum"] = cum_v
    f["ifr2"] = g_at["fechamento"].transform(lambda s: _ifr(s, 2))
    f["ifr14"] = g_at["fechamento"].transform(lambda s: _ifr(s, 14))

    # entrada: barra seguinte, mesmo dia e antes da zeragem
    prox_dia = g_at["dia"].shift(-1)
    prox_min = g_at["minuto"].shift(-1)
    f["entrada_ok"] = (prox_dia == b["dia"]) & (prox_min <= b["fim_pregao"] - ZERAR_ANTES_MIN)
    f = f[f["minuto"].isin(momentos)].copy()
    f["i_entrada"] = f["i_local"] + 1

    # volume acumulado vs média dos 20 dias anteriores no mesmo horário
    f = f.sort_values(["ativo", "minuto", "dia"])
    media20 = f.groupby(["ativo", "minuto"])["vol_acum"].transform(
        lambda s: s.rolling(20, min_periods=10).mean().shift(1))
    f["vol_relativo"] = f["vol_acum"] / media20

    # contexto diário: só dias anteriores
    diario = b.groupby(["ativo", "dia"], sort=True).agg(abre=("abertura", "first"), fecha=("fechamento", "last"))
    gd = diario.groupby(level="ativo")
    fech_ant = gd["fecha"].shift(1)
    r = gd["fecha"].pct_change()
    ctx = pd.DataFrame({"gap": diario["abre"] / fech_ant - 1,
                        "ret_1d": r.groupby(level="ativo").shift(1),
                        "ret_5d": fech_ant / gd["fecha"].shift(6) - 1,
                        "vol_20d": r.groupby(level="ativo").transform(
                            lambda s: s.rolling(20, min_periods=10).std().shift(1))}).reset_index()
    f = f.merge(ctx, on=["ativo", "dia"], how="left")

    # mercado (mini-índice), pela barra do mesmo horário (já fechada no momento de decisão)
    if mini_indice is not None and len(mini_indice):
        f = f.merge(_variaveis_mini_indice(mini_indice), on="time", how="left")
    else:
        f["win_ret_abertura"] = np.nan
        f["win_ret_6"] = np.nan
    f["hora"] = f["minuto"] / 60
    f = f[f["entrada_ok"] & (f["atr"] > 0)].drop(columns=["entrada_ok", "vol_acum"])
    return f.sort_values(["dia", "minuto", "ativo"]).reset_index(drop=True)


# ---------------------------------------------------------------- rótulo

def operacoes_padrao(b: pd.DataFrame, f: pd.DataFrame) -> pd.DataFrame:
    """Compra padrão em cada linha de `f`, com a saída resolvida pelo simulador (por ativo)."""
    partes = []
    for ativo, linhas in f.groupby("ativo", sort=False):
        barras_at = b[b["ativo"] == ativo].reset_index(drop=True)
        entrada = barras_at["abertura"].to_numpy(float)[linhas["i_entrada"].to_numpy()]
        cand = pd.DataFrame({"ativo": ativo, "dia": linhas["dia"].to_numpy(), "estrategia": "ml",
                             "lado": 1, "i_entrada": linhas["i_entrada"].to_numpy(),
                             "stop": entrada - STOP_ATR * linhas["atr"].to_numpy(),
                             "alvo": entrada + ALVO_ATR * linhas["atr"].to_numpy(),
                             "pontuacao": np.nan}, index=linhas.index)
        partes.append(resolver_saidas(barras_at, cand, ZERAR_ANTES_MIN))
    ops = pd.concat(partes).loc[f.index]
    ops["resultado_pct"] = (ops["preco_saida"] / ops["preco_entrada"] - 1) * 100
    return ops


def montar_base(barras: pd.DataFrame, mini_indice: pd.DataFrame | None = None,
                data_final: str | pd.Timestamp = DATA_FINAL_PADRAO) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(variáveis + rótulo, operações padrão resolvidas). Etapa mais lenta: dá para reaproveitar."""
    b = preparar_barras(barras, data_final)
    f = calcular_variaveis(b, mini_indice)
    ops = operacoes_padrao(b, f)
    f["resultado_pct"] = ops["resultado_pct"]
    f["rotulo"] = (ops["resultado_pct"] > CORTE_ROTULO_PCT).astype(int)
    return f, ops


# ---------------------------------------------------------------- walk-forward

def trimestres_de_teste(dias: pd.Series, data_final, meses_min_treino: int = 12) -> list[pd.Timestamp]:
    primeiro = pd.Timestamp(dias.min())
    inicio = (primeiro + pd.DateOffset(months=meses_min_treino)).to_period("Q").start_time
    if inicio - pd.DateOffset(months=meses_min_treino) < primeiro:
        inicio = inicio + pd.DateOffset(months=3)            # garante pelo menos 12 meses de treino
    lista = []
    while inicio <= pd.Timestamp(data_final):
        lista.append(inicio)
        inicio = inicio + pd.DateOffset(months=3)
    return lista


def walk_forward(base: pd.DataFrame, fabrica, data_final=DATA_FINAL_PADRAO, quantil: float = 0.95,
                 meses_min_treino: int = 12, embargo_dias: int = 0,
                 colunas: list[str] | None = None) -> tuple[pd.Series, pd.DataFrame, list]:
    """Probabilidade fora da amostra (trimestre a trimestre) + resumo com a régua de cada trimestre.

    Janela crescente: treina com TODOS os dias antes do trimestre de teste (mínimo de 12 meses).
    `embargo_dias`: descarta os últimos N pregões do treino colados ao teste. No day trade o
    rótulo se resolve no próprio dia, então 0 já não vaza; fica como opção.
    Régua = quantil das probabilidades no PRÓPRIO treino (0,95 = só os 5% mais confiantes).
    """
    colunas = colunas or VARIAVEIS
    data_final = pd.Timestamp(data_final)
    prob = pd.Series(np.nan, index=base.index)
    dias = np.sort(base["dia"].unique())
    resumo, modelos = [], []
    for inicio in trimestres_de_teste(base["dia"], data_final, meses_min_treino):
        fim = min(inicio + pd.DateOffset(months=3), data_final + pd.Timedelta(days=1))
        anteriores = dias[dias < np.datetime64(inicio)]
        if embargo_dias:
            anteriores = anteriores[:-embargo_dias]
        if not len(anteriores):
            continue
        treino = base["dia"] <= anteriores[-1]
        teste = (base["dia"] >= inicio) & (base["dia"] < fim)
        if not teste.any() or treino.sum() < 100:
            continue
        x, y = base.loc[treino, colunas], base.loc[treino, "rotulo"].astype(int)
        modelo = fabrica()
        modelo.fit(x, y)
        no_treino = modelo.predict_proba(x)[:, 1]
        regua = float(np.quantile(no_treino, quantil))
        prob[teste] = modelo.predict_proba(base.loc[teste, colunas])[:, 1]
        resumo.append({"inicio": inicio, "fim_treino": pd.Timestamp(anteriores[-1]),
                       "linhas_treino": int(treino.sum()), "taxa_base": float(y.mean()), "regua": regua,
                       "linhas_teste": int(teste.sum()),
                       "acima_regua_teste": int((prob[teste] >= regua).sum())})
        modelos.append((inicio, modelo))
        log.info("day trade ML %s: treino %s linhas até %s, régua %.3f", inicio.date(), int(treino.sum()),
                 pd.Timestamp(anteriores[-1]).date(), regua)
    return prob, pd.DataFrame(resumo), modelos


def candidatos_ml(barras: pd.DataFrame, modelo: str = "logistica", data_final=DATA_FINAL_PADRAO,
                  quantil: float = 0.95, mini_indice: pd.DataFrame | None | bool = True,
                  base: tuple[pd.DataFrame, pd.DataFrame] | None = None, embargo_dias: int = 0,
                  devolver_resumo: bool = False):
    """Trades fora da amostra do modelo, já com saídas resolvidas (prontos para simulador.simular).

    mini_indice: True = carrega o WIN_N do disco; None/False = sem variáveis de mercado; ou um DataFrame.
    base: resultado de `montar_base` (para não recalcular ao comparar modelos).
    """
    if base is None:
        win = carregar_mini_indice() if mini_indice is True else (mini_indice if mini_indice is not False else None)
        base = montar_base(barras, win, data_final)
    f, ops = base
    prob, resumo, _ = walk_forward(f, FABRICAS[modelo], data_final, quantil, embargo_dias=embargo_dias)
    regua = pd.Series(np.nan, index=f.index)
    for r in resumo.itertuples():
        fim = r.inicio + pd.DateOffset(months=3)
        regua[(f["dia"] >= r.inicio) & (f["dia"] < fim)] = r.regua
    entrar = prob.notna() & (prob >= regua)
    t = ops[entrar].copy()
    t["pontuacao"] = prob[entrar]
    t["estrategia"] = f"ml_{modelo}"
    t = t.drop(columns=["resultado_pct"]).sort_values(["hora_entrada", "ativo"]).reset_index(drop=True)
    return (t, resumo) if devolver_resumo else t
