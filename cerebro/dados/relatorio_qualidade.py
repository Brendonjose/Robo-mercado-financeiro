"""Relatório de qualidade dos dados (HTML que abre no navegador ou no celular).

Uso:
    python -m cerebro.dados.relatorio_qualidade            # gera o arquivo
    python -m cerebro.dados.relatorio_qualidade --enviar   # gera e manda no Telegram
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import sys
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from cerebro.coleta import bcb, cotahist, ibovespa, yahoo  # noqa: E402
from cerebro.dados import precos, universo  # noqa: E402
from comum import avisos  # noqa: E402
from comum.config import RAIZ, carregar_env  # noqa: E402

PASTA_RELATORIOS = RAIZ / "data" / "relatorios"
AZUL, LARANJA = "#257de0", "#f47230"          # paleta validada (daltonismo)
TEXTO, TEXTO_2, GRADE = "#191919", "#666666", "#e6e6e6"
ACOES_GRAFICO = ["PETR4", "VALE3", "ITUB4"]


# ---------- verificações ----------

def verificar_sanidade(bruto: pd.DataFrame) -> dict:
    """Problemas óbvios nos preços brutos da B3."""
    tol = 1e-6
    return {
        "Preço zero ou negativo": int((bruto[["abertura", "maxima", "minima", "fechamento"]] <= 0).any(axis=1).sum()),
        "Máxima menor que a mínima": int((bruto["maxima"] < bruto["minima"] - tol).sum()),
        "Fechamento fora da faixa do dia": int(((bruto["fechamento"] > bruto["maxima"] + tol) |
                                                (bruto["fechamento"] < bruto["minima"] - tol)).sum()),
        "Linhas duplicadas (data + ticker)": int(bruto.duplicated(["data", "ticker"]).sum()),
    }


def pregoes_faltando(datas_b3: pd.Series, datas_indice: pd.Series) -> list[str]:
    """Dias em que o índice Ibovespa teve pregão mas a B3 não tem arquivo."""
    inicio = datas_b3.min()
    b3 = set(pd.to_datetime(datas_b3).dt.normalize())
    idx = {d for d in pd.to_datetime(datas_indice).dt.normalize() if d >= inicio and d <= datas_b3.max()}
    return sorted(str(d.date()) for d in idx - b3)


def datas_reais_do_indice(indice: pd.DataFrame) -> pd.Series:
    """O Yahoo às vezes repete o valor do dia anterior em dias sem pregão
    (ex.: 29/12, quando a B3 não abre). Esses dias são descartados."""
    i = indice.sort_values("data")
    return i.loc[i["ibovespa"].diff() != 0, "data"]


def comparar_com_yahoo(ajustados: pd.DataFrame, dias: int = 250) -> pd.DataFrame:
    """Compara o fechamento bruto da B3 com o do Yahoo no último ano."""
    corte = ajustados["data"].max() - pd.Timedelta(days=int(dias * 1.45))
    recentes = ajustados[ajustados["data"] >= corte]
    linhas = []
    for ativo, g in recentes.groupby("ativo"):
        y = yahoo.carregar_acao(ativo)
        if y is None or y.empty:
            continue
        # o Yahoo corrige o passado pelos desdobramentos; desfazemos para comparar com o bruto
        y = y.sort_values("data").copy()
        razoes = y["desdobramento"].replace(0, 1.0).fillna(1.0).to_numpy()
        depois = np.append(np.cumprod(razoes[::-1])[::-1][1:], 1.0)
        y["bruto_yahoo"] = y["fechamento_yahoo"] * depois
        m = g.merge(y[["data", "bruto_yahoo"]], on="data")
        if len(m) < 20:
            continue
        dif = (m["fechamento_bruto"] / m["bruto_yahoo"] - 1).abs()
        linhas.append({"ativo": ativo, "dias": len(m),
                       "dias_diferentes_pct": round(100 * float((dif > 0.01).mean()), 1),
                       "dif_maxima_pct": round(100 * float(dif.max()), 1)})
    return pd.DataFrame(linhas).sort_values("dias_diferentes_pct", ascending=False)


# ---------- gráficos ----------

def _estilo(ax, titulo: str) -> None:
    ax.set_title(titulo, loc="left", fontsize=11, color=TEXTO, fontweight="bold")
    ax.grid(axis="y", color=GRADE, linewidth=0.8)
    for lado in ("top", "right", "left"):
        ax.spines[lado].set_visible(False)
    ax.spines["bottom"].set_color("#bbbbbb")
    ax.tick_params(colors=TEXTO_2, labelsize=8, length=0)


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def grafico_acoes(ajustados: pd.DataFrame) -> str:
    fig, eixos = plt.subplots(len(ACOES_GRAFICO), 1, figsize=(8, 2.6 * len(ACOES_GRAFICO)))
    for ax, ativo in zip(eixos, ACOES_GRAFICO):
        g = ajustados[ajustados["ativo"] == ativo].sort_values("data")
        if g.empty:
            continue
        ax.plot(g["data"], g["fechamento"], color=AZUL, linewidth=1.6, label="Ajustado por proventos")
        ax.plot(g["data"], g["fechamento_bruto"], color=LARANJA, linewidth=1.2, linestyle="--",
                label="Bruto (B3, sem ajuste)")
        ax.annotate(f"hoje R$ {g['fechamento_bruto'].iloc[-1]:.2f}\n(bruto = ajustado)",
                    (g["data"].iloc[-1], g["fechamento"].iloc[-1]), xytext=(6, 0),
                    textcoords="offset points", fontsize=7.5, color=TEXTO, va="center")
        primeiro = g.iloc[0]
        ax.annotate(f"bruto R$ {primeiro['fechamento_bruto']:.2f}", (primeiro["data"], primeiro["fechamento_bruto"]),
                    xytext=(0, 6), textcoords="offset points", fontsize=7.5, color=TEXTO)
        ax.annotate(f"ajustado R$ {primeiro['fechamento']:.2f}", (primeiro["data"], primeiro["fechamento"]),
                    xytext=(0, -11), textcoords="offset points", fontsize=7.5, color=TEXTO)
        _estilo(ax, f"{ativo} — preço de fechamento (R$)")
    eixos[0].legend(loc="upper left", fontsize=8, frameon=False)
    fig.tight_layout()
    return _png(fig)


def grafico_simples(datas, valores, titulo: str) -> str:
    fig, ax = plt.subplots(figsize=(8, 2.6))
    ax.plot(datas, valores, color=AZUL, linewidth=1.6)
    _estilo(ax, titulo)
    fig.tight_layout()
    return _png(fig)


# ---------- HTML ----------

def _tabela(df: pd.DataFrame, max_linhas: int = 40) -> str:
    if df is None or df.empty:
        return "<p class='ok'>Nada a mostrar ✔</p>"
    extra = f"<p class='nota'>… e mais {len(df) - max_linhas} linhas.</p>" if len(df) > max_linhas else ""
    return df.head(max_linhas).to_html(index=False, border=0, classes="tabela", escape=True) + extra


def _cartao(titulo: str, valor: str, nota: str = "") -> str:
    return (f"<div class='cartao'><div class='rot'>{html.escape(titulo)}</div>"
            f"<div class='val'>{html.escape(valor)}</div><div class='nota'>{html.escape(nota)}</div></div>")


CSS = """
body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;color:#191919;max-width:900px;margin:auto;padding:16px;line-height:1.45}
h1{font-size:22px;margin-bottom:4px} h2{font-size:17px;margin-top:32px;border-bottom:1px solid #e6e6e6;padding-bottom:4px}
.sub{color:#666;margin-top:0} .nota{color:#666;font-size:12px} .ok{color:#0a7d1d}
.cartoes{display:flex;flex-wrap:wrap;gap:10px} .cartao{border:1px solid #e6e6e6;border-radius:8px;padding:10px 14px;min-width:150px;flex:1}
.rot{font-size:12px;color:#666} .val{font-size:20px;font-weight:600}
.tabela{border-collapse:collapse;font-size:12.5px;width:100%} .tabela th{text-align:left;color:#666;border-bottom:1px solid #ccc;padding:4px 6px}
.tabela td{border-bottom:1px solid #eee;padding:4px 6px} img{max-width:100%}
.explica{background:#f6f8fb;border-radius:8px;padding:10px 14px;font-size:13.5px}
"""


def gerar(destino: Path | None = None) -> Path:
    bruto = cotahist.carregar()
    ajustados = precos.carregar_ajustados()
    diag = pd.read_parquet(precos.ARQ_DIAGNOSTICO)
    trocas = pd.read_parquet(precos.ARQ_TROCAS)
    uni = universo.carregar()
    indice = pd.read_parquet(yahoo.ARQ_IBOV)
    comp = ibovespa.carregar()
    selic = bcb.carregar("selic_diaria")
    dolar = bcb.carregar("dolar_ptax")

    sanidade = verificar_sanidade(bruto)
    _, limpeza = precos.limpar(bruto)
    faltando = pregoes_faltando(bruto["data"], datas_reais_do_indice(indice))
    comparacao = comparar_com_yahoo(ajustados)
    divergentes = comparacao[comparacao["dias_diferentes_pct"] > 5] if not comparacao.empty else comparacao
    ultimo = bruto["data"].max().date()
    mes_atual = pd.Timestamp(date.today().replace(day=1))
    no_universo = set(uni[uni["mes"] == min(mes_atual, uni["mes"].max())]["ticker"])
    comp_fora = sorted(set(comp["ticker"]) - no_universo)

    por_ano = (bruto.groupby(bruto["data"].dt.year)
               .agg(pregoes=("data", "nunique"), acoes=("ticker", "nunique"))
               .reset_index().rename(columns={"data": "ano"}))
    selic_aa = ((1 + selic["valor"] / 100) ** 252 - 1) * 100
    verificar = diag[diag["status"] == "verificar"][
        ["ativo", "tickers", "fonte_eventos", "saltos_individuais"]].rename(
        columns={"fonte_eventos": "fonte do ajuste", "saltos_individuais": "dias com salto > 40%"})
    st = diag["status"].value_counts().to_dict()
    dias_mercado = sorted(precos.dias_de_mercado_extremo(bruto))

    problemas = len(faltando) + sanidade["Linhas duplicadas (data + ticker)"] + sanidade["Máxima menor que a mínima"]
    veredito = ("✅ Nenhum problema grave encontrado." if problemas == 0 else
                f"⚠️ {problemas} ponto(s) de atenção — veja as seções abaixo.")

    partes = [f"""<!DOCTYPE html><html lang="pt-br"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Qualidade dos dados</title>
<style>{CSS}</style></head><body>
<h1>Relatório de qualidade dos dados</h1>
<p class="sub">Gerado em {date.today():%d/%m/%Y} · último pregão no histórico: <b>{ultimo:%d/%m/%Y}</b></p>
<p><b>{veredito}</b></p>
<div class="cartoes">
{_cartao("Período", f"{bruto['data'].min():%Y} a {ultimo:%Y}", f"{bruto['data'].nunique()} pregões")}
{_cartao("Ações no histórico B3", f"{bruto['ticker'].nunique()}", "todos os tickers, inclusive os que saíram da bolsa")}
{_cartao("Universo do robô", f"{diag['ativo'].nunique()} empresas", "que já estiveram entre as 100 mais negociadas")}
{_cartao("Ajuste por proventos", f"{st.get('ok', 0)} ok", f"{st.get('verificar', 0)} para verificar")}
</div>

<h2>1. Os dados estão inteiros?</h2>
<div class="explica">Conferimos o histórico oficial da B3 contra o calendário do índice Ibovespa
(se houve pregão e a B3 não tem o arquivo, é falha) e procuramos preços impossíveis.</div>
<p>Pregões faltando: <b>{len(faltando)}</b> {('— ' + ', '.join(faltando[:20])) if faltando else '✔'}</p>
{_tabela(pd.DataFrame({'verificação': list(sanidade), 'ocorrências no arquivo da B3': list(sanidade.values())}))}
<p class="nota">Preços zerados são descartados ({limpeza['linhas_preco_zero_removidas']}) e fechamentos fora da faixa
do dia têm a faixa alargada ({limpeza['linhas_faixa_corrigida']}) antes de qualquer uso. São defeitos raros do próprio
arquivo oficial e já estão corrigidos.</p>
<h3>Pregões e ações por ano</h3>
{_tabela(por_ano, 30)}

<h2>2. Preço bruto × preço ajustado</h2>
<div class="explica">Quando a empresa paga dividendo ou desdobra ações, o preço "cai" sem ninguém
perder dinheiro. O <b>preço ajustado</b> (linha azul) corrige o passado para a série ficar contínua —
é ele que o robô usa para aprender. O <b>bruto</b> (laranja tracejado) é o preço real negociado,
usado nas ordens. Por isso as linhas se encontram no fim e se afastam no passado.</div>
<img src="data:image/png;base64,{grafico_acoes(ajustados)}" alt="Preço bruto e ajustado de PETR4, VALE3 e ITUB4">

<h2>3. Ações para verificar</h2>
<div class="explica">Variações de mais de 40% de um dia para o outro que o ajuste não explicou.
Muitas são <b>quedas reais</b> (ex.: Americanas em jan/2023). Dias em que o mercado inteiro
despencou não entram aqui: foram detectados {len(dias_mercado)} dias assim
({', '.join(dias_mercado)}).
<br>"sem Yahoo" = empresa que saiu da bolsa; o desdobramento foi detectado pela própria B3,
mas os dividendos dela ficam sem ajuste (efeito pequeno).</div>
{_tabela(verificar)}

<h2>4. B3 × Yahoo (último ano)</h2>
<div class="explica">O Yahoo é fonte não oficial. Comparamos o fechamento dele com o da B3:
abaixo, as ações em que mais de 5% dos dias diferiram mais de 1%.</div>
<p>Ações comparadas: <b>{len(comparacao)}</b> · com diferença relevante: <b>{len(divergentes)}</b></p>
{_tabela(divergentes)}

<h2>5. Composição do Ibovespa</h2>
<p>Carteira de {comp['data'].iloc[0]:%d/%m/%Y}: <b>{len(comp)} ações</b>.
Fora do universo do robô deste mês: <b>{len(comp_fora)}</b> {('— ' + ', '.join(comp_fora)) if comp_fora else '✔'}</p>
<img src="data:image/png;base64,{grafico_simples(indice['data'], indice['ibovespa'], 'Índice Ibovespa (pontos)')}" alt="Índice Ibovespa">

<h2>6. Indicadores do Banco Central</h2>
<p>Selic até {selic['data'].max():%d/%m/%Y} · dólar até {dolar['data'].max():%d/%m/%Y}</p>
<img src="data:image/png;base64,{grafico_simples(selic['data'], selic_aa, 'Selic (% ao ano)')}" alt="Selic">
<img src="data:image/png;base64,{grafico_simples(dolar['data'], dolar['valor'], 'Dólar PTAX (R$)')}" alt="Dólar">

<h2>7. Trocas de ticker detectadas</h2>
<div class="explica">Empresas que mudaram de código. O robô junta o histórico das duas.</div>
{_tabela(trocas.assign(data=trocas['data'].dt.strftime('%d/%m/%Y')).sort_values('data'), 100)}
</body></html>"""]

    PASTA_RELATORIOS.mkdir(parents=True, exist_ok=True)
    destino = destino or PASTA_RELATORIOS / f"qualidade_{date.today():%Y-%m-%d}.html"
    destino.write_text("".join(partes), encoding="utf-8")
    return destino


def main() -> int:
    parser = argparse.ArgumentParser(description="Gera o relatório de qualidade dos dados")
    parser.add_argument("--enviar", action="store_true", help="manda o relatório no Telegram")
    args = parser.parse_args()
    carregar_env()
    arquivo = gerar()
    print(f"Relatório gerado: {arquivo}")
    if args.enviar:
        ok = avisos.enviar("📋 Relatório de qualidade dos dados. Abra o arquivo no navegador.", arquivo)
        print("Enviado no Telegram." if ok else "Não foi possível enviar no Telegram (veja o log).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
