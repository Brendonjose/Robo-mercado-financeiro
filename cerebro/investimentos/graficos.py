"""Gráficos simples em SVG montados no servidor (sem JavaScript).

Cores do site (site.css): --verde, --azul-cinza, --ambar e mais duas para BDR e renda fixa.
A cor nunca fica sozinha: a legenda/tabela ao lado traz nome, valor e %.
"""

from __future__ import annotations

from html import escape

from comum.dinheiro import brl

CORES_TIPO = {"Ações": "var(--verde)", "FII": "var(--azul-cinza)", "ETF": "var(--ambar)",
              "BDR": "#8c4f6b", "Renda fixa": "#3f6fb0"}
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def cor_tipo(tipo: str) -> str:
    return CORES_TIPO.get(tipo, "var(--tinta-2)")


def barra_alocacao(alocacao: list[dict]) -> str:
    """Barra horizontal empilhada (100%), com 2px de folga entre os pedaços."""
    if not alocacao:
        return ""
    largura, altura, folga = 1000, 36, 4
    x, partes = 0.0, []
    rotulo = ", ".join(f"{a['tipo']} {a['pct']:.0f}%".replace(".", ",") for a in alocacao)
    for i, a in enumerate(alocacao):
        w = largura * a["pct"] / 100
        w_desenho = max(w - (folga if i < len(alocacao) - 1 else 0), 2)
        partes.append(f'<rect x="{x:.1f}" y="0" width="{w_desenho:.1f}" height="{altura}" '
                      f'fill="{cor_tipo(a["tipo"])}"><title>{escape(a["tipo"])}: {brl(a["valor"])} '
                      f'({a["pct"]:.1f}%)</title></rect>')
        x += w
    return (f'<svg class="inv-alocacao" viewBox="0 0 {largura} {altura}" preserveAspectRatio="none" '
            f'role="img" aria-label="Alocação por tipo: {escape(rotulo)}">{"".join(partes)}</svg>')


def barras_mensais(meses: list[dict]) -> str:
    """Colunas de proventos por mês (últimos 12). Rótulo de valor só no maior mês e no atual."""
    if not meses or not any(m["valor"] for m in meses):
        return ""
    n = len(meses)
    larg_col, gap, alt_plot, topo, base_txt = 40, 10, 130, 26, 46
    largura = n * larg_col + (n - 1) * gap
    altura = topo + alt_plot + base_txt
    maior = max(m["valor"] for m in meses) or 1
    i_maior = max(range(n), key=lambda i: meses[i]["valor"])
    partes = [f'<line x1="0" x2="{largura}" y1="{topo + alt_plot}" y2="{topo + alt_plot}" class="eixo"/>']
    for i, m in enumerate(meses):
        x = i * (larg_col + gap)
        h = alt_plot * m["valor"] / maior
        y = topo + alt_plot - h
        nome_mes = MESES[int(m["mes"][5:7]) - 1]
        nome = f"{nome_mes}/{m['mes'][2:4]}"
        atual = i == n - 1
        if m["valor"]:
            # retângulo com cantos de cima arredondados (4px), apoiado na base
            r = min(4, h / 2, larg_col / 2)
            partes.append(
                f'<path class="col{" atual" if atual else ""}" d="M{x},{topo + alt_plot} V{y + r:.1f} '
                f'Q{x},{y:.1f} {x + r},{y:.1f} H{x + larg_col - r} Q{x + larg_col},{y:.1f} '
                f'{x + larg_col},{y + r:.1f} V{topo + alt_plot} Z"><title>{nome}: {brl(m["valor"])}</title></path>')
        if m["valor"] and (i == i_maior or atual):
            # o rótulo da primeira/última coluna se alinha à borda para não ser cortado
            ancora, xt = ("start", x) if i == 0 else (("end", x + larg_col) if atual else ("middle", x + larg_col / 2))
            partes.append(f'<text x="{xt}" y="{y - 6:.1f}" class="valor" style="text-anchor:{ancora}">'
                          f'{brl(m["valor"]).replace("R$ ", "")}</text>')
        partes.append(f'<text x="{x + larg_col / 2}" y="{topo + alt_plot + 22}" class="mes">{nome_mes}</text>')
        if i == 0 or nome_mes == "jan":
            partes.append(f'<text x="{x + larg_col / 2}" y="{altura - 2}" class="ano">{m["mes"][:4]}</text>')
    soma = sum(m["valor"] for m in meses)
    return (f'<svg class="inv-meses" viewBox="0 0 {largura} {altura}" role="img" '
            f'aria-label="Proventos por mês nos últimos 12 meses, total {brl(soma)}">{"".join(partes)}</svg>')
