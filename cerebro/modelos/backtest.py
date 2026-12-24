"""Motor de backtest: simula a carteira dia a dia como se o robô operasse.

Regras da simulação (iguais às do robô real):
- A estratégia decide DEPOIS do fechamento do dia t; a ordem é executada na
  ABERTURA do dia t+1 (nunca no preço que gerou o sinal).
- Toda compra nasce com stop = entrada - k x ATR (volatilidade média).
- Tamanho: perda máxima no stop = risco_pct do capital; quantidade INTEIRA de
  ações (mercado fracionário); limite de % do capital por ordem; só com caixa.
- Saídas, nesta ordem de prioridade (conservador):
  1. abriu abaixo do stop (gap)  -> vende na abertura
  2. mínima tocou o stop          -> vende no stop
  3. máxima tocou o alvo          -> vende no alvo
  4. sinal de saída da estratégia -> vende na abertura seguinte
  5. passou do prazo máximo       -> vende no fechamento
- Papel sem nenhum preço por max_dias pregões seguidos (saiu da bolsa ou está suspenso): a posição é
  encerrada pelo último preço, conta como operação e libera a vaga. Se ele voltar a
  negociar antes disso, a operação segue normalmente.
- Preços ajustados por proventos (dividendo entra como retorno); a quantidade
  de ações é calculada com o preço bruto (o que se paga de verdade).
- Custos: corretagem, emolumentos e slippage em toda ordem; IR mensal de 15%
  sobre o lucro, com isenção para vendas de até R$ 20 mil no mês e
  compensação de prejuízos.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import yaml

from comum.config import PASTA_CONFIG


@dataclass
class Custos:
    corretagem_por_ordem: float = 0.0
    emolumentos_pct: float = 0.030
    slippage_pct: float = 0.10
    ir_swing_pct: float = 15.0
    isencao_vendas_mes: float = 20000.0
    custodia_mensal: float = 0.0

    @classmethod
    def do_arquivo(cls) -> "Custos":
        with open(PASTA_CONFIG / "custos.yaml", encoding="utf-8") as f:
            return cls(**yaml.safe_load(f))


@dataclass
class Parametros:
    capital: float = 1500.0
    risco_pct: float = 1.0               # perda máxima no stop, % do capital
    max_posicoes: int = 4
    max_entradas_dia: int | None = None  # novas compras por dia (None = sem limite)
    max_valor_ordem_pct: float = 40.0    # % do capital numa única ordem
    stop_atr: float = 2.0                # stop = entrada - stop_atr x ATR
    alvo_atr: float | None = None        # alvo = entrada + alvo_atr x ATR (None = sem alvo)
    max_dias: int = 20                   # prazo máximo da operação (pregões)
    aplicar_isencao: bool = True         # isenção de IR para vendas <= R$ 20 mil/mês
    rendimento_caixa: pd.Series | None = None  # taxa diária (decimal) do dinheiro parado, ex.: CDI
    custos: Custos = field(default_factory=Custos)


@dataclass
class Resultado:
    patrimonio: pd.Series                # valor da carteira em cada fechamento
    operacoes: pd.DataFrame              # uma linha por operação fechada
    impostos: pd.DataFrame               # IR pago por mês
    abertas: pd.DataFrame = field(default_factory=pd.DataFrame)  # posições ainda abertas no fim


def _tabela(mercado: pd.DataFrame, coluna: str) -> pd.DataFrame:
    return mercado.pivot(index="data", columns="ativo", values=coluna)


def simular(mercado: pd.DataFrame, sinais: pd.DataFrame, p: Parametros) -> Resultado:
    """mercado: data, ativo, abertura, maxima, minima, fechamento (ajustados),
    fator (ajustado = bruto x fator), atr (ajustado, conhecido no fechamento).

    especial (opcional): True no pregão em que o papel está na lista separada da B3
    (recuperação judicial etc.): o preço vale para quem já tem, mas não se compra.

    sinais: data, ativo, entrar (bool), sair (bool), pontuacao (maior = melhor).
    Um sinal na data t vira ordem na abertura de t+1.
    """
    c = p.custos
    datas = pd.DatetimeIndex(sorted(mercado["data"].unique()))
    ativos = sorted(mercado["ativo"].unique())
    col = {a: i for i, a in enumerate(ativos)}
    tab = {k: _tabela(mercado, k).reindex(index=datas, columns=ativos).to_numpy(float)
           for k in ["abertura", "maxima", "minima", "fechamento", "fator", "atr"]}
    ab, mx, mn, fe, fat, atr = (tab[k] for k in ["abertura", "maxima", "minima", "fechamento", "fator", "atr"])

    lista = (_tabela(mercado, "especial").reindex(index=datas, columns=ativos).eq(True).to_numpy()
             if "especial" in mercado else np.zeros(ab.shape, dtype=bool))

    pos_data = {d: i for i, d in enumerate(datas)}
    entradas_por_dia: dict[int, list] = {}
    saidas_por_dia: dict[int, set] = {}
    s = sinais[sinais["data"].isin(pos_data)]
    for (d, g) in s[s["entrar"].astype(bool)].groupby("data"):
        g = g.sort_values("pontuacao", ascending=False)
        entradas_por_dia[pos_data[d]] = [a for a in g["ativo"] if a in col]
    for (d, g) in s[s["sair"].astype(bool)].groupby("data"):
        saidas_por_dia[pos_data[d]] = set(g["ativo"])

    slip = c.slippage_pct / 100
    emol = c.emolumentos_pct / 100
    caixa = p.capital
    posicoes: dict[str, dict] = {}
    operacoes, patrimonio = [], np.empty(len(datas))
    vendas_mes: dict[str, float] = {}
    lucro_mes: dict[str, float] = {}
    impostos: list[dict] = []
    prejuizo_acumulado = 0.0

    def vender(a: str, pos: dict, preco_adj: float, i: int, motivo: str) -> None:
        nonlocal caixa
        valor = pos["qtd"] * pos["preco_bruto"] * (preco_adj / pos["entrada_adj"])
        custo = valor * emol + c.corretagem_por_ordem
        caixa += valor - custo
        resultado = valor - custo - pos["custo_total"]
        mes = datas[i].strftime("%Y-%m")
        vendas_mes[mes] = vendas_mes.get(mes, 0.0) + valor
        lucro_mes[mes] = lucro_mes.get(mes, 0.0) + resultado
        operacoes.append({"ativo": a, "entrada": datas[pos["i"]], "saida": datas[i],
                          "qtd": pos["qtd"], "preco_entrada": pos["preco_bruto"],
                          "valor_entrada": pos["custo_total"], "valor_saida": valor - custo,
                          "resultado": resultado, "retorno_pct": 100 * resultado / pos["custo_total"],
                          "dias": i - pos["i"], "motivo": motivo})
        del posicoes[a]

    def valor_carteira(i: int) -> float:
        total = caixa
        for a, pos in posicoes.items():
            preco = fe[i, col[a]]
            if np.isnan(preco):
                preco = pos["ultimo_adj"]
            pos["ultimo_adj"] = preco
            total += pos["qtd"] * pos["preco_bruto"] * (preco / pos["entrada_adj"])
        return total

    rende = (p.rendimento_caixa.reindex(datas).fillna(0.0).to_numpy(float)
             if p.rendimento_caixa is not None else np.zeros(len(datas)))

    for i in range(len(datas)):
        if i > 0 and caixa > 0:
            caixa *= 1 + rende[i]                 # dinheiro parado rende (ex.: CDB/Tesouro Selic)
        # 1) ordens na abertura, decididas no fechamento anterior
        if i > 0:
            for a in list(saidas_por_dia.get(i - 1, ())):
                if a in posicoes and not np.isnan(ab[i, col[a]]):
                    vender(a, posicoes[a], ab[i, col[a]] * (1 - slip), i, "sinal")
            patrimonio_ref = patrimonio[i - 1]
            compras_hoje = 0
            for a in entradas_por_dia.get(i - 1, []):
                if len(posicoes) >= p.max_posicoes or (p.max_entradas_dia and compras_hoje >= p.max_entradas_dia):
                    break
                j = col[a]
                if lista[i, j]:
                    continue
                if a in posicoes or np.isnan(ab[i, j]) or np.isnan(atr[i - 1, j]) or atr[i - 1, j] <= 0:
                    continue
                entrada_adj = ab[i, j] * (1 + slip)
                stop_adj = entrada_adj - p.stop_atr * atr[i - 1, j]
                if stop_adj <= 0:
                    continue
                preco_bruto = entrada_adj / fat[i, j]
                risco_acao = (entrada_adj - stop_adj) / fat[i, j]
                qtd = math.floor(patrimonio_ref * p.risco_pct / 100 / risco_acao)
                limite_valor = min(patrimonio_ref * p.max_valor_ordem_pct / 100, caixa - c.corretagem_por_ordem)
                qtd = min(qtd, math.floor(limite_valor / (preco_bruto * (1 + emol))))
                if qtd < 1:
                    continue
                valor = qtd * preco_bruto
                custo_total = valor * (1 + emol) + c.corretagem_por_ordem
                caixa -= custo_total
                compras_hoje += 1
                posicoes[a] = {"i": i, "qtd": qtd, "entrada_adj": entrada_adj, "preco_bruto": preco_bruto,
                               "stop": stop_adj, "custo_total": custo_total, "ultimo_adj": entrada_adj, "sem_preco": 0,
                               "alvo": entrada_adj + p.alvo_atr * atr[i - 1, j] if p.alvo_atr else None}

        # 2) stops, alvos e prazo durante o dia
        for a in list(posicoes):
            pos, j = posicoes[a], col[a]
            if np.isnan(ab[i, j]):
                pos["sem_preco"] += 1
                if pos["sem_preco"] >= p.max_dias:
                    vender(a, pos, pos["ultimo_adj"], i, "sem preço na bolsa")
                continue
            pos["sem_preco"] = 0
            if pos["i"] < i and ab[i, j] <= pos["stop"]:
                vender(a, pos, ab[i, j] * (1 - slip), i, "gap no stop")
            elif mn[i, j] <= pos["stop"]:
                vender(a, pos, pos["stop"] * (1 - slip), i, "stop")
            elif pos["alvo"] is not None and mx[i, j] >= pos["alvo"]:
                vender(a, pos, max(pos["alvo"], ab[i, j]), i, "alvo")
            elif i - pos["i"] >= p.max_dias:
                vender(a, pos, fe[i, j] * (1 - slip), i, "prazo")

        # 3) fim do mês: custódia e IR (pagos com o caixa, com compensação de prejuízo)
        mes = datas[i].strftime("%Y-%m")
        if i == len(datas) - 1 or datas[i + 1].strftime("%Y-%m") != mes:
            caixa -= c.custodia_mensal
            if mes in lucro_mes:
                lucro = lucro_mes[mes]
                isento = p.aplicar_isencao and vendas_mes[mes] <= c.isencao_vendas_mes
                ir = 0.0
                if lucro < 0:
                    prejuizo_acumulado += -lucro
                elif not isento:
                    base = max(0.0, lucro - prejuizo_acumulado)
                    prejuizo_acumulado = max(0.0, prejuizo_acumulado - lucro)
                    ir = base * c.ir_swing_pct / 100
                caixa -= ir
                impostos.append({"mes": mes, "vendas": round(vendas_mes[mes], 2), "lucro": round(lucro, 2),
                                 "isento": isento, "ir": round(ir, 2)})
        patrimonio[i] = valor_carteira(i)

    abertas = pd.DataFrame([{"ativo": a, "entrada": datas[pos["i"]], "qtd": pos["qtd"],
                             "preco_entrada": pos["preco_bruto"], "stop": pos["stop"] / fat[pos["i"], col[a]],
                             "alvo": pos["alvo"] / fat[pos["i"], col[a]] if pos["alvo"] else None,
                             "valor_atual": pos["qtd"] * pos["preco_bruto"] * (pos["ultimo_adj"] / pos["entrada_adj"]),
                             "dias": len(datas) - 1 - pos["i"]} for a, pos in posicoes.items()])
    return Resultado(patrimonio=pd.Series(patrimonio, index=datas),
                     operacoes=pd.DataFrame(operacoes), impostos=pd.DataFrame(impostos), abertas=abertas)


def metricas(r: Resultado, capital: float) -> dict:
    op, pat = r.operacoes, r.patrimonio
    ganhos = op.loc[op["resultado"] > 0, "resultado"].sum() if len(op) else 0.0
    perdas = -op.loc[op["resultado"] < 0, "resultado"].sum() if len(op) else 0.0
    anos = max((pat.index[-1] - pat.index[0]).days / 365.25, 1e-9)
    final = float(pat.iloc[-1])
    queda = (pat / pat.cummax() - 1).min()
    return {
        "capital_final": round(final, 2),
        "lucro_liquido": round(final - capital, 2),
        "retorno_total_pct": round(100 * (final / capital - 1), 1),
        "retorno_anual_pct": round(100 * ((final / capital) ** (1 / anos) - 1), 1),
        "operacoes": int(len(op)),
        "taxa_acerto_pct": round(100 * float((op["resultado"] > 0).mean()), 1) if len(op) else 0.0,
        "profit_factor": round(ganhos / perdas, 2) if perdas > 0 else float("inf") if ganhos > 0 else 0.0,
        "drawdown_max_pct": round(100 * float(-queda), 1),
        "ganho_medio": round(float(op.loc[op["resultado"] > 0, "resultado"].mean()), 2) if (op["resultado"] > 0).any() else 0.0,
        "perda_media": round(float(op.loc[op["resultado"] < 0, "resultado"].mean()), 2) if (op["resultado"] < 0).any() else 0.0,
        "dias_medios": round(float(op["dias"].mean()), 1) if len(op) else 0.0,
        "ir_pago": round(float(r.impostos["ir"].sum()), 2) if len(r.impostos) else 0.0,
    }
