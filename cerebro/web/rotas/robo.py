"""Página do robô trader: situação, conta demo, compras previstas, carteira simulada e o botão de parar.

O robô guarda valores em reais (float); daqui para a tela vai tudo em centavos, como no resto do site.
Os caminhos são lidos na hora do pedido (os testes usam um banco à parte).
"""

from __future__ import annotations

import re
from urllib.parse import quote_plus

from fastapi import APIRouter, Form, Request
from fastapi.responses import FileResponse, RedirectResponse, Response

from cerebro.painel import dados as D
from cerebro.web import demo
from cerebro.web.base import templates
from comum import estado as est

router = APIRouter()

OPERACOES_A_VISTA = 30


def _c(reais) -> int | None:
    """Reais do banco do robô em centavos; vazio e "não é número" (NaN do pandas) viram None."""
    return None if reais is None or reais != reais else round(float(reais) * 100)


def _posicao(p: dict) -> dict:
    qtd, pm, atual = p.get("qtd") or 0, p.get("preco_medio") or 0, p.get("preco_atual") or 0
    return {"ativo": p.get("ativo"), "qtd": qtd, "preco_medio": _c(pm), "preco_atual": _c(atual) if atual else None,
            "resultado": _c((atual - pm) * qtd) if atual else None,
            "resultado_pct": 100 * (atual / pm - 1) if atual and pm else None,
            "stop": _c(p["stop"]) if p.get("stop") else None, "alvo": _c(p["alvo"]) if p.get("alvo") else None}


def _encerradas(op) -> dict | None:
    if not len(op):
        return None
    itens = [{**o, "resultado": _c(o["resultado"]), "motivo": demo.MOTIVOS.get(o["motivo"], o["motivo"])}
             for o in op.sort_values("saida", ascending=False).head(OPERACOES_A_VISTA).to_dict("records")]
    return {"itens": itens, "n": len(op), "acerto": 100 * (op["resultado"] > 0).mean(), "total": _c(op["resultado"].sum())}


def _relatorio(estado, tipo: str) -> dict | None:
    r = estado.ultimo_relatorio(tipo)
    return r and {"data_hora": r["data_hora"], "texto": demo.texto_limpo(r["texto"])}


@router.get("/robo")
def pagina(request: Request, aviso: str = "", aviso_tipo: str = ""):
    estado = est.EstadoRobo(est.CAMINHO_PADRAO)
    painel, modelo, agora = D.ler(est.CAMINHO_PADRAO), D.modelo_info(D.PASTA_MODELOS), demo.agora()
    real, contato = estado.carteira_real(), estado.ultimo_contato()
    fotos = estado.carteira_real_hist()
    fase = demo.andamento(agora.date(), set(fotos["data"].astype(str).str[:10])) if contato or real else None
    return templates.TemplateResponse(request, "robo.html", {
        "status": estado.status(), "contato": contato, "sinal": demo.sinal(contato, agora), "hoje": agora.date().isoformat(),
        "fase": fase if fase and fase["n"] else None,
        "real": real and {"capital": _c(real["capital"]), "caixa": _c(real["caixa"]), "data_hora": real["data_hora"]},
        "posicoes": [_posicao(p) for p in (real or {}).get("posicoes", [])],
        "candidatos": [{"ativo": c["ativo"], "qtd": c["qtd"], "prob": c["prob"], "preco": _c(c["preco_ref"]),
                        "stop": _c(c["stop_ref"]), "alvo": _c(c["alvo_ref"])} for c in painel.candidatos.to_dict("records")],
        "decisao": painel.decisao, "encerradas": _encerradas(painel.operacoes), "tem_curva": len(painel.patrimonio) > 1,
        "modelo": modelo and {**modelo, "nome": re.sub(r"_\d{8}$", "", modelo["versao"]).replace("_", " ")},
        "retreino": D.proximo_retreino(modelo["trimestre"]) if modelo else None,
        "rel_semanal": _relatorio(estado, "semanal"), "rel_ir": _relatorio(estado, "ir"),
        "tem_backtest": D.relatorio_mais_recente(D.PASTA_RELATORIOS) is not None,
        "eventos": [demo.acontecimento(e) for e in estado.ultimos_eventos(8)],
        "aviso": aviso, "aviso_tipo": aviso_tipo if aviso_tipo in ("erro", "atencao") else ""})


@router.get("/dados/robo")
def curva():
    """Capital da carteira simulada por pregão, em centavos, no formato de rotas/dados.py."""
    pat = D.ler(est.CAMINHO_PADRAO).patrimonio
    if len(pat) < 2:
        return {"numeros": {"valor": None, "resultado": None, "resultado_pct": None}, "nota": None, "eixo": [], "series": [],
                "frase": "A curva aparece depois de dois pregões de simulação."}
    valores = [_c(v) for v in pat.values]
    comeco, fim = valores[0], valores[-1]
    return {"numeros": {"valor": fim, "resultado": fim - comeco, "resultado_pct": 100 * (fim / comeco - 1) if comeco else None},
            "frase": None, "nota": None, "passo": "dia", "eixo": [f"{d:%Y-%m-%d}" for d in pat.index],
            "series": [{"nome": "Capital simulado", "cor": "c1", "estilo": "area", "valores": valores},
                       {"nome": "Capital no começo", "cor": "apoio", "estilo": "tracejada", "valores": [comeco] * len(valores)}]}


def _voltar(aviso: str, erro: bool = False) -> RedirectResponse:
    return RedirectResponse(f"/robo?aviso={quote_plus(aviso)}{'&aviso_tipo=erro' if erro else ''}", status_code=303)


@router.post("/robo/chave")
def chave(acao: str = Form(...), confirmo: str = Form("")):
    if confirmo != "sim":
        return _voltar("Marque a confirmação antes de parar ou retomar.", erro=True)
    estado = est.EstadoRobo(est.CAMINHO_PADRAO)
    if acao == "parar":
        estado.parar("parado pelo site")
        return _voltar("Robô parado. Ele não faz compras novas até você retomar.")
    if acao == "retomar":
        estado.retomar("retomado pelo site")
        return _voltar("Robô ligado. Ele volta a comprar quando houver sinal.")
    return RedirectResponse("/robo", status_code=303)


@router.get("/robo/backtest")
def backtest():
    rel = D.relatorio_mais_recente(D.PASTA_RELATORIOS)
    if rel is None:
        return Response("Nenhum relatório de backtest no servidor.", status_code=404)
    return FileResponse(rel, media_type="text/html")
