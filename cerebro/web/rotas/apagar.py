"""Tela A pagar: contas do mês, pagar e desfazer, dívidas, contas fixas e as dívidas da planilha."""

from __future__ import annotations

import io

from fastapi import APIRouter, Request

from cerebro.financas import apagar, banco, dividas, dividas_planilha, fixas, quitacao
from cerebro.web import envios, filtros, formularios as form
from cerebro.web.base import data_br, mes_por_extenso, templates
from cerebro.web.formularios import Campos, recusar, voltar
from cerebro.web.rotas.dados import ORIGENS, SITUACOES, filtros_apagar
from comum.dinheiro import brl, quantidade, quantidade_br

router = APIRouter(prefix="/apagar")

FILTROS = ("mes", "conta", "origem", "situacao")


# ---------------------------------------------------------------- a página
def _listas(r: dict) -> dict:
    return {"atrasadas": r["atrasadas"], "abertas": [i for i in r["itens"] if i["falta"]],
            "pagas": [i for i in r["itens"] if not i["falta"]]}


def _dividas(con) -> dict:
    """Em aberto na ordem em que terminam; quitadas à parte. `quitar`: quanto custa hoje cada uma que economiza."""
    todas = dividas.listar(con)
    quitar = {d["id"]: s for d, s in quitacao.simular_todas(con) if s and s["economia"]}
    return {"quitar": quitar,
            "economiza_mais": max(quitar, key=lambda i: quitar[i]["economia"]) if len(quitar) > 1 else None,
            "dividas": sorted((d for d in todas if d["restantes"]), key=lambda d: (d["mes_final"], d["id"])),
            "quitadas": [d for d in todas if not d["restantes"]]}


def _fixas(con) -> dict:
    mes = banco.mes_atual()
    todas = fixas.listar(con)
    return {"fixas": [f for f in todas if (f["mes_fim"] or "9999") >= mes],
            "encerradas": [f for f in todas if (f["mes_fim"] or "9999") < mes]}


@router.get("")
def pagina(request: Request, mes: str = "", conta: str = "", origem: str = "", situacao: str = ""):
    m, atual = filtros.mes(mes), banco.mes_atual()
    escolhidos = filtros_apagar(conta, origem, situacao)
    with banco.sessao() as con:
        todas = apagar.do_mes(con, m)
        lista = apagar.do_mes(con, m, **escolhidos) if any(escolhidos.values()) else todas
        proximos = apagar.proximos(con, atual)
        contas = banco.contas(con, so_ativas=False)
        ativas = [c for c in contas if c["ativa"]]
        # conta fora de uso só fica no filtro enquanto há algo dela no mês, ou se é a escolhida
        no_mes = {i["conta_id"] for i in todas["itens"] + todas["atrasadas"]} | {escolhidos["conta_id"]}
        ctx = {
            "do_mes": todas, "lista": lista, **_listas(lista), **_dividas(con), **_fixas(con),
            "divida": apagar.divida_total(con), "proximos_total": sum(p["falta"] for p in proximos),
            "atraso": apagar.do_mes(con, atual, situacao="atrasada") if m == atual else None,
            "contas": ativas, "conta_padrao": banco.conta_padrao(con)["id"] if ativas else None,
            "opcoes_conta": [("", "Conta")] + [(c["id"], c["nome"]) for c in contas if c["ativa"] or c["id"] in no_mes],
            "cartoes_sem_dias": [c for c in ativas if c["tipo"] == "cartao" and not c["fatura_desde"]],
        }
    return templates.TemplateResponse(request, "apagar/index.html", {
        **ctx, **form.aviso(request), "hoje": banco.hoje().isoformat(), "mes": m, "mes_atual": atual,
        "ultimo_mes": banco.somar_meses(atual, 11),
        "mes_antes": banco.somar_meses(m, -1), "mes_depois": banco.somar_meses(m, 1),
        "filtro": {"mes": m, "conta": escolhidos["conta_id"] or "", "origem": escolhidos["origem"] or "",
                   "situacao": escolhidos["situacao"] or ""},
        "filtrado": any(escolhidos.values()),
        "opcoes_origem": [("", "Tipo"), *ORIGENS.items()],
        "opcoes_situacao": [("", "Situação"), *SITUACOES.items()]})


# ---------------------------------------------------------------- pagar e desfazer
def _na_lista(campos: dict) -> dict:
    """Os filtros que estavam valendo, para voltar à mesma lista."""
    return {k: form.texto(campos, k) for k in FILTROS}


@router.post("/pagar")
def pagar(campos: Campos):
    item_id = form.texto(campos, "item_id")
    try:
        with banco.sessao() as con:
            conta_id = form.conta(con, campos)
            pagamento = apagar.pagar(con, item_id, conta_id, form.data(campos))
            lanc = banco.lancamento(con, con.execute("SELECT lancamento_id FROM fin_pagamentos WHERE id = ?",
                                                     (pagamento,)).fetchone()[0])
    except ValueError as e:
        return voltar("/apagar", f"Não gravei o pagamento. {e}", erro=True, **_na_lista(campos))
    return voltar("/apagar", f"Pagamento gravado: {lanc['descricao']}, {brl(lanc['valor'])}, em {data_br(lanc['data'])}, "
                             f"pela conta {lanc['conta']}.", **_na_lista(campos))


@router.post("/desfazer")
def desfazer(campos: Campos):
    try:
        with banco.sessao() as con:
            item = apagar.desfazer_item(con, form.texto(campos, "item_id"))
    except ValueError as e:
        return voltar("/apagar", f"Não desfiz. {e}", erro=True, **_na_lista(campos))
    return voltar("/apagar", f"Pagamento desfeito: {item['descricao']} voltou para a lista de contas a pagar.",
                  **_na_lista(campos))


# ---------------------------------------------------------------- contas fixas
def _dados_fixa(con, campos: dict) -> dict:
    categoria = form.texto(campos, "categoria")
    return dict(descricao=form.texto(campos, "descricao"), valor=form.valor(campos),
                dia=form.inteiro(campos, "dia", "o dia do vencimento"), conta_id=form.conta(con, campos, obrigatoria=False),
                categoria=categoria if categoria in banco.categorias(con, "despesa") else "Outros",
                mes_inicio=form.mes(campos, "mes_inicio", "o primeiro mês"),
                mes_fim=form.mes(campos, "mes_fim", "o último mês") if form.texto(campos, "mes_fim") else None)


def _pagina_fixa(request: Request, con, fixa: dict | None):
    padrao = {"descricao": "", "valor": "", "dia": "", "conta_id": "", "categoria": "Contas da casa",
              "mes_inicio": banco.mes_atual(), "mes_fim": ""}
    if fixa:
        padrao = {**{k: fixa[k] if fixa[k] is not None else "" for k in padrao}, "valor": brl(fixa["valor"])[3:]}
    mes = filtros.mes(request.query_params.get("mes"))
    do_mes = con.execute("SELECT valor FROM fin_fixas_mes WHERE fixa_id = ? AND mes = ?",
                         (fixa["id"], mes)).fetchone() if fixa else None
    trocas = con.execute("SELECT mes, valor FROM fin_fixas_mes WHERE fixa_id = ? AND mes >= ? ORDER BY mes",
                         (fixa["id"], banco.mes_atual())).fetchall() if fixa else []
    return templates.TemplateResponse(request, "apagar/fixa.html", {
        **form.aviso(request), "fixa": fixa, "v": form.preenchido(request, padrao), "contas": banco.contas(con),
        "categorias": banco.categorias(con, "despesa"), "mes": mes, "mes_atual": banco.mes_atual(),
        "valor_mes": do_mes["valor"] if do_mes else (fixa or {}).get("valor"), "trocas": trocas})


def _fixa(con, fixa_id: int) -> dict | None:
    return next((f for f in fixas.listar(con) if f["id"] == fixa_id), None)


@router.get("/fixas/nova")
def nova_fixa(request: Request):
    with banco.sessao() as con:
        return _pagina_fixa(request, con, None)


@router.post("/fixas")
def criar_fixa(campos: Campos):
    try:
        with banco.sessao() as con:
            fixas.salvar(con, **_dados_fixa(con, campos))
    except ValueError as e:
        return recusar("/apagar/fixas/nova", e, campos)
    return voltar("/apagar#fixas", f"Conta fixa {form.texto(campos, 'descricao')} criada.")


@router.get("/fixas/{fixa_id:numero}")
def ver_fixa(request: Request, fixa_id: int):
    with banco.sessao() as con:
        fixa = _fixa(con, fixa_id)
        if not fixa:
            return voltar("/apagar", "Essa conta fixa não existe mais.", erro=True)
        return _pagina_fixa(request, con, fixa)


@router.post("/fixas/{fixa_id:numero}")
def editar_fixa(fixa_id: int, campos: Campos):
    try:
        with banco.sessao() as con:
            fixas.salvar(con, **_dados_fixa(con, campos), fixa_id=fixa_id)
    except ValueError as e:
        return recusar(f"/apagar/fixas/{fixa_id}", e, campos)
    return voltar("/apagar#fixas", f"Conta fixa {form.texto(campos, 'descricao')} salva.")


@router.post("/fixas/{fixa_id:numero}/valor")
def valor_do_mes(fixa_id: int, campos: Campos):
    try:
        mes, valor = form.mes(campos, "mes", "o mês"), form.valor(campos)
        with banco.sessao() as con:
            fixas.valor_do_mes(con, fixa_id, mes, valor)
            nome = _fixa(con, fixa_id)["descricao"]
    except ValueError as e:
        return voltar(f"/apagar/fixas/{fixa_id}", str(e), erro=True, mes=form.texto(campos, "mes"))
    return voltar("/apagar", f"{nome} em {mes_por_extenso(mes)}: {brl(valor)}. Nos outros meses não muda.", mes=mes)


@router.post("/fixas/{fixa_id:numero}/encerrar")
def encerrar_fixa(fixa_id: int, campos: Campos):
    try:
        mes = form.mes(campos, "mes_fim", "o último mês cobrado")
        with banco.sessao() as con:
            fixas.encerrar(con, fixa_id, mes)
            nome = _fixa(con, fixa_id)["descricao"]
    except ValueError as e:
        return voltar("/apagar", str(e), erro=True)
    return voltar("/apagar#fixas", f"{nome} encerrada: a última cobrança é a de {mes_por_extenso(mes)}.")


# ---------------------------------------------------------------- dívidas
def _primeiro_dia(texto: str) -> str:
    """O campo é só mês (AAAA-MM); a dívida guarda o primeiro dia."""
    return f"{texto}-01"


def _dados_divida(con, campos: dict) -> dict:
    return dict(descricao=form.texto(campos, "descricao"),
                data_inicio=_primeiro_dia(form.mes(campos, "data_inicio", "o mês da primeira parcela")),
                valor_parcela=form.valor(campos, "valor_parcela", "o valor da parcela"),
                qtd_parcelas=form.inteiro(campos, "qtd_parcelas", "a quantidade de parcelas"),
                dia_vencimento=form.inteiro(campos, "dia_vencimento", "o dia do vencimento"),
                conta_id=form.conta(con, campos, obrigatoria=False),
                pagas_inicio=form.inteiro(campos, "pagas_inicio", "as parcelas já pagas", 0))


def _juros(campos: dict) -> tuple | None:
    """O que foi informado, para `quitacao.salvar_divida`."""
    origem = form.texto(campos, "juros_origem")
    if origem == "taxa":
        try:
            return origem, quantidade(form.texto(campos, "juros_taxa").replace("%", "")), None
        except ValueError:
            raise ValueError("Escreva os juros por mês só com o número, como 1,78.") from None
    if origem == "emprestado":
        return origem, form.valor(campos, "juros_emprestado", "o valor que você pegou emprestado"), None
    if origem == "banco":
        return origem, form.valor(campos, "juros_banco", "o valor de quitação do banco"), form.data(campos, "juros_data")
    return (origem, 0, None) if origem else None


def _parecidos(con, pago: dict) -> list[dict]:
    """Gastos já lançados que podem ser o pagamento digitado, para perguntar."""
    try:
        return quitacao.gastos_parecidos(con, form.conta(con, pago, "pago_conta"), form.valor(pago, "pago_valor"),
                                      form.data(pago, "pago_em"))
    except ValueError:
        return []


def _quitacao(request: Request, con, d: dict) -> dict:
    """A simulação pedida no endereço (`em`, `parcelas`) e o formulário de quem já quitou."""
    q = request.query_params
    try:
        em = banco.validar_data(q.get("em", ""))
    except ValueError:
        em = None
    n = q.get("parcelas", "")
    quantas = min(int(n), d["restantes"]) or None if n.isdecimal() and len(n) < 8 else None
    s, agora = quitacao.simular(con, d, em, quantas), quitacao.simular(con, d, None, quantas)
    da_conta = banco.conta(con, d["conta_id"]) if d["conta_id"] else None
    conta = da_conta if da_conta and da_conta["ativa"] else next((c for c in banco.contas(con) if c["tipo"] != "cartao"), None)
    pago = form.preenchido(request, {"pago_em": banco.hoje().isoformat(), "pago_conta": conta["id"] if conta else "",
                                     "pago_valor": ""})
    return {"s": s, "quantas": quantas or d["restantes"], "nao_quita": quitacao.por_que_nao_quita(con, d),
            "estimado": agora and agora["valor"], "pago": pago,
            "quitando": "pago_em" in q, "parecidos": _parecidos(con, pago) if q.get("erro") and "pago_em" in q else [],
            "taxa": f"{100 * d['juros_mes']:.2f}".replace(".", ",") if d["juros_mes"] is not None else ""}


def _pagina_divida(request: Request, con, d: dict | None):
    padrao = {"descricao": "", "valor_parcela": "", "qtd_parcelas": "", "data_inicio": banco.mes_atual(),
              "dia_vencimento": "", "conta_id": "", "pagas_inicio": "0", "juros_origem": "", "juros_taxa": "",
              "juros_emprestado": "", "juros_banco": "", "juros_data": banco.hoje().isoformat()}
    pagamentos, item, quitar = [], None, {}
    if d:
        padrao |= {k: d[k] if d[k] is not None else padrao[k] for k in padrao if k in d}
        padrao |= {"data_inicio": d["data_inicio"][:7], "valor_parcela": brl(d["valor_parcela"])[3:]}
        if d["juros_origem"] == "taxa":
            padrao["juros_taxa"] = quantidade_br(round(100 * d["juros_mes"], 8))
        elif d["juros_origem"]:
            padrao["juros_" + d["juros_origem"]] = brl(d["juros_informado"])[3:]
        pagamentos = con.execute("SELECT l.id, l.data, l.valor, c.nome AS conta FROM fin_lancamentos l JOIN fin_contas c "
                                 "ON c.id = l.conta_id WHERE l.divida_id = ? ORDER BY l.data DESC, l.id DESC",
                                 (d["id"],)).fetchall()
        item, quitar = apagar.proxima_parcela(con, d["id"]), _quitacao(request, con, d)
    return templates.TemplateResponse(request, "apagar/divida.html", {
        **form.aviso(request), **quitar, "d": d, "v": form.preenchido(request, padrao), "contas": banco.contas(con),
        "hoje": banco.hoje().isoformat(), "confirmar_qtd": "confirmar" in request.query_params,
        "pagamentos": pagamentos, "proxima": item[-7:] if item else None})


@router.get("/dividas/nova")
def nova_divida(request: Request):
    with banco.sessao() as con:
        return _pagina_divida(request, con, None)


@router.post("/dividas")
def criar_divida(campos: Campos):
    try:
        with banco.sessao() as con:
            quitacao.salvar_divida(con, _juros(campos), **_dados_divida(con, campos))
    except ValueError as e:
        return recusar("/apagar/dividas/nova", e, campos)
    return voltar("/apagar#dividas", f"Dívida {form.texto(campos, 'descricao')} criada.")


CONSELHO = "Envie uma cópia só com a aba das dívidas."


# as rotas da planilha vêm antes de /dividas/{divida_id}
@router.get("/dividas/planilha")
def planilha(request: Request):
    return templates.TemplateResponse(request, "apagar/planilha.html", {
        **form.aviso(request), "campo_arquivo": envios.campo_arquivo(CONSELHO)})


@router.post("/dividas/planilha")
def enviar_planilha(campos: Campos):
    try:
        nome, conteudo = envios.receber(campos.get("arquivo"), CONSELHO)
        linhas = dividas_planilha.ler(io.BytesIO(conteudo))
        if not linhas:
            raise ValueError(f'A aba "{dividas_planilha.ABA}" não tem nenhuma dívida.')
    except ValueError as e:
        return voltar("/apagar/dividas/planilha", str(e), erro=True)
    return voltar("/apagar/dividas/planilha/conferir", envio=envios.guardar({"arquivo": nome, "linhas": linhas}))


CAMPOS_LINHA = ("incluir", "descricao", "valor", "qtd", "inicio", "dia", "conta", "pagas")


def _digitadas(con, linhas: list[dict], respostas: list[dict] | None) -> list[dict]:
    """Cada linha da planilha com o que vai em cada campo: a resposta já dada ou o que foi lido."""
    saida, vistas = [], set()
    for i, x in enumerate(linhas):
        gravada = bool(con.execute("SELECT 1 FROM fin_dividas WHERE chave_importacao = ?", (x["chave"],)).fetchone())
        v = respostas[i] if respostas else {
            "incluir": "" if x["chave"] in vistas else "sim", "descricao": x["descricao"],
            "valor": brl(x["valor_parcela"])[3:] if x["valor_parcela"] else "", "qtd": x["qtd_parcelas"] or "",
            "inicio": (x["inicio"] or "")[:7], "dia": x["dia_vencimento"] or "",
            "conta": dividas_planilha.sugerir_conta(con, x["banco"]) or "", "pagas": x["pagas_sugeridas"]}
        vistas.add(x["chave"])
        saida.append({**x, "gravada": gravada, "v": v})
    return saida


@router.get("/dividas/planilha/conferir")
def conferir_planilha(request: Request, envio: str = ""):
    guardado = envios.ler(envio)
    if not guardado or "linhas" not in guardado:
        return voltar("/apagar/dividas/planilha", envios.VENCIDO, erro=True)
    with banco.sessao() as con:
        linhas = _digitadas(con, guardado["linhas"], guardado.get("respostas"))
        return templates.TemplateResponse(request, "apagar/conferir.html", {
            **form.aviso(request), "envio": envio, "arquivo": guardado["arquivo"], "linhas": linhas,
            "contas": banco.contas(con), "novas": sum(1 for x in linhas if not x["gravada"])}, headers=envios.SEM_GUARDAR)


def _conferida(con, x: dict, r: dict) -> dict:
    """Linha da planilha com as respostas, pronta para `dividas_planilha.gravar`."""
    try:
        return {"chave": x["chave"], "descricao": r["descricao"], "valor_parcela": form.valor(r, "valor", "o valor da parcela"),
                "qtd_parcelas": form.inteiro(r, "qtd", "a quantidade de parcelas"),
                "inicio": _primeiro_dia(form.mes(r, "inicio", "o mês da primeira parcela")),
                "dia_vencimento": form.inteiro(r, "dia", "o dia do vencimento"),
                "conta_id": form.conta(con, r, "conta", obrigatoria=False),
                "pagas": form.inteiro(r, "pagas", "as parcelas já pagas", 0)}
    except ValueError as e:
        raise ValueError(f"{r['descricao'] or x['descricao'] or 'Dívida sem descrição'}: {e}") from None


@router.post("/dividas/planilha/gravar")
def gravar_planilha(campos: Campos):
    envio = form.texto(campos, "envio")
    guardado = envios.ler(envio)
    if not guardado or "linhas" not in guardado:
        return voltar("/apagar/dividas/planilha", envios.VENCIDO, erro=True)
    respostas = [{c: form.texto(campos, f"{c}_{i}") for c in CAMPOS_LINHA} for i in range(len(guardado["linhas"]))]
    try:
        with banco.sessao() as con:
            escolhidas = [_conferida(con, x, r) for x, r in zip(guardado["linhas"], respostas) if r["incluir"]]
            if not escolhidas:
                raise ValueError("Marque pelo menos uma dívida para gravar.")
            r = dividas_planilha.gravar(con, escolhidas)
    except ValueError as e:
        envios.guardar({**guardado, "respostas": respostas}, envio)
        return voltar("/apagar/dividas/planilha/conferir", f"Nada foi gravado. {e}", erro=True, envio=envio)
    envios.apagar(envio)
    texto = "1 dívida gravada." if r["novas"] == 1 else f"{r['novas']} dívidas gravadas."
    if r["ja_existiam"]:
        texto += " 1 já existia e não mudou." if r["ja_existiam"] == 1 else f" {r['ja_existiam']} já existiam e não mudaram."
    return voltar("/apagar#dividas", texto)


@router.post("/dividas/planilha/cancelar")
def cancelar_planilha(campos: Campos):
    envios.apagar(form.texto(campos, "envio"))
    return voltar("/apagar", "Conferência cancelada. Nenhuma dívida foi gravada.")


@router.get("/dividas/{divida_id:numero}")
def ver_divida(request: Request, divida_id: int):
    with banco.sessao() as con:
        d = dividas.obter(con, divida_id)
        if not d:
            return voltar("/apagar", "Essa dívida não existe mais.", erro=True)
        return _pagina_divida(request, con, d)


@router.post("/dividas/{divida_id:numero}")
def editar_divida(divida_id: int, campos: Campos):
    try:
        with banco.sessao() as con:
            if not dividas.obter(con, divida_id):
                return voltar("/apagar", "Essa dívida não existe mais.", erro=True)
            quitacao.salvar_divida(con, _juros(campos), divida_id, **_dados_divida(con, campos),
                                   confirmado=form.texto(campos, "confirmo_qtd") == form.texto(campos, "qtd_parcelas"))
    except dividas.PrecisaConfirmar as e:
        return recusar(f"/apagar/dividas/{divida_id}", e, {**campos, "confirmar": "1"})
    except ValueError as e:
        return recusar(f"/apagar/dividas/{divida_id}", e, campos)
    return voltar("/apagar#dividas", f"Dívida {form.texto(campos, 'descricao')} salva.")


@router.post("/dividas/{divida_id:numero}/quitar")
def quitar_divida(divida_id: int, campos: Campos):
    pagina_ = f"/apagar/dividas/{divida_id}"
    try:
        with banco.sessao() as con:
            valor, mesmo = form.valor(campos, "pago_valor", "o valor pago"), form.texto(campos, "mesmo")
            parcelas = form.inteiro(campos, "parcelas", "quantas parcelas você quitou")
            quitacao.quitar(con, divida_id, parcelas, form.data(campos, "pago_em"), form.conta(con, campos, "pago_conta"), valor,
                            form.inteiro(campos, "faltavam", "quantas parcelas faltavam"),
                            int(mesmo) if mesmo.isdecimal() and len(mesmo) < 19 else None)
            d = dividas.obter(con, divida_id)
    except ValueError as e:
        return recusar(pagina_, f"Não gravei a quitação. {e}", campos)
    economia = d["quitacoes"][-1]["faltava"] - d["quitacoes"][-1]["valor"]
    texto = f"Dívida {d['descricao']} quitada." if not d["restantes"] else \
        f"Parcelas de {d['descricao']} quitadas antes da hora: {parcelas}. Agora termina em {mes_por_extenso(d['mes_final'])}."
    return voltar(pagina_, texto + (f" Você economizou {brl(economia)}." if economia > 0 else ""))


@router.post("/dividas/{divida_id:numero}/quitacoes/{quitacao_id:numero}/desfazer")
def desfazer_quitacao(divida_id: int, quitacao_id: int):
    pagina_ = f"/apagar/dividas/{divida_id}"
    try:
        with banco.sessao() as con:
            q = quitacao.desfazer(con, divida_id, quitacao_id)
    except ValueError as e:
        return voltar(pagina_, str(e), erro=True)
    return voltar(pagina_, "Quitação desfeita: as parcelas voltaram para A pagar" + (
        ". O gasto continua em Gastos, porque o dinheiro saiu mesmo da conta." if q["gasto_ficou"] else " e o gasto saiu."))


@router.post("/dividas/{divida_id:numero}/excluir")
def excluir_divida(divida_id: int, campos: Campos):
    if form.texto(campos, "confirmo") != "sim":
        return voltar(f"/apagar/dividas/{divida_id}", "Marque a caixa de confirmação para apagar a dívida.",
                      erro=True)
    with banco.sessao() as con:
        d = dividas.obter(con, divida_id)
        if d:
            dividas.excluir(con, divida_id)
    if not d:
        return voltar("/apagar", "Essa dívida não existe mais.", erro=True)
    return voltar("/apagar#dividas", f"Dívida {d['descricao']} apagada. Os pagamentos já feitos continuam em Gastos.")
