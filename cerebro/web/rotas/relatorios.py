"""Relatórios: escolher mês, ano ou datas, conferir os números principais e baixar em Excel ou PDF.

O período vem no endereço. Se algo está errado, a página diz o quê ao lado do campo e guarda o que foi escolhido;
o endereço de baixar volta para ela em vez de entregar um período que ninguém pediu.
"""

from __future__ import annotations

import threading
from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

from cerebro.financas import banco as fin
from cerebro.relatorios import pessoal
from cerebro.web import filtros
from cerebro.web.base import MESES, templates
from cerebro.web.rotas import dados

router = APIRouter()

TIPOS = [("mes", "Mês"), ("ano", "Ano"), ("datas", "Datas")]
MAX_ANOS = 3                    # período maior deixaria o arquivo enorme e o servidor ocupado
ERRO_MES, ERRO_ANO = "Escolha o mês e o ano na lista.", "Escolha o ano na lista."


def _data(texto: str, qual: str) -> str:
    try:
        return fin.validar_data(texto)
    except fin.ForaDoLimite as e:
        raise ValueError(str(e)) from None
    except ValueError:
        raise ValueError(f"Escolha a data {qual}.") from None


def _datas(de: str, ate: str) -> tuple[str, str] | None:
    """O período, ou None enquanto falta escolher uma das datas; a que já veio é conferida."""
    de, ate = de and _data(de, "inicial"), ate and _data(ate, "final")
    if not (de and ate):
        return None
    if ate < de:
        raise ValueError("A data final vem antes da inicial. Troque uma das duas.")
    d = date.fromisoformat(de)
    if ate >= fin.dia_no_mes(f"{d.year + MAX_ANOS}-{d.month:02d}", d.day):
        raise ValueError(f"Escolha no máximo {MAX_ANOS} anos por vez.")
    return de, ate


def _escolha(tipo: str, mes: str, ano: str, de: str, ate: str) -> dict:
    """O que foi pedido: {"tipo", "mes" (1 a 12), "ano", "de", "ate" (como vieram), "periodo", "erro"}.
    Sem erro e sem período: falta escolher as datas.

    `mes` aceita 1 a 12, com `ano`, ou AAAA-MM. Campo que não veio vale o mês de hoje."""
    hoje, tipo = fin.hoje(), filtros.escolha(tipo, dict(TIPOS), "mes")
    if len(mes) == 7 and filtros.mes(mes) == mes:
        ano, mes = mes[:4], mes[5:]
    n_mes, n_ano = filtros.inteiro(mes or str(hoje.month), 1, 12), filtros.inteiro(ano or str(hoje.year), 2000, 2100)
    e = {"tipo": tipo, "mes": n_mes or hoje.month, "ano": n_ano or hoje.year, "de": de, "ate": ate, "periodo": None, "erro": ""}
    try:
        if tipo == "datas":
            e["periodo"] = _datas(de, ate)
        elif not n_ano or (tipo == "mes" and not n_mes):
            raise ValueError(ERRO_MES if tipo == "mes" else ERRO_ANO)
        elif tipo == "ano":
            e["periodo"] = (f"{n_ano}-01-01", f"{n_ano}-12-31")
        else:
            m = f"{n_ano}-{n_mes:02d}"
            e["periodo"] = (f"{m}-01", fin.dia_no_mes(m, 31))
    except ValueError as erro:
        e["erro"] = str(erro)
    return e


def _anos(con, escolhido: int) -> list[int]:
    """Do primeiro ano com algum dado até o ano que vem."""
    este = fin.hoje().year
    primeiros = [con.execute(f"SELECT MIN(data) FROM {tabela} WHERE data >= '2000'").fetchone()[0]
                 for tabela in ("fin_lancamentos", "inv_operacoes", "inv_proventos", "pat_diario")]
    anos = {*range(min([este, *(int(p[:4]) for p in primeiros if p)]), este + 2), escolhido}
    return sorted((a for a in anos if a <= 2100), reverse=True)


@router.get("/relatorios")
def pagina(request: Request, tipo: str = "", mes: str = "", ano: str = "", de: str = "", ate: str = ""):
    e = _escolha(tipo, mes.strip(), ano.strip(), de.strip(), ate.strip())
    passado = fin.somar_meses(fin.mes_atual(), -1)
    with dados.abrir() as con:
        previa = pessoal.resumo(con, *e["periodo"]) if e["periodo"] else None
        anos = _anos(con, e["ano"])
        tem_dado = any(con.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone()
                       for t in ("fin_lancamentos", "inv_operacoes", "inv_proventos", "fin_dividas", "fin_fixas"))
    return templates.TemplateResponse(request, "relatorios.html", {
        "e": e, "tipos": TIPOS, "meses": [(n, nome[:3]) for n, nome in enumerate(MESES, start=1)], "nomes_meses": MESES,
        "anos": anos, "previa": previa, "tem_dado": tem_dado, "sem_registro": pessoal.SEM_REGISTRO,
        "mes_passado": f"/relatorios?tipo=mes&mes={int(passado[5:])}&ano={passado[:4]}"})


_um_por_vez = threading.Lock()      # dois relatórios grandes juntos ocupariam o servidor pequeno
FORMATOS = {"xlsx": (lambda d: pessoal.excel(d), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            "pdf": (lambda d: pessoal.pdf(d), "application/pdf")}


@router.get("/relatorios/baixar")
def baixar(tipo: str = "", mes: str = "", ano: str = "", de: str = "", ate: str = "", formato: str = ""):
    e = _escolha(tipo, mes.strip(), ano.strip(), de.strip(), ate.strip())
    if not e["periodo"] or formato not in FORMATOS:
        volta = {"tipo": tipo, "mes": mes, "ano": ano, "de": de, "ate": ate}
        return RedirectResponse("/relatorios?" + urlencode({k: v for k, v in volta.items() if v}), status_code=303)
    gerar, mime = FORMATOS[formato]
    with _um_por_vez:
        with dados.abrir() as con:
            relatorio = pessoal.montar(con, *e["periodo"])
        conteudo = gerar(relatorio)
    return Response(conteudo, media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="{relatorio["periodo"]["arquivo"]}.{formato}"', "Cache-Control": "no-store"})
