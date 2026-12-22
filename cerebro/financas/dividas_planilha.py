"""Dívidas da planilha de controle (aba "Controle Financeiro").

`ler` não grava nada: devolve as linhas com avisos para a pessoa conferir. `gravar` recebe as conferidas.
A `chave` sai da linha original da planilha: mesmo que ela seja corrigida na conferência ou a dívida seja
editada depois, enviar a planilha de novo não duplica nem desfaz a edição.
"""

from __future__ import annotations

import hashlib

import openpyxl

from cerebro.financas import banco, dividas
from cerebro.investimentos.importar_comum import (achar_cabecalho, chave_coluna, coluna, ler_centavos, ler_data,
                                                  ler_numero, valor_em)
from comum.dinheiro import MAXIMO

ABA = "Controle Financeiro"
COLUNAS = {"data": "data", "valor": "valor parcelas", "qtd": "qnt. parcelas", "descricao": "descricao",
           "vencimento": "vencimento", "banco": "banco", "pagas": "parcelas pagas", "primeira": "primeira parcela"}


def _abrir(caminho) -> list[tuple]:
    # arquivo estragado falha de muitos jeitos dentro do openpyxl (zip, XML, tipo), na abertura ou só ao ler as linhas
    try:
        wb = openpyxl.load_workbook(caminho, data_only=True, read_only=True)
        try:
            aba = next((n for n in wb.sheetnames if chave_coluna(n) == chave_coluna(ABA)), None)
            linhas = list(wb[aba].iter_rows(values_only=True)) if aba else None
        finally:
            wb.close()
    except Exception:
        raise ValueError("Não consegui abrir o arquivo: ele não é uma planilha do Excel ou está incompleto. Salve a "
                         "planilha de novo em Excel (.xlsx) e envie outra vez.") from None
    if linhas is None:
        raise ValueError(f'A planilha não tem a aba "{ABA}".')
    return linhas


def _texto(v) -> str:
    t = " ".join(str(v if v is not None else "").split())
    return "" if t.startswith("#") else t                # '#REF!' é erro de fórmula


def _inteiro(v) -> int | None:
    n = ler_numero(v)
    return int(n) if n is not None and n == int(n) else None


def _pagas_sugeridas(inicio: str | None, qtd: int | None) -> int:
    """Parcelas que venceriam antes do mês atual."""
    if not inicio or not qtd:
        return 0
    hoje = banco.mes_atual()
    meses = (int(hoje[:4]) - int(inicio[:4])) * 12 + int(hoje[5:7]) - int(inicio[5:7])
    return max(0, min(meses, qtd))


def _montar(descricao: str, valor, qtd, data, primeira, vencimento, nome_banco, pagas) -> dict:
    inicio = ler_data(primeira) or ler_data(data)
    valor, qtd, dia, pagas = ler_centavos(valor), _inteiro(qtd), _inteiro(vencimento), _inteiro(pagas)
    sugeridas = _pagas_sugeridas(inicio, qtd)
    avisos = []
    if not descricao:
        avisos.append("Falta a descrição.")
    if not valor or valor < 0:
        avisos.append("Falta o valor da parcela.")
    if not qtd or qtd < 0:
        avisos.append("Falta a quantidade de parcelas.")
    if dia is None or not 1 <= dia <= 31:
        avisos.append("Falta o dia do vencimento (1 a 31).")
    if not inicio:
        avisos.append("Falta a data da primeira parcela.")
    elif not ler_data(primeira):
        avisos.append('"Primeira Parcela" está vazia: usei a coluna "Data". Confira o mês.')
    if not nome_banco:
        avisos.append("Sem banco na planilha.")
    if pagas is None:
        avisos.append("A planilha não diz quantas parcelas foram pagas.")
    elif inicio and qtd and pagas != sugeridas:
        avisos.append(f"A planilha diz {pagas} pagas; pelas datas seriam {sugeridas}.")
    base = f"{banco.normalizar(descricao)}|{inicio or ''}|{valor or ''}|{qtd or ''}"
    if valor and valor > MAXIMO:
        valor = None
        avisos.append("O valor da parcela na planilha é alto demais. Digite o certo.")
    if qtd and qtd > dividas.MAX_PARCELAS:
        qtd = None
        avisos.append(f"A quantidade de parcelas na planilha passa de {dividas.MAX_PARCELAS}. Digite a certa.")
    return {"chave": hashlib.sha256(base.encode()).hexdigest(), "descricao": descricao, "valor_parcela": valor,
            "qtd_parcelas": qtd, "inicio": inicio, "dia_vencimento": dia, "banco": nome_banco,
            "pagas_planilha": pagas, "pagas_sugeridas": sugeridas, "avisos": avisos}


def ler(caminho) -> list[dict]:
    """Linhas da planilha para conferir. O que não deu para ler vem None, com o aviso dizendo o que falta."""
    linhas = _abrir(caminho)
    inicio, mapa = achar_cabecalho(linhas, [COLUNAS[c] for c in ("descricao", "valor", "qtd")])
    if inicio is None:
        raise ValueError(f'Não achei o cabeçalho da aba "{ABA}" (Descrição, Valor Parcelas, Qnt. Parcelas).')
    pos = {nome: coluna(mapa, titulo) for nome, titulo in COLUNAS.items()}
    saida, vistas = [], set()
    for linha in linhas[inicio + 1:]:
        c = {nome: valor_em(linha, j) for nome, j in pos.items()}
        descricao = _texto(c["descricao"])
        if not descricao and not (ler_centavos(c["valor"]) and _inteiro(c["qtd"])):
            continue                                    # linha vazia ou total
        d = _montar(descricao, c["valor"], c["qtd"], c["data"], c["primeira"], c["vencimento"],
                    _texto(c["banco"]), c["pagas"])
        if d["chave"] in vistas:
            d["avisos"].append("Linha repetida na planilha: só uma será gravada. Se são duas dívidas, "
                               "cadastre a outra à mão.")
        vistas.add(d["chave"])
        saida.append(d)
    return saida


def sugerir_conta(con, nome_banco: str | None) -> int | None:
    """Conta com o nome do banco da planilha; None se não reconhecer, para a pessoa escolher."""
    conta = banco.achar_conta(con, nome_banco or "")
    return conta["id"] if conta else None


def gravar(con, linhas_conferidas: list[dict]) -> dict:
    """Grava as linhas de `ler` já conferidas, com `conta_id` (ou None) e `pagas`. Tudo ou nada.

    A que já foi gravada antes não muda, mesmo que a dívida tenha sido editada aqui.
    """
    r = {"novas": 0, "ja_existiam": 0}
    with banco.transacao(con):
        for x in linhas_conferidas:
            if con.execute("SELECT 1 FROM fin_dividas WHERE chave_importacao = ?", (x["chave"],)).fetchone():
                r["ja_existiam"] += 1
                continue
            try:
                if x["conta_id"] and not banco.conta(con, x["conta_id"]):
                    raise ValueError("Conta inexistente.")
                if not x["inicio"]:
                    raise ValueError("Informe a data da primeira parcela.")
                dividas.salvar(con, x["descricao"], x["inicio"], x["valor_parcela"] or 0, x["qtd_parcelas"] or 0,
                               x["dia_vencimento"] or 0, x["conta_id"], x["pagas"] or 0,
                               chave_importacao=x["chave"], commit=False)
            except ValueError as e:
                raise ValueError(f"{x['descricao'] or 'Dívida sem descrição'}: {e}") from None
            r["novas"] += 1
    return r
