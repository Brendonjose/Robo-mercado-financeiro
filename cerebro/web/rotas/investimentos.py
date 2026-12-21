"""Páginas da carteira de longo prazo: posições, proventos, lançamentos e importação.

Sem JavaScript: formulários HTML com POST e redirecionamento (303) com aviso na URL.
"""
from __future__ import annotations

import tempfile
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse

from cerebro.investimentos import banco, carteira, cotacoes, graficos
from cerebro.investimentos.importar_b3 import importar_b3
from cerebro.investimentos.importar_b3 import texto_relatorio as texto_b3
from cerebro.investimentos.importar_planilha import importar_planilha
from cerebro.investimentos.importar_planilha import texto_relatorio as texto_planilha
from cerebro.web.base import templates
from comum import pessoal_db
from comum.dinheiro import centavos

router = APIRouter()
LIMITE_ARQUIVO = 15 * 1024 * 1024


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
    return {"ativo": "investimentos", "aviso": p.get("aviso", ""),
            "aviso_tipo": "erro" if p.get("erro") else ""}


def _quantidade(texto: str) -> float:
    q = centavos(texto) / 100
    if q <= 0:
        raise ValueError("quantidade precisa ser maior que zero")
    return q


def _data(texto: str | None) -> str:
    if not texto:
        return banco.agora()[:10]
    return date.fromisoformat(texto).isoformat()


# ---------------------------------------------------------------- página principal
@router.get("/investimentos")
def pagina(request: Request):
    with _con() as con:
        pos = carteira.calcular(con)
        tot = carteira.totais(pos)
        p12 = carteira.proventos_12m(con)
        meses = carteira.proventos_por_mes(con, 12)
        aloc = carteira.alocacao(pos)
        ativos = [r["ticker"] for r in con.execute("SELECT ticker FROM inv_ativos ORDER BY ticker")]
        n_ops = con.execute("SELECT COUNT(*) FROM inv_operacoes").fetchone()[0]
    total = tot["valor_atual"] or 1
    datas = sorted({p.data_cotacao for p in pos if p.data_cotacao})
    return templates.TemplateResponse(request, "investimentos/index.html", {
        **_base(request), "posicoes": pos, "tot": tot, "proventos_12m": p12,
        "yield_12m": 100 * p12 / tot["investido"] if tot["investido"] else None,
        "alocacao": aloc, "cor": graficos.cor_tipo, "grafico_alocacao": graficos.barra_alocacao(aloc),
        "meses": meses, "grafico_meses": graficos.barras_mensais(meses),
        "total_meses": sum(m["valor"] for m in meses), "pct": lambda v: 100 * v / total,
        "ativos": ativos, "tipos_ativo": banco.TIPOS_ATIVO, "tipos_provento": banco.TIPOS_PROVENTO,
        "corretoras": banco.CORRETORAS, "hoje": banco.agora()[:10], "n_ops": n_ops,
        "cotacao_mais_velha": datas[0] if datas else None,
        "sem_cotacao": [p.ticker for p in pos if p.cotacao is None and p.tipo != "Renda fixa"],
        "renda_fixa": [p for p in pos if p.tipo == "Renda fixa"],
    })


@router.post("/investimentos/operacao")
def nova_operacao(operacao: str = Form(...), ticker: str = Form(...), quantidade: str = Form(...),
                  preco: str = Form(...), taxas: str = Form(""), corretora: str = Form(""),
                  tipo: str = Form(""), data: str = Form("")):
    try:
        tipo = tipo if tipo in banco.TIPOS_ATIVO else ""
        id_ = None
        with _con() as con:
            id_ = banco.registrar_operacao(con, _data(data), ticker, operacao, _quantidade(quantidade),
                                           centavos(preco), taxas=centavos(taxas) if taxas.strip() else 0,
                                           corretora=corretora or None, tipo=tipo, origem="site")
    except ValueError as e:
        return _volta("/investimentos", f"Não gravei: {e}.", erro=True, ancora="#lancar")
    return _volta("/investimentos", f"{operacao.capitalize()} de {ticker.upper()} gravada (nº {id_}).")


@router.post("/investimentos/provento")
def novo_provento(ticker: str = Form(...), valor: str = Form(...), tipo: str = Form("Dividendo"),
                  corretora: str = Form(""), data: str = Form("")):
    try:
        with _con() as con:
            id_ = banco.registrar_provento(con, _data(data), ticker.strip() or None, tipo, centavos(valor),
                                           corretora=corretora or None, origem="site")
    except ValueError as e:
        return _volta("/investimentos", f"Não gravei: {e}.", erro=True, ancora="#lancar")
    return _volta("/investimentos", f"Provento gravado (nº {id_}).")


@router.post("/investimentos/cotacoes")
def atualizar():
    with _con() as con:
        r = cotacoes.atualizar_cotacoes(con)
    if r["falhou"]:
        return _volta("/investimentos", f"Cotações atualizadas: {len(r['ok'])}. Sem cotação agora: "
                      f"{', '.join(r['falhou'])} (ficou a última conhecida).", erro=not r["ok"])
    return _volta("/investimentos", f"Cotações atualizadas: {len(r['ok'])}.")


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
def lancamentos(request: Request):
    with _con() as con:
        ops = banco.operacoes(con)
        provs = banco.proventos(con)
        por_ano = carteira.proventos_por_ano(con)
        por_ativo = carteira.proventos_por_ativo(con)
        realizados = [p for p in carteira.calcular(con, incluir_zeradas=True) if p.lucro_realizado]
    return templates.TemplateResponse(request, "investimentos/lancamentos.html", {
        **_base(request), "operacoes": ops, "proventos": provs, "por_ano": por_ano,
        "por_ativo": por_ativo, "realizados": realizados,
        "total_proventos": sum(a["valor"] for a in por_ano),
        "total_realizado": sum(p.lucro_realizado for p in realizados)})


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
    return _volta("/investimentos/lancamentos", f"Provento nº {id_} apagado." if ok
                  else f"Provento nº {id_} não existe.", erro=not ok, ancora="#proventos")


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
