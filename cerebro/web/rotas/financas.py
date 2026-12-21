"""Páginas de finanças pessoais: lançamentos do mês, contas, dívidas e importação de extrato.

Sem JavaScript: formulários HTML com POST e redirecionamento (303) com aviso na URL.
"""
from __future__ import annotations

import re
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse

from cerebro.financas import banco, dividas, importar
from cerebro.web.base import templates
from comum.dinheiro import centavos

router = APIRouter()


def _volta(caminho: str, aviso: str, erro: bool = False, **extra) -> RedirectResponse:
    q = {k: v for k, v in extra.items() if v}
    q["aviso"] = aviso
    if erro:
        q["erro"] = "1"
    return RedirectResponse(f"{caminho}?{urlencode(q)}", status_code=303)


def _mes(texto: str | None) -> str:
    return texto if texto and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", texto) else banco.mes_atual()


def _base(request: Request, ativo: str = "financas") -> dict:
    p = request.query_params
    return {"ativo": ativo, "aviso": p.get("aviso", ""), "aviso_tipo": "erro" if p.get("erro") else ""}


def _int(texto: str | None) -> int | None:
    return int(texto) if texto and str(texto).strip().isdigit() else None


NOMES_MES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
             "setembro", "outubro", "novembro", "dezembro"]


def _nome_mes(mes: str) -> str:
    return f"{NOMES_MES[int(mes[5:7]) - 1]} de {mes[:4]}"


# ---------------------------------------------------------------- página principal
@router.get("/financas")
def pagina(request: Request, mes: str | None = None):
    mes = _mes(mes)
    with banco.sessao() as con:
        cs = banco.contas(con)
        divs = dividas.listar(con, mes_ref=banco.mes_atual())
        ctx = {
            **_base(request), "mes": mes, "nome_mes": _nome_mes(mes),
            "mes_anterior": banco.somar_meses(mes, -1), "mes_seguinte": banco.somar_meses(mes, 1),
            "eh_mes_atual": mes == banco.mes_atual(), "hoje": banco.hoje().isoformat(),
            "contas": cs, "saldo_contas": sum(c["saldo"] for c in cs),
            "totais": banco.totais_mes(con, mes), "lancamentos": banco.lancamentos_mes(con, mes),
            "por_categoria": banco.por_categoria(con, mes),
            "categorias_despesa": banco.categorias(con, "despesa"),
            "categorias_receita": banco.categorias(con, "receita"),
            "dividas": [d for d in divs if d["restantes"] > 0],
            "quitadas": [d for d in divs if d["restantes"] == 0],
            "dividas_total": sum(d["total_restante"] for d in divs),
            "dividas_mes": sum(d["valor_parcela"] for d in divs if d["status"] in ("PAGAR", "ATRASADA")),
            "conta_padrao": banco.conta_padrao(con)["id"] if cs else None,
        }
    return templates.TemplateResponse(request, "financas/index.html", ctx)


# ---------------------------------------------------------------- lançamentos
def _dados_lanc(tipo, valor, conta_id, conta_destino_id):
    v = centavos(valor)
    if v <= 0:
        raise ValueError("O valor precisa ser maior que zero.")
    if tipo not in banco.TIPOS_LANC:
        raise ValueError("Escolha o tipo do lançamento.")
    return v, int(conta_id), _int(conta_destino_id)


@router.post("/financas/lancamentos")
def criar_lancamento(data: str = Form(...), descricao: str = Form(""), valor: str = Form(...),
                     tipo: str = Form("despesa"), categoria: str = Form(""), conta_id: str = Form(...),
                     conta_destino_id: str = Form("")):
    mes = data[:7] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", data or "") else None
    try:
        v, cid, destino = _dados_lanc(tipo, valor, conta_id, conta_destino_id)
        with banco.sessao() as con:
            cat = categoria if categoria in banco.categorias(con) else None
            lid = banco.lancar(con, data, descricao, v, tipo, cid, categoria=cat, conta_destino_id=destino)
    except ValueError as e:
        return _volta("/financas", f"Não gravei: {e}", erro=True, mes=mes)
    return _volta("/financas", f"Lançamento #{lid} gravado.", mes=mes)


@router.get("/financas/lancamentos/{lid}")
def editar_lancamento_form(request: Request, lid: int):
    with banco.sessao() as con:
        l = banco.lancamento(con, lid)
        if not l:
            return _volta("/financas", f"Lançamento #{lid} não existe.", erro=True)
        ctx = {**_base(request), "l": l, "contas": banco.contas(con, so_ativas=False),
               "categorias": banco.categorias(con), "tipos": banco.TIPOS_LANC}
    return templates.TemplateResponse(request, "financas/lancamento.html", ctx)


@router.post("/financas/lancamentos/{lid}")
def editar_lancamento(lid: int, data: str = Form(...), descricao: str = Form(""), valor: str = Form(...),
                      tipo: str = Form(...), categoria: str = Form(""), conta_id: str = Form(...),
                      conta_destino_id: str = Form("")):
    try:
        v, cid, destino = _dados_lanc(tipo, valor, conta_id, conta_destino_id)
        with banco.sessao() as con:
            cat = categoria if categoria in banco.categorias(con) else None
            banco.editar(con, lid, data, descricao, v, tipo, cid, cat, destino)
    except ValueError as e:
        return _volta(f"/financas/lancamentos/{lid}", f"Não salvei: {e}", erro=True)
    return _volta("/financas", f"Lançamento #{lid} alterado.", mes=data[:7])


@router.post("/financas/lancamentos/{lid}/excluir")
def excluir_lancamento(lid: int, mes: str = Form("")):
    with banco.sessao() as con:
        l = banco.excluir(con, lid)
    if not l:
        return _volta("/financas", f"Lançamento #{lid} não existe.", erro=True, mes=mes)
    return _volta("/financas", f"Lançamento #{lid} apagado ({l['descricao']}).", mes=mes or l["data"][:7])


# ---------------------------------------------------------------- contas
@router.get("/financas/contas")
def pagina_contas(request: Request):
    with banco.sessao() as con:
        ctx = {**_base(request), "contas": banco.contas(con, so_ativas=False), "tipos": banco.TIPOS_CONTA}
    return templates.TemplateResponse(request, "financas/contas.html", ctx)


@router.post("/financas/contas")
def criar_conta(nome: str = Form(...), tipo: str = Form("corrente"), saldo_inicial: str = Form("0")):
    try:
        with banco.sessao() as con:
            banco.salvar_conta(con, nome, tipo, centavos(saldo_inicial or "0"))
    except (ValueError, Exception) as e:     # nome repetido cai aqui (UNIQUE)
        return _volta("/financas/contas", f"Não criei a conta: {e}", erro=True)
    return _volta("/financas/contas", f"Conta {nome.strip()} criada.")


@router.post("/financas/contas/{conta_id}")
def editar_conta(conta_id: int, nome: str = Form(...), tipo: str = Form(...),
                 saldo_inicial: str = Form("0"), ativa: str = Form("")):
    try:
        with banco.sessao() as con:
            banco.salvar_conta(con, nome, tipo, centavos(saldo_inicial or "0"), conta_id, ativa == "sim")
    except Exception as e:
        return _volta("/financas/contas", f"Não salvei: {e}", erro=True)
    return _volta("/financas/contas", f"Conta {nome.strip()} salva.")


# ---------------------------------------------------------------- dívidas
def _dados_divida(descricao, data_inicio, valor_parcela, qtd_parcelas, dia_vencimento, conta_id, pagas):
    mes = data_inicio.strip()
    if re.fullmatch(r"\d{4}-\d{2}", mes):          # campo type=month
        mes += "-01"
    return dict(descricao=descricao, data_inicio=mes, valor_parcela=centavos(valor_parcela),
                qtd_parcelas=int(qtd_parcelas), dia_vencimento=int(dia_vencimento),
                conta_id=_int(conta_id), pagas_inicio=int(pagas or 0))


@router.post("/financas/dividas")
def criar_divida(descricao: str = Form(...), data_inicio: str = Form(...), valor_parcela: str = Form(...),
                 qtd_parcelas: str = Form(...), dia_vencimento: str = Form("10"), conta_id: str = Form(""),
                 pagas_inicio: str = Form("0")):
    try:
        with banco.sessao() as con:
            did = dividas.salvar(con, **_dados_divida(descricao, data_inicio, valor_parcela, qtd_parcelas,
                                                      dia_vencimento, conta_id, pagas_inicio))
    except ValueError as e:
        return _volta("/financas", f"Não cadastrei a dívida: {e}", erro=True)
    return RedirectResponse(f"/financas?{urlencode({'aviso': f'Dívida #{did} cadastrada.'})}#dividas",
                            status_code=303)


@router.get("/financas/dividas/{did}")
def editar_divida_form(request: Request, did: int):
    with banco.sessao() as con:
        d = dividas.obter(con, did)
        if not d:
            return _volta("/financas", f"Dívida #{did} não existe.", erro=True)
        pagamentos = [dict(r) for r in con.execute(
            "SELECT id, data, valor FROM fin_lancamentos WHERE divida_id = ? ORDER BY data, id", (did,))]
        ctx = {**_base(request), "d": d, "contas": banco.contas(con), "pagamentos": pagamentos}
    return templates.TemplateResponse(request, "financas/divida.html", ctx)


@router.post("/financas/dividas/{did}")
def editar_divida(did: int, descricao: str = Form(...), data_inicio: str = Form(...),
                  valor_parcela: str = Form(...), qtd_parcelas: str = Form(...),
                  dia_vencimento: str = Form("10"), conta_id: str = Form(""), pagas_inicio: str = Form("0")):
    try:
        with banco.sessao() as con:
            dividas.salvar(con, divida_id=did, **_dados_divida(descricao, data_inicio, valor_parcela,
                                                               qtd_parcelas, dia_vencimento, conta_id,
                                                               pagas_inicio))
    except ValueError as e:
        return _volta(f"/financas/dividas/{did}", f"Não salvei: {e}", erro=True)
    return _volta("/financas", f"Dívida #{did} alterada.")


@router.post("/financas/dividas/{did}/pagar")
def pagar_divida(did: int):
    try:
        with banco.sessao() as con:
            lid, d = dividas.pagar(con, did)
    except ValueError as e:
        return _volta("/financas", str(e), erro=True)
    fim = "Dívida quitada." if d["restantes"] == 0 else f"Faltam {d['restantes']} parcelas."
    return _volta("/financas", f"Parcela de {d['descricao']} paga (lançamento #{lid}). {fim}")


@router.post("/financas/dividas/{did}/excluir")
def excluir_divida(did: int, confirmo: str = Form("")):
    if confirmo != "sim":
        return _volta(f"/financas/dividas/{did}", "Marque a confirmação para apagar a dívida.", erro=True)
    with banco.sessao() as con:
        dividas.excluir(con, did)
    return _volta("/financas", f"Dívida #{did} apagada.")


# ---------------------------------------------------------------- importação e regras
@router.get("/financas/importar")
def pagina_importar(request: Request):
    with banco.sessao() as con:
        regras = banco.regras(con)
        agrupadas: dict[str, list] = {}
        for r in regras:
            agrupadas.setdefault(r["categoria"], []).append(r)
        ctx = {**_base(request), "contas": banco.contas(con), "regras": agrupadas,
               "categorias": banco.categorias(con)}
    return templates.TemplateResponse(request, "financas/importar.html", ctx)


@router.post("/financas/importar")
async def enviar_extrato(conta_id: str = Form(...), arquivo: UploadFile = File(...)):
    conteudo = await arquivo.read()
    if not conteudo:
        return _volta("/financas/importar", "O arquivo veio vazio.", erro=True)
    if len(conteudo) > 5_000_000:
        return _volta("/financas/importar", "Arquivo grande demais (máx. 5 MB).", erro=True)
    try:
        transacoes = importar.ler_arquivo(arquivo.filename or "", conteudo)
        with banco.sessao() as con:
            r = importar.importar(con, int(conta_id), transacoes)
    except ValueError as e:
        return _volta("/financas/importar", f"Não importei: {e}", erro=True)
    meses = sorted({t["data"][:7] for t in transacoes})
    return _volta("/financas", f"Extrato importado: {r['novos']} novos, {r['duplicados']} já existiam"
                               f"{', ' + str(r['ignorados']) + ' com valor zero' if r['ignorados'] else ''}.",
                  mes=meses[-1] if meses else None)


@router.post("/financas/regras")
def criar_regra(palavra: str = Form(...), categoria: str = Form(...)):
    try:
        with banco.sessao() as con:
            banco.salvar_regra(con, palavra, categoria)
    except ValueError as e:
        return _volta("/financas/importar", str(e), erro=True)
    return _volta("/financas/importar", f"Regra salva: \"{banco.normalizar(palavra)}\" vai para {categoria}.")


@router.post("/financas/regras/{rid}/excluir")
def apagar_regra(rid: int):
    with banco.sessao() as con:
        banco.excluir_regra(con, rid)
    return _volta("/financas/importar", "Regra apagada.")
