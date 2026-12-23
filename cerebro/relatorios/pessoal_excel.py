"""Relatório pessoal em Excel: uma aba por assunto, valores como número e datas como data.

Texto digitado pela pessoa nunca vira fórmula. As abas são gravadas linha a linha (write_only), para gastar pouca memória.
"""

from __future__ import annotations

import io
import re
from datetime import date

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties

from cerebro.investimentos.banco import NOMES_TIPO
from cerebro.relatorios import pessoal
from comum.datas import data_br

REAIS = '"R$" #,##0.00;-"R$" #,##0.00'
FORMATOS = {"reais": REAIS, "data": "dd/mm/yyyy", "mes": "mm/yyyy", "pct": '0.0"%"', "cotas": "#,##0.########"}
ORIGENS = {"parcela": "Parcela", "fixa": "Conta fixa", "fatura": "Fatura de cartão"}

AZUL, TEXTO, APOIO, LINHA = "2440E0", "12183A", "5A6282", "E1E5F1"
NORMAL, FORTE = Font(name="Calibri", size=11, color=TEXTO), Font(name="Calibri", size=11, bold=True, color=TEXTO)
CLARO = Font(name="Calibri", size=11, color=APOIO)
CABECALHO = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
FUNDO_CABECALHO, FUNDO_TOTAL = PatternFill("solid", fgColor=AZUL), PatternFill("solid", fgColor="E7ECFF")
BORDA = Border(bottom=Side("thin", color=LINHA))
PROIBIDOS = re.compile(r"[\x00-\x08\x0b-\x1f\ufffe\uffff]")      # o Excel recusa o arquivo com estes


class _Aba:
    """`colunas`: [(título, tipo, largura)]. Tipos: texto, reais, data, mes, pct, cotas."""

    def __init__(self, livro: Workbook, nome: str, colunas: list[tuple[str, str, int]]):
        self.ws, self.colunas, self.linha = livro.create_sheet(nome), colunas, 1
        self.ws.freeze_panes = "A2"
        self.ws.sheet_view.showGridLines = False
        for n, (_, _, largura) in enumerate(colunas, start=1):
            self.ws.column_dimensions[get_column_letter(n)].width = largura
        para_imprimir(self.ws)
        self.ws.print_title_rows = "1:1"
        self.ws.append([_celula(self.ws, titulo, fonte=CABECALHO, fundo=FUNDO_CABECALHO, direita=tipo in ("reais", "pct", "cotas"))
                        for titulo, tipo, _ in colunas])

    def por(self, valores: list) -> None:
        self.linha += 1
        self.ws.append([_celula(self.ws, v, tipo) for v, (_, tipo, _) in zip(valores, self.colunas)])

    def fechar(self, total: list, vazio: str) -> None:
        """Linha de total (fora do filtro) ou, sem nenhuma linha, a frase que diz isso."""
        if self.linha == 1:
            self.por([vazio] + [None] * (len(self.colunas) - 1))
        self.ws.auto_filter.ref = f"A1:{get_column_letter(len(self.colunas))}{self.linha}"
        self.ws.append([_celula(self.ws, v, tipo if n else "texto", fonte=FORTE, fundo=FUNDO_TOTAL)
                        for n, (v, (_, tipo, _)) in enumerate(zip(total, self.colunas))])


def _celula(ws, valor, tipo: str = "texto", fonte=NORMAL, fundo=None, direita: bool = False, quebra: bool = True) -> WriteOnlyCell:
    c = WriteOnlyCell(ws)
    if valor is None:
        pass
    elif isinstance(valor, str):
        # o limite do Excel é 32.767 meias letras (UTF-16): figurinha conta por duas
        c.value = PROIBIDOS.sub("", valor).encode("utf-16-le", "ignore")[:2 * 32_767].decode("utf-16-le", "ignore")
        c.data_type = "s"                               # "=1+1" é texto
        c.quotePrefix = c.value[:1] in tuple("=+-@#\t\n")    # e continua texto se a pessoa editar a célula
        c.alignment = Alignment(vertical="top", wrap_text=quebra, horizontal="right" if direita else "left",
                                indent=0 if direita or not quebra else 1)
    else:
        c.value = valor / 100 if tipo == "reais" else valor
        c.number_format = FORMATOS[tipo]
        c.alignment = Alignment(vertical="top", horizontal="left" if tipo in ("data", "mes") else None,
                                indent=1 if tipo in ("data", "mes") else 0)
    c.font, c.border = fonte, BORDA
    if fundo:
        c.fill = fundo
    return c


def para_imprimir(ws) -> None:
    ws.page_setup.orientation, ws.page_setup.paperSize = "landscape", 9         # A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)


def _dia(texto: str):
    try:
        return date.fromisoformat(texto[:10])
    except ValueError:
        return texto


# ---------------------------------------------------------------- abas
def _resumo(livro: Workbook, d: dict) -> None:
    ws, p, r = livro.create_sheet("Resumo"), d["periodo"], d["resumo"]
    ws.sheet_view.showGridLines = False
    for coluna, largura in (("A", 34), ("B", 26), ("C", 70)):
        ws.column_dimensions[coluna].width = largura
    para_imprimir(ws)
    solta = lambda v, fonte: ws.append([_sem_borda(_celula(ws, v, fonte=fonte, quebra=False))])     # noqa: E731
    solta(p["titulo"], Font(name="Calibri", size=20, bold=True, color=AZUL))
    solta(p["subtitulo"] or None, CLARO)
    ws.append([])
    ws.append([_celula(ws, t, fonte=CABECALHO, fundo=FUNDO_CABECALHO, direita=t == "Valor") for t in ("O que", "Valor", "O que quer dizer")])
    na_data = f"Em {data_br(p['data_carteira'])}"
    rende = r["rendimento"] or {"valor": None, "pct": None}
    linhas = [("Recebeu", r["recebeu"], "Receitas do período, sem transferências nem investimentos"),
              ("Gastou", r["gastou"], "Despesas do período, sem transferências nem investimentos"),
              ("Sobrou", r["sobrou"], "Recebeu menos gastou"),
              ("Total das contas a pagar", d["apagar"]["total"], "O que vence no período, mais o que estava atrasado"),
              ("Já pago", d["apagar"]["pago"], ""),
              ("Falta pagar", d["apagar"]["falta"], ""),
              ("Patrimônio investido", r["investido"], f"{na_data}, a preço de mercado"),
              ("Quanto você colocou", r["colocado"], "Custo do que ainda está na carteira"),
              ("Rendimento no período", rende["valor"], "Valorização mais dividendos recebidos"),
              ("Dividendos recebidos", r["dividendos"], "Já entraram"),
              ("Dividendos previstos", r["previsto"], "Estimativa, ainda não entraram"),
              ("Saldo nas contas", r["saldo"], f"{na_data}, sem os cartões"),
              ("Dívida", r["divida"], f"{na_data}: parcelas que faltam e cartões")]
    for nome, valor, explica in linhas:
        if valor is None:
            valor = "Não se aplica" if nome == "Rendimento no período" else pessoal.SEM_REGISTRO
        ws.append([_celula(ws, nome, fonte=FORTE), _celula(ws, valor, "reais" if isinstance(valor, int) else "texto", direita=True),
                   _celula(ws, explica or None, fonte=CLARO)])
    if d["notas"]:
        ws.append([])
        solta("Para entender os números", FORTE)
        for nota in d["notas"]:
            solta(nota, CLARO)


def _sem_borda(c: WriteOnlyCell) -> WriteOnlyCell:
    c.border = Border()
    return c


def _meses(livro: Workbook, d: dict) -> None:
    aba, r = _Aba(livro, "Mês a mês", [("Mês", "mes", 20), ("Recebeu", "reais", 18), ("Gastou", "reais", 18), ("Sobrou", "reais", 18),
                                       ("Dividendos", "reais", 18)]), d["resumo"]
    for m in d["meses"]:
        aba.por([_dia(m["mes"] + "-01"), m["receitas"], m["despesas"], m["receitas"] - m["despesas"], m["dividendos"]])
    aba.fechar(["Total do período", r["recebeu"], r["gastou"], r["sobrou"], r["dividendos"]], "Nada neste período")


def _categorias(livro: Workbook, d: dict) -> None:
    aba, r = _Aba(livro, "Categorias", [("Categoria", "texto", 32), ("Tipo", "texto", 14), ("Recebeu", "reais", 18), ("Gastou", "reais", 18)]), d["resumo"]
    for c in d["categorias"]["receitas"]:
        aba.por([c["categoria"], "Receita", c["valor"], None])
    for c in d["categorias"]["despesas"]:
        aba.por([c["categoria"], "Gasto", None, c["valor"]])
    aba.fechar(["Total do período", None, r["recebeu"], r["gastou"]], "Nada neste período")


def _a_pagar(livro: Workbook, d: dict) -> None:
    aba, a = _Aba(livro, "Contas a pagar", [
        ("Vencimento", "data", 17), ("Conta a pagar", "texto", 38), ("Detalhe", "texto", 32), ("Origem", "texto", 18), ("Conta", "texto", 20),
        ("Situação", "texto", 13), ("Valor", "reais", 16), ("Pago", "reais", 16), ("Falta", "reais", 16)]), d["apagar"]
    def linha(i: dict, detalhe: str, valor: int, pago: int):
        aba.por([_dia(i["vencimento"]), i["descricao"], detalhe[:1].upper() + detalhe[1:], ORIGENS[i["origem"]], i["conta"],
                 pessoal.situacao(i), valor, pago, i["falta"]])
    for i in a["atrasadas"]:                            # do que é de antes do período conta só o que falta
        linha(i, f"{i['detalhe']}, de antes do período", i["falta"], 0)
    for i in a["itens"]:
        linha(i, i["detalhe"], i["valor"], i["pago"])
    aba.fechar(["Total do período", None, None, None, None, None, a["total"], a["pago"], a["falta"]], "Nenhuma conta")


def _carteira(livro: Workbook, d: dict) -> None:
    aba, t = _Aba(livro, "Carteira", [
        ("Ativo", "texto", 24), ("Nome", "texto", 30), ("Tipo", "texto", 20), ("Cotas", "cotas", 13), ("Preço médio", "reais", 15),
        ("Custo", "reais", 16), ("Preço", "reais", 15), ("Preço de", "data", 14), ("Valor", "reais", 16), ("Resultado", "reais", 16),
        ("Resultado %", "pct", 14)]), d["carteira"]["totais"]
    for x in d["carteira"]["posicoes"]:
        pct = None if x.resultado_pct is None else round(x.resultado_pct, 2)
        aba.por([x.ticker, x.nome, NOMES_TIPO.get(x.tipo, x.tipo), x.quantidade, x.preco_medio, x.custo, x.cotacao,
                 _dia(x.data_cotacao) if x.data_cotacao else "Preço pago", x.valor_atual, x.resultado, pct])
    pct = None if t["resultado_pct"] is None else round(t["resultado_pct"], 2)
    aba.fechar([f"Total em {data_br(d['periodo']['data_carteira'])}", None, None, None, None, t["investido"], None, None, t["valor_atual"],
                t["resultado"], pct], "Nenhum ativo")


def _operacoes(livro: Workbook, d: dict) -> None:
    aba, o = _Aba(livro, "Operações", [
        ("Data", "data", 17), ("Ativo", "texto", 24), ("Operação", "texto", 13), ("Cotas", "cotas", 13), ("Preço", "reais", 15),
        ("Taxas", "reais", 13), ("Comprou", "reais", 16), ("Vendeu", "reais", 16), ("Corretora", "texto", 18)]), d["operacoes"]
    for x in o["itens"]:
        compra = x["operacao"] == "compra"
        aba.por([_dia(x["data"]), x["ticker"], x["operacao"].capitalize(), x["quantidade"], x["preco"], x["taxas"],
                 x["total"] if compra else None, None if compra else x["total"], x["corretora"]])
    aba.fechar(["Total do período", None, None, None, None, sum(x["taxas"] for x in o["itens"]), o["compras"], o["vendas"], None],
               "Nenhuma operação")


def _dividendos(livro: Workbook, d: dict) -> None:
    aba, v = _Aba(livro, "Dividendos", [
        ("Data ou mês", "data", 17), ("Ativo", "texto", 26), ("Pagamento", "texto", 16), ("Situação", "texto", 13), ("Recebido", "reais", 16),
        ("Previsto", "reais", 16)]), d["dividendos"]
    for x in v["recebidos"]:
        aba.por([_dia(x["data"]), x["ticker"] or "Sem ativo identificado", x["tipo"], "Recebido", x["valor"], None])
    aba.colunas[0] = ("Data ou mês", "mes", 17)         # previsão só tem mês
    for x in v["previstos"]:
        aba.por([_dia(x["mes"] + "-01"), x["ticker"], "Estimativa", "Previsto", None, x["valor"]])
    aba.fechar(["Total do período", None, None, None, v["total"]["recebido"], v["total"]["previsto"]], "Nenhum dividendo")


def _lancamentos(livro: Workbook, d: dict) -> None:
    aba, r = _Aba(livro, "Lançamentos", [
        ("Data", "data", 17), ("Descrição", "texto", 44), ("Categoria", "texto", 24), ("Tipo", "texto", 16), ("Conta", "texto", 30),
        ("Recebeu", "reais", 16), ("Gastou", "reais", 16), ("Fora das somas", "reais", 18)]), d["resumo"]
    for x in d["lancamentos"]["itens"]:
        fora, receita = pessoal.fora_das_somas(x), x["tipo"] == "receita"
        tipo = "Transferência" if x["tipo"] == "transferencia" else "Investimento" if fora else "Receita" if receita else "Gasto"
        conta = f"{x['conta']} para {x['conta_destino']}" if x["tipo"] == "transferencia" else x["conta"]
        aba.por([_dia(x["data"]), pessoal.nome_do_lancamento(x), x["categoria"], tipo, conta, x["valor"] if receita and not fora else None,
                 x["valor"] if not receita and not fora else None, x["valor"] if fora else None])
    aba.fechar(["Total do período", None, None, None, None, r["recebeu"], r["gastou"], None], "Nenhum lançamento")


def gerar(dados: dict) -> bytes:
    livro = Workbook(write_only=True)
    livro.properties.title, livro.properties.creator = f"Relatório: {dados['periodo']['titulo']}", "Meu patrimônio"
    for aba in (_resumo, _meses, _categorias, _a_pagar, _carteira, _operacoes, _dividendos, _lancamentos):
        aba(livro, dados)
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()
