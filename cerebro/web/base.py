"""Peças comuns do site: templates (Jinja2), menu, ícones, arquivos estáticos e filtros de texto."""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from fastapi import Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

from cerebro.financas import banco as fin
from comum.dinheiro import brl

PASTA = Path(__file__).resolve().parent
MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro")

# (chave, nome, ícone, endereços em ordem de preferência). Só aparece no menu a página que existe.
MENU = [("inicio", "Início", "inicio", ("/",)),
        ("apagar", "A pagar", "apagar", ("/apagar",)),
        ("gastos", "Gastos", "gastos", ("/gastos",)),
        ("investimentos", "Investimentos", "investimentos", ("/investimentos",)),
        ("dividendos", "Dividendos", "dividendos", ("/dividendos",)),
        ("relatorios", "Relatórios", "relatorios", ("/relatorios",)),
        ("robo", "Robô", "robo", ("/robo",))]
# o que cabe na barra de baixo do celular; o resto vai para "Mais"
BARRA_CELULAR = ("inicio", "apagar", "investimentos", "dividendos")

ICONES = {
    "inicio": '<path d="M4 11.2 12 4l8 7.2V19a1.2 1.2 0 0 1-1.2 1.2H15v-5.4H9v5.4H5.2A1.2 1.2 0 0 1 4 19z"/>',
    "apagar": '<path d="M6 3.5h12v17l-2.4-1.6-2.4 1.6-2.4-1.6-2.4 1.6L6 18.9zM9.5 8.5h5M9.5 12.5h5"/>',
    "gastos": '<path d="M4 7.5h13.5A2.5 2.5 0 0 1 20 10v7.5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2zm0 0 11-3.2v3.2M16.2 13.6h.1"/>',
    "investimentos": '<path d="M4 17l5.2-5.4 3.8 3.6L20 8M14.8 7.6H20v5.2"/>',
    "dividendos": '<path d="M12 4a8 8 0 1 0 8 8M12 8v8M14.4 9.4c-.6-.7-1.5-1-2.4-1-1.3 0-2.3.7-2.3 1.8 0 2.5 4.8 1.2 4.8 3.7 0 1.1-1.1 1.8-2.5 1.8-1 0-2-.4-2.6-1.2M17 3v5M14.5 5.5h5"/>',
    "relatorios": '<path d="M6 3.5h8l4 4v13H6zM14 3.5v4h4M9.5 17v-3M12 17v-5.5M14.5 17v-2"/>',
    "robo": '<path d="M5.5 9h13v9.5h-13zM12 5v4M9.3 13h.1M14.7 13h.1M9.5 16h5M3 12.5v3M21 12.5v3"/>',
    "mais": '<path d="M5 12h.1M12 12h.1M19 12h.1"/>',
    "lancar": '<path d="M12 5v14M5 12h14"/>',
    "olho": '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    "olho-fechado": '<path d="M4 4l16 16M9.9 5.8A9.3 9.3 0 0 1 12 5.5c6 0 9.5 6.5 9.5 6.5a17 17 0 0 1-2.9 3.6M6.2 7.7A16.5 16.5 0 0 0 2.5 12s3.5 6.5 9.5 6.5c1.6 0 3-.4 4.2-1.1M9.9 10.1a2.8 2.8 0 0 0 4 4"/>',
    "lua": '<path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z"/>',
    "sol": '<circle cx="12" cy="12" r="3.8"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4"/>',
    "antes": '<path d="M14.5 6 8.5 12l6 6"/>',
    "depois": '<path d="M9.5 6l6 6-6 6"/>',
    "fechar": '<path d="M7 7l10 10M17 7L7 17"/>',
    "alerta": '<path d="M12 4 2.8 19.5h18.4zM12 10v4.5M12 17h.1"/>',
}


# ---------------------------------------------------------------- textos
def data_br(v) -> str:
    """'2026-12-21' -> '21/12/2026'."""
    if not v:
        return "—"
    if isinstance(v, (date, datetime)):
        return v.strftime("%d/%m/%Y")
    s = str(v)[:10]
    return f"{s[8:10]}/{s[5:7]}/{s[0:4]}" if len(s) == 10 and s[4] == "-" else s


def _pct(v, sinal: bool = True) -> str:
    if v is None:
        return "—"
    t = f"{abs(v):.1f}".replace(".", ",") + "%"
    return ("−" if v < 0 else ("+" if sinal and v > 0 else "")) + t


def mes_por_extenso(mes: str) -> str:
    """'2026-12' -> 'dezembro'; de outro ano, 'janeiro de 2027'."""
    nome = MESES[int(mes[5:7]) - 1]
    return nome if mes[:4] == fin.mes_atual()[:4] else f"{nome} de {mes[:4]}"


def dinheiro(centavos: int | None, sinal: bool = False, chave: str = "", de: str = "") -> Markup:
    """Valor em reais pronto para a tela: o CSS diminui o "R$" e os centavos nos números grandes e o
    botão do olho esconde. `sinal`: põe + ou − e pinta de ganho ou perda. `chave` (e `de`): deixa o
    gráfico trocar o número quando o filtro muda (ver graficos.js)."""
    classe = "valor"
    if sinal and centavos:
        classe += " ganho" if centavos > 0 else " perda"
    atributos = "".join(Markup(' {}="{}"').format(n, v) for n, v in (("data-valor", chave), ("data-de", de)) if v)
    if sinal:
        atributos += " data-sinal"
    texto = brl(centavos, sinal=sinal)
    if centavos is None:
        miolo = Markup(texto)
    else:
        antes, _, numero = texto.partition("R$ ")
        inteiro, _, cents = numero.partition(",")
        miolo = Markup(f"{antes}<small>R$\u00a0</small>{inteiro}<small>,{cents}</small>")
    return Markup(f'<span class="{classe}"{atributos}><span class="v">{miolo}</span></span>')


def com_valores(texto: str | None) -> Markup:
    """Frase pronta com os valores em reais no formato de `dinheiro`: o botão do olho esconde também estes."""
    return Markup(re.sub(r"R\$ ([\d.]+,\d\d)", lambda m: dinheiro(int(re.sub(r"\D", "", m[1]))), str(escape(texto or ""))))


def situacao(item: dict, hoje: str) -> tuple[str, str]:
    """(texto, classe) da etiqueta de uma conta a pagar; texto vazio quando não há nada a destacar."""
    if item["situacao"] == "paga":
        return "Paga", "paga"
    dias = (date.fromisoformat(item["vencimento"]) - date.fromisoformat(hoje)).days
    if dias < 0:
        return f"Atrasada há {-dias} dia{'s' if dias < -1 else ''}", "atrasada"
    if dias < 2:
        return ("Vence hoje", "Vence amanhã")[dias], "perto"
    return (f"Vence em {dias} dias", "perto") if dias <= 7 else ("", "")


def icone(nome: str) -> Markup:
    return Markup('<svg class="icone" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" '
                  f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONES[nome]}</svg>')


# ---------------------------------------------------------------- arquivos estáticos
@lru_cache(maxsize=64)
def _versao(caminho: Path, modificado: int) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()[:10]


def estatico(nome: str) -> str:
    """Endereço com a versão do conteúdo: o navegador guarda por um ano e só baixa de novo se mudar."""
    caminho = PASTA / "static" / nome
    return f"/static/{nome}?v={_versao(caminho, caminho.stat().st_mtime_ns)}"


class Estaticos(StaticFiles):
    async def get_response(self, path: str, scope):
        r = await super().get_response(path, scope)
        # em vendor/ a versão está no nome do arquivo
        fixo = scope.get("query_string", b"").startswith(b"v=") or path.replace("\\", "/").startswith("vendor/")
        r.headers["cache-control"] = "public, max-age=31536000, immutable" if fixo else "no-cache"
        return r


# ---------------------------------------------------------------- menu
def menu_de(rotas: set[str]) -> list[dict]:
    """Itens do menu cujas páginas existem."""
    menu = []
    for chave, nome, icone_, enderecos in MENU:
        href = next((e for e in enderecos if e in rotas), None)
        if href:
            menu.append({"chave": chave, "nome": nome, "icone": icone_, "href": href, "enderecos": enderecos})
    return menu


def _atual(item: dict, caminho: str) -> bool:
    return any(caminho == e or (e != "/" and caminho.startswith(e + "/")) for e in item["enderecos"])


def _contexto(request: Request) -> dict:
    rotas = request.app.state.rotas
    menu = [{**m, "atual": _atual(m, request.url.path)} for m in menu_de(rotas)]
    barra = [m for m in menu if m["chave"] in BARRA_CELULAR]
    return {"rotas": rotas, "menu": menu, "barra": barra, "mais": [m for m in menu if m not in barra]}


templates = Jinja2Templates(directory=str(PASTA / "templates"), context_processors=[_contexto])
templates.env.filters.update(
    brl=brl, brl_s=lambda c: brl(c, sinal=True), data=data_br, pct=_pct, dinheiro=dinheiro, com_valores=com_valores,
    cartao=fin.cartao_por_extenso,
    mes=mes_por_extenso, mes_curto=lambda m: MESES[int(m[5:7]) - 1][:3],
    reais=lambda r: brl(round((r or 0) * 100)),     # valores em reais (float) do robô
    digitado=lambda c: "" if c is None else brl(c).replace("−", "-").replace("R$ ", ""))     # para campo de formulário
templates.env.globals.update(estatico=estatico, icone=icone, situacao=situacao)


def curva_svg(valores: list[float], largura: int = 640, altura: int = 140) -> str:
    """Linha simples em SVG (gerada no servidor, sem JavaScript). Linha tracejada = valor inicial."""
    if len(valores) < 2:
        return ""
    lo, hi = min(valores), max(valores)
    hi = hi if hi > lo else lo + 1
    def y(v): return altura - 6 - (v - lo) / (hi - lo) * (altura - 12)
    passo = largura / (len(valores) - 1)
    pts = " ".join(f"{i * passo:.1f},{y(v):.1f}" for i, v in enumerate(valores))
    cor = "var(--positivo)" if valores[-1] >= valores[0] else "var(--negativo)"
    return (f'<svg viewBox="0 0 {largura} {altura}" width="100%" height="{altura}" preserveAspectRatio="none" '
            f'role="img" aria-label="Curva de capital"><line x1="0" x2="{largura}" y1="{y(valores[0]):.1f}" '
            f'y2="{y(valores[0]):.1f}" stroke="var(--linha)" stroke-dasharray="4 4"/><polyline points="{pts}" '
            f'fill="none" stroke="{cor}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>')
