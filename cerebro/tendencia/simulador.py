"""Simulador da estratégia de tendência (rompimento de canal), diário.

Regras (fixadas antes de ver o resultado, sem otimizar):
- **Entrada** comprada quando o fechamento passa da máxima dos últimos `entrada` dias;
  vendida (só futuros) quando cai abaixo da mínima.
- **Saída** quando o fechamento rompe o canal contrário de `saida` dias, ou no stop.
- **Stop** a `stop_vol` x oscilação média (média de 20 dias da variação absoluta diária).
  Como só temos o fechamento, o stop é conferido no fechamento e a saída sai no preço do
  dia. ATENÇÃO: isso NÃO é conservador — com stop intradiário (na corretora) o resultado
  real tende a ser pior (teste no período 2021–2026: PF 1,75 → 1,28).
- O sinal é calculado no fechamento do dia t e executado no fechamento do dia t+1
  (sem usar informação do futuro).
- **Tamanho** pela volatilidade: perda no stop = `risco_pct` do capital. ETFs: no máximo
  `max_ativo_pct` do capital por ativo e sem usar mais dinheiro do que há em caixa.
- Custos: taxas da B3 + slippage por lado; nos futuros, cada troca de contrato custa uma
  ida e volta. Dinheiro parado rende CDI (nos futuros, o capital todo fica em garantia
  rendendo CDI). IR de 15% sobre o lucro do mês, compensando prejuízos anteriores.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from cerebro.tendencia.dados import Ativo


@dataclass
class Regras:
    capital: float = 1000.0
    risco_pct: float = 1.5
    entrada: int = 50
    saida: int = 20
    stop_vol: float = 3.0
    janela_vol: int = 20
    max_ativo_pct: float = 25.0       # ETFs: valor máximo por ativo (% do capital)
    max_alavancagem: float = 3.0      # futuros: soma do valor dos contratos / capital
    vendido: bool = False             # permite posição vendida (futuros)
    fracionario: bool = True          # ETFs: compra de 1 em 1 cota
    taxa_b3_pct: float = 0.030        # ETFs, por lado
    slippage_pct: float = 0.05        # ETFs, por lado
    ir_pct: float = 15.0


@dataclass
class Posicao:
    ativo: str
    lado: int            # +1 comprado, -1 vendido
    qtd: int
    entrada_data: pd.Timestamp
    preco_entrada: float
    stop: float
    custos: float = 0.0
    resultado: float = 0.0   # acumulado dia a dia (R$, antes de custos)
    dias: int = 0


@dataclass
class Resultado:
    patrimonio: pd.Series
    operacoes: pd.DataFrame
    ir_pago: float
    regras: Regras
    extra: dict = field(default_factory=dict)


def _custo_lado(at: Ativo, r: Regras, qtd: int, valor_unit: float) -> float:
    if at.tipo == "etf":
        return qtd * valor_unit * (r.taxa_b3_pct + r.slippage_pct) / 100
    return qtd * (at.taxa_b3 + at.tick * at.multiplicador)


def simular(precos: pd.DataFrame, valor_unit: pd.DataFrame, ativos: dict[str, Ativo],
            cdi: pd.Series, r: Regras, inicio: str = "2010-01-01", fim: str | None = None) -> Resultado:
    """precos: série usada nos sinais (e cujo retorno dá o resultado);
    valor_unit: valor de 1 unidade em R$ (cota do ETF ou 1 contrato do futuro)."""
    nomes = [n for n in precos.columns if n in ativos]
    px = precos[nomes]
    vol = px.diff().abs().rolling(r.janela_vol).mean()
    maxe = px.shift(1).rolling(r.entrada).max()
    mine = px.shift(1).rolling(r.entrada).min()
    maxs = px.shift(1).rolling(r.saida).max()
    mins = px.shift(1).rolling(r.saida).min()
    ret = px.pct_change()
    vu_ontem = valor_unit.shift(1)

    datas = px.index[(px.index >= pd.Timestamp(inicio)) & ((fim is None) | (px.index <= pd.Timestamp(fim or "2100")))]
    so_etf = all(ativos[n].tipo == "etf" for n in nomes)
    caixa = r.capital            # ETFs: dinheiro fora das cotas. Futuros: o capital todo
    posicoes: dict[str, Posicao] = {}
    pendentes: dict[str, int] = {}   # sinais do dia anterior: +1 compra, -1 venda, 0 sair
    ops, pat = [], {}
    lucro_mes, prejuizo_acum, ir_total = 0.0, 0.0, 0.0
    mes_atual = None

    def patrimonio(d) -> float:
        if so_etf:
            return caixa + sum(p.qtd * valor_unit.at[d, p.ativo] for p in posicoes.values())
        return caixa + sum(p.resultado - p.custos for p in posicoes.values())

    def fechar(p: Posicao, d, motivo: str):
        nonlocal caixa, lucro_mes
        v = valor_unit.at[d, p.ativo]
        c = _custo_lado(ativos[p.ativo], r, p.qtd, v)
        p.custos += c
        liquido = p.resultado - p.custos
        if so_etf:
            caixa += p.qtd * v - c
        else:
            caixa += liquido
        lucro_mes += liquido
        ops.append({"ativo": p.ativo, "lado": "compra" if p.lado > 0 else "venda", "qtd": p.qtd,
                    "entrada": p.entrada_data, "saida": d, "dias": p.dias, "motivo": motivo,
                    "resultado": liquido, "custos": p.custos})
        del posicoes[p.ativo]

    def apurar_ir():
        """IR de 15% sobre o lucro do mês, abatendo o prejuízo acumulado de meses anteriores."""
        nonlocal caixa, lucro_mes, prejuizo_acum, ir_total
        base = lucro_mes - prejuizo_acum
        if lucro_mes < 0:
            prejuizo_acum += -lucro_mes
        elif base > 0:
            imposto = base * r.ir_pct / 100
            caixa -= imposto
            ir_total += imposto
            prejuizo_acum = 0.0
        else:
            prejuizo_acum -= lucro_mes
        lucro_mes = 0.0

    for i, d in enumerate(datas):
        # 0) IR do mês anterior (pago no mês seguinte; aqui, na virada)
        if mes_atual is not None and d.month != mes_atual:
            apurar_ir()
        mes_atual = d.month

        # 1) rendimento do dinheiro parado (CDI do dia)
        taxa = cdi.get(d, 0.0)
        if so_etf:
            caixa += max(caixa, 0) * taxa
        else:
            caixa += max(caixa, 0) * taxa

        # 2) resultado do dia das posições abertas (antes de executar ordens de hoje)
        for p in list(posicoes.values()):
            rt = ret.at[d, p.ativo]
            if not np.isnan(rt):
                if so_etf:
                    v_ontem = valor_unit.at[d, p.ativo] / (1 + rt)
                    p.resultado += p.qtd * (valor_unit.at[d, p.ativo] - v_ontem)
                else:
                    # ajuste do dia = valor do contrato de ONTEM x variação de hoje. (Antes usava o
                    # valor de hoje, o que dava um ganho extra de ~rt² por dia a quem estava comprado:
                    # muito grande no bitcoin.)
                    v_ontem = vu_ontem.at[d, p.ativo]
                    if np.isnan(v_ontem):
                        v_ontem = valor_unit.at[d, p.ativo]
                    p.resultado += p.lado * p.qtd * v_ontem * rt
            p.dias += 1
            at = ativos[p.ativo]
            if at.rolagem_dias and p.dias % at.rolagem_dias == 0:
                c = 2 * _custo_lado(at, r, p.qtd, valor_unit.at[d, p.ativo])
                p.custos += c
                if so_etf:
                    caixa -= c

        # 3) executa os sinais de ontem no fechamento de hoje
        for nome, sinal in pendentes.items():
            p = posicoes.get(nome)
            if sinal == 0:
                if p:
                    fechar(p, d, "canal de saída")
                continue
            if p is not None:
                continue
            at, preco, v = ativos[nome], px.at[d, nome], valor_unit.at[d, nome]
            vv = vol.at[d, nome]
            if any(np.isnan(x) for x in (preco, v, vv)) or vv <= 0:
                continue
            perda_unid = r.stop_vol * vv / preco * v          # R$ perdidos por unidade no stop
            pat_hoje = patrimonio(d)
            qtd = math.floor(pat_hoje * r.risco_pct / 100 / perda_unid)
            if at.tipo == "etf":
                lim = math.floor(pat_hoje * r.max_ativo_pct / 100 / v)
                lim_caixa = math.floor(caixa / (v * (1 + (r.taxa_b3_pct + r.slippage_pct) / 100)))
                qtd = min(qtd, lim, lim_caixa)
                if not r.fracionario:
                    qtd = (qtd // 10) * 10 if v < 50 else qtd
            else:
                exposto = sum(q.qtd * valor_unit.at[d, q.ativo] for q in posicoes.values())
                qtd = min(qtd, math.floor((pat_hoje * r.max_alavancagem - exposto) / v))
            if qtd <= 0:
                continue
            c = _custo_lado(at, r, qtd, v)
            if at.tipo == "etf":
                caixa -= qtd * v + c
            posicoes[nome] = Posicao(nome, sinal, qtd, d, preco, preco - sinal * r.stop_vol * vv, custos=c)
        pendentes = {}

        # 4) stop conferido no fechamento: sai hoje mesmo, no preço do fechamento
        for p in list(posicoes.values()):
            preco = px.at[d, p.ativo]
            if p.entrada_data != d and ((p.lado > 0 and preco <= p.stop) or (p.lado < 0 and preco >= p.stop)):
                fechar(p, d, "stop")

        # 5) sinais de hoje (para executar amanhã)
        for nome in nomes:
            preco = px.at[d, nome]
            if np.isnan(preco) or np.isnan(maxe.at[d, nome]):
                continue
            p = posicoes.get(nome)
            if p is None:
                if preco > maxe.at[d, nome]:
                    pendentes[nome] = 1
                elif r.vendido and ativos[nome].tipo == "futuro" and preco < mine.at[d, nome]:
                    pendentes[nome] = -1
            elif (p.lado > 0 and preco < mins.at[d, nome]) or (p.lado < 0 and preco > maxs.at[d, nome]):
                pendentes[nome] = 0

        pat[d] = patrimonio(d)

    # fecha o que sobrou no último dia (só para o relatório)
    if len(datas):
        for p in list(posicoes.values()):
            fechar(p, datas[-1], "fim do teste")
        # IR do último mês (antes ficava de fora, inflando o patrimônio final)
        apurar_ir()
        pat[datas[-1]] = patrimonio(datas[-1])
    return Resultado(pd.Series(pat, dtype=float), pd.DataFrame(ops), ir_total, r)


def metricas(res: Resultado, cdi: pd.Series | None = None) -> dict:
    p = res.patrimonio
    if p.empty:
        return {}
    ops = res.operacoes
    anos = max((p.index[-1] - p.index[0]).days / 365.25, 1e-9)
    ganho = ops.loc[ops.resultado > 0, "resultado"].sum() if len(ops) else 0.0
    perda = -ops.loc[ops.resultado < 0, "resultado"].sum() if len(ops) else 0.0
    mensal = p.resample("ME").last().pct_change().dropna()
    seq = mx = 0
    for v in mensal:
        seq = seq + 1 if v < 0 else 0
        mx = max(mx, seq)
    queda = (p / p.cummax() - 1).min()
    out = {
        "capital_inicial": round(res.regras.capital, 2),
        "capital_final": round(p.iloc[-1], 2),
        "lucro_liquido": round(p.iloc[-1] - res.regras.capital, 2),
        "retorno_anual_pct": round(100 * ((p.iloc[-1] / res.regras.capital) ** (1 / anos) - 1), 1),
        "queda_max_pct": round(100 * queda, 1),
        "operacoes": int(len(ops)),
        "acerto_pct": round(100 * (ops.resultado > 0).mean(), 1) if len(ops) else 0.0,
        "profit_factor": round(ganho / perda, 2) if perda > 0 else float("inf"),
        "meses_negativos_seguidos": int(mx),
        "ir_pago": round(res.ir_pago, 2),
    }
    if cdi is not None:
        c = cdi.reindex(p.index).fillna(0)
        out["cdi_anual_pct"] = round(100 * ((1 + c).prod() ** (1 / anos) - 1), 1)
    return out
