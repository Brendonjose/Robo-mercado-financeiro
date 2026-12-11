"""Simulador do day trade (estudo): pote separado, custos completos, IR de 20% e limites de perda.

Divisão do trabalho:
1. Cada ESTRATÉGIA gera "candidatos": entradas possíveis (ativo, barra de entrada, stop, alvo),
   usando só barras JÁ FECHADAS. A saída de cada candidato é resolvida aqui, por `resolver_saidas`,
   igual para todas as estratégias.
2. A CARTEIRA (`simular`) percorre os candidatos em ordem de horário e aplica as regras do pote:
   risco por operação, posições ao mesmo tempo, entradas por dia, stop diário, teto de perda mensal,
   custos e imposto.

Convenções:
- Preços em reais do MT5 (ajustados). O preço NEGOCIADO = preço x fator_bruto (custos e lotes).
- Entrada na ABERTURA da barra seguinte ao sinal. Saída: stop, alvo ou zeragem (barra que começa
  `zerar_antes_min` minutos antes do fim do pregão), o que vier primeiro.
- Na mesma barra, se o stop e o alvo forem atingidos, conta o STOP (hipótese conservadora).
- Abertura que pula o stop (gap) sai no preço da abertura, não no stop.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

COLUNAS_CANDIDATO = ["ativo", "dia", "estrategia", "lado", "i_entrada", "stop", "alvo", "pontuacao"]


@dataclass
class ParametrosDT:
    pote: float = 500.0                 # capital separado para o day trade (R$)
    risco_pct: float = 2.0              # perda máxima planejada por operação, % do pote atual
    max_posicoes: int = 2               # posições abertas ao mesmo tempo
    max_entradas_dia: int = 4
    stop_diario_pct: float = 4.0        # perdeu isso no dia (% do pote): para até amanhã
    teto_perda_mes_pct: float = 10.0    # perdeu isso no mês (% do pote no início do mês): para até o mês seguinte
    emolumentos_pct: float = 0.023      # B3 day trade (negociação + liquidação), por ordem
    spread_pct: float = 0.05            # spread estimado (metade paga na entrada, metade na saída)
    extra_fracionario_pct: float = 0.05 # spread a mais no fracionário (menos de 100 ações), por ordem
    slippage_pct: float = 0.02          # escorregão por ordem a mercado (entrada, stop e zeragem)
    tick: float = 0.01                  # menor variação de preço (R$)
    ir_pct: float = 20.0                # imposto do day trade sobre o lucro do mês (sem isenção)
    permitir_vendido: bool = False      # vender antes de comprar (short): desligado até confirmar com a Rico


@dataclass
class ResultadoDT:
    operacoes: pd.DataFrame
    patrimonio: pd.Series               # pote ao fim de cada dia (depois do IR pago no mês)
    impostos: pd.DataFrame
    bloqueios: dict = field(default_factory=dict)   # quantas entradas cada regra barrou


def resolver_saidas(barras: pd.DataFrame, candidatos: pd.DataFrame, zerar_antes_min: int = 10) -> pd.DataFrame:
    """Para cada candidato, acha a saída (stop, alvo ou zeragem) olhando só as barras do mesmo dia.

    barras: as de UM ativo, com dia, minuto, abertura, maxima, minima, fechamento, fim_pregao, fator_bruto,
    em ordem de horário e com índice 0..n-1 (i_entrada aponta para esse índice).
    """
    if candidatos.empty:
        return candidatos.assign(preco_entrada=[], i_saida=[], preco_saida=[], motivo=[], fator_bruto=[],
                                 hora_entrada=[], hora_saida=[])
    ab, mx, mn, fe = (barras[c].to_numpy(float) for c in ["abertura", "maxima", "minima", "fechamento"])
    dia = barras["dia"].to_numpy()
    minuto = barras["minuto"].to_numpy()
    fim = barras["fim_pregao"].to_numpy()
    fator = barras["fator_bruto"].to_numpy(float)
    tempo = barras["time"].to_numpy() if "time" in barras else None
    n = len(barras)
    saidas = []
    for c in candidatos.itertuples(index=False):
        i = int(c.i_entrada)
        lado = int(c.lado)
        entrada = ab[i]
        stop, alvo = float(c.stop), float(c.alvo) if c.alvo == c.alvo and c.alvo is not None else np.nan
        limite_zerar = fim[i] - zerar_antes_min
        j, preco, motivo = i, fe[i], "zeragem"
        while True:
            # stop: se a barra abre além do stop, sai na abertura (gap)
            if lado == 1:
                if j > i and ab[j] <= stop:
                    preco, motivo = ab[j], "stop"; break
                if mn[j] <= stop:
                    preco, motivo = stop, "stop"; break
                if alvo == alvo and j > i and ab[j] >= alvo:
                    preco, motivo = ab[j], "alvo"; break
                if alvo == alvo and mx[j] >= alvo:
                    preco, motivo = alvo, "alvo"; break
            else:
                if j > i and ab[j] >= stop:
                    preco, motivo = ab[j], "stop"; break
                if mx[j] >= stop:
                    preco, motivo = stop, "stop"; break
                if alvo == alvo and j > i and ab[j] <= alvo:
                    preco, motivo = ab[j], "alvo"; break
                if alvo == alvo and mn[j] <= alvo:
                    preco, motivo = alvo, "alvo"; break
            prox = j + 1
            if prox >= n or dia[prox] != dia[i] or minuto[prox] > limite_zerar:
                preco, motivo = fe[j], "zeragem"; break       # zera no fechamento da última barra permitida
            j = prox
        saidas.append((entrada, j, preco, motivo, fator[i],
                       tempo[i] if tempo is not None else minuto[i], tempo[j] if tempo is not None else minuto[j]))
    s = pd.DataFrame(saidas, columns=["preco_entrada", "i_saida", "preco_saida", "motivo", "fator_bruto",
                                      "hora_entrada", "hora_saida"], index=candidatos.index)
    return pd.concat([candidatos, s], axis=1)


def _custo_ordem(valor_bruto: float, preco_bruto: float, qtd: int, p: ParametrosDT, a_mercado: bool) -> float:
    """Custo (R$) de uma ordem: emolumentos + metade do spread (mín. meio tick) + slippage + fracionário."""
    meio_spread = max(p.spread_pct / 100 * preco_bruto / 2, p.tick / 2) * qtd
    custo = valor_bruto * p.emolumentos_pct / 100 + meio_spread
    if a_mercado:
        custo += valor_bruto * p.slippage_pct / 100
    if qtd % 100:
        custo += (qtd % 100) * preco_bruto * p.extra_fracionario_pct / 100
    return custo


def simular(trades: pd.DataFrame, p: ParametrosDT | None = None) -> ResultadoDT:
    """trades: candidatos já com saída resolvida (resolver_saidas), de todos os ativos e estratégias.

    Escolha entre candidatos no mesmo horário: maior pontuação primeiro.
    """
    p = p or ParametrosDT()
    cols = ["ativo", "dia", "estrategia", "lado", "qtd", "hora_entrada", "hora_saida", "preco_entrada_bruto",
            "preco_saida_bruto", "motivo", "bruto", "custos", "resultado", "pote_antes"]
    bloqueios = {"posicoes": 0, "entradas_dia": 0, "stop_diario": 0, "teto_mes": 0, "tamanho": 0, "vendido": 0}
    if trades.empty:
        return ResultadoDT(pd.DataFrame(columns=cols), pd.Series(dtype=float), pd.DataFrame(), bloqueios)

    t = trades.sort_values(["hora_entrada", "pontuacao"], ascending=[True, False]).reset_index(drop=True)
    pote = p.pote
    abertas: list[dict] = []              # posições abertas: hora_saida, resultado, valor
    ops: list[dict] = []
    fim_dia: dict = {}
    impostos: list[dict] = []
    dia_atual = mes_atual = None
    perda_dia = 0.0
    pote_inicio_dia = pote
    entradas_dia = 0
    pote_inicio_mes = pote
    lucro_mes = 0.0
    prejuizo_acumulado = 0.0

    def fechar_ate(hora):
        nonlocal pote, perda_dia, lucro_mes
        # a saída acontece DENTRO da barra que começa em hora_saida: só libera a vaga e o dinheiro
        # para entradas em barras posteriores (nunca na abertura dessa mesma barra)
        for pos in sorted([x for x in abertas if x["hora_saida"] < hora], key=lambda x: x["hora_saida"]):
            abertas.remove(pos)
            pote += pos["resultado"]
            lucro_mes += pos["resultado"]
            if pos["resultado"] < 0:
                perda_dia += -pos["resultado"]

    def fechar_mes():
        nonlocal pote, lucro_mes, prejuizo_acumulado
        base = lucro_mes - prejuizo_acumulado
        imposto = 0.0
        if lucro_mes < 0:
            prejuizo_acumulado += -lucro_mes
        elif base > 0:
            imposto = base * p.ir_pct / 100
            prejuizo_acumulado = 0.0
        else:
            prejuizo_acumulado -= lucro_mes
        pote -= imposto
        impostos.append({"mes": str(mes_atual), "resultado": round(lucro_mes, 2), "imposto": round(imposto, 2),
                         "prejuizo_a_compensar": round(prejuizo_acumulado, 2)})
        lucro_mes = 0.0

    for c in t.itertuples(index=False):
        dia = pd.Timestamp(c.dia)
        mes = dia.to_period("M")
        if dia != dia_atual:
            fechar_ate(pd.Timestamp.max)                 # day trade: tudo fecha no mesmo dia
            if dia_atual is not None:
                fim_dia[dia_atual] = pote
            if mes != mes_atual:
                if mes_atual is not None:
                    fechar_mes()
                    fim_dia[dia_atual] = pote
                mes_atual, pote_inicio_mes = mes, pote
            dia_atual, perda_dia, entradas_dia, pote_inicio_dia = dia, 0.0, 0, pote
        fechar_ate(c.hora_entrada)
        if c.lado == -1 and not p.permitir_vendido:
            bloqueios["vendido"] += 1
            continue
        resultado_mes = pote - pote_inicio_mes
        if -resultado_mes >= pote_inicio_mes * p.teto_perda_mes_pct / 100:
            bloqueios["teto_mes"] += 1
            continue
        if perda_dia >= pote_inicio_dia * p.stop_diario_pct / 100:
            bloqueios["stop_diario"] += 1
            continue
        if entradas_dia >= p.max_entradas_dia:
            bloqueios["entradas_dia"] += 1
            continue
        if len(abertas) >= p.max_posicoes or any(x["ativo"] == c.ativo for x in abertas):
            bloqueios["posicoes"] += 1
            continue
        fator = float(c.fator_bruto)
        entrada_b = float(c.preco_entrada) * fator
        stop_b = float(c.stop) * fator
        distancia = abs(entrada_b - stop_b)
        livre = pote - sum(x["valor"] for x in abertas)
        if distancia <= 0 or entrada_b <= 0:
            bloqueios["tamanho"] += 1
            continue
        qtd = int(min(pote * p.risco_pct / 100 / distancia, livre / entrada_b))
        if qtd < 1:
            bloqueios["tamanho"] += 1
            continue
        saida_b = float(c.preco_saida) * fator
        bruto = (saida_b - entrada_b) * qtd * c.lado
        custos = (_custo_ordem(entrada_b * qtd, entrada_b, qtd, p, True)
                  + _custo_ordem(saida_b * qtd, saida_b, qtd, p, c.motivo != "alvo"))
        res = bruto - custos
        abertas.append({"ativo": c.ativo, "hora_saida": c.hora_saida, "resultado": res, "valor": entrada_b * qtd})
        entradas_dia += 1
        ops.append({"ativo": c.ativo, "dia": dia, "estrategia": c.estrategia, "lado": c.lado, "qtd": qtd,
                    "hora_entrada": c.hora_entrada, "hora_saida": c.hora_saida,
                    "preco_entrada_bruto": round(entrada_b, 2), "preco_saida_bruto": round(saida_b, 2),
                    "motivo": c.motivo, "bruto": round(bruto, 2), "custos": round(custos, 2),
                    "resultado": round(res, 2), "pote_antes": round(pote, 2)})
    fechar_ate(pd.Timestamp.max)
    fim_dia[dia_atual] = pote
    fechar_mes()
    fim_dia[dia_atual] = pote
    pat = pd.Series(fim_dia).sort_index()
    return ResultadoDT(pd.DataFrame(ops, columns=cols), pat, pd.DataFrame(impostos), bloqueios)


def metricas(r: ResultadoDT, p: ParametrosDT | None = None) -> dict:
    """Números do relatório: lucro, profit factor, acerto, queda máxima, nº de operações."""
    p = p or ParametrosDT()
    op = r.operacoes
    if op.empty:
        return {"operacoes": 0, "lucro_liquido": 0.0, "profit_factor": float("nan"), "acerto_pct": float("nan"),
                "queda_max_pct": 0.0, "pote_final": p.pote, "imposto_total": 0.0, "custos_total": 0.0}
    ganhos, perdas = op.loc[op.resultado > 0, "resultado"].sum(), -op.loc[op.resultado < 0, "resultado"].sum()
    pat = pd.concat([pd.Series([p.pote]), r.patrimonio.reset_index(drop=True)])
    queda = float((1 - pat / pat.cummax()).max() * 100)
    imposto = float(r.impostos["imposto"].sum()) if len(r.impostos) else 0.0
    return {"operacoes": int(len(op)), "lucro_liquido": round(float(pat.iloc[-1] - p.pote), 2),
            "profit_factor": round(float(ganhos / perdas), 2) if perdas else float("inf"),
            "acerto_pct": round(float((op.resultado > 0).mean() * 100), 1),
            "queda_max_pct": round(queda, 1), "pote_final": round(float(pat.iloc[-1]), 2),
            "imposto_total": round(imposto, 2), "custos_total": round(float(op.custos.sum()), 2)}
