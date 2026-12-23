"""Importa os Excel da Área do Investidor da B3 (gratuitos): "Negociação" e "Movimentação".

- Negociação: Data do Negócio, Tipo de Movimentação (Compra/Venda), Mercado, Prazo/Vencimento,
  Instituição, Código de Negociação, Quantidade, Preço, Valor. Vira compra/venda.
  Código fracionário (BBAS3F) vira o código normal (BBAS3). Opções, termo e futuros são ignorados.
- Movimentação: Entrada/Saída, Data, Movimentação, Produto ('BBAS3 - BANCO DO BRASIL S/A'),
  Instituição, Quantidade, Preço unitário, Valor da Operação. Só os créditos de Rendimento,
  Dividendo, Juros Sobre Capital Próprio e Reembolso viram provento; o resto é contado e ignorado
  (as compras e vendas vêm do arquivo de Negociação).

As colunas são achadas pelo nome (sem ligar para acento/maiúscula); o arquivo pode ter as duas
abas ou só uma. Idempotente: importar de novo não duplica (mesma chave da planilha do dono,
então a mesma operação vinda das duas fontes também não duplica se o preço for o mesmo).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from cerebro.investimentos import banco
from cerebro.investimentos.importar_comum import (Ocorrencias, achar_cabecalho, chave_operacao,
                                                  chave_provento, coluna, contagem, ler_centavos, ler_data,
                                                  ler_numero, valor_em)

EVENTOS_PROVENTO = ("rendimento", "dividendo", "juros sobre capital", "reembolso")
MERCADOS_IGNORADOS = ("opc", "termo", "futuro")


def _negociacao(linhas, i, mapa, con, rel, oc) -> None:
    jd = coluna(mapa, "data do negocio", "data")
    jtipo = coluna(mapa, "tipo de movimentacao", "tipo")
    jm, jinst = coluna(mapa, "mercado"), coluna(mapa, "instituicao")
    jc = coluna(mapa, "codigo de negociacao", "codigo")
    jq, jp, jv = coluna(mapa, "quantidade"), coluna(mapa, "preco"), coluna(mapa, "valor")
    for n_linha, linha in enumerate(linhas[i + 1:], i + 2):
        op = banco.sem_acento(valor_em(linha, jtipo))
        if op not in ("compra", "venda"):
            continue
        if any(p in banco.sem_acento(valor_em(linha, jm)) for p in MERCADOS_IGNORADOS):
            rel["linhas_ignoradas"]["Mercado de opções/termo/futuro"] += 1
            continue
        data = ler_data(valor_em(linha, jd))
        ticker = banco.normalizar_ticker(valor_em(linha, jc))
        q, preco = ler_numero(valor_em(linha, jq)), ler_numero(valor_em(linha, jp))
        if not data or not ticker or not q or not preco:
            rel["erros"].append(f"Negociação, linha {n_linha}: faltou data, código, quantidade ou preço.")
            continue
        q = abs(q)
        preco_c = round(preco * 100)
        valor = ler_centavos(valor_em(linha, jv))
        valor = abs(valor) if valor else round(q * preco_c)
        rel["operacoes_lidas"] += 1
        novo = banco.registrar_operacao(
            con, data, ticker, op, q, preco_c, corretora=banco.normalizar_corretora(valor_em(linha, jinst)),
            origem="b3", chave=oc.chave(chave_operacao(data, ticker, op, q, preco_c)), valor=valor)
        rel["operacoes_novas" if novo else "operacoes_ja_existiam"] += 1


def _movimentacao(linhas, i, mapa, con, rel, oc) -> None:
    jes, jd = coluna(mapa, "entrada/saida", "entrada"), coluna(mapa, "data")
    jmov, jprod = coluna(mapa, "movimentacao"), coluna(mapa, "produto")
    jinst, jq = coluna(mapa, "instituicao"), coluna(mapa, "quantidade")
    jv = coluna(mapa, "valor da operacao", "valor")
    for linha in linhas[i + 1:]:
        mov = banco.sem_acento(valor_em(linha, jmov))
        if not mov:
            continue
        if banco.sem_acento(valor_em(linha, jes)) not in ("credito", "entrada") or \
                not any(mov.startswith(e) for e in EVENTOS_PROVENTO):
            rel["linhas_ignoradas"][str(valor_em(linha, jmov)).strip()] += 1
            continue
        data = ler_data(valor_em(linha, jd))
        valor = ler_centavos(valor_em(linha, jv))
        if not data or not valor or valor <= 0:
            rel["linhas_ignoradas"][f"{valor_em(linha, jmov)} sem valor"] += 1
            continue
        tipo = banco.normalizar_tipo_provento(mov)
        rel["proventos_lidos"] += 1
        novo = banco.registrar_provento(
            con, data, banco.normalizar_ticker(valor_em(linha, jprod)) or None, tipo, valor,
            ler_numero(valor_em(linha, jq)), banco.normalizar_corretora(valor_em(linha, jinst)),
            origem="b3", chave=oc.chave(chave_provento(data, tipo, valor)))
        rel["proventos_novos" if novo else "proventos_ja_existiam"] += 1


def importar_b3(con, caminho: Path | str) -> dict:
    import openpyxl

    banco.criar_tabelas(con)
    rel = {"abas": [], "operacoes_lidas": 0, "operacoes_novas": 0, "operacoes_ja_existiam": 0,
           "proventos_lidos": 0, "proventos_novos": 0, "proventos_ja_existiam": 0,
           "linhas_ignoradas": Counter(), "erros": []}
    try:
        wb = openpyxl.load_workbook(caminho, data_only=True, read_only=True)
    except Exception as e:
        rel["erros"].append(f"Não consegui abrir o arquivo como Excel (.xlsx): {e}")
        return rel
    oc_ops, oc_prov = Ocorrencias(), Ocorrencias()
    try:
        for ws in wb.worksheets:
            linhas = [tuple(r) for r in ws.iter_rows(values_only=True)]
            i, mapa = achar_cabecalho(linhas, ["data do negocio", "codigo de negociacao", "quantidade", "preco"])
            if i is not None:
                rel["abas"].append(f"{ws.title} (negociação)")
                _negociacao(linhas, i, mapa, con, rel, oc_ops)
                continue
            i, mapa = achar_cabecalho(linhas, ["entrada", "movimentacao", "produto", "data"])
            if i is not None:
                rel["abas"].append(f"{ws.title} (movimentação)")
                _movimentacao(linhas, i, mapa, con, rel, oc_prov)
    finally:
        wb.close()
    if not rel["abas"]:
        rel["erros"].append("Não reconheci o arquivo: esperava o Excel de Negociação ou de Movimentação "
                            "da Área do Investidor da B3.")
    rel["linhas_ignoradas"] = dict(rel["linhas_ignoradas"])
    return rel


def texto_relatorio(rel: dict) -> str:
    partes = []
    if rel["operacoes_lidas"]:
        partes.append(contagem("Operações", "nova", rel["operacoes_novas"], rel["operacoes_ja_existiam"]))
    if rel["proventos_lidos"]:
        partes.append(contagem("Proventos", "novo", rel["proventos_novos"], rel["proventos_ja_existiam"]))
    ign = sum(rel["linhas_ignoradas"].values())
    if ign:
        partes.append(f"{ign} {'linha ignorada' if ign == 1 else 'linhas ignoradas'} (transferências, liquidações etc.).")
    if not partes and not rel["erros"]:
        partes.append("Nada para importar neste arquivo.")
    return "\n".join(partes + rel["erros"][:5])
