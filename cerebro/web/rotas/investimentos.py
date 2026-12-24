"""Páginas da carteira de longo prazo: evolução, alocação, variação, tabela de ativos, histórico e importação.

Os gráficos vêm de /dados/*; tabelas e listas são refeitas aqui quando o filtro muda (blocos com
data-troca). Formulário gravado redireciona (303) com o aviso no endereço, mantendo os filtros; recusado,
a página volta com o que foi digitado e a mensagem ao lado do campo (422).
"""
from __future__ import annotations

import tempfile
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qsl, urlencode

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse

from cerebro.financas import banco as fin
from cerebro.investimentos import banco, carteira, cotacoes, desdobramentos, dividendos, evolucao
from cerebro.investimentos.banco import ErroCampo
from cerebro.investimentos.dividendos import provento_antigo
from cerebro.investimentos.importar_b3 import importar_b3
from cerebro.investimentos.importar_b3 import texto_relatorio as texto_b3
from cerebro.investimentos.importar_planilha import importar_planilha
from cerebro.investimentos.importar_planilha import texto_relatorio as texto_planilha
from cerebro.web import envios, filtros
from cerebro.web.base import com_valores, templates
from cerebro.web.rotas import dados
from comum import pessoal_db
from comum.dinheiro import centavos, quantidade, quantidade_br as cotas

router = APIRouter()
LIMITE_ARQUIVO = 15 * 1024 * 1024
CONSELHO = "Confira se escolheu o arquivo certo."
CAMPO_ARQUIVO = envios.campo_arquivo(CONSELHO, LIMITE_ARQUIVO)      # Dividendos tem o mesmo formulário
ESPERA_BOTAO = 45               # segundos que "Atualizar preços agora" espera o Yahoo
LINHAS_A_VISTA = 6              # operações e dividendos mostrados antes do "ver os outros"

# colunas da tabela de ativos: chave, título, como a ordem começa no primeiro toque
COLUNAS = [("ativo", "Ativo", "asc"), ("quantidade", "Quantidade", "desc"), ("preco_medio", "Preço médio", "desc"),
           ("preco", "Preço atual", "desc"), ("colocado", "Você colocou", "desc"), ("valor", "Vale hoje", "desc"),
           ("resultado", "Resultado", "desc"), ("pct", "Resultado em\u00a0%", "desc"), ("parte", "Parte da carteira", "desc"),
           ("dividendos", "Dividendos em 12 meses", "desc")]
# a mesma escolha em lista, para o celular
ORDENS = [("valor-desc", "Maior valor"), ("valor-asc", "Menor valor"), ("pct-desc", "Maior ganho em %"), ("pct-asc", "Maior perda em %"),
          ("resultado-desc", "Maior ganho em R$"), ("resultado-asc", "Maior perda em R$"), ("dividendos-desc", "Mais dividendos"),
          ("ativo-asc", "Nome, de A a Z")]
ORDEM_PADRAO = "valor-desc"
FILTROS = ("p", "de", "ate", "passo", "tipo", "ativo", "ordem", "medida")
COTAS_NOVAS = ("registrar", "dia")      # vêm do aviso de desdobramento; depois de gravar não servem mais

# opções de lista suspensa: (valor, texto)
templates.env.globals["NOMES_ESPECIE"] = carteira.NOMES_ESPECIE
templates.env.filters.update(cotas=cotas, par=lambda x: (x, x), muda_cotas=desdobramentos.muda, nome_tipo=lambda t, nomes: (t, nomes.get(t, t)))


def _con():
    con = pessoal_db.conectar()
    banco.criar_tabelas(con)
    return closing(con)


def _volta(caminho: str, aviso: str, erro: bool = False, ancora: str = "") -> RedirectResponse:
    q = {"aviso": aviso}
    if erro:
        q["erro"] = "1"
    return RedirectResponse(f"{caminho}?{urlencode(q)}{ancora}", status_code=303)


def _base(request: Request) -> dict:
    p = request.query_params
    return {"aviso": p.get("aviso", ""), "aviso_tipo": "erro" if p.get("erro") else ""}


async def _campos(request: Request) -> dict[str, str]:
    return {k: v for k, v in (await request.form()).items() if isinstance(v, str)}


Campos = Annotated[dict, Depends(_campos)]


def _ler(campos: dict, nome: str, ler=centavos):
    try:
        return ler(campos.get(nome, ""))
    except ValueError as e:
        raise ErroCampo(nome, str(e)) from None


def _codigo(campos: dict) -> str:
    if not campos.get("ticker", "").strip():
        raise ErroCampo("ticker", "escreva o código do ativo")
    return campos["ticker"]


def _filtros(campos: dict, nomes=FILTROS) -> dict[str, str]:
    """Filtros que estavam na tela quando o formulário foi enviado (campo escondido `volta`)."""
    return {k: v for k, v in parse_qsl(campos.get("volta", "")) if k in nomes}


def _gravado(campos: dict, aviso: str, erro: bool = False) -> RedirectResponse:
    q = {**_filtros(campos), "aviso": aviso, **({"erro": "1"} if erro else {})}
    return RedirectResponse(f"/investimentos?{urlencode(q)}", status_code=303)


def _recusado(request: Request, form: str, campos: dict, e: ErroCampo):
    texto = str(e)
    return _tela(request, _filtros(campos, FILTROS + COTAS_NOVAS),
                 {form: {"valores": campos, "campo": e.campo, "erro": f"{texto[:1].upper()}{texto[1:]}."}})


def contas_do_dinheiro(con) -> list[dict]:
    """Contas que uma compra, venda ou dividendo pode movimentar (cartão não)."""
    return [c for c in fin.contas(con) if c["tipo"] in ("corrente", "carteira")]


def _conta(con, campos: dict) -> dict | None:
    """Conta escolhida no formulário; vazio = não mexer no saldo."""
    texto = campos.get("conta_id", "").strip()
    if not texto:
        return None
    conta = next((c for c in contas_do_dinheiro(con) if str(c["id"]) == texto), None)
    if conta is None:
        raise ErroCampo("conta_id", "escolha uma conta corrente ou corretora da lista")
    return conta


# ---------------------------------------------------------------- página principal
def _ordenar(linhas: list[dict], ordem: str) -> list[dict]:
    """Ordena pela coluna; quem não tem o número fica sempre no fim."""
    coluna, sentido = ordem.rsplit("-", 1)
    com = sorted((x for x in linhas if x[coluna] is not None), key=lambda x: x["ativo"])
    com.sort(key=lambda x: x[coluna], reverse=sentido == "desc")
    return com + [x for x in linhas if x[coluna] is None]


def _tabela(con, posicoes, tipo: str, ordem: str, hoje: date) -> dict:
    partes = carteira.participacao(posicoes)
    em_12m = {d["ticker"]: d["recebido"] for d in dividendos.por_ativo(
        dividendos.recebidos(con, carteira.inicio_12m(hoje), hoje.isoformat()))}
    vistas = [p for p in posicoes if not tipo or p.tipo == tipo]
    linhas = [{"p": p, "ativo": p.ticker, "quantidade": p.quantidade, "preco_medio": p.preco_medio, "preco": p.cotacao,
               "colocado": p.custo, "valor": p.valor_atual, "resultado": p.resultado, "pct": p.resultado_pct,
               "parte": partes[p.ticker], "dividendos": em_12m.get(p.ticker, 0)} for p in vistas]
    return {"linhas": _ordenar(linhas, ordem), "tot": carteira.totais(vistas)}


def _com_total(operacoes) -> list[dict]:
    """Da mais nova para a mais antiga."""
    return sorted(({**dict(o), "total": carteira.total_da_operacao(o)} for o in operacoes), key=lambda o: o["data"], reverse=True)


def _ativo(con, p: carteira.Posicao, hoje: date) -> dict:
    """O que é só do ativo escolhido: operações e dividendos."""
    recebidos = dividendos.recebidos(con, tickers=[p.ticker])
    recebidos_12m = dividendos.recebidos(con, carteira.inicio_12m(hoje), hoje.isoformat(), tickers=[p.ticker])
    operacoes = _com_total([*carteira.automaticos(con, p.ticker), *banco.operacoes(con, p.ticker)])
    return {"p": p, "operacoes": operacoes,
            "recebidos": recebidos[::-1], "previstos": dividendos.previstos(con, hoje, tickers=[p.ticker]),
            "total": dividendos.somar(dividendos.por_ativo(recebidos))["recebido"],
            "em_12m": dividendos.somar(dividendos.por_ativo(recebidos_12m))["recebido"]}


@router.get("/investimentos")
def pagina(request: Request):
    return _tela(request, dict(request.query_params))


def _tela(request: Request, q: dict[str, str], forms: dict | None = None):
    """A página com os filtros de `q`. `forms`: formulário recusado, {nome: {"valores", "campo", "erro"}}."""
    p, de, ate, passo, ativo, medida = (q.get(k, "") for k in ("p", "de", "ate", "passo", "ativo", "medida"))
    hoje = fin.hoje()
    tipo = filtros.escolha(q.get("tipo", ""), banco.TIPOS_ATIVO, "")
    ordem = filtros.escolha(q.get("ordem", ""), [f"{c}-{s}" for c, _, _ in COLUNAS for s in ("asc", "desc")], ORDEM_PADRAO)
    with dados.abrir() as con:
        todas = carteira.calcular(con, incluir_zeradas=True)
        posicoes = [x for x in todas if x.quantidade > 0]
        escolhido = next((x for x in todas if x.ticker == ativo.strip().upper()), None)
        pendentes = carteira.desdobramentos_pendentes(con)
        todos = [{**a, "texto": com_valores(desdobramentos.texto(a))} for a in carteira.automaticos(con)]
        perguntas = [a for a in todos if a["parecidas"]]        # só somem com a resposta
        automaticos = [a for a in todos if not a["parecidas"] and (not a["visto_em"] or a["novidade_em"] > a["visto_em"])]
        ctx = {
            "tot": carteira.totais(posicoes), "rendimento_ano": evolucao.rendimento(con, f"{hoje.year}-01-01", hoje.isoformat()),
            "dividendos_12m": carteira.proventos_12m(con, hoje), "tabela": _tabela(con, posicoes, tipo, ordem, hoje),
            "detalhe": _ativo(con, escolhido, hoje) if escolhido else None, "contas_opcoes": [("", "Não mexer no saldo"), *((c["id"], c["nome"]) for c in contas_do_dinheiro(con))],
            "saltos": [com_valores(desdobramentos.texto_salto(s)) for s in desdobramentos.saltos(con)],
            "provento_antigo": provento_antigo(con, hoje), "precos": dados.textos_precos(con, posicoes, hoje),
        }
    return templates.TemplateResponse(request, "investimentos/index.html", {
        **_base(request), **ctx, "hoje": hoje.isoformat(), "ano": hoje.year, "posicoes": posicoes,
        "tem_operacao": bool(todas), "desdobramentos": pendentes, "automaticos": automaticos, "perguntas": perguntas,
        "registrar": next((d for d in pendentes if d["cotas_novas"] and (d["ticker"], d["data"]) == (q.get("registrar"), q.get("dia"))), None),
        "forms": forms or {}, "volta": urlencode({k: v for k, v in q.items() if v and k in FILTROS + COTAS_NOVAS}),
        "ativos": sorted((x.ticker, x.ticker if x.quantidade > 0 else f"{x.ticker} (vendido)") for x in todas),
        "tipos": [t for t in banco.TIPOS_ATIVO if any(x.tipo == t for x in todas)], "nomes_tipo": dados.NOMES_TIPO,
        "cores_tipo": dados.CORES_TIPO, "periodos": filtros.PERIODOS, "p_atual": filtros.escolha(p, dict(filtros.PERIODOS), "1a"),
        "de": de, "ate": ate, "passos": dados.PASSOS, "passo": filtros.escolha(passo, dados.PASSOS, "dia"), "tipo": tipo,
        "ativo": escolhido.ticker if escolhido else "", "medidas": dados.MEDIDAS,
        "medida": filtros.escolha(medida, dados.MEDIDAS, "pct"), "colunas": COLUNAS, "ordem": ordem,
        "ordens": ORDENS if ordem in dict(ORDENS) else [(ordem, "Coluna escolhida"), *ORDENS],
        "a_vista": LINHAS_A_VISTA, "tipos_ativo": banco.TIPOS_ATIVO, "tipos_provento": banco.TIPOS_PROVENTO,
        "corretoras": banco.CORRETORAS, "nota_previsto": dados.NOTA_PREVISTO,
        "renda_fixa": [x for x in posicoes if x.tipo == "Renda fixa"]}, status_code=422 if forms else 200)


def _sobre_o_saldo(conta: dict | None) -> str:
    return f" O saldo de {conta['nome']} também mudou." if conta else ""


@router.get("/investimentos/operacao")
@router.get("/investimentos/provento")
@router.get("/investimentos/cotacao-manual")
def so_formulario():
    """Endereço de formulário recusado, aberto de novo sem os dados."""
    return RedirectResponse("/investimentos", status_code=303)


@router.post("/investimentos/operacao")
def nova_operacao(request: Request, campos: Campos):
    try:                        # na ordem da tela: o primeiro campo errado é o apontado
        operacao = campos.get("operacao", "")
        if operacao not in ("compra", "venda"):
            raise ErroCampo("operacao", "escolha compra ou venda")
        data = banco.conferir_data(campos.get("data") or banco.agora()[:10])
        ticker, qtd, preco = _codigo(campos), _ler(campos, "quantidade", quantidade), _ler(campos, "preco")
        taxas = _ler(campos, "taxas") if campos.get("taxas", "").strip() else 0
        with _con() as con:
            conta = _conta(con, campos)
            id_ = banco.registrar_operacao(con, data, ticker, operacao, qtd, preco, taxas=taxas,
                                           corretora=campos.get("corretora"), origem="site",
                                           tipo=filtros.escolha(campos.get("tipo"), banco.TIPOS_ATIVO, ""),
                                           conta_id=conta["id"] if conta else None)
            desdobramentos.rever(con, banco.codigo_do_ativo(con, ticker))
    except ErroCampo as e:
        return _recusado(request, "operacao", campos, e)
    return _gravado(campos, f"{operacao.capitalize()} de {ticker.strip().upper()} gravada (nº {id_}).{_sobre_o_saldo(conta)}")


@router.post("/investimentos/provento")
def novo_provento(request: Request, campos: Campos):
    try:
        ticker, valor = _codigo(campos), _ler(campos, "valor")
        with _con() as con:
            conta = _conta(con, campos)
            id_ = banco.registrar_provento(con, campos.get("data") or banco.agora()[:10], ticker,
                                           campos.get("tipo") or "Dividendo", valor, corretora=campos.get("corretora"),
                                           origem="site", conta_id=conta["id"] if conta else None)
    except ErroCampo as e:
        return _recusado(request, "provento", campos, e)
    return _gravado(campos, f"Dividendo gravado (nº {id_}).{_sobre_o_saldo(conta)}")


@router.post("/investimentos/cotacoes")
def atualizar(campos: Campos):
    pronta, situacao = cotacoes.atualizador.pedir()
    if situacao == "andamento":
        return _gravado(campos, "Já há uma busca de preços em andamento. Os números mudam aqui sozinhos quando ela acabar.")
    if not pronta.wait(ESPERA_BOTAO):
        return _gravado(campos, "A busca dos preços está demorando. Eles aparecem aqui assim que chegarem.")
    r = cotacoes.atualizador.resultado
    if situacao == "recente":               # nada foi buscado agora: diz de quando são os preços
        with _con() as con:
            quando = dados.textos_precos(con, carteira.calcular(con), fin.hoje())["nota_curta"]
        return _gravado(campos, f"A última busca foi há menos de um minuto{'' if r else ' e não deu certo'}. "
                        f"Tente de novo daqui a pouco. {quando}".strip(), erro=not r)
    if r is None:
        return _gravado(campos, "Não deu para buscar os preços agora. Ficou o último conhecido.", erro=True)
    if r["falhou"]:
        return _gravado(campos, f"Preços atualizados: {len(r['ok'])}. Sem preço novo: "
                        f"{', '.join(r['falhou'])} (ficou o último conhecido).", erro=not r["ok"])
    return _gravado(campos, f"Preços atualizados: {len(r['ok'])}.")


@router.post("/investimentos/cotacao-manual")
def cotacao_manual(request: Request, campos: Campos):
    ticker = campos.get("ticker", "")
    with _con() as con:
        p = next((p for p in carteira.calcular(con) if p.ticker == ticker), None)
        if p is None:
            return _gravado(campos, "Essa aplicação não está mais na carteira.", erro=True)
        try:
            total = _ler(campos, "valor")
            banco.conferir_valor(total, "valor", "o valor")
            cotacoes.definir_manual(con, ticker, round(total / p.quantidade))
        except ErroCampo as e:
            return _recusado(request, "renda_fixa", campos, e)
    return _gravado(campos, f"Valor de {ticker} atualizado.")


@router.post("/investimentos/desdobramento/dispensar")
def dispensar_desdobramento(campos: Campos):
    ticker, dia = campos.get("ticker", ""), campos.get("data", "")
    with _con() as con:
        d = next((d for d in carteira.desdobramentos_pendentes(con) if d["ticker"] == ticker and dia in d["datas"]), None)
        if d is None:
            return _gravado(campos, "Esse aviso já não estava mais aberto.")
        banco.dispensar_desdobramento(con, ticker, d["data"])
    return _gravado(campos, f"Aviso dispensado. O evento fica fora da conta, e {ticker} continua com {cotas(d['hoje'])}. Para voltar atrás, "
                    f"toque em {'Refazer' if d['suspenso'] else 'Mostrar o aviso'} em Compras e vendas.")


@router.post("/investimentos/desdobramento/mostrar")
def mostrar_desdobramento(campos: Campos):
    """Desfaz o "Dispensar"."""
    ticker, dia = campos.get("ticker", ""), campos.get("data", "")
    with _con() as con:
        d = next((d for d in carteira.dispensados(con) if d["ticker"] == ticker and dia in d["datas"]), None)
        if d is None or not banco.mostrar_desdobramento(con, ticker, d["datas"]):
            return _volta("/investimentos/lancamentos", "Esse aviso já não estava dispensado.", erro=True)
    return _volta("/investimentos", f"O aviso de {ticker} voltou.")


def _numeros(texto: str) -> list[int]:
    return [int(x) for x in texto.split(",") if x.isascii() and x.isdigit() and len(x) < 10]


def _visto(campos: Campos) -> tuple[str, str]:
    """As quantidades que a tela mostrava ao lado do botão."""
    return campos.get("hoje", ""), campos.get("ficaria", "")


@router.post("/investimentos/desdobramento/lancar")
def lancar_desdobramento(campos: Campos):
    """O "Lançar" do aviso: a pessoa conferiu e confirma."""
    try:
        with _con() as con:
            d = desdobramentos.confirmar(con, campos.get("ticker", ""), campos.get("data", ""), _visto(campos))
    except ValueError as e:
        return _gravado(campos, str(e), erro=True)
    if d is None:
        return _gravado(campos, "Esse aviso já não estava mais aberto.")
    return _gravado(campos, f"Lançado. {d['ticker']} foi de {cotas(d['hoje'])} para {cotas(d['ficaria'])}. O total investido não mudou. "
                    "Se estiver errado, use Desfazer em Compras e vendas.")


@router.post("/investimentos/desdobramento/outras")
def outras_cotas(campos: Campos):
    """O "São outras cotas"."""
    numeros = _numeros(f"{campos.get('id', '')},{campos.get('ate', '')}")
    with _con() as con:
        a = desdobramentos.sao_outras_cotas(con, *numeros) if len(numeros) == 2 else None
    if a is None:
        return _gravado(campos, "Isso já tinha mudado. Confira os avisos.", erro=True)
    return _gravado(campos, f"Certo, são outras cotas. A quantidade de {a['ticker']} não mudou.")


@router.post("/investimentos/desdobramento/visto")
def desdobramento_visto(campos: Campos):
    with _con() as con:
        desdobramentos.marcar_vistos(con, _numeros(campos.get("ids", "")))
    return _gravado(campos, "Certo. O que foi lançado continua em Compras e vendas.")


@router.post("/investimentos/desdobramento/{acao}")
def mudar_desdobramento(acao: str, campos: Campos):
    """Desfazer ou refazer um lançamento automático. Volta para a tela de onde veio."""
    volta = (lambda aviso, erro=False: _volta("/investimentos/lancamentos", aviso, erro)) if campos.get("tela") == "lancamentos" \
        else (lambda aviso, erro=False: _gravado(campos, aviso, erro))
    funcao = {"desfazer": desdobramentos.desfazer, "refazer": lambda con, n: desdobramentos.refazer(con, n, _visto(campos))}.get(acao)
    numeros = _numeros(campos.get("id", ""))
    try:
        with _con() as con:
            r = funcao(con, numeros[0]) if funcao and numeros else None
    except ValueError as e:
        return volta(str(e), True)
    if r is None:
        return volta("Esse lançamento automático já tinha mudado. Confira a lista.", True)
    if acao == "refazer" and r["suspenso"]:
        return volta(f"Há uma dúvida sobre este evento, e {r['ticker']} continua com {cotas(r['hoje'])}. Veja o aviso em Investimentos.")
    if acao == "refazer":
        return volta(f"Lançado de novo. {r['ticker']} foi de {cotas(r['hoje'])} para {cotas(r['ficaria'])}.")
    return volta(f"Desfeito. A quantidade de {r['ticker']} voltou a ser a de antes, e o site não lança esse evento de novo. "
                 "Se mudar de ideia, use Refazer em Compras e vendas.")


# ---------------------------------------------------------------- lançamentos (histórico)
@router.get("/investimentos/lancamentos")
def lancamentos(request: Request, corretora: str = "", p: str = "", de: str = "", ate: str = ""):
    hoje = fin.hoje()
    inicio, fim = filtros.periodo(p, de, ate, hoje)
    if p != "datas" or not ate:
        fim = "9999-12-31"              # lançamento com data futura também tem de aparecer
    with _con() as con:
        ops, provs = [*carteira.automaticos(con), *desdobramentos.desfeitos(con), *banco.operacoes(con)], banco.proventos(con)
        realizados = [x for x in carteira.calcular(con, incluir_zeradas=True) if x.lucro_realizado]
    corretoras = sorted({x["corretora"] for x in [*ops, *provs] if x["corretora"]})
    corretora = filtros.escolha(corretora, corretoras, "")

    def filtrar(linhas):
        return [dict(x) for x in linhas if (inicio or "") <= x["data"] <= fim and corretora in ("", x["corretora"])]
    return templates.TemplateResponse(request, "investimentos/lancamentos.html", {
        **_base(request), "operacoes": _com_total(filtrar(ops)),
        "proventos": filtrar(provs), "ha_operacoes": bool(ops), "ha_proventos": bool(provs),
        "periodos": filtros.PERIODOS, "p_atual": filtros.escolha(p, dict(filtros.PERIODOS), "1a"), "de": de, "ate": ate,
        "corretoras": corretoras, "corretora": corretora, "realizados": sorted(realizados, key=lambda x: -x.lucro_realizado),
        "total_realizado": carteira.totais(realizados)["lucro_realizado"]})


@router.post("/investimentos/operacao/{id_}/apagar")
def apagar_operacao(id_: int):
    try:
        with _con() as con:
            r = con.execute("SELECT ticker FROM inv_operacoes WHERE id = ?", (id_,)).fetchone()
            ok = banco.apagar_operacao(con, id_)
            if ok:
                desdobramentos.rever(con, r["ticker"])
    except ValueError as e:
        return _volta("/investimentos/lancamentos", str(e), erro=True)
    return _volta("/investimentos/lancamentos", f"Operação nº {id_} apagada." if ok
                  else f"Operação nº {id_} não existe.", erro=not ok)


@router.post("/investimentos/provento/{id_}/apagar")
def apagar_provento(id_: int):
    with _con() as con:
        ok = banco.apagar_provento(con, id_)
    return _volta("/investimentos/lancamentos", f"Dividendo nº {id_} apagado." if ok
                  else f"Dividendo nº {id_} não existe.", erro=not ok, ancora="#proventos")


# ---------------------------------------------------------------- importação
@router.get("/investimentos/importar")
def pagina_importar(request: Request):
    return templates.TemplateResponse(request, "investimentos/importar.html", {
        **_base(request), "campo_arquivo": CAMPO_ARQUIVO})


async def _salvar_temporario(arquivo: UploadFile) -> Path:
    dados = await arquivo.read(LIMITE_ARQUIVO + 1)
    if not dados:
        raise ValueError("O arquivo veio vazio. Escolha o arquivo e envie de novo.")
    if len(dados) > LIMITE_ARQUIVO:
        raise ValueError(envios.aviso_grande(LIMITE_ARQUIVO, CONSELHO))
    tmp = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
    tmp.write(dados)
    tmp.close()
    return Path(tmp.name)


def _importar(fonte: str, caminho: Path) -> tuple[str, int]:
    """O que dizer e quantas linhas foram lidas."""
    with _con() as con:
        if fonte == "planilha":
            rel = importar_planilha(con, caminho)
            texto = texto_planilha(rel)
            houve = rel["operacoes_lidas"] or rel["proventos_lidos"]
        else:
            rel = importar_b3(con, caminho)
            texto = texto_b3(rel)
            houve = rel["operacoes_lidas"] or rel["proventos_lidos"]
        desdobramentos.rever(con)
        texto += "".join(f" {frase}" for a in carteira.automaticos(con) if (frase := desdobramentos.compras_parecidas(a)))
        if any(d["suspenso"] for d in carteira.desdobramentos_pendentes(con)):
            texto += " Um desdobramento que o site tinha lançado ficou em dúvida e saiu da conta: veja o aviso em Investimentos."
    return texto, houve


@router.post("/investimentos/importar/{fonte}")
async def importar(fonte: str, arquivo: UploadFile = File(...)):
    if fonte not in ("planilha", "b3"):
        return _volta("/investimentos/importar", "Tipo de importação desconhecido.", erro=True)
    try:
        caminho = await _salvar_temporario(arquivo)
    except ValueError as e:
        return _volta("/investimentos/importar", str(e), erro=True)
    try:                        # fora da linha que atende o site: ler o arquivo e conferir demora
        texto, houve = await run_in_threadpool(_importar, fonte, caminho)
    finally:
        caminho.unlink(missing_ok=True)
    if houve:
        cotacoes.atualizador.garantir()         # em segundo plano: a resposta não espera o Yahoo
    return _volta("/investimentos/importar", texto, erro=not houve)
