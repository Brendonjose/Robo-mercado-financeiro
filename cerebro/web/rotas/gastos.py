"""Tela Gastos: lançamentos, receitas e despesas, contas e cartões, importação de extrato e regras.

Os endereços antigos (/financas) redirecionam para cá ou para A pagar.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from cerebro.financas import apagar, banco, conciliar, gastos, importar, resumo
from cerebro.web import envios, filtros, formularios as form
from cerebro.web.base import templates
from cerebro.web.formularios import Campos, recusar, voltar
from comum.dinheiro import ValorAlto, brl

router = APIRouter()

PERIODO_PADRAO = "6m"
POR_VEZ = 30                    # lançamentos à vista; "Ver mais" soma outros tantos
DE_INVESTIMENTO = ("Este lançamento veio de uma compra, venda ou provento. Para mudar ou apagar, "
                   "use Investimentos.")
NOMES_TIPO = {"despesa": "Gasto", "receita": "Receita", "transferencia": "Transferência"}


# ---------------------------------------------------------------- a página
def _por_mes(lancamentos: list[dict]) -> list[tuple[str, list[dict]]]:
    meses: dict[str, list[dict]] = {}
    for x in lancamentos:
        meses.setdefault(x["data"][:7], []).append(x)
    return list(meses.items())


def _futuro_do_mes(con) -> dict:
    """Receitas e despesas deste mês com data depois de hoje, que os números do alto já somam."""
    amanha, mes = banco.hoje() + timedelta(days=1), banco.mes_atual()
    r = gastos.resumo(con, amanha.isoformat(), banco.dia_no_mes(mes, 31))
    return {"receitas": r["receitas"], "despesas": r["despesas"]}


def _contas(con) -> dict:
    """Contas com o saldo; cartões com o que falta pagar neles (a soma é a parte "cartões" da dívida total)."""
    todas, devido = banco.contas(con), apagar.divida_dos_cartoes(con)
    return {"contas_saldo": [c for c in todas if c["tipo"] != "cartao"],
            "cartoes": [{**c, "deve": devido[c["id"]]} for c in todas if c["tipo"] == "cartao"],
            "saldo": resumo.saldo_contas(con)}


def _opcoes_conta(con, escolhida: int | None) -> list[tuple]:
    """Conta fora de uso só fica no filtro se tem lançamento (para o histórico ser achado) ou se é a escolhida."""
    ficam = {escolhida} | {r[0] for r in con.execute(
        "SELECT conta_id FROM fin_lancamentos UNION SELECT conta_destino_id FROM fin_lancamentos")}
    return [("", "Conta")] + [(c["id"], c["nome"]) for c in banco.contas(con, so_ativas=False)
                              if c["ativa"] or c["id"] in ficam]


@router.get("/gastos")
def pagina(request: Request, p: str = "", de: str = "", ate: str = "", categoria: str = "", conta: str = "", q: str = "",
           n: str = ""):
    p = filtros.escolha(p, dict(filtros.PERIODOS), PERIODO_PADRAO)
    inicio, fim, ate_hoje = filtros.periodo_gastos(p, de, ate)
    conta_id, limite = filtros.inteiro(conta), filtros.inteiro(n, 1, 100_000) or POR_VEZ
    with banco.sessao() as con:
        filtro = (categoria.strip() or None, conta_id, q, limite)
        lista = gastos.lancamentos(con, inicio, fim, *filtro)
        meses = gastos.resumo(con, inicio, fim, *filtro[:3])["meses"] if p not in ("tudo", "datas") else []
        partido = meses and meses[0]["mes"] == inicio[:7] and not inicio.endswith("-01")
        amanha = (banco.hoje() + timedelta(days=1)).isoformat()
        futuros = gastos.lancamentos(con, amanha, "9999-12-31", *filtro, mais_novos=False)
        ctx = {
            **_contas(con), "totais": banco.totais_mes(con, banco.mes_atual()), "futuro_do_mes": _futuro_do_mes(con),
            "futuros": futuros["lancamentos"] if ate_hoje else [], "total_futuros": futuros["total"],
            "tem_futuro": banco.tem_lancamento_futuro(con), "ate_hoje": ate_hoje,
            "mes_partido": inicio if partido else "",
            "meses": _por_mes(lista["lancamentos"]), "total": lista["total"], "a_vista": len(lista["lancamentos"]),
            "tem_lancamento": bool(con.execute("SELECT 1 FROM fin_lancamentos LIMIT 1").fetchone()),
            "opcoes_conta": _opcoes_conta(con, conta_id),
            "opcoes_categoria": [("", "Categoria")] + [(r[0], r[0]) for r in con.execute(
                "SELECT nome FROM fin_categorias UNION SELECT DISTINCT categoria FROM fin_lancamentos ORDER BY 1")],
        }
    return templates.TemplateResponse(request, "gastos/index.html", {
        **ctx, **form.aviso(request), "mes_atual": banco.mes_atual(), "periodos": filtros.PERIODOS, "p_atual": p,
        "periodo_padrao": PERIODO_PADRAO, "de": de, "ate": ate, "categoria": categoria.strip(), "conta": conta_id or "",
        "q": q, "limite": limite, "ver_mais": "/gastos?" + urlencode({k: v for k, v in {
            "p": p, "de": de, "ate": ate, "categoria": categoria.strip(), "conta": conta_id or "", "q": q,
            "n": limite + POR_VEZ}.items() if v})})


# ---------------------------------------------------------------- lançamentos
def _dados_lancamento(con, campos: dict) -> dict:
    tipo = form.texto(campos, "tipo")
    if tipo not in banco.TIPOS_LANC:
        raise ValueError("Escolha se é gasto, receita ou transferência.")
    categoria = form.texto(campos, "categoria")
    return dict(data=form.data(campos), descricao=form.texto(campos, "descricao"), valor=form.valor(campos), tipo=tipo,
                conta_id=form.conta(con, campos), categoria=categoria if categoria in banco.categorias(con) else None,
                conta_destino_id=form.conta(con, campos, "conta_destino_id") if tipo == "transferencia" else None)


def _pagina_lancamento(request: Request, con, lanc: dict | None):
    contas = banco.contas(con, so_ativas=lanc is None)
    if lanc:
        padrao = {k: lanc[k] if lanc[k] is not None else "" for k in ("tipo", "descricao", "data", "conta_id",
                                                                     "conta_destino_id", "categoria")}
        padrao["valor"] = brl(lanc["valor"])[3:]
    else:
        padrao = {"tipo": "despesa", "valor": "", "descricao": "", "categoria": "", "conta_destino_id": "",
                  "conta_id": banco.conta_padrao(con)["id"] if contas else "", "data": banco.hoje().isoformat()}
    v = form.preenchido(request, padrao)
    v["tipo"] = filtros.escolha(v["tipo"], NOMES_TIPO, "despesa")
    pagamentos = apagar.pagamentos_do_lancamento(con, lanc["id"]) if lanc else []
    quitacao = banco.quitacao_do_lancamento(con, lanc["id"]) if lanc else None
    return templates.TemplateResponse(request, "gastos/lancamento.html", {
        **form.aviso(request), "l": lanc, "v": v, "contas": contas, "tipos": NOMES_TIPO,
        "categorias": {t: banco.categorias(con, t) for t in ("despesa", "receita")},
        "quitacao": quitacao, "pagamento": "quitacao" if quitacao else pagamentos[0]["origem"] if pagamentos else ("parcela" if lanc and lanc["divida_id"] else None)})


@router.get("/gastos/lancamentos/novo")
def novo_lancamento(request: Request):
    with banco.sessao() as con:
        return _pagina_lancamento(request, con, None)


@router.post("/gastos/lancamentos")
def criar_lancamento(campos: Campos):
    try:
        with banco.sessao() as con:
            d = _dados_lancamento(con, campos)
            banco.lancar(con, **d)
    except ValueError as e:
        return recusar("/gastos/lancamentos/novo", e, campos)
    nome = NOMES_TIPO[d["tipo"]]
    return voltar("/gastos", f"{nome} de {brl(d['valor'])} {'gravado' if d['tipo'] == 'despesa' else 'gravada'}.")


@router.get("/gastos/lancamentos/{lid:numero}")
def ver_lancamento(request: Request, lid: int):
    with banco.sessao() as con:
        lanc = banco.lancamento(con, lid)
        if not lanc:
            return voltar("/gastos", "Esse lançamento não existe mais.", erro=True)
        return _pagina_lancamento(request, con, lanc)


def _editavel(con, lid: int) -> dict:
    lanc = banco.lancamento(con, lid)
    if not lanc:
        raise ValueError("Esse lançamento não existe mais.")
    if lanc["origem"] == "investimento":
        raise ValueError(DE_INVESTIMENTO)
    return lanc


@router.post("/gastos/lancamentos/{lid:numero}")
def editar_lancamento(lid: int, campos: Campos):
    try:
        with banco.sessao() as con:
            _editavel(con, lid)
            banco.editar(con, lid, **_dados_lancamento(con, campos))
    except ValueError as e:
        return recusar(f"/gastos/lancamentos/{lid}", e, campos)
    return voltar("/gastos", "Lançamento salvo.")


@router.post("/gastos/lancamentos/{lid:numero}/excluir")
def excluir_lancamento(lid: int):
    try:
        with banco.sessao() as con:
            _editavel(con, lid)
            lanc = banco.excluir(con, lid)
    except ValueError as e:
        return voltar("/gastos", str(e), erro=True)
    texto = f"Lançamento apagado: {lanc['descricao'] or NOMES_TIPO[lanc['tipo']]}, {brl(lanc['valor'])}."
    if lanc["pagamento"] == "quitacao":
        texto += " Era a quitação de uma dívida: as parcelas voltaram para A pagar."
    elif lanc["pagamento"] or lanc["divida_id"]:
        texto += " A conta que ele pagava voltou para A pagar."
    return voltar("/gastos", texto)


# ---------------------------------------------------------------- contas e cartões
def _dados_conta(campos: dict, atual: dict | None) -> dict:
    tipo = form.texto(campos, "tipo")
    if tipo not in banco.TIPOS_CONTA:
        raise ValueError("Escolha o tipo da conta.")
    dados = dict(nome=form.texto(campos, "nome"), tipo=tipo, ativa=not atual or form.texto(campos, "ativa") == "sim",
                 saldo_inicial=atual["saldo_inicial"] if atual else 0)
    if tipo != "cartao":
        # a pessoa informa o saldo de hoje; o inicial é o que falta para os lançamentos chegarem nele
        if form.texto(campos, "saldo_hoje"):
            dados["saldo_inicial"] += form.valor_ou_zero(campos, "saldo_hoje") - (atual["saldo_hoje"] if atual else 0)
        return dados
    if "devia" in campos:                    # o campo mostra o que está gravado: vazio quer dizer zero
        dados["saldo_inicial"] = -form.valor_ou_zero(campos, "devia")
    preenchidos = [c for c in ("dia_fechamento", "dia_vencimento", "fatura_desde") if form.texto(campos, c)]
    if form.texto(campos, "limpar") == "sim" or not preenchidos:
        return {**dados, "limpar_fatura": True}
    if len(preenchidos) < 3:
        raise ValueError("Preencha os três campos da fatura (dia em que fecha, dia em que vence e a partir de que mês "
                         "acompanhar) ou deixe os três vazios.")
    return {**dados, "dia_fechamento": form.inteiro(campos, "dia_fechamento", "o dia em que a fatura fecha"),
            "dia_vencimento": form.inteiro(campos, "dia_vencimento", "o dia em que a fatura vence"),
            "fatura_desde": form.mes(campos, "fatura_desde", "o mês da primeira fatura a acompanhar")}


def _conta(con, conta_id: int) -> dict | None:
    c = next((c for c in banco.contas(con, so_ativas=False) if c["id"] == conta_id), None)
    return c and {**c, "saldo_hoje": banco.saldo_ate_hoje(con, conta_id)}


def _salvar_conta(campos: dict, conta_id: int | None = None) -> str:
    """Grava e devolve o nome; ValueError com o motivo quando não dá."""
    with banco.sessao() as con:
        atual = _conta(con, conta_id) if conta_id else None
        if conta_id and not atual:
            raise ValueError("Essa conta não existe mais.")
        dados = _dados_conta(campos, atual)
        try:
            banco.salvar_conta(con, **dados, conta_id=conta_id)
        except sqlite3.IntegrityError:
            raise ValueError(f"Já existe uma conta com o nome {dados['nome']}. Escolha outro nome.") from None
    return dados["nome"]


def _pagina_conta(request: Request, c: dict | None):
    padrao = {"nome": "", "tipo": "corrente", "saldo_hoje": "", "devia": "", "dia_fechamento": "", "dia_vencimento": "",
              "fatura_desde": "", "ativa": "sim"}
    if c:
        padrao |= {k: c[k] or "" for k in ("nome", "tipo", "dia_fechamento", "dia_vencimento", "fatura_desde")}
        padrao |= {"ativa": "sim" if c["ativa"] else "",
                   "devia": brl(-c["saldo_inicial"])[3:] if c["saldo_inicial"] < 0 else
                   f"-{brl(c['saldo_inicial'])[3:]}" if c["saldo_inicial"] else ""}
    v = form.preenchido(request, padrao)
    v["tipo"] = filtros.escolha(v["tipo"], banco.TIPOS_CONTA, "corrente")
    return templates.TemplateResponse(request, "gastos/conta.html", {
        **form.aviso(request), "c": c, "v": v, "tipos": banco.TIPOS_CONTA})


@router.get("/gastos/contas")
def contas(request: Request):
    with banco.sessao() as con:
        ctx = {**_contas(con), "inativas": [c for c in banco.contas(con, so_ativas=False) if not c["ativa"]]}
    return templates.TemplateResponse(request, "gastos/contas.html", {**ctx, **form.aviso(request)})


@router.get("/gastos/contas/nova")
def nova_conta(request: Request):
    return _pagina_conta(request, None)


@router.post("/gastos/contas")
def criar_conta(campos: Campos):
    try:
        nome = _salvar_conta(campos)
    except ValueError as e:
        return recusar("/gastos/contas/nova", e, campos)
    return voltar("/gastos/contas", f"Conta {nome} criada.")


@router.get("/gastos/contas/{conta_id:numero}")
def ver_conta(request: Request, conta_id: int):
    with banco.sessao() as con:
        c = _conta(con, conta_id)
    return _pagina_conta(request, c) if c else voltar("/gastos/contas", "Essa conta não existe mais.", erro=True)


@router.post("/gastos/contas/{conta_id:numero}")
def editar_conta(conta_id: int, campos: Campos):
    try:
        nome = _salvar_conta(campos, conta_id)
    except ValueError as e:
        return recusar(f"/gastos/contas/{conta_id}", e, campos)
    return voltar("/gastos/contas", f"Conta {nome} salva.")


# ---------------------------------------------------------------- importar extrato
def _codigo(par: dict) -> str:
    return f"{par['acao']}|{par['alvo']}"


def _vistos(pares: list[dict]) -> str:
    """Resumo dos pares mostrados: se mudou na hora de gravar, a pessoa precisa ver de novo."""
    return hashlib.sha256(json.dumps([[p["i"], _codigo(p), p["incerto"]] for p in pares]).encode()).hexdigest()[:20]


def _certos(pares: list[dict]) -> dict:
    """Os que já vêm marcados: o que já está lançado e o que salvar vai marcar como pago."""
    certos = [x for x in pares if not x["incerto"]]
    paga = [x for x in certos if x["acao"] != "lancamento" or x.get("vira_pagamento")]
    return {"ja_estao": [x for x in certos if x not in paga], "vao_pagar": paga}


CONSELHO = "Baixe do banco um período menor."


@router.get("/gastos/importar")
def pagina_importar(request: Request):
    with banco.sessao() as con:
        contas_ = banco.contas(con)
    return templates.TemplateResponse(request, "gastos/importar.html", {
        **form.aviso(request), "contas": contas_, "campo_arquivo": envios.campo_arquivo(CONSELHO),
        "conta_id": filtros.inteiro(request.query_params.get("conta_id"))})


@router.post("/gastos/importar")
def enviar_extrato(campos: Campos):
    try:
        with banco.sessao() as con:
            conta_id = form.conta(con, campos)
        nome, conteudo = envios.receber(campos.get("arquivo"), CONSELHO)
        try:
            transacoes = importar.ler_arquivo(nome, conteudo)
        except importar.ErroImportacao as e:
            raise ValueError(f"Não consegui ler o arquivo: {e}") from None
        except (banco.ForaDoLimite, ValorAlto) as e:
            raise ValueError(f"Há uma linha estranha no arquivo. {e}") from None
        except (ValueError, KeyError, TypeError):
            raise ValueError("Não consegui ler o arquivo: há uma data ou um valor que não reconheço. Baixe o extrato de "
                             "novo no banco, em OFX se houver.") from None
        if not transacoes:
            raise ValueError("O arquivo não tem nenhum lançamento. Confira o período escolhido no banco.")
    except ValueError as e:
        return voltar("/gastos/importar", str(e), erro=True, conta_id=form.texto(campos, "conta_id"))
    return voltar("/gastos/importar/conferir",
                  envio=envios.guardar({"arquivo": nome, "conta_id": conta_id, "transacoes": transacoes}))


def _guardado(envio: str) -> dict | None:
    guardado = envios.ler(envio)
    return guardado if guardado and "transacoes" in guardado else None


def _saldo_depois(con, guardado: dict, pares: list[dict]) -> int | None:
    """O saldo de hoje com as respostas da tela; None se com elas a importação seria recusada."""
    marcados = {p["i"]: (p["acao"], p["alvo"]) for p in pares if p["resposta"] == p["codigo"]}
    try:
        return importar.saldo_depois(con, guardado["conta_id"], guardado["transacoes"], marcados)
    except ValueError:
        return None


@router.get("/gastos/importar/conferir")
def conferir_extrato(request: Request, envio: str = ""):
    guardado = _guardado(envio)
    if not guardado:
        return voltar("/gastos/importar", envios.VENCIDO, erro=True)
    with banco.sessao() as con:
        conta = banco.conta(con, guardado["conta_id"])
        linhas = conciliar.situacoes(con, guardado["conta_id"], guardado["transacoes"])
        respostas = guardado.get("respostas", {})
        pares = [x["par"] for x in linhas if x["par"]]
        for par in pares:
            # só vale a resposta dada a este mesmo par: se a sugestão mudou, começa do zero
            codigo, antes = _codigo(par), respostas.get(str(par["i"]))
            resposta = antes["resposta"] if antes and antes["par"] == codigo else None if par["incerto"] else codigo
            # pagamento no extrato do cartão: recusar não cria lançamento nenhum
            par.update(codigo=codigo, resposta=resposta, credito=conciliar.credito_de_pagamento(conta, par["transacao"]))
        saldo = None if conta["tipo"] == "cartao" else _saldo_depois(con, guardado, pares)
    contagem = {s: sum(1 for x in linhas if x["situacao"] == s) for s in ("repetida", "zero", "pagamento")}
    return templates.TemplateResponse(request, "gastos/conferir.html", {
        **form.aviso(request), "envio": envio, "arquivo": guardado["arquivo"], "conta": conta, "vistos": _vistos(pares),
        "incertos": [x for x in pares if x["incerto"]], **_certos(pares),
        "novas": [x for x in linhas if x["situacao"] == "nova"], "contagem": contagem,
        "saldo": saldo, "saldo_no_banco": guardado.get("saldo_no_banco", ""),
        "sem_resposta": sum(1 for x in pares if x["incerto"] and not x["resposta"])}, headers=envios.SEM_GUARDAR)


@router.post("/gastos/importar/saldo")
def saldo_do_extrato(request: Request, campos: Campos):
    """O trecho "o saldo fica" com as respostas que estão na tela. Só leitura."""
    guardado = _guardado(form.texto(campos, "envio"))
    ctx = {"motivo": "" if guardado else envios.VENCIDO}
    if guardado:
        with banco.sessao() as con:
            pares = conciliar.propor(con, guardado["conta_id"], guardado["transacoes"])
            if form.texto(campos, "vistos") != _vistos(pares):
                ctx["motivo"] = "Seus lançamentos mudaram depois que esta tela abriu. Atualize a página para ver o saldo."
            else:
                for par in pares:
                    par.update(codigo=_codigo(par), resposta=form.texto(campos, f"par_{par['i']}"))
                ctx.update(conta=banco.conta(con, guardado["conta_id"]), saldo=_saldo_depois(con, guardado, pares),
                           sem_resposta=sum(1 for x in pares if x["incerto"] and not x["resposta"]))
    return templates.TemplateResponse(request, "gastos/_saldo.html", ctx, status_code=409 if ctx["motivo"] else 200,
                                      headers=envios.SEM_GUARDAR)


@router.post("/gastos/importar/gravar")
def gravar_extrato(campos: Campos):
    envio = form.texto(campos, "envio")
    guardado = _guardado(envio)
    if not guardado:
        return voltar("/gastos/importar", envios.VENCIDO, erro=True)
    conta_id, transacoes = guardado["conta_id"], guardado["transacoes"]
    try:
        with banco.sessao() as con:
            pares = conciliar.propor(con, conta_id, transacoes)
            if form.texto(campos, "vistos") != _vistos(pares):
                raise ValueError("Seus lançamentos mudaram depois que esta tela abriu, e as sugestões mudaram junto. "
                                 "Confira de novo e salve.")
            sem_resposta = sum(1 for p in pares if p["incerto"] and not form.texto(campos, f"par_{p['i']}"))
            if sem_resposta:
                raise ValueError("Falta responder 1 lançamento." if sem_resposta == 1 else
                                 f"Falta responder {sem_resposta} lançamentos.")
            confirmados = {p["i"]: (p["acao"], p["alvo"]) for p in pares if form.texto(campos, f"par_{p['i']}") == _codigo(p)}
            no_banco = form.valor_ou_zero(campos, "saldo_no_banco") if form.texto(campos, "saldo_no_banco") else None
            r = importar.importar(con, conta_id, transacoes, confirmados, no_banco)
            conta = banco.conta(con, conta_id)
    except ValueError as e:
        respostas = {k.removeprefix("mostrado_"): {"par": v, "resposta": form.texto(campos, k.replace("mostrado_", "par_"))}
                     for k, v in campos.items() if k.startswith("mostrado_") and isinstance(v, str)}
        envios.guardar({**guardado, "respostas": respostas, "saldo_no_banco": form.texto(campos, "saldo_no_banco")}, envio)
        return voltar("/gastos/importar/conferir", f"Nada foi gravado. {e}", erro=True, envio=envio)
    envios.apagar(envio)
    recusados = [p for p in pares if p["i"] not in confirmados]
    creditos = [p for p in recusados if conciliar.credito_de_pagamento(conta, p["transacao"])]
    datas = [t["data"] for t in transacoes]
    return voltar("/gastos/importar/resultado", novos=r["novos"], ligados=r["ligados"], repetidos=r["duplicados"],
                  pagamentos=r["pagamentos_ignorados"], recusados=len(recusados) - len(creditos),
                  gastos=",".join(p["alvo"] for p in creditos if p.get("vira_pagamento")), de=min(datas), ate=max(datas),
                  conta=conta_id)


@router.get("/gastos/importar/resultado")
def resultado(request: Request, de: str = "", ate: str = "", conta: str = ""):
    q = request.query_params
    n = {k: filtros.inteiro(q.get(k), 0) or 0 for k in ("novos", "ligados", "repetidos", "pagamentos", "recusados")}
    with banco.sessao() as con:
        achados = [banco.lancamento(con, int(x)) for x in re.findall(r"\b[0-9]{1,18}\b", q.get("gastos", ""))[:50]]
        conta_ = _conta(con, filtros.inteiro(conta) or 0)
    return templates.TemplateResponse(request, "gastos/resultado.html", {
        "n": n, "conta": conta_, "gastos": [x for x in achados if x and x["tipo"] == "despesa"], "lista": "/gastos?" + urlencode({"p": "datas", "de": de, "ate": ate, "conta": filtros.inteiro(conta) or ""})})


@router.post("/gastos/importar/cancelar")
def cancelar_extrato(campos: Campos):
    envios.apagar(form.texto(campos, "envio"))
    return voltar("/gastos", "Importação cancelada. Nada foi gravado.")


# ---------------------------------------------------------------- regras de categoria
@router.get("/gastos/regras")
def regras(request: Request):
    with banco.sessao() as con:
        grupos: dict[str, list] = {}
        for r in banco.regras(con):
            grupos.setdefault(r["categoria"], []).append(r)
        categorias = banco.categorias(con)
    return templates.TemplateResponse(request, "gastos/regras.html", {
        **form.aviso(request), "grupos": grupos, "categorias": categorias,
        "v": form.preenchido(request, {"palavra": "", "categoria": ""})})


@router.post("/gastos/regras")
def criar_regra(campos: Campos):
    palavra, categoria = form.texto(campos, "palavra"), form.texto(campos, "categoria")
    try:
        with banco.sessao() as con:
            banco.salvar_regra(con, palavra, categoria)
    except ValueError as e:
        return recusar("/gastos/regras", e, campos)
    return voltar("/gastos/regras", f'Regra salva: "{banco.normalizar(palavra)}" vai para {categoria}.')


@router.post("/gastos/regras/{regra_id:numero}/excluir")
def excluir_regra(regra_id: int):
    with banco.sessao() as con:
        banco.excluir_regra(con, regra_id)
    return voltar("/gastos/regras", "Regra apagada.")


# ---------------------------------------------------------------- endereços antigos
@router.get("/financas")
def financas(mes: str = ""):
    destino = "/gastos"
    if mes and filtros.mes(mes) == mes:
        destino += "?" + urlencode({"p": "datas", "de": f"{mes}-01", "ate": banco.dia_no_mes(mes, 31)})
    return RedirectResponse(destino, status_code=301)


@router.get("/financas/{resto:path}")
def financas_dentro(resto: str):
    """O destino vem desta lista, e não do que foi pedido: não dá para usar o site para mandar a outro lugar."""
    partes = resto.strip("/").split("/")
    if partes[0] in ("contas", "importar"):
        destino = f"/gastos/{partes[0]}"
    elif len(partes) == 2 and partes[0] in ("lancamentos", "dividas") and re.fullmatch(r"[0-9]{1,18}", partes[1]):
        destino = f"/{'gastos' if partes[0] == 'lancamentos' else 'apagar'}/{partes[0]}/{int(partes[1])}"
    else:
        destino = "/gastos"
    return RedirectResponse(destino, status_code=301)
