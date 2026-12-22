"""Páginas da carteira de longo prazo: evolução, alocação, variação, tabela de ativos, histórico e importação.

Os gráficos vêm de /dados/*; tabelas e listas são refeitas aqui quando o filtro muda (blocos com
data-troca). Formulários são POST com redirecionamento (303) e aviso no endereço.
"""
from __future__ import annotations

import tempfile
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse

from cerebro.financas import banco as fin
from cerebro.investimentos import banco, carteira, cotacoes, dividendos, evolucao
from cerebro.investimentos.importar_b3 import importar_b3
from cerebro.investimentos.importar_b3 import texto_relatorio as texto_b3
from cerebro.investimentos.importar_planilha import importar_planilha
from cerebro.investimentos.importar_planilha import texto_relatorio as texto_planilha
from cerebro.web import filtros
from cerebro.web.base import templates
from cerebro.web.rotas import dados
from cerebro.web.rotas.geral import precos_parados, provento_antigo
from comum import pessoal_db
from comum.dinheiro import centavos

router = APIRouter()
LIMITE_ARQUIVO = 15 * 1024 * 1024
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


def cotas(q: float) -> str:
    """10 -> '10'; 1234567 -> '1.234.567'; 0.5 -> '0,5'."""
    texto = f"{q:,.8f}".rstrip("0").rstrip(".")
    return texto.translate(str.maketrans(",.", ".,"))


# opções de lista suspensa: (valor, texto)
templates.env.filters.update(cotas=cotas, par=lambda x: (x, x), nome_tipo=lambda t, nomes: (t, nomes.get(t, t)))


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


def _quantidade(texto: str) -> float:
    q = centavos(texto) / 100
    if q <= 0:
        raise ValueError("quantidade precisa ser maior que zero")
    return q


def _data(texto: str | None) -> str:
    if not texto:
        return banco.agora()[:10]
    return date.fromisoformat(texto).isoformat()


def contas_do_dinheiro(con) -> list[dict]:
    """Contas que uma compra, venda ou dividendo pode movimentar (cartão não)."""
    return [c for c in fin.contas(con) if c["tipo"] in ("corrente", "carteira")]


def _conta(con, texto: str) -> dict | None:
    """Conta escolhida no formulário; vazio = não mexer no saldo."""
    if not texto.strip():
        return None
    conta = next((c for c in contas_do_dinheiro(con) if str(c["id"]) == texto.strip()), None)
    if conta is None:
        raise ValueError("escolha uma conta corrente ou corretora da lista")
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


def _ativo(con, p: carteira.Posicao, hoje: date) -> dict:
    """O que é só do ativo escolhido: operações e dividendos."""
    recebidos = dividendos.recebidos(con, tickers=[p.ticker])
    recebidos_12m = dividendos.recebidos(con, carteira.inicio_12m(hoje), hoje.isoformat(), tickers=[p.ticker])
    return {"p": p, "operacoes": [{**dict(o), "total": carteira.total_da_operacao(o)} for o in banco.operacoes(con, p.ticker)],
            "recebidos": recebidos[::-1], "previstos": dividendos.previstos(con, hoje, tickers=[p.ticker]),
            "total": dividendos.somar(dividendos.por_ativo(recebidos))["recebido"],
            "em_12m": dividendos.somar(dividendos.por_ativo(recebidos_12m))["recebido"]}


@router.get("/investimentos")
def pagina(request: Request, p: str = "", de: str = "", ate: str = "", passo: str = "", tipo: str = "", ativo: str = "",
           ordem: str = "", medida: str = "", registrar: str = "", dia: str = ""):
    hoje = fin.hoje()
    tipo = filtros.escolha(tipo, banco.TIPOS_ATIVO, "")
    ordem = filtros.escolha(ordem, [f"{c}-{s}" for c, _, _ in COLUNAS for s in ("asc", "desc")], ORDEM_PADRAO)
    with dados.abrir() as con:
        todas = carteira.calcular(con, incluir_zeradas=True)
        posicoes = [x for x in todas if x.quantidade > 0]
        escolhido = next((x for x in todas if x.ticker == ativo.strip().upper()), None)
        desdobramentos = carteira.desdobramentos_pendentes(con)
        ctx = {
            "tot": carteira.totais(posicoes), "rendimento_ano": evolucao.rendimento(con, f"{hoje.year}-01-01", hoje.isoformat()),
            "dividendos_12m": carteira.proventos_12m(con, hoje), "tabela": _tabela(con, posicoes, tipo, ordem, hoje),
            "detalhe": _ativo(con, escolhido, hoje) if escolhido else None, "contas": contas_do_dinheiro(con),
            "provento_antigo": provento_antigo(con, hoje),
        }
    datas = sorted({x.data_cotacao for x in posicoes if x.data_cotacao and x.tipo != "Renda fixa"})
    return templates.TemplateResponse(request, "investimentos/index.html", {
        **_base(request), **ctx, "hoje": hoje.isoformat(), "ano": hoje.year, "posicoes": posicoes,
        "tem_operacao": bool(todas), "desdobramentos": desdobramentos,
        "registrar": next((d for d in desdobramentos if d["cotas_novas"] and (d["ticker"], d["data"]) == (registrar, dia)), None),
        "ativos": sorted((x.ticker, x.ticker if x.quantidade > 0 else f"{x.ticker} (vendido)") for x in todas),
        "tipos": [t for t in banco.TIPOS_ATIVO if any(x.tipo == t for x in todas)], "nomes_tipo": dados.NOMES_TIPO,
        "cores_tipo": dados.CORES_TIPO, "periodos": filtros.PERIODOS, "p_atual": filtros.escolha(p, dict(filtros.PERIODOS), "1a"),
        "de": de, "ate": ate, "passos": dados.PASSOS, "passo": filtros.escolha(passo, dados.PASSOS, "dia"), "tipo": tipo,
        "ativo": escolhido.ticker if escolhido else "", "medidas": dados.MEDIDAS,
        "medida": filtros.escolha(medida, dados.MEDIDAS, "pct"), "colunas": COLUNAS, "ordem": ordem,
        "ordens": ORDENS if ordem in dict(ORDENS) else [(ordem, "Coluna escolhida"), *ORDENS],
        "a_vista": LINHAS_A_VISTA, "tipos_ativo": banco.TIPOS_ATIVO, "tipos_provento": banco.TIPOS_PROVENTO,
        "corretoras": banco.CORRETORAS, "preco_mais_velho": datas[0] if datas else None, "preco_mais_novo": datas[-1] if datas else None,
        "precos_parados": precos_parados(posicoes, hoje), "nota_previsto": dados.NOTA_PREVISTO,
        "sem_preco": [x.ticker for x in posicoes if x.cotacao is None and x.tipo != "Renda fixa"],
        "renda_fixa": [x for x in posicoes if x.tipo == "Renda fixa"]})


def _sobre_o_saldo(conta: dict | None) -> str:
    return f" O saldo de {conta['nome']} também mudou." if conta else ""


@router.post("/investimentos/operacao")
def nova_operacao(operacao: str = Form(...), ticker: str = Form(...), quantidade: str = Form(...),
                  preco: str = Form(...), taxas: str = Form(""), corretora: str = Form(""),
                  tipo: str = Form(""), data: str = Form(""), conta_id: str = Form("")):
    try:
        tipo = tipo if tipo in banco.TIPOS_ATIVO else ""
        with _con() as con:
            conta = _conta(con, conta_id)
            id_ = banco.registrar_operacao(con, _data(data), ticker, operacao, _quantidade(quantidade),
                                           centavos(preco), taxas=centavos(taxas) if taxas.strip() else 0,
                                           corretora=corretora or None, tipo=tipo, origem="site",
                                           conta_id=conta["id"] if conta else None)
    except ValueError as e:
        return _volta("/investimentos", f"Não gravei: {e}.", erro=True, ancora="#lancar")
    return _volta("/investimentos", f"{operacao.capitalize()} de {ticker.upper()} gravada (nº {id_}).{_sobre_o_saldo(conta)}")


@router.post("/investimentos/provento")
def novo_provento(ticker: str = Form(...), valor: str = Form(...), tipo: str = Form("Dividendo"),
                  corretora: str = Form(""), data: str = Form(""), conta_id: str = Form("")):
    try:
        with _con() as con:
            conta = _conta(con, conta_id)
            id_ = banco.registrar_provento(con, _data(data), ticker.strip() or None, tipo, centavos(valor),
                                           corretora=corretora or None, origem="site", conta_id=conta["id"] if conta else None)
    except ValueError as e:
        return _volta("/investimentos", f"Não gravei: {e}.", erro=True, ancora="#lancar-provento")
    return _volta("/investimentos", f"Dividendo gravado (nº {id_}).{_sobre_o_saldo(conta)}")


@router.post("/investimentos/cotacoes")
def atualizar():
    with _con() as con:
        r = cotacoes.atualizar_cotacoes(con)
    if r["falhou"]:
        return _volta("/investimentos", f"Preços atualizados: {len(r['ok'])}. Sem preço novo: "
                      f"{', '.join(r['falhou'])} (ficou o último conhecido).", erro=not r["ok"])
    return _volta("/investimentos", f"Preços atualizados: {len(r['ok'])}.")


@router.post("/investimentos/cotacao-manual")
def cotacao_manual(ticker: str = Form(...), valor: str = Form(...)):
    try:
        with _con() as con:
            pos = {p.ticker: p for p in carteira.calcular(con)}
            p = pos.get(ticker)
            if p is None:
                raise ValueError("ativo sem posição")
            total = centavos(valor)
            cotacoes.definir_manual(con, ticker, round(total / p.quantidade))
    except ValueError as e:
        return _volta("/investimentos", f"Não gravei: {e}.", erro=True)
    return _volta("/investimentos", f"Valor de {ticker} atualizado.")


# ---------------------------------------------------------------- lançamentos (histórico)
@router.get("/investimentos/lancamentos")
def lancamentos(request: Request, corretora: str = "", p: str = "", de: str = "", ate: str = ""):
    hoje = fin.hoje()
    inicio, fim = filtros.periodo(p, de, ate, hoje)
    if p != "datas" or not ate:
        fim = "9999-12-31"              # lançamento com data futura também tem de aparecer
    with _con() as con:
        ops, provs = banco.operacoes(con), banco.proventos(con)
        realizados = [x for x in carteira.calcular(con, incluir_zeradas=True) if x.lucro_realizado]
    corretoras = sorted({x["corretora"] for x in [*ops, *provs] if x["corretora"]})
    corretora = filtros.escolha(corretora, corretoras, "")

    def filtrar(linhas):
        return [dict(x) for x in linhas if (inicio or "") <= x["data"] <= fim and corretora in ("", x["corretora"])]
    return templates.TemplateResponse(request, "investimentos/lancamentos.html", {
        **_base(request), "operacoes": [{**o, "total": carteira.total_da_operacao(o)} for o in filtrar(ops)],
        "proventos": filtrar(provs), "ha_operacoes": bool(ops), "ha_proventos": bool(provs),
        "periodos": filtros.PERIODOS, "p_atual": filtros.escolha(p, dict(filtros.PERIODOS), "1a"), "de": de, "ate": ate,
        "corretoras": corretoras, "corretora": corretora, "realizados": sorted(realizados, key=lambda x: -x.lucro_realizado),
        "total_realizado": carteira.totais(realizados)["lucro_realizado"]})


@router.post("/investimentos/operacao/{id_}/apagar")
def apagar_operacao(id_: int):
    with _con() as con:
        ok = banco.apagar_operacao(con, id_)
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
    return templates.TemplateResponse(request, "investimentos/importar.html", _base(request))


async def _salvar_temporario(arquivo: UploadFile) -> Path | None:
    dados = await arquivo.read(LIMITE_ARQUIVO + 1)
    if not dados or len(dados) > LIMITE_ARQUIVO:
        return None
    tmp = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
    tmp.write(dados)
    tmp.close()
    return Path(tmp.name)


@router.post("/investimentos/importar/{fonte}")
async def importar(fonte: str, arquivo: UploadFile = File(...)):
    if fonte not in ("planilha", "b3"):
        return _volta("/investimentos/importar", "Tipo de importação desconhecido.", erro=True)
    caminho = await _salvar_temporario(arquivo)
    if caminho is None:
        return _volta("/investimentos/importar", "Arquivo vazio ou maior que 15 MB.", erro=True)
    try:
        with _con() as con:
            if fonte == "planilha":
                rel = importar_planilha(con, caminho)
                texto = texto_planilha(rel)
                houve = rel["operacoes_lidas"] or rel["proventos_lidos"]
            else:
                rel = importar_b3(con, caminho)
                texto = texto_b3(rel)
                houve = rel["operacoes_lidas"] or rel["proventos_lidos"]
    finally:
        caminho.unlink(missing_ok=True)
    return _volta("/investimentos/importar", texto, erro=not houve)
