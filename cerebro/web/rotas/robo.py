"""Página do robô trader: status, conta demo/real e compras previstas."""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import FileResponse, RedirectResponse, Response

from cerebro.painel import dados as D
from cerebro.web.base import curva_svg, templates
from comum.estado import EstadoRobo

router = APIRouter()


@router.get("/robo")
def pagina(request: Request, aviso: str = ""):
    estado = EstadoRobo()
    painel = D.ler()
    real = estado.carteira_real()
    posicoes = []
    for p in (real or {}).get("posicoes", []):
        qtd, pm, atual = p.get("qtd") or 0, p.get("preco_medio") or 0, p.get("preco_atual") or 0
        posicoes.append({**p, "resultado": (atual - pm) * qtd if atual else None})
    cand = painel.candidatos.to_dict("records") if len(painel.candidatos) else []
    op = painel.operacoes
    historico = op.sort_values("saida", ascending=False).head(30).to_dict("records") if len(op) else []
    resumo_op = ({"n": len(op), "acerto": 100 * (op["resultado"] > 0).mean(), "total": float(op["resultado"].sum())}
                 if len(op) else None)
    pat = painel.patrimonio
    modelo = D.modelo_info()
    ctx = {"curva": curva_svg(list(pat.values)) if len(pat) > 1 else "",
           "curva_ini": pat.index[0] if len(pat) else None, "curva_fim": float(pat.iloc[-1]) if len(pat) else None,
           "historico": historico, "resumo_op": resumo_op, "decisao": painel.decisao,
           "modelo": modelo, "retreino": D.proximo_retreino(modelo["trimestre"]) if modelo else None,
           "rel_semanal": estado.ultimo_relatorio("semanal"), "rel_ir": estado.ultimo_relatorio("ir"),
           "tem_backtest": D.relatorio_mais_recente() is not None,
           "ativo": "robo", "status": estado.status(), "real": real, "posicoes": posicoes,
           "candidatos": cand, "contato": estado.ultimo_contato(), "eventos": estado.ultimos_eventos(8),
           "aviso": aviso}
    return templates.TemplateResponse(request, "robo.html", ctx)


@router.post("/robo/chave")
def chave(acao: str = Form(...), confirmo: str = Form("")):
    if confirmo != "sim":
        return RedirectResponse("/robo?aviso=Marque+a+confirmação+antes+de+parar+ou+retomar.", status_code=303)
    estado = EstadoRobo()
    if acao == "parar":
        estado.parar("parado pelo site")
    elif acao == "retomar":
        estado.retomar("retomado pelo site")
    return RedirectResponse("/robo", status_code=303)


@router.get("/robo/backtest")
def backtest():
    rel = D.relatorio_mais_recente()
    if rel is None:
        return Response("Nenhum relatório de backtest no servidor.", status_code=404)
    return FileResponse(rel, media_type="text/html")
