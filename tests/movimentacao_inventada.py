"""Arquivos da B3 inventados, com o mesmo formato (e o mesmo defeito) dos verdadeiros."""

import re
import zipfile

import openpyxl

COLUNAS_MOV = ["Entrada/Saída", "Data", "Movimentação", "Produto", "Instituição", "Quantidade", "Preço unitário", "Valor da Operação"]
COLUNAS_NEG = ["Data do Negócio", "Tipo de Movimentação", "Mercado", "Prazo/Vencimento", "Instituição", "Código de Negociação",
               "Quantidade", "Preço", "Valor"]
LIQ = "Transferência - Liquidação"


def linha(es, data, mov, papel, q, preco=None, valor=None):
    """Uma linha da Movimentação. Sem preço e valor, a B3 escreve "-"."""
    valor = valor if valor is not None else round(q * preco, 2) if preco else "-"
    return [es, data, mov, f"{papel} - EMPRESA {papel[:4]} S.A.", "XP INVESTIMENTOS CCTVM S/A", q, preco or "-", valor]


def compra(data, papel, q, preco):
    return linha("Credito", data, LIQ, papel, q, preco)


def saida(data, papel, q, preco=None):
    return linha("Debito", data, LIQ, papel, q, preco)


def emprestimo(data, papel, q):
    return linha("Credito", data, "Empréstimo", papel, q)


def dividendo(data, papel, valor, tipo="Dividendo", q=10):
    return linha("Credito", data, tipo, papel, q, round(valor / q, 4), valor)


def estragar_dimensao(caminho):
    """Como a B3 salva: o arquivo diz que a aba só tem a célula A1."""
    with zipfile.ZipFile(caminho) as z:
        partes = {n: z.read(n) for n in z.namelist()}
    with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, conteudo in partes.items():
            if nome.startswith("xl/worksheets/sheet"):
                conteudo, n = re.subn(rb'<dimension ref="[^"]*"', b'<dimension ref="A1"', conteudo)
                assert n == 1
            z.writestr(nome, conteudo)
    return caminho


def _salvar(caminho, titulo, colunas, linhas):
    wb = openpyxl.Workbook()
    wb.active.title = titulo
    for x in [colunas, *linhas]:
        wb.active.append(x)
    wb.save(caminho)
    return estragar_dimensao(caminho)


def movimentacao(caminho, *linhas):
    return _salvar(caminho, "Movimentação", COLUNAS_MOV, linhas)


def negociacao(caminho, *linhas):
    """linhas: (data, "Compra" ou "Venda", código, quantidade, preço)."""
    return _salvar(caminho, "Negociação", COLUNAS_NEG, [
        [d, op, "Mercado à Vista", "-", "XP INVESTIMENTOS CCTVM S/A", papel, q, preco, round(q * preco, 2)] for d, op, papel, q, preco in linhas])


def planilha(caminho, ops=(), provs=()):
    """Controle de Patrimônio. ops: (operação, data, código, quantidade, preço); provs: (código, data, evento, quantidade, valor)."""
    wb = openpyxl.Workbook()
    a = wb.active
    a.title = "Operações - B3"
    a.append(["Operação", "Data", "Código", "Quantidade", "Cotação", "Nome Empresa", "Tipo", "Total Operação"])
    for op, dia, papel, q, preco in ops:
        a.append([op, dia, papel, q, preco, f"EMPRESA {papel[:4]}", "Ações", q * preco])
    b = wb.create_sheet("Proventos - B3")
    b.append(["Produto", "Pagamento", "Tipo de Evento", "Instituição", "Quantidade", "Valor líquido", "Tipo"])
    for papel, dia, evento, q, valor in provs:
        b.append([papel, dia, evento, "XP", q, valor, "Ações"])
    wb.save(caminho)
    return estragar_dimensao(caminho)
