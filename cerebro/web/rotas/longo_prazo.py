"""Robô de longo prazo: metas, pedido do mês, sugestões, página de cada empresa e relatórios (desenho, seção 5).

Só mostra e anota: nenhuma tela compra nada. As contas estão em cerebro/longo_prazo e a arrumação para a tela em
cerebro/web/longo_prazo.py. Pedido recusado volta com o que foi digitado e a mensagem ao lado do campo (422).
"""

from __future__ import annotations

import logging
import threading
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.routing import APIRoute

from cerebro.financas import banco as fin
from cerebro.investimentos import desdobramentos
from cerebro.investimentos.banco import ErroCampo
from cerebro.longo_prazo import ciclo, objetivo, vigia
from cerebro.web import filtros, formularios, longo_prazo as tela
from cerebro.web.base import templates
from cerebro.web.formularios import Campos
from cerebro.web.rotas import dados
from comum.datas import mes_e_ano

PAGINA = "/longo-prazo"
log = logging.getLogger("longo_prazo.site")


class _Explica(APIRoute):
    """Limites ou banco estragado: a página diz qual arquivo é e onde está o conserto, em vez do erro 500."""

    def get_route_handler(self):
        atender = super().get_route_handler()

        async def com_explicacao(request: Request):
            try:
                return await atender(request)
            except HTTPException:
                raise
            except Exception:
                ruim = await run_in_threadpool(vigia.problema)
                if not ruim:
                    raise
                log.exception("Longo prazo parado")
                if request.url.path.startswith("/dados/"):
                    return JSONResponse({"detail": ruim.texto}, 503)
                return templates.TemplateResponse(request, "longo_prazo/parado.html", {"texto": ruim.texto}, status_code=503)
        return com_explicacao


router = APIRouter(route_class=_Explica)


def _mostrar(request: Request, nome: str, ctx: dict, status: int = 200):
    return templates.TemplateResponse(request, f"longo_prazo/{nome}.html", {
        **formularios.aviso(request), "aviso_fixo": tela.textos.AVISO_FIXO, "decisoes": tela.textos.DECISOES,
        "situacoes": tela.SITUACOES, "pesos": tela.PESOS, "feito_por_ia": tela.textos.FEITO_POR_IA,
        "icone_nivel": tela.ICONE_NIVEL, "nomes_nivel": tela.analise.NOME_NIVEL, **ctx},
        status_code=status)


# ---------------------------------------------------------------- página principal
def _inicio(request: Request, form: dict | None = None):
    hoje = fin.hoje()
    with dados.abrir() as con, tela.abrir_mercado() as con_m:
        ctx = tela.inicio(con, con_m, hoje)
        ctx["em_aberto"] = desdobramentos.em_aberto(con)
        ctx["precos"] = dados.textos_precos(con, dados.carteira.calcular(con), hoje)
    if form:
        ctx["campos"] = {k: form["valores"].get(k, "") for k in ctx["campos"]}
    return _mostrar(request, "inicio", {**ctx, "form": form or {}, "ruim": lambda campo: {"aria-invalid": "true"} if form and form["campo"] == campo else {},
                                         "tipos": tela.TIPOS}, 422 if form else 200)


@router.get(PAGINA)
def pagina(request: Request):
    return _inicio(request)


@router.get(PAGINA + "/objetivo")
@router.get(PAGINA + "/decisao")
def so_formulario():
    """Endereço de formulário recusado, aberto de novo sem os dados."""
    return RedirectResponse(PAGINA, status_code=303)


@router.post(PAGINA + "/objetivo")
def gravar_pedido(request: Request, campos: Campos):
    from cerebro.telegram import cmd_longo_prazo as conversa
    campos = {k: v for k, v in campos.items() if isinstance(v, str)}
    mes = fin.hoje().isoformat()[:7]
    with dados.abrir() as con, tela.abrir_mercado() as con_m:
        setores = tela.opcoes_de_setor(ciclo.ler_selos(con, con_m), objetivo.efetivo(con, mes))
        try:
            objetivo.gravar(con, tela.ler_pedido(campos, mes, setores))
        except ErroCampo as e:
            texto = str(e).rstrip(".")
            return _inicio(request, {"valores": campos, "campo": tela.NOMES_CAMPO.get(e.campo, e.campo),
                                     "erro": f"{texto[:1].upper()}{texto[1:]}."})
        conversa.encerrar(con, mes)             # a pergunta aberta no Telegram já está respondida
        ciclo.criar_tabelas(con)
        entrega = ciclo.frase_da_entrega(con, mes, tela.agora())
    return formularios.voltar(PAGINA, f"Pedido de {mes_e_ano(mes)} guardado. {entrega}")


# ---------------------------------------------------------------- decisões
@router.post(PAGINA + "/decisao")
def decidir(campos: Campos):
    mes, ticker, decisao = (formularios.texto(campos, n) for n in ("mes", "ticker", "decisao"))
    with dados.abrir() as con:
        ciclo.criar_tabelas(con)
        try:
            resposta = ciclo.decidir(con, mes, ticker, decisao)
        except ValueError:
            return formularios.voltar(PAGINA, "Essa decisão não é de uma empresa do relatório. Nada mudou.", erro=True)
        gravou = ciclo.decisoes(con, mes).get(ticker) == decisao
        existe = ciclo.ler_relatorio(con, mes) is not None
    volta = formularios.texto(campos, "volta")
    destino = PAGINA
    if existe and volta == "empresa":
        destino = f"{PAGINA}/empresa/{quote(ticker, safe='')}"
    elif existe and volta == "relatorio":
        destino = f"{PAGINA}/relatorio/{quote(mes, safe='')}"
    if gravou:                  # a resposta do Telegram ensina o comando de lá; aqui basta dizer o que foi anotado
        resposta = f"“{tela.textos.DECISOES.get(decisao, decisao)}” anotado para {ticker}."
        if decisao == "comprar":
            resposta += " O robô não compra nada: compre na corretora e depois lance em Investimentos."
    return formularios.voltar(destino, resposta, erro=not gravou)


# ---------------------------------------------------------------- busca e empresa
def _busca(request: Request, q: str, status: int = 200):
    with dados.abrir() as con, tela.abrir_mercado() as con_m:
        itens, tem = tela.procurar(con, con_m, q), bool(tela._papeis_conhecidos(con, con_m))
        carga = None if tem else tela.primeira_carga(con_m)
    return _mostrar(request, "buscar", {"q": q, "itens": itens, "errado": status == 404, "sem_carga": carga}, status)


@router.get(PAGINA + "/buscar")
def buscar(request: Request, q: str = ""):
    with dados.abrir() as con, tela.abrir_mercado() as con_m:
        achado = tela.achar(con, con_m, q)
    if achado:
        return RedirectResponse(f"{PAGINA}/empresa/{quote(achado[0], safe='')}", status_code=303)
    return _busca(request, q.strip()[:60])


@router.get(PAGINA + "/empresa/{ticker:path}")
def empresa(request: Request, ticker: str, passo: str = "", cotas: str = ""):
    with dados.abrir() as con, tela.abrir_mercado() as con_m:
        achado = tela.achar(con, con_m, ticker)
        ctx = tela.empresa(con, con_m, *achado, fin.hoje(), cotas) if achado else None
    if ctx is None:
        return _busca(request, ticker[:60], 404)
    return _mostrar(request, "empresa", {**ctx, "periodos_dividendo": tela.PERIODOS.items(),
                                          "passo": filtros.escolha(passo, tela.PERIODOS, "ano")})


# ---------------------------------------------------------------- relatórios
@router.get(PAGINA + "/relatorio/{mes}")
def relatorio(request: Request, mes: str):
    with dados.abrir() as con, tela.abrir_mercado() as con_m:
        ctx = tela.relatorio(con, con_m, mes)
    if ctx is None:
        raise HTTPException(404)
    return _mostrar(request, "relatorio", {**ctx, "mes_do_relatorio": mes})


_um_por_vez = threading.Lock()      # dois PDFs juntos ocupariam o servidor pequeno


@router.get(PAGINA + "/relatorio/{mes}/pdf")
def baixar_pdf(mes: str):
    from cerebro.relatorios import longo_prazo_pdf
    with dados.abrir() as con:
        ciclo.criar_tabelas(con)
        rel = ciclo.ler_relatorio(con, mes)
    if rel is None:
        raise HTTPException(404)
    with _um_por_vez:
        conteudo = longo_prazo_pdf.gerar(rel)
    return Response(conteudo, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="longo-prazo-{rel["mes"]}.pdf"', "Cache-Control": "no-store"})


# ---------------------------------------------------------------- dados da busca e dos gráficos
@router.get("/dados/longo-prazo/busca")
def dados_busca(q: str = ""):
    with dados.abrir() as con, tela.abrir_mercado() as con_m:
        return {"itens": tela.procurar(con, con_m, q)}


def _desenhar(ticker: str, grafico):
    with dados.abrir() as con, tela.abrir_mercado() as con_m:
        achado = tela.achar(con, con_m, ticker)
        if achado is None:
            raise HTTPException(404)
        return grafico(con_m, *achado)


@router.get("/dados/longo-prazo/preco/{ticker}")
def dados_preco(ticker: str):
    return _desenhar(ticker, lambda con_m, t, selo: tela.grafico_preco(con_m, t, selo, fin.hoje()))


@router.get("/dados/longo-prazo/dividendos/{ticker}")
def dados_dividendos(ticker: str, passo: str = "ano"):
    passo = filtros.escolha(passo, tela.PERIODOS, "ano")
    return _desenhar(ticker, lambda con_m, t, _: tela.grafico_dividendos(con_m, t, passo, fin.hoje()))


@router.get("/dados/longo-prazo/resultado/{ticker}")
def dados_resultado(ticker: str, conta: str = "lucro"):
    return _desenhar(ticker, lambda con_m, t, _: tela.grafico_resultado(con_m, t, conta, fin.hoje()))
