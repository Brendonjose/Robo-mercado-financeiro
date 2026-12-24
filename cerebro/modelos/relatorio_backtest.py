"""Relatório comparativo da Fase 3 (backtest swing), em HTML para leigo.

Uso:
    python -m cerebro.modelos.relatorio_backtest            # gera o arquivo
    python -m cerebro.modelos.relatorio_backtest --enviar   # gera e manda no Telegram

Roda as 4 estratégias de 2018 até hoje (fora da amostra), compara com Ibovespa
e CDI, testa custos dobrados e IR sem isenção e dá o veredito pelos critérios
mínimos do briefing (PF >= 1,2; queda máxima <= 15%; >= 100 operações).
"""

from __future__ import annotations

import argparse
import html
import logging
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from cerebro.dados import precos  # noqa: E402
from cerebro.dados import variaveis as V  # noqa: E402
from cerebro.dados.relatorio_qualidade import CSS, _cartao, _estilo, _png, _tabela  # noqa: E402
from cerebro.modelos import estrategias as E  # noqa: E402
from cerebro.modelos import ml  # noqa: E402
from cerebro.modelos.backtest import Custos, metricas, simular  # noqa: E402
from comum import avisos  # noqa: E402
from comum.config import RAIZ, carregar_env  # noqa: E402
from comum.logs import configurar_logs  # noqa: E402

log = logging.getLogger(__name__)

PASTA_RELATORIOS = RAIZ / "data" / "relatorios"
INICIO_TESTE = 2018
FIM_DESENVOLVIMENTO = 2023      # 2024 em diante = "cofre", não usado para ajustar nada
CRITERIOS = {"profit_factor": 1.2, "drawdown_max_pct": 15.0, "operacoes": 100}
CAPITAL = 750.0
RISCO_PCT = 1.5
MAX_VALOR_ORDEM_PCT = 25.0      # no máximo 25% do capital numa ação (protege de gaps como o de 26/10/2026)
QUANTIL = 0.99                  # ML: compra só os 1% mais confiantes (régua calculada no treino)
RETREINO_MESES = 3              # retreino trimestral (decidido 09/12/2026)
# paleta categórica validada (daltonismo); contraste baixo -> rótulos diretos + tabelas
CORES = {"Cruzamento de médias": "#257de0", "IFR2": "#f47230",
         "Regressão logística": "#00b894", "LightGBM": "#f2a600"}
CINZA = "#8a8a8a"


# ---------- cálculo ----------

def _referencias(datas: pd.DatetimeIndex, capital: float) -> pd.DataFrame:
    ib = pd.read_parquet(V.PASTA_MACRO / "ibovespa.parquet").set_index("data")["ibovespa"]
    ib = ib.reindex(datas, method="ffill")
    cdi = pd.read_parquet(V.PASTA_MACRO / "cdi_diario.parquet").set_index("data")["valor"]
    cdi = (1 + cdi[cdi.index >= datas[0]] / 100).cumprod().reindex(datas, method="ffill").fillna(1.0)
    return pd.DataFrame({"Ibovespa": capital * ib / ib.iloc[0], "CDI": capital * cdi / cdi.iloc[0]})


def _por_ano(curva: pd.Series, capital: float) -> pd.Series:
    fim = curva.groupby(curva.index.year).last()
    inicio = fim.shift(1).fillna(capital)
    return (100 * (fim / inicio - 1)).round(1)


def _ajustar(p):
    """Regras de operação comuns a todas as estratégias (decididas em 08/12/2026)."""
    return replace(p, capital=CAPITAL, risco_pct=RISCO_PCT, max_valor_ordem_pct=MAX_VALOR_ORDEM_PCT,
                   rendimento_caixa=_cdi_diario())


def _cdi_diario() -> pd.Series:
    return pd.read_parquet(V.PASTA_MACRO / "cdi_diario.parquet").set_index("data")["valor"] / 100


def rodar() -> dict:
    log.info("calculando variáveis e rótulos")
    v = V.carregar_tudo()
    v = v[v["data"] >= f"{INICIO_TESTE - 9}-01-01"].reset_index(drop=True)
    rotulo = V.rotular(v, ml.STOP_ATR, ml.ALVO_ATR, ml.HORIZONTE)
    anos = range(INICIO_TESTE, date.today().year + 1)
    teste = v["data"] >= f"{INICIO_TESTE}-01-01"
    cofre = v["data"] > f"{FIM_DESENVOLVIMENTO}-12-31"
    lista = precos.carregar_lista_separada()
    mercado = E.com_lista_separada(E.mercado(v[teste]), lista)

    estrategias = {}
    s, p = E.cruzamento_medias(v)
    estrategias["Cruzamento de médias"] = (s, _ajustar(p), None)
    s, p = E.ifr2(v)
    estrategias["IFR2"] = (s, _ajustar(p), None)
    for nome, fabrica in [("Regressão logística", ml.regressao_logistica), ("LightGBM", ml.lightgbm)]:
        log.info("walk-forward %s", nome)
        prob, resumo = ml.walk_forward(v, rotulo, fabrica, anos, meses=RETREINO_MESES)
        s, p = ml.sinais_ml(v, prob, resumo, quantil=QUANTIL)
        estrategias[nome] = (s, _ajustar(p), (prob, resumo))

    saltos = v.loc[v["salto"], ["data", "ativo"]]
    res = {}
    for nome, (s, p, extra) in estrategias.items():
        s = s[s["data"] >= f"{INICIO_TESTE}-01-01"]
        base = simular(mercado, s, p)
        caro = simular(mercado, s, replace(p, custos=replace(p.custos, slippage_pct=2 * p.custos.slippage_pct)))
        sem_isencao = simular(mercado, s, replace(p, aplicar_isencao=False))
        sem_cdi = simular(mercado, s, replace(p, rendimento_caixa=None))
        desenv = simular(mercado[mercado["data"] <= f"{FIM_DESENVOLVIMENTO}-12-31"], s, p)
        no_cofre = simular(mercado[mercado["data"] > f"{FIM_DESENVOLVIMENTO}-12-31"], s[s["data"] > f"{FIM_DESENVOLVIMENTO}-12-31"], p)
        op = base.operacoes
        cruza = op.apply(lambda o: ((saltos["ativo"] == o["ativo"]) & (saltos["data"] > o["entrada"])
                                    & (saltos["data"] <= o["saida"])).any(), axis=1) if len(op) else pd.Series(dtype=bool)
        sens = {}
        if extra is not None:
            prob, resumo = extra
            for rotulo_regra, kw in [("1% mais confiantes (usada)", {"quantil": 0.99}),
                                     ("2% mais confiantes", {"quantil": 0.98}),
                                     ("3% mais confiantes", {"quantil": 0.97}),
                                     ("1,5× a taxa média", {"lift": 1.5}),
                                     ("2× a taxa média", {"lift": 2.0})]:
                s2, _ = ml.sinais_ml(v, prob, resumo, **kw)
                sens[rotulo_regra] = metricas(simular(mercado, s2[s2["data"] >= f"{INICIO_TESTE}-01-01"], p), p.capital)
        res[nome] = {"p": p, "base": base, "m": metricas(base, p.capital),
                     "m_caro": metricas(caro, p.capital), "m_sem_isencao": metricas(sem_isencao, p.capital),
                     "m_sem_cdi": metricas(sem_cdi, p.capital),
                     "m_desenv": metricas(desenv, p.capital), "m_cofre": metricas(no_cofre, p.capital),
                     "cruza_salto": int(cruza.sum()),
                     "resultado_cruza": float(op.loc[cruza, "resultado"].sum()) if len(op) else 0.0,
                     "sens": sens}
    datas = next(iter(res.values()))["base"].patrimonio.index
    datas_cofre = next(iter(res.values()))["base"].patrimonio.loc[f"{FIM_DESENVOLVIMENTO + 1}-01-01":].index
    return {"res": res, "ref": _referencias(datas, CAPITAL), "ref_cofre": _referencias(datas_cofre, CAPITAL),
            "custos": Custos.do_arquivo()}


def passa(m: dict) -> dict:
    return {"profit_factor": m["profit_factor"] >= CRITERIOS["profit_factor"],
            "drawdown_max_pct": m["drawdown_max_pct"] <= CRITERIOS["drawdown_max_pct"],
            "operacoes": m["operacoes"] >= CRITERIOS["operacoes"]}


# ---------- gráficos ----------

def _rotulos_finais(ax, finais: list[tuple[str, float, str]], gap: float) -> None:
    """Rótulos diretos no fim das linhas, afastados para não se sobreporem."""
    finais = sorted(finais, key=lambda x: x[1])
    pos = []
    for _, y, _ in finais:
        pos.append(max(y, pos[-1] + gap) if pos else y)
    x = ax.get_xlim()[1]
    for (nome, y, cor), yp in zip(finais, pos):
        ax.annotate(f"{nome}  R$ {y:,.0f}".replace(",", "."), (x, y), xytext=(x, yp),
                    textcoords="data", fontsize=8, color="#191919", va="center",
                    annotation_clip=False)


def grafico_curvas(r: dict) -> str:
    fig, ax = plt.subplots(figsize=(8, 4.2))
    finais = []
    for nome, dados in r["res"].items():
        c = dados["base"].patrimonio
        ax.plot(c.index, c.values, color=CORES[nome], linewidth=2, label=nome)
        finais.append((nome, c.iloc[-1], CORES[nome]))
    for nome, estilo in [("Ibovespa", "--"), ("CDI", ":")]:
        c = r["ref"][nome]
        ax.plot(c.index, c.values, color=CINZA, linewidth=1.6, linestyle=estilo, label=nome)
        finais.append((nome, c.iloc[-1], CINZA))
    ax.axhline(CAPITAL, color="#bbbbbb", linewidth=0.8)
    _estilo(ax, f"Quanto viraram R$ {CAPITAL:.0f} aplicados em jan/{INICIO_TESTE} (após custos e IR)")
    ax.margins(x=0)
    lim = ax.get_ylim()
    _rotulos_finais(ax, finais, gap=(lim[1] - lim[0]) * 0.045)
    ax.legend(loc="upper left", fontsize=8, frameon=False, ncol=2)
    fig.tight_layout()
    return _png(fig)


def grafico_quedas(r: dict) -> str:
    fig, eixos = plt.subplots(2, 2, figsize=(8, 4.4), sharex=True, sharey=True)
    for ax, (nome, dados) in zip(eixos.flat, r["res"].items()):
        c = dados["base"].patrimonio
        queda = 100 * (c / c.cummax() - 1)
        ax.fill_between(queda.index, queda.values, 0, color=CORES[nome], alpha=0.35, linewidth=0)
        ax.plot(queda.index, queda.values, color=CORES[nome], linewidth=1.2)
        ax.axhline(-CRITERIOS["drawdown_max_pct"], color="#191919", linewidth=0.8, linestyle="--")
        _estilo(ax, f"{nome}: pior {queda.min():.0f}%")
    eixos[0, 0].annotate("limite −15%", (eixos[0, 0].get_xlim()[0], -15), xytext=(2, 3),
                         textcoords="offset points", fontsize=7.5, color="#191919")
    fig.suptitle("Queda a partir do último pico (%)", x=0.02, ha="left", fontsize=11, fontweight="bold")
    fig.tight_layout()
    return _png(fig)


# ---------- HTML ----------

def _fmt(m: dict) -> dict:
    pf = m["profit_factor"]
    return {"Lucro líquido (R$)": f"{m['lucro_liquido']:,.0f}".replace(",", "."),
            "Retorno ao ano": f"{m['retorno_anual_pct']:.1f}%",
            "Operações": str(m["operacoes"]), "Taxa de acerto": f"{m['taxa_acerto_pct']:.0f}%",
            "Profit factor": "∞" if pf == float("inf") else f"{pf:.2f}",
            "Queda máxima": f"{m['drawdown_max_pct']:.0f}%",
            "Ganho médio (R$)": f"{m['ganho_medio']:.2f}", "Perda média (R$)": f"{m['perda_media']:.2f}",
            "Dias por operação": f"{m['dias_medios']:.0f}", "IR pago (R$)": f"{m['ir_pago']:.2f}"}


def gerar(r: dict, destino: Path | None = None) -> Path:
    res, ref = r["res"], r["ref"]
    hoje = date.today()
    capital = CAPITAL

    linhas = [{"Estratégia": n, **_fmt(d["m"])} for n, d in res.items()]
    for nome in ("Ibovespa", "CDI"):
        c = ref[nome]
        anos = (c.index[-1] - c.index[0]).days / 365.25
        queda = abs(100 * (c / c.cummax() - 1).min())
        linhas.append({"Estratégia": f"{nome} (referência)",
                       "Lucro líquido (R$)": f"{c.iloc[-1] - capital:,.0f}".replace(",", "."),
                       "Retorno ao ano": f"{100 * ((c.iloc[-1] / capital) ** (1 / anos) - 1):.1f}%",
                       "Queda máxima": f"{queda:.0f}%"})
    tabela_geral = pd.DataFrame(linhas).astype(object).fillna("—")

    veredito = []
    aprovadas = []
    for n, d in res.items():
        ok, ok_caro = passa(d["m"]), passa(d["m_caro"])
        tudo, robusto = all(ok.values()), all(ok_caro.values())
        ganha_cdi = d["m"]["capital_final"] > ref["CDI"].iloc[-1]
        vizinhas = [m for k, m in d["sens"].items() if k.startswith(("2%", "3%"))]
        estavel = all(m["profit_factor"] >= 1.1 for m in vizinhas) if vizinhas else None
        ok_cofre = d["m_cofre"]["profit_factor"] >= CRITERIOS["profit_factor"]
        d.update(passa=tudo and robusto, ganha_cdi=ganha_cdi, estavel=estavel, ok_cofre=ok_cofre)
        if tudo and robusto:
            aprovadas.append(n)
        veredito.append({"Estratégia": n,
                         "Profit factor ≥ 1,2": "✅" if ok["profit_factor"] else "❌",
                         "Queda máx. ≤ 15%": "✅" if ok["drawdown_max_pct"] else "❌",
                         "≥ 100 operações": "✅" if ok["operacoes"] else "❌",
                         "Resiste a custo dobrado?": "✅" if robusto else "❌",
                         "Estável se mudar a régua?": "—" if estavel is None else ("✅" if estavel else "⚠️"),
                         "Ganha do CDI?": "✅" if ganha_cdi else "❌",
                         "PF ≥ 1,2 no cofre?": "✅" if ok_cofre else "❌",
                         "Resultado": "PASSA" if tudo and robusto else ("Passa só no custo normal" if tudo else "NÃO PASSA")})
    veredito = pd.DataFrame(veredito)

    por_ano = pd.DataFrame({n: _por_ano(d["base"].patrimonio, capital) for n, d in res.items()})
    for nome in ("Ibovespa", "CDI"):
        por_ano[nome] = _por_ano(ref[nome], capital)
    por_ano.index.name = "Ano"
    por_ano = por_ano.map(lambda x: f"{x:+.1f}%").reset_index()

    sens = pd.DataFrame([{"Estratégia": n, "Cenário": cen,
                          "Lucro (R$)": f"{m['lucro_liquido']:,.0f}".replace(",", "."),
                          "Profit factor": f"{m['profit_factor']:.2f}", "Queda máx.": f"{m['drawdown_max_pct']:.0f}%",
                          "IR pago (R$)": f"{m['ir_pago']:.2f}"}
                         for n, d in res.items()
                         for cen, m in [("Normal", d["m"]), ("Slippage dobrado (0,20%)", d["m_caro"]),
                                        ("IR de 15% sem isenção", d["m_sem_isencao"]),
                                        ("Sem CDI no dinheiro parado", d["m_sem_cdi"])]])
    sens_ml = pd.DataFrame([{"Estratégia": n, "Régua de entrada": lift, "Operações": m["operacoes"],
                             "Profit factor": f"{m['profit_factor']:.2f}", "Queda máx.": f"{m['drawdown_max_pct']:.0f}%",
                             "Lucro (R$)": f"{m['lucro_liquido']:,.0f}".replace(",", ".")}
                            for n, d in res.items() for lift, m in d["sens"].items()])
    ref_cofre = r["ref_cofre"]
    periodos = []
    for n, d in res.items():
        for nome_per, m in [(f"Desenvolvimento {INICIO_TESTE}–{FIM_DESENVOLVIMENTO}", d["m_desenv"]),
                            (f"Cofre {FIM_DESENVOLVIMENTO + 1}–{ref.index[-1]:%Y}", d["m_cofre"])]:
            periodos.append({"Estratégia": n, "Período": nome_per, "Retorno total": f"{m['retorno_total_pct']:+.0f}%",
                             "Profit factor": f"{m['profit_factor']:.2f}", "Queda máx.": f"{m['drawdown_max_pct']:.0f}%",
                             "Operações": str(m["operacoes"])})
    for nome in ("CDI", "Ibovespa"):
        c = ref_cofre[nome]
        periodos.append({"Estratégia": f"{nome} (referência)", "Período": f"Cofre {FIM_DESENVOLVIMENTO + 1}–{ref.index[-1]:%Y}",
                         "Retorno total": f"{100 * (c.iloc[-1] / c.iloc[0] - 1):+.0f}%"})
    periodos = pd.DataFrame(periodos).astype(object).fillna("—")
    saltos = pd.DataFrame([{"Estratégia": n, "Operações que atravessaram salto suspeito": d["cruza_salto"],
                            "Resultado delas (R$)": f"{d['resultado_cruza']:.2f}"} for n, d in res.items()])
    motivos = pd.DataFrame({n: d["base"].operacoes["motivo"].value_counts() for n, d in res.items()}).fillna(0).astype(int)
    motivos.index.name = "Motivo da venda"
    motivos = motivos.reset_index()

    melhor = max(res, key=lambda n: res[n]["m"]["profit_factor"] if res[n]["m"]["operacoes"] >= 100 else 0)
    c = r["custos"]
    cdi_final = ref["CDI"].iloc[-1]
    if aprovadas:
        itens = []
        for n in aprovadas:
            d = res[n]
            alertas = []
            if d["estavel"] is False:
                alertas.append("o resultado muda muito se a régua de entrada mudar um pouco (sinal de fragilidade)")
            if not d["ganha_cdi"]:
                alertas.append(f"terminaria com R$ {d['m']['capital_final']:,.0f}, "
                               f"abaixo de deixar tudo no CDI (R$ {cdi_final:,.0f})".replace(",", "."))
            if not d["ok_cofre"]:
                alertas.append("não repetiu o resultado no cofre (anos nunca usados nos ajustes)")
            txt = f"<li><b>{html.escape(n)}</b> passa nos critérios mínimos do briefing, inclusive com custo dobrado."
            if alertas:
                txt += " <b>Porém:</b> " + "; ".join(alertas) + "."
            itens.append(txt + "</li>")
        conclusao = "<ul>" + "".join(itens) + "</ul>"
        conclusao += ("<p><b>Leitura honesta:</b> há sinal de vantagem nos dados, mas ela é pequena e incerta. O modelo compra principalmente ações que já "
                      "estão subindo com volatilidade moderada, e os sinais se acumulam nos dias de forte alta do mercado "
                      "depois de uma queda (ex.: abril/2020, agosto/2022, outubro/2026). As operações feitas com o Ibovespa "
                      "em queda foram poucas e, no total, perderam. Em vários anos o resultado fica perto do CDI, e ele é "
                      "sensível a detalhes da regra. A conta demo e o teste real pequeno servem justamente para confirmar "
                      "antes de aumentar o capital.</p>")
    else:
        conclusao = ("<p><b>Nenhuma estratégia passou em todos os critérios.</b> "
                     "Pelo briefing, nenhuma deveria ir para dinheiro real assim.</p>")

    partes = [f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Backtest swing — {hoje:%d/%m/%Y}</title>
<style>{CSS}</style></head><body>
<h1>Backtest de swing trade em ações</h1>
<p class="sub">Gerado em {hoje:%d/%m/%Y}. Período testado: jan/{INICIO_TESTE} a {ref.index[-1]:%m/%Y}, sempre fora da amostra.</p>
<div class="explica">
<b>O que é isto:</b> simulamos o robô operando no passado com as suas regras: capital de R$ {CAPITAL:.0f}, risco de {str(RISCO_PCT).replace(".", ",")}% por operação
(R$ {f'{CAPITAL * RISCO_PCT / 100:.2f}'.replace('.', ',')} no começo), stop em toda compra, quantidade inteira de ações, até {res[melhor]['p'].max_posicoes}
posições ao mesmo tempo, no máximo {MAX_VALOR_ORDEM_PCT:.0f}% do capital em cada ação, dinheiro parado rendendo CDI,
custos de {f"{c.emolumentos_pct:.2f}".replace(".", ",")}% de emolumentos e {f"{c.slippage_pct:.2f}".replace(".", ",")}% de slippage por ordem (corretagem e custódia zero, Rico),
e IR de {c.ir_swing_pct:.0f}% com a isenção de vendas até R$ {c.isencao_vendas_mes / 1000:.0f} mil no mês. A decisão é tomada depois do fechamento
e a ordem sai na abertura do dia seguinte. Os modelos de machine learning são treinados só com dados anteriores a cada ano
e retreinados a cada 3 meses (<i>walk-forward</i>).</div>
<h2>Conclusão</h2>{conclusao}
<div class="cartoes">"""]
    for n in res:
        m = res[n]["m"]
        partes.append(_cartao(n, f"R$ {m['capital_final']:,.0f}".replace(",", "."),
                              f"PF {m['profit_factor']:.2f} · queda máx. {m['drawdown_max_pct']:.0f}% · {m['operacoes']} op."))
    partes.append(f"""</div>
<h2>Veredito pelos critérios do briefing</h2>{_tabela(veredito)}
<p class="nota">"Resiste a custo dobrado" = continua passando com slippage de 0,20% por ordem (o dobro do normal).
"Estável se mudar a régua" = profit factor de pelo menos 1,1 comprando os 2% ou os 3% mais confiantes, em vez de 1% (só ML).
"Ganha do CDI" = termina acima de quem deixou tudo no CDI. "Cofre" = {FIM_DESENVOLVIMENTO + 1} em diante, anos que não foram
usados para escolher nenhuma regra.</p>
<h2>Desenvolvimento × cofre</h2>{_tabela(periodos)}
<p class="nota">As regras foram ajustadas olhando só {INICIO_TESTE}–{FIM_DESENVOLVIMENTO}. O cofre foi aberto uma única vez, no fim.
No cofre o capital recomeça em R$ {CAPITAL:.0f}. Duas réguas candidatas, empatadas no desenvolvimento, foram levadas ao cofre:
os 1% mais confiantes (usada) e 1,5× a taxa média; as duas passaram lá. Depois disso o motor foi corrigido (24/12/2026:
ação que sai da bolsa é encerrada pelo último preço, em vez de ficar presa na carteira) e o cofre foi recalculado, sem mudar nenhuma regra.</p>
<h2>Curva de capital</h2>
<img src="data:image/png;base64,{grafico_curvas(r)}" alt="Evolução do capital em cada estratégia, Ibovespa e CDI">
<h2>Resumo de cada estratégia</h2>{_tabela(tabela_geral)}
<h2>Ano a ano</h2>{_tabela(por_ano)}
<h2>Quedas (drawdown)</h2>
<img src="data:image/png;base64,{grafico_quedas(r)}" alt="Queda a partir do pico em cada estratégia">
<h2>E se os custos forem maiores? E o IR?</h2>{_tabela(sens)}
<p class="nota">Com capital pequeno, as vendas ficam abaixo de R$ 20 mil por mês e o IR de swing é isento. A linha "sem isenção"
mostra o que aconteceria com um capital maior.</p>
<h2>Sensibilidade dos modelos de ML</h2>{_tabela(sens_ml)}
<p class="nota">A régua usada (os 1% mais confiantes, calculada com os dados de treino de cada ano) foi escolhida olhando só
{INICIO_TESTE}–{FIM_DESENVOLVIMENTO}. Esta tabela mostra se o resultado depende muito dessa escolha: se mudar pouco, é bom sinal.</p>
<h2>Como as operações terminaram</h2>{_tabela(motivos)}
<h2>Cuidados com os dados</h2>{_tabela(saltos)}
<p class="nota">Saltos suspeitos são variações acima de 40% num dia, que podem ser erro de ajuste ou queda real. O universo de cada
mês são as 100 ações mais negociadas no mês anterior, incluindo as que depois saíram da bolsa (sem viés de sobrevivência).</p>
<h2>Como ler</h2>
<div class="explica">
<b>Profit factor:</b> soma dos ganhos ÷ soma das perdas. Acima de 1 ganha dinheiro; o critério pede pelo menos 1,2.<br>
<b>Queda máxima (drawdown):</b> a maior perda a partir de um pico de capital. É o "aperto no estômago" que você teria passado.<br>
<b>Taxa de acerto:</b> % de operações com lucro. Pode ser baixa e ainda assim ganhar, se os ganhos forem maiores que as perdas.<br>
<b>Fora da amostra:</b> resultado em anos que o modelo não viu no treino. É o único que vale.<br>
<b>Slippage:</b> diferença entre o preço esperado e o preço em que a ordem realmente sai.<br>
<b>Cruzamento de médias:</b> compra quando a média de 20 dias passa acima da de 50; vende quando volta para baixo.<br>
<b>IFR2:</b> compra ação em tendência de alta que caiu forte em 2 dias, esperando o repique.<br>
<b>Regressão logística e LightGBM:</b> modelos que estimam a chance de a ação subir 3 ATR antes de cair 2 ATR em até 10 pregões,
usando 15 variáveis (retornos, médias, IFR, volatilidade, volume e Ibovespa). ATR é a oscilação média diária da ação.<br>
<b>Atenção:</b> resultado passado não garante resultado futuro. O backtest é um filtro: elimina o que não funcionaria, mas
não prova que vai funcionar. Por isso vêm depois a conta demo e o teste real pequeno.
</div></body></html>""")
    PASTA_RELATORIOS.mkdir(parents=True, exist_ok=True)
    destino = destino or PASTA_RELATORIOS / f"backtest_{hoje:%Y-%m-%d}.html"
    destino.write_text("".join(partes), encoding="utf-8")
    return destino


def main() -> int:
    parser = argparse.ArgumentParser(description="Gera o relatório comparativo de backtest")
    parser.add_argument("--enviar", action="store_true", help="manda o relatório no Telegram")
    args = parser.parse_args()
    carregar_env()
    configurar_logs("backtest.log")
    r = rodar()
    arquivo = gerar(r)
    print(f"Relatório gerado: {arquivo}")
    for n, d in r["res"].items():
        m = d["m"]
        print(f"  {n:22s} PF {m['profit_factor']:.2f} | queda {m['drawdown_max_pct']:.0f}% | {m['operacoes']} op. | "
              f"lucro R$ {m['lucro_liquido']:.0f}")
    if args.enviar:
        ok = avisos.enviar("📊 Relatório de backtest (Fase 3). Abra o arquivo no navegador.", arquivo)
        print("Enviado no Telegram." if ok else "Não foi possível enviar no Telegram (veja o log).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
