"""Junta os arquivos baixados num banco só para o estudo, cada dado com o dia em que ficou público.

- Balanço: o dia é o da entrega à CVM (DT_RECEB). O arquivo da CVM traz os números só da última versão de cada
  balanço, então ele só existe para o estudo a partir da entrega dessa versão. A data da 1ª versão fica guardada
  para medir quanto isso pesa.
- Quantidade de ações: até 2019 a CVM não a publica junto do balanço. Vem do formulário de referência (FRE), pela
  data em que cada mudança de capital foi aprovada. A conferência com o lucro por ação é a mesma do robô.
- Lucro de 2007 a 2009: os balanços abertos da CVM começam em 2010, que traz 2009 para comparar. Os anos de antes vêm
  das "informações financeiras selecionadas" do FRE, com o dia da entrega dele.
- Dividendos: B3 (inclusive de quem saiu da bolsa) e Yahoo, juntados pela função do robô, no valor da época.
- Desdobramentos: B3 e Yahoo, aceitos só se o preço confirma. Sem fonte, os que o próprio preço mostra.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import sqlite3
import zipfile
from bisect import bisect_right
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from cerebro.coleta import b3_dividendos, cvm
from cerebro.dados import ajuste
from cerebro.longo_prazo import dividendos
from cerebro.longo_prazo.estudo import cofre

log = logging.getLogger("estudo.base")

PRIMEIRO_ANO = 2010
CENTAVOS = 0.10                 # abaixo disto, um centavo de variação parece desdobramento
RAZOES_ANTIGAS = (2, 3, 4, 5, 6, 8, 10, 20, 25, 50, 100, 200, 250, 300, 400, 500, 1000, 2000, 2500, 3000, 5000,
                  10_000, 50_000)
VEZES_DE_ERRO = 3               # fontes de dividendo que diferem tanto assim não falam da mesma quantidade
DIAS_MESMO_EVENTO = 10          # desdobramentos das duas fontes a até tantos dias são o mesmo

TABELAS = """
CREATE TABLE documentos (cnpj TEXT, data TEXT, tipo TEXT, versao INTEGER, em_unidades INTEGER, acoes_informadas REAL,
    acoes_pelo_lucro TEXT, periodos TEXT, recebido TEXT, recebido_v1 TEXT);
CREATE TABLE anos_do_fre (cnpj TEXT, fim TEXT, recebido TEXT, lucro REAL, patrimonio REAL, receita REAL);
CREATE TABLE estreia (cnpj TEXT PRIMARY KEY, data TEXT);        -- primeiro negócio na B3 de algum papel da empresa
CREATE TABLE cadastro (cnpj TEXT, recebido TEXT, nome TEXT, setor TEXT, tipo TEXT, recuperacao INTEGER);
CREATE TABLE codigos (ticker TEXT PRIMARY KEY, cnpj TEXT, acoes_por_papel INTEGER, origem TEXT);
CREATE TABLE ativos (ticker TEXT PRIMARY KEY, ativo TEXT);
CREATE TABLE fontes (ativo TEXT PRIMARY KEY, yahoo INTEGER, b3 INTEGER);
CREATE TABLE pagamentos (ativo TEXT, data TEXT, valor REAL, capital REAL, fonte TEXT, na_duvida INTEGER,
    valor_b3 REAL);         -- o que valeria se, na dúvida, a lista da B3 mandasse
CREATE TABLE desdobramentos (ativo TEXT, data TEXT, fator REAL, origem TEXT);
CREATE TABLE recusados (ativo TEXT, data TEXT, fator REAL, origem TEXT);
CREATE TABLE em_acoes (ativo TEXT, data TEXT, recebe TEXT, por_papel REAL, tipo TEXT);      -- recebe: ISIN
CREATE TABLE fii_mes (cnpj TEXT, mes TEXT, isin TEXT, vp_cota REAL, cotas REAL, segmento TEXT, nome TEXT, recebido TEXT, dy REAL);
"""

# Units: quantas ações cada uma tinha. A CVM só informa a composição de 2018 em diante; estas são de antes ou vêm
# sem composição legível. (até o dia, ações por unit); o último vale daí em diante.
UNITS = {
    "SANB11": [("2014-06-01", 105), ("9999", 2)],       # 55 ON + 50 PN; depois do grupamento, 1 ON + 1 PN
    "BBTG11": [("9999", 3)], "BPAC11": [("9999", 3)], "TAEE11": [("9999", 3)], "TRNA11": [("9999", 3)],
    "ALUP11": [("9999", 3)], "SULA11": [("9999", 3)], "KLBN11": [("9999", 5)], "ENGI11": [("9999", 5)],
    "STBP11": [("9999", 5)], "TIET11": [("9999", 5)], "VVAR11": [("9999", 3)], "RNEW11": [("9999", 3)],
    "ABRE11": [("9999", 3)], "KROT11": [("9999", 7)], "ALLL11": [("9999", 5)], "AEDU11": [("9999", 7)],
    "SEBB11": [("9999", 7)], "CTAX11": [("9999", 5)], "CPLE11": [("9999", 5)], "MODL11": [("9999", 3)],
    "BRBI11": [("9999", 3)], "GETT11": [("9999", 2)], "BIDI11": [("9999", 3)], "IGTI11": [("9999", 3)], "BMGB11": [("9999", 4)], "SAPR11": [("9999", 5)],
}


# Desdobramentos que faltam na B3 e no Yahoo. Conferidos no preço e na quantidade negociada (as duas mudam juntas).
DESDOBRAMENTOS_A_MAO = {
    "BBDC3": [("2004-12-14", 3)], "BRFS3": [("2006-04-12", 3)], "GAZO4": [("2008-06-09", 0.1)],
    "VIVO3": [("2008-10-14", 0.25)],
    "BBTG12": [("2017-09-08", 1 / 9)], "BIDI11": [("2021-05-26", 3)], "BIDI3": [("2021-05-26", 3)],
    "BIDI4": [("2019-07-04", 6), ("2021-05-26", 3)], "CCXC3": [("2018-05-28", 0.1)], "CIEL3": [("2014-04-01", 2)],
    "BTTL4": [("2015-11-19", 0.04)], "CTAX4": [("2013-04-30", 5)], "FRTA3": [("2019-07-03", 0.2)],
    "GSHP3": [("2019-03-27", 2)], "GUAR3": [("2019-05-02", 8)], "IDVL4": [("2019-01-07", 0.1)], "IGBR3": [("2021-11-22", 0.1)], "JPSA4": [("2016-04-28", 0.1)],
    "LINX3": [("2016-06-15", 3)], "LLIS3": [("2012-05-16", 3), ("2017-06-05", 1 / 6.6)],
    "LUPA3": [("2015-06-18", 0.002)], "MTIG4": [("2015-05-29", 0.025), ("2016-07-06", 0.05)],
    "OGXP3": [("2016-06-02", 0.01)], "SLED4": [("2021-12-23", 0.04)], "TCNO3": [("2016-04-22", 1 / 15)],
    "MMXM3": [("2014-01-30", 1 / 6)], "MNDL4": [("2011-05-30", 6)], "PORT3": [("2022-05-16", 6)], "PPLA11": [("2020-03-18", 1 / 15)],
    "RANI3": [("2012-04-20", 20)], "RLOG3": [("2016-06-10", 0.25)], "RNEW11": [("2018-11-22", 0.1)],
    "SQIA3": [("2019-10-01", 4)], "TELB4": [("2011-01-24", 0.0001)],
    "TERI3": [("2015-11-26", 0.02)], "TESA3": [("2013-05-16", 0.1), ("2015-10-21", 1 / 30)],
    "TOYB3": [("2015-08-27", 1 / 250_000)], "TOYB4": [("2015-08-26", 1 / 250_000)],
    "UGPA3": [("2011-08-05", 4)], "UGPA4": [("2011-02-17", 4)],
    # emenda de 24/12/2026, pelo número de ações na CVM ou pela lista da B3 (que o preço, com a volatilidade, não confirmava)
    "ATOM3": [("2016-07-26", 1 / 3)], "ADHM3": [("2016-06-22", 0.1), ("2017-01-23", 0.25)],
    "BRPR3": [("2023-02-24", 0.025), ("2023-08-31", 0.04)],         # no segundo, devolveu quase todo o capital no mesmo dia
    "AMER3": [("2024-08-27", 0.01)], "NGRD3": [("2024-10-08", 0.04)], "PDGR3": [("2025-02-28", 0.008), ("2025-11-17", 0.005)],
    "AZUL3": [("2026-02-19", 1 / 75)], "LIQO3": [("2026-07-31", 0.3)], "JFEN3": [("2026-09-18", 0.2)],
    "SEQL3": [("2026-11-03", 1 / 150)],
    # sem lista da B3 entre os arquivos baixados: comunicado da empresa, número de ações na CVM e, na NUTR3, a lista da B3
    "NUTR3": [("2015-08-21", 0.01), ("2023-05-02", 100)], "SGPS3": [("2015-10-22", 0.25), ("2024-07-02", 0.2)],
    # FIIs, pelo número de cotas no informe da CVM, com o patrimônio igual
    "BLMO11": [("2023-12-27", 262)], "SADI11": [("2024-10-17", 10)]}

# Saltos que o programa tomaria por desdobramento e não são, ou são de outro tamanho (o certo está na lista acima).
NAO_E_DESDOBRAMENTO = {
    ("RPMG4", "2012-10-23"),                                        # volta ao pregão depois do pedido de recuperação
    ("ADHM3", "2017-01-23"), ("BRPR3", "2023-08-31"),
    # dia em que a bolsa inteira saltou, e o número de ações na CVM não mudou
    ("ARML3", "2026-10-26"), ("CEAB3", "2026-10-26"), ("PGMN3", "2026-10-26"), ("SBFG3", "2026-10-26")}

# Reorganizações em que o dono recebeu papéis que a lista não avalia: em dinheiro, por ação, igual à queda do dia.
RECEBIDO_A_MAO = {
    "ITUB3": ("2021-10-04", 5.59), "ITUB4": ("2021-10-04", 5.33),       # XPart, depois XP
    "LAME3": ("2021-07-19", 12.79), "LAME4": ("2021-07-19", 13.00),     # Americanas
    "JSLG3": ("2020-11-11", 20.40)}                                     # virou Simpar; o código voltou com outra empresa


# Trocas de código em que a quantidade muda, que o programa de trocas do robô não acha: (antigo, novo, dia, novos por antigo).
# Só quando o código novo não existia antes: quem é trocado por outra classe que já negociava sai pelo último preço.
TROCAS_A_MAO: list[tuple[str, str, str, float]] = [
    # só a parte exploratória alcança as de antes de 2010
    ("CGAS4", "CGAS5", "2001-06-04", 1), ("PLAS4", "PLAS3", "2007-04-13", 1), ("BRSR11", "BRSR6", "2007-09-03", 3),
    ("EQTL11", "EQTL3", "2008-04-07", 1), ("ESTC11", "ESTC3", "2008-07-11", 1),
    # fim de units e de classes
    ("AEDU11", "AEDU3", "2010-12-06", 1), ("CLSC6", "CLSC4", "2012-01-20", 1), ("TRNA11", "TAEE11", "2012-05-29", 1),
    ("ABRE11", "ABRE3", "2014-09-26", 3), ("STBP11", "STBP3", "2016-08-22", 5), ("SUZB5", "SUZB3", "2017-11-10", 1),
    ("BMGB11", "BMGB4", "2019-11-29", 4), ("NATU3", "NTCO3", "2019-12-18", 1), ("TIET11", "AESB3", "2021-03-29", 1),
    # depois de 2022: fatores da lista da B3 e da proposta das empresas
    ("NTCO3", "NATU3", "2025-07-02", 1), ("GOLL4", "GOLL54", "2025-06-12", 1), ("AZUL4", "AZUL54", "2025-12-23", 1),
    ("AZUL54", "AZUL53", "2026-01-13", 75), ("AZUL53", "AZUL3", "2026-04-20", 1), ("RAIZ4", "RAIZ55", "2026-11-03", 1),
    ("TRAD3", "ECOM3", "2026-07-07", 1), ("FICT3", "FASA3", "2026-08-31", 1)]


# ---------- leitura ----------

def _linhas(z: zipfile.ZipFile, nome: str) -> Iterable[dict]:
    with z.open(nome) as bruto:
        yield from csv.DictReader(io.TextIOWrapper(bruto, "latin-1", newline=""), delimiter=";",
                                  quoting=csv.QUOTE_NONE)


def _dia(texto: str) -> date:
    return date.fromisoformat(texto[:10])


class Capital:
    """Ações da empresa numa data, pelo capital aprovado até ela (FRE)."""

    def __init__(self, linhas: Iterable[tuple[str, str, str, float]]):
        """linhas: (cnpj, dia da aprovação, tipo do capital, quantidade), da entrega mais velha à mais nova."""
        dias: dict[str, dict[str, tuple[int, float]]] = defaultdict(dict)
        for cnpj, dia, tipo, quantidade in linhas:
            ordem = {"Capital Emitido": 1, "Capital Subscrito": 2, "Capital Integralizado": 3}.get(tipo, 0)
            if ordem and quantidade > 0 and dia and ordem >= dias[cnpj].get(dia, (0, 0))[0]:
                dias[cnpj][dia] = (ordem, quantidade)
        self.linhas = {c: sorted((d, q) for d, (_, q) in v.items()) for c, v in dias.items()}

    def em(self, cnpj: str, dia: str) -> float | None:
        linhas = self.linhas.get(cnpj, [])
        n = bisect_right(linhas, (dia, float("inf")))
        return linhas[n - 1][1] if n else None


def ler_capital(pasta: Path, ano_final: int) -> Capital:
    linhas = []
    for ano in range(PRIMEIRO_ANO, ano_final + 1):
        with zipfile.ZipFile(pasta / f"fre_cia_aberta_{ano}.zip") as z:
            linhas += [(r["CNPJ_Companhia"], r["Data_Autorizacao_Aprovacao"], r["Tipo_Capital"],
                        float(r["Quantidade_Total_Acoes"] or 0)) for r in _linhas(z, f"fre_cia_aberta_capital_social_{ano}.csv")]
    return Capital(linhas)


ANO_SEM_BALANCO = 2009          # até aqui a CVM não abre os balanços: vale o resumo do FRE


def acertar_escala_do_fre(con: sqlite3.Connection) -> dict[str, int]:
    """Há FRE em milhares (ou milhões) de reais com o rótulo "Unidade". O patrimônio do balanço da mesma empresa mostra: se
    ele é perto de 1.000 (ou 1 milhão) de vezes o do FRE, a entrega inteira é multiplicada. Devolve {cnpj: vezes}."""
    balanco: dict[str, dict[str, float]] = defaultdict(dict)
    for cnpj, texto in con.execute("SELECT cnpj, periodos FROM documentos WHERE tipo = 'dfp' AND data < '2013'"):
        balanco[cnpj] |= {p[0]: abs(p[4]) for p in json.loads(texto) if p[1] == 12 and p[4]}
    entregas = defaultdict(list)
    for cnpj, recebido, fim, patrimonio in con.execute("SELECT cnpj, recebido, fim, patrimonio FROM anos_do_fre ORDER BY fim"):
        if patrimonio and balanco[cnpj]:
            perto = min(balanco[cnpj], key=lambda f: abs((_dia(f) - _dia(fim)).days))
            entregas[cnpj, recebido].append((abs((_dia(perto) - _dia(fim)).days), balanco[cnpj][perto] / abs(patrimonio)))
    achados = {}
    for (cnpj, recebido), razoes in entregas.items():
        razao = min(razoes)[1]              # a do ano mais perto do balanço
        vezes = next((v for v in (1000, 1_000_000) if v / 2 < razao < v * 2), None)
        if vezes:
            achados[cnpj] = vezes
            con.execute("UPDATE anos_do_fre SET lucro = lucro * ?1, patrimonio = patrimonio * ?1, receita = receita * ?1 "
                        "WHERE cnpj = ?2 AND recebido = ?3", (vezes, cnpj, recebido))
    return achados


def _guardar_anos_do_fre(con: sqlite3.Connection, pasta: Path, ano: int, ate: str) -> None:
    """Lucro, patrimônio e receita dos anos fechados até 2009, como a empresa informou no FRE."""
    contas = {"Resultado Líquido": 0, "Patrimônio Líquido": 1}
    with zipfile.ZipFile(pasta / f"fre_cia_aberta_{ano}.zip") as z:
        recebido = {(r["CNPJ_CIA"], int(r["VERSAO"])): r["DT_RECEB"] for r in _linhas(z, f"fre_cia_aberta_{ano}.csv")}
        lidos: dict[tuple, list] = {}
        for r in _linhas(z, f"fre_cia_aberta_informacao_financeira_{ano}.csv"):
            fim, inicio = r["Data_Fim_Exercicio_Social"], r["Data_Inicio_Exercicio_Social"]
            campo = 2 if r["Descricao_Conta"].startswith("Rec. Liq.") else contas.get(r["Descricao_Conta"])
            valor = cvm._numero(r["Valor"])
            if (campo is None or valor is None or not fim or not inicio or int(fim[:4]) > ANO_SEM_BALANCO
                    or cvm._meses(inicio, fim) != 12 or r["Escala_Moeda"] != "Unidade" or r["Tipo_Moeda"] != "Real"):
                continue
            chave = (r["CNPJ_Companhia"], fim, recebido.get((r["CNPJ_Companhia"], int(r["Versao"])), "9999"),
                     r["Informacao_Financeira"] == "Consolidado")
            lidos.setdefault(chave, [None] * 3)[campo] = valor
    consolidados = {c[:3] for c in lidos if c[3]}
    con.executemany("INSERT INTO anos_do_fre VALUES (?, ?, ?, ?, ?, ?)", [
        (*c[:3], *v) for c, v in lidos.items() if c[2] <= ate and v[0] is not None
        and (c[3] or c[:3] not in consolidados)])


class _ZipComCapital:
    """O ZIP da CVM de antes de 2020 com a tabela de quantidade de ações que falta, montada com o FRE.

    Assim quem lê os balanços é a mesma função do robô."""

    def __init__(self, z: zipfile.ZipFile, tipo: str, ano: int, capital: Capital):
        self.z, self.nome = z, f"{tipo}_cia_aberta_composicao_capital_{ano}.csv"
        texto = ["CNPJ_CIA;DT_REFER;VERSAO;QT_ACAO_TOTAL_CAP_INTEGR;QT_ACAO_TOTAL_TESOURO"]
        for r in _linhas(z, f"{tipo}_cia_aberta_{ano}.csv"):
            q = capital.em(r["CNPJ_CIA"], r["DT_REFER"])
            if q:
                texto.append(f"{r['CNPJ_CIA']};{r['DT_REFER']};{r['VERSAO']};{q:.0f};0")
        self.tabela = "\n".join(texto).encode("latin-1")

    def namelist(self) -> list[str]:
        return [*self.z.namelist(), self.nome]

    def open(self, nome: str):
        return io.BytesIO(self.tabela) if nome == self.nome else self.z.open(nome)


def _guardar_documentos(con: sqlite3.Connection, pasta: Path, tipo: str, ano: int, capital: Capital, ate: str) -> None:
    arquivo = pasta / f"{tipo}_cia_aberta_{ano}.zip"
    if not arquivo.exists():
        return
    with zipfile.ZipFile(arquivo) as z:
        recebido, primeiro = {}, {}
        for r in _linhas(z, f"{tipo}_cia_aberta_{ano}.csv"):
            chave = (r["CNPJ_CIA"], r["DT_REFER"])
            recebido[(*chave, int(r["VERSAO"]))] = r["DT_RECEB"]
            primeiro[chave] = min(primeiro.get(chave, "9999"), r["DT_RECEB"])
        com_tabela = f"{tipo}_cia_aberta_composicao_capital_{ano}.csv" in z.namelist()
        documentos = cvm._ler_balancos(z if com_tabela else _ZipComCapital(z, tipo, ano, capital), tipo, ano)
    con.executemany("INSERT INTO documentos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
        (d.cnpj, d.data, tipo, d.versao, d.em_unidades, d.acoes_informadas, json.dumps(d.acoes_pelo_lucro),
         json.dumps([[*p, *v] for p, v in d.periodos.items()]), recebido[d.cnpj, d.data, d.versao],
         primeiro[d.cnpj, d.data])
        for d in documentos if recebido[d.cnpj, d.data, d.versao] <= ate])


def _guardar_cadastro(con: sqlite3.Connection, pasta: Path, ano: int, ate: str) -> dict[str, str]:
    """Setor e situação de cada empresa, com o dia da entrega. Devolve {código CVM: cnpj}."""
    with zipfile.ZipFile(pasta / f"fca_cia_aberta_{ano}.zip") as z:
        indice = list(_linhas(z, f"fca_cia_aberta_{ano}.csv"))
        recebido = {(r["CNPJ_CIA"], int(r["VERSAO"])): r["DT_RECEB"] for r in indice}
        con.executemany("INSERT INTO cadastro VALUES (?, ?, ?, ?, ?, ?)", [
            (r["CNPJ_Companhia"], dia, r["Nome_Empresarial"].strip(), r["Setor_Atividade"].strip(),
             cvm._tipo(r["Setor_Atividade"]), cvm._recuperacao(r["Situacao_Emissor"]))
            for r in _linhas(z, f"fca_cia_aberta_geral_{ano}.csv")
            if (dia := recebido.get((r["CNPJ_Companhia"], int(r["Versao"])), f"{ano}-12-31")) <= ate])
    return {r["CD_CVM"].lstrip("0"): r["CNPJ_CIA"] for r in indice}


# ---------- códigos ----------

def ligar_ativos(tickers: Iterable[str], trocas: pd.DataFrame, ate: date) -> dict[str, str]:
    """{código de qualquer época: último código da mesma ação até o dia}."""
    trocas = trocas[trocas["data"] <= pd.Timestamp(ate)].sort_values("data", kind="stable")
    atual = {t: t for t in {*tickers, *trocas["antigo"], *trocas["novo"]}}
    for antigo, novo in zip(trocas["antigo"], trocas["novo"]):      # em ordem: um código pode voltar anos depois
        for t in [t for t, fim in atual.items() if fim == antigo]:
            atual[t] = novo
        atual[novo] = novo
    return atual


def juntar_trocas(trocas: pd.DataFrame, a_mao: Iterable[tuple] | None = None) -> pd.DataFrame:
    """As trocas de código que o robô achou pelo preço e as que mudaram a quantidade, que ele não acha."""
    novas = pd.DataFrame([t[:3] for t in (TROCAS_A_MAO if a_mao is None else a_mao)], columns=["antigo", "novo", "data"])
    return pd.concat([trocas, novas.assign(data=pd.to_datetime(novas["data"]))], ignore_index=True)


def fatores_da_troca(tickers: list[str], a_mao: Iterable[tuple] | None = None) -> list[tuple[str, float]]:
    """[(dia, papéis novos por antigo)] das trocas à mão por que o papel passou."""
    return [(dia, fator) for antigo, novo, dia, fator in (TROCAS_A_MAO if a_mao is None else a_mao)
            if antigo in tickers and novo in tickers and fator != 1]


def acoes_da_unit(ticker: str, dia: str) -> int | None:
    return next((n for limite, n in UNITS.get(ticker, []) if dia < limite), None)


# ---------- desdobramentos ----------

def _numero_b3(evento: dict) -> float:
    return float(evento["factor"].replace(".", "").replace(",", "."))


def _e_a_mesma_acao(evento: dict, meus: set[str]) -> bool:
    """A ação entregue é a própria: mesmo ISIN, um que o papel já teve, ou o recibo ("R01") que depois vira ela."""
    recebe = evento["assetIssued"]
    return not recebe or recebe in meus or (recebe[:6] in {i[:6] for i in meus} and recebe[6:9] == "R01")


def _fator_b3(evento: dict, meus: set[str]) -> float | None:
    """Papéis novos por antigo. None = o evento não muda a quantidade deste papel."""
    if not _e_a_mesma_acao(evento, meus):
        return None
    numero = _numero_b3(evento)
    if evento["label"] == "GRUPAMENTO":
        return numero or None
    if evento["label"] in ("DESDOBRAMENTO", "BONIFICACAO"):
        return 1 + numero / 100
    return None


def _recebe_em_acoes(evento: dict, meus: set[str]) -> tuple[str, float] | None:
    """(ISIN, quantas por papel) quando o dono recebe ação de outro código: cisão ou bonificação em outra classe."""
    if evento["label"] not in ("BONIFICACAO", "CIS RED CAP", "CIS RED CAP QTD", "REST CAP ACOES") or _e_a_mesma_acao(evento, meus):
        return None
    return evento["assetIssued"], _numero_b3(evento) / 100


def _data_b3(texto: str) -> date:
    return date(int(texto[6:]), int(texto[3:5]), int(texto[:2]))


def juntar_desdobramentos(precos: pd.DataFrame, yahoo: list, b3: list) -> tuple[list[tuple], list[tuple]]:
    """(aceitos, recusados), em [(dia ISO, fator, origem)]. O preço da B3 precisa mostrar o salto dos grandes."""
    aceitos: list[tuple] = []
    recusados: list[tuple] = []
    for origem, eventos in (("b3", b3), ("yahoo", yahoo)):
        if not eventos:
            continue
        df = pd.DataFrame({"data": pd.to_datetime([d for d, _ in eventos]), "desdobramento": [f for _, f in eventos]})
        df = df[(df["data"] >= precos["data"].iloc[0]) & (df["data"] <= precos["data"].iloc[-1])]
        if df.empty:
            continue
        bons, ruins = ajuste.confirmar_desdobramentos(precos, df)
        for destino, lista in ((aceitos, bons), (recusados, ruins)):
            for dia, fator in lista:
                novo = (dia.date().isoformat(), float(fator), origem)
                if not any(abs((_dia(novo[0]) - _dia(d)).days) <= DIAS_MESMO_EVENTO and abs(np.log(f / fator)) < 0.05
                           for d, f, _ in destino):
                    destino.append(novo)
    if not yahoo and not b3:
        aceitos = [(d.date().isoformat(), f, "preco") for d, f in ajuste.inferir_desdobramentos_b3(precos)
                   if precos.loc[precos["data"].between(d - pd.Timedelta(days=7), d), "fechamento"].min() >= CENTAVOS]
    return sorted(aceitos), sorted(recusados)


def desdobramentos_antigos(precos: pd.DataFrame, aceitos: list[tuple]) -> list[tuple]:
    """Os de antes de 2010 que faltam nas duas fontes. Muitos eram de 1.000 para 1, fora da lista de razões do ajuste
    comum. Só para a parte exploratória: o preço salta para perto de uma razão redonda, e a quantidade acompanha."""
    precos = precos[precos["data"] < f"{PRIMEIRO_ANO}-01-01"]
    preco, quantidade = precos["fechamento"].to_numpy(float), precos["quantidade"].to_numpy(float)
    achados = []
    for i in range(1, len(preco)):
        salto = np.log(preco[i] / preco[i - 1]) if preco[i] > 0 and preco[i - 1] > 0 else 0
        razao = min(RAZOES_ANTIGAS, key=lambda r: abs(np.log(r) - abs(salto)))
        if abs(salto) < np.log(1.8) or abs(np.log(razao) - abs(salto)) > 0.18 or max(preco[i], preco[i - 1]) < CENTAVOS:
            continue
        mudou = np.log(np.median(quantidade[i:i + 15]) / np.median(quantidade[max(0, i - 15):i]))
        fator = razao if salto < 0 else 1 / razao
        dia = precos["data"].iloc[i].date().isoformat()
        if abs(mudou - np.log(fator)) < np.log(razao) / 2 and not any(
                abs((_dia(dia) - _dia(d)).days) <= DIAS_MESMO_EVENTO for d, *_ in aceitos):
            achados.append((dia, fator, "preco"))
    return achados


# ---------- dividendos ----------

def _na_quantidade_da_epoca(pagos: list, desdobramentos: list) -> dict[str, float]:
    """O Yahoo fala na quantidade de hoje: desfaz com os desdobramentos do próprio Yahoo."""
    saida: dict[str, float] = {}
    for dia, valor in pagos:
        for quando, fator in desdobramentos:
            if quando > dia:
                valor *= fator
        saida[dia] = saida.get(dia, 0) + valor
    return saida


def _anuncios(pagos: b3_dividendos.Pagamentos, fins: list[tuple[str, str]]) -> dict[str, b3_dividendos.Anuncio]:
    """Da lista da B3, só a classe que o papel tinha no dia, pelo primeiro dia sem direito.

    fins: (código, último pregão com ele), do mais velho ao mais novo."""
    saida: dict[str, b3_dividendos.Anuncio] = {}
    for (tipo, data_com), a in pagos.items():
        ticker = next((t for t, fim in fins if data_com <= fim), fins[-1][0])
        if tipo != dividendos.CLASSES.get(ticker[4:]):
            continue
        dia = dividendos._pregao_seguinte(_dia(data_com)).isoformat()
        antes = saida.get(dia, b3_dividendos.Anuncio((), False))
        saida[dia] = b3_dividendos.Anuncio((*antes.parcelas, *a.parcelas), antes.tinha_preco or a.tinha_preco)
    return saida


# ---------- montagem ----------

class Baixados:
    """As respostas guardadas da B3 e do Yahoo."""

    def __init__(self, pasta: Path, desde: str = "2004-01-01"):
        self.pasta, self.desde = pasta, desde
        self.empresas = {}
        for arquivo in (pasta / "b3div").glob("*.json"):
            r = json.loads(arquivo.read_text())
            if r.get("empresa"):
                self.empresas[arquivo.stem] = r["empresa"][0] | {"dividendos": r.get("dividendos")}
        self.nomes = pd.read_parquet(pasta / "nomes.parquet")
        self.por_nome = {}
        for arquivo in (pasta / "b3nome").glob("*.json"):
            r = json.loads(arquivo.read_text())
            if "dividendos" in r:
                self.por_nome[r["nome"]] = r["dividendos"]

    def yahoo(self, tickers: Iterable[str]) -> dict | None:
        for t in tickers:
            arquivo = self.pasta / "yahoo" / f"{t}.json"
            if arquivo.exists() and (r := json.loads(arquivo.read_text()))["n"]:
                return r
        return None

    def lista_b3(self, tickers: list[str]) -> tuple[b3_dividendos.Pagamentos, bool]:
        """Os pagamentos de todos os nomes que o papel já teve, e se a B3 respondeu alguma coisa."""
        juntos: b3_dividendos.Pagamentos = {}
        nomes = set(self.nomes.loc[self.nomes["ticker"].isin(tickers), "nome"])
        listas = [self.por_nome[n] for n in sorted(nomes) if n in self.por_nome]
        listas += [e["dividendos"] for t in tickers if (e := self.empresas.get(t[:4])) and e["dividendos"]]
        for lista in listas:
            for chave, a in b3_dividendos._agrupar(lista, self.desde).items():
                if chave not in juntos or len(a.parcelas) > len(juntos[chave].parcelas):
                    juntos[chave] = a
        return juntos, any(listas)

    def eventos_b3(self, tickers: list[str], isins: set[str]) -> list[dict]:
        vistos = {json.dumps(e, sort_keys=True): e for t in tickers if (emp := self.empresas.get(t[:4]))
                  for e in emp["stockDividends"] if e["isinCode"] in isins}
        return list(vistos.values())


def _guardar_papel(con: sqlite3.Connection, ativo: str, tickers: list[str], precos: pd.DataFrame, baixados: Baixados,
                   ate: str) -> None:
    yahoo, (lista, tem_b3) = baixados.yahoo(tickers), baixados.lista_b3(tickers)
    con.execute("INSERT INTO fontes VALUES (?, ?, ?)", (ativo, yahoo is not None, tem_b3))
    meus = set(precos["isin"])
    eventos = baixados.eventos_b3(tickers, meus)
    seguinte = {id(e): dividendos._pregao_seguinte(_data_b3(e["lastDatePrior"])).isoformat() for e in eventos}
    do_b3 = [(seguinte[id(e)], f) for e in eventos if (f := _fator_b3(e, meus)) and f != 1]
    do_yahoo = [(d, f) for d, f in (yahoo or {}).get("desdobramentos", []) if f != 1]
    aceitos, recusados = juntar_desdobramentos(precos, do_yahoo, do_b3)
    aceitos = [e for e in aceitos if (ativo, e[0]) not in NAO_E_DESDOBRAMENTO]
    aceitos += [(d, f, "a mão") for d, f in [x for t in tickers for x in DESDOBRAMENTOS_A_MAO.get(t, ())]
                if not any(abs((_dia(d) - _dia(e[0])).days) <= DIAS_MESMO_EVENTO for e in aceitos)]
    aceitos += desdobramentos_antigos(precos, aceitos)
    aceitos += [(d, f, "troca") for d, f in fatores_da_troca(tickers)]
    con.executemany("INSERT INTO desdobramentos VALUES (?, ?, ?, ?)", [
        (ativo, *e) for e in aceitos if e[0] <= ate])
    con.executemany("INSERT INTO recusados VALUES (?, ?, ?, ?)", [(ativo, *e) for e in recusados if e[0] <= ate])
    a_mao = next((RECEBIDO_A_MAO[t] for t in tickers if t in RECEBIDO_A_MAO), None)
    for e in eventos:
        dia, recebido = seguinte[id(e)], _recebe_em_acoes(e, meus)
        if recebido and dia <= ate and not (a_mao and a_mao[0] == dia):
            con.execute("INSERT INTO em_acoes VALUES (?, ?, ?, ?, ?)", (ativo, dia, *recebido, e["label"]))
    if a_mao and a_mao[0] <= ate:
        con.execute("INSERT INTO em_acoes VALUES (?, ?, NULL, ?, 'a mão')", (ativo, *a_mao))
    pagos = _na_quantidade_da_epoca((yahoo or {}).get("dividendos", []), (yahoo or {}).get("desdobramentos", []))
    fins = {t: d.date().isoformat() for t, d in zip(precos["ticker"], precos["data"])}      # em ordem de dia
    anuncios = _anuncios(lista, sorted(fins.items(), key=lambda x: x[1]))
    juntos = dividendos.juntar({d: v for d, v in pagos.items() if d <= ate},
                               {d: a for d, a in anuncios.items() if d <= ate})
    con.executemany("INSERT INTO pagamentos VALUES (?, ?, ?, ?, ?, ?, ?)", [
        (ativo, p.data, p.valor, p.capital or 0, p.fonte, p.na_duvida, valor_da_b3(p)) for p in juntos])


def valor_da_b3(p: dividendos.Pagamento) -> float:
    """O dividendo se, na discordância, a lista da B3 mandasse. Diferença de 3 vezes ou mais é quantidade trocada."""
    if not p.na_duvida:
        return p.valor
    oficial = p.valor_b3 - (p.capital or 0)
    return oficial if oficial < VEZES_DE_ERRO * p.valor else p.valor


def ler_precos(pasta: Path, ate: date, colunas: list[str] | None = None) -> pd.DataFrame:
    """Preços sem ajuste, até o dia. Quem pede dia do cofre precisa ter passado por cofre.conferir."""
    partes = [pd.read_parquet(a, columns=colunas) for a in sorted(pasta.glob("*.parquet")) if int(a.stem) <= ate.year]
    df = pd.concat(partes, ignore_index=True)
    return df[df["data"] <= pd.Timestamp(ate)]


def ler_precos_todos(pasta: Path, especial: Path, ate: date, colunas: list[str] | None = None) -> pd.DataFrame:
    """Com as ações em recuperação judicial ou regime especial, que a B3 lista à parte e o robô não lê.
    Servem para o valor de quem já tinha o papel, não para a escolha."""
    junto = pd.concat([ler_precos(pasta, ate, colunas), ler_precos(especial, ate, colunas)], ignore_index=True)
    return junto.sort_values(["data", "ticker"], kind="stable").reset_index(drop=True)


def _guardar_estreias(con: sqlite3.Connection, antigos: Path, df: pd.DataFrame) -> None:
    """O primeiro negócio de cada empresa na B3, com os preços de antes de 2010 também."""
    velhos = pd.concat([pd.read_parquet(a, columns=["data", "ticker"]) for a in antigos.glob("*.parquet")]
                       + [df[["data", "ticker"]]])
    primeiro = velhos.groupby("ticker")["data"].min()
    estreias: dict[str, str] = {}
    for ticker, cnpj in con.execute("SELECT ticker, cnpj FROM codigos WHERE cnpj IS NOT NULL"):
        if ticker in primeiro:
            dia = primeiro[ticker].date().isoformat()
            estreias[cnpj] = min(dia, estreias.get(cnpj, dia))
    con.executemany("INSERT INTO estreia VALUES (?, ?)", estreias.items())


def montar(destino: Path, baixado: Path, precos: Path, trocas: Path, ate: date, abrir_cofre: bool = False) -> None:
    """Grava o banco do estudo com o que era público até o dia."""
    cofre.conferir(ate, abrir_cofre)
    limite, pasta = ate.isoformat(), baixado / "cvm"
    destino.unlink(missing_ok=True)
    con = sqlite3.connect(destino)
    con.executescript(TABELAS)
    capital = ler_capital(pasta, ate.year)
    por_codigo_cvm: dict[str, str] = {}
    for ano in range(PRIMEIRO_ANO, ate.year + 1):
        por_codigo_cvm |= _guardar_cadastro(con, pasta, ano, limite)
        if ano <= ANO_SEM_BALANCO + 3:
            _guardar_anos_do_fre(con, pasta, ano, limite)
        for tipo in ("dfp", "itr"):
            _guardar_documentos(con, pasta, tipo, ano, capital, limite)
        log.info("CVM %d: pronto", ano)
        con.commit()
    log.info("FRE em milhares ou milhões: %d empresas", len(acertar_escala_do_fre(con)))
    baixados, do_cadastro = Baixados(baixado), _codigos_do_cadastro(pasta, ate.year)
    df = ler_precos_todos(precos, baixado / "b3_especial", ate, COLUNAS)
    for ativo, tickers in _guardar_papeis(con, df, baixados, pd.read_parquet(trocas), ate):
        for t in tickers:
            cnpj = _cnpj(t, tickers, baixados, por_codigo_cvm, do_cadastro)
            con.execute("INSERT INTO codigos VALUES (?, ?, ?, ?)", (t, cnpj, None if t[4:] == "11" else 1, "b3"))
    _guardar_estreias(con, baixado / "acoes_antigas", df)
    con.commit()
    con.close()


COLUNAS = ["data", "ticker", "isin", "fechamento", "quantidade"]


def _guardar_papeis(con: sqlite3.Connection, df: pd.DataFrame, baixados: Baixados, trocas: pd.DataFrame,
                    ate: date) -> Iterable[tuple[str, list[str]]]:
    """Dividendos e desdobramentos de cada papel. Devolve (papel, códigos que ele teve, do mais novo ao mais velho)."""
    mapa = ligar_ativos(set(baixados.nomes["ticker"]), juntar_trocas(trocas), ate)
    df = df[df["ticker"].isin(mapa)].assign(ativo=lambda x: x["ticker"].map(mapa)).sort_values("data")
    for ativo, parte in df.groupby("ativo"):
        tickers = list(dict.fromkeys(reversed(parte["ticker"].tolist())))
        parte = parte.drop_duplicates("data", keep="last").reset_index(drop=True)
        _guardar_papel(con, ativo, tickers, parte, baixados, ate.isoformat())
        con.executemany("INSERT INTO ativos VALUES (?, ?)", [(t, ativo) for t in tickers])
        yield ativo, tickers


def montar_parcial(destino: Path, baixado: Path, precos: Path, ate: date, abrir_cofre: bool = False) -> None:
    """Banco da parte exploratória: só preços, dividendos e desdobramentos, com os anos de antes de 2010."""
    cofre.conferir(ate, abrir_cofre)
    destino.unlink(missing_ok=True)
    con = sqlite3.connect(destino)
    con.executescript(TABELAS)
    velhos = ler_precos(baixado / "acoes_antigas", ate, COLUNAS)
    # a ELPL4 de até 2006 virou outra classe; o código voltou em 2010, com a empresa já grupada em 250 para 1
    velhos = velhos[(velhos["ticker"] != "ELPL4") | (velhos["data"] > "2006-12-31")]
    df = pd.concat([velhos,
                    ler_precos_todos(precos, baixado / "b3_especial", ate, COLUNAS)], ignore_index=True)
    baixados = Baixados(baixado, desde="1995-01-01")
    for _ in _guardar_papeis(con, df[df["data"] >= "1998-03-16"], baixados,
                             pd.read_parquet(baixado / "trocas_todas.parquet"), ate):
        pass
    con.commit()
    con.close()


# ---------- FIIs ----------

def montar_fiis(destino: Path, baixado: Path, ate: date, abrir_cofre: bool = False) -> None:
    """Informes mensais com o dia da entrega. Os dividendos também vêm deles: o Yahoo não tem os de dezembro de 2017 a
    março de 2022, nem os dos fundos que acabaram."""
    cofre.conferir(ate, abrir_cofre)
    limite = ate.isoformat()
    destino.unlink(missing_ok=True)
    con = sqlite3.connect(destino)
    con.executescript(TABELAS)
    for ano in range(2016, ate.year + 1):
        _guardar_informes(con, baixado / "cvm" / f"inf_mensal_fii_{ano}.zip", ano, limite)
    df = ler_precos(baixado / "fii_bruto", ate, COLUNAS)
    baixados = Baixados(baixado)
    baixados.empresas, baixados.nomes = {}, pd.read_parquet(baixado / "liquidos_fii.parquet").assign(nome="")
    sem_trocas = pd.DataFrame({"antigo": [], "novo": [], "data": pd.to_datetime([])})
    for ativo, _ in _guardar_papeis(con, df, baixados, sem_trocas, ate):
        _dividendos_do_informe(con, ativo, df[df["ticker"] == ativo], limite)
    con.commit()
    con.close()


def _guardar_informes(con: sqlite3.Connection, arquivo: Path, ano: int, ate: str) -> None:
    with zipfile.ZipFile(arquivo) as z:
        contas = {(_cnpj_fundo(r), r["Data_Referencia"], r["Versao"]): r
                  for r in _linhas(z, f"inf_mensal_fii_complemento_{ano}.csv")}
        for g in _linhas(z, f"inf_mensal_fii_geral_{ano}.csv"):
            c = contas.get((_cnpj_fundo(g), g["Data_Referencia"], g["Versao"]))
            if c is None or not g["Data_Entrega"] or g["Data_Entrega"][:10] > ate:
                continue
            vp = cvm._numero(c["Valor_Patrimonial_Cotas"])
            con.execute("INSERT INTO fii_mes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                _cnpj_fundo(g), g["Data_Referencia"][:7], (g["Codigo_ISIN"] or "").strip().upper() or None,
                vp if vp and vp > 0 else None, cvm._numero(c["Cotas_Emitidas"]), g["Segmento_Atuacao"] or None,
                g.get("Nome_Fundo") or g.get("Nome_Fundo_Classe"), g["Data_Entrega"][:10],
                cvm._numero(c["Percentual_Dividend_Yield_Mes"])))


def _cnpj_fundo(r: dict) -> str:
    return r.get("CNPJ_Fundo") or r["CNPJ_Fundo_Classe"]


def _dividendos_do_informe(con: sqlite3.Connection, ativo: str, precos: pd.DataFrame, ate: str) -> None:
    """O informe dá o rendimento do mês como parte do valor patrimonial da cota. Entra no 1º pregão do mês seguinte."""
    linhas = con.execute("SELECT mes, dy * vp_cota, MAX(recebido) FROM fii_mes WHERE isin = ? AND dy > 0 AND dy < 0.1 "
                         "AND vp_cota > 0 GROUP BY mes", (precos["isin"].iloc[-1],)).fetchall()
    pregoes = sorted(d.date().isoformat() for d in precos["data"].unique())
    con.execute("DELETE FROM pagamentos WHERE ativo = ?", (ativo,))
    con.execute("UPDATE fontes SET yahoo = 0, b3 = ? WHERE ativo = ?", (bool(linhas), ativo))
    for mes, valor, _ in linhas:
        dia = next((d for d in pregoes if d[:7] > mes), None)
        if dia and dia <= ate:
            con.execute("INSERT INTO pagamentos VALUES (?, ?, ?, 0, 'informe', 0, ?)", (ativo, dia, valor, valor))


# Empresas que a B3 não acha mais pelo código: CNPJ conferido pelo nome no cadastro da CVM.
CNPJ_A_MAO = {
    "ABRE": "02.541.982/0001-54", "AEDU": "04.310.392/0001-46", "ALLL": "02.387.241/0001-60",
    "AMAR": "61.189.288/0001-89", "ARTR": "02.919.555/0001-67", "ATOM": "00.359.742/0001-08",
    "BBTG": "30.306.294/0001-45", "BHGR": "08.723.106/0001-25", "BICB": "07.450.604/0001-89",
    "BISA": "07.700.557/0001-84", "BTTL": "42.331.462/0001-31", "CCIM": "67.203.208/0001-89",
    "DMMO": "08.926.302/0001-05", "INET": "00.359.742/0001-08", "KROT": "02.800.026/0001-40",
    "LLXL": "08.741.499/0001-08", "LVTC": "05.917.486/0001-40", "MARI": "61.189.288/0001-89",
    "MLFT": "53.790.218/0001-53", "OGSA": "08.926.302/0001-05", "OHLB": "02.919.555/0001-67",
    "PARC": "42.278.473/0001-03", "RDCD": "01.425.787/0001-04", "TCSL": "02.558.115/0001-21",
    "TMAR": "33.000.118/0001-79", "TRNA": "07.859.971/0001-30", "TVIT": "07.073.027/0001-53",
    "UOLL": "01.109.184/0001-95"}


def _codigos_do_cadastro(pasta: Path, ano_final: int) -> dict[str, str]:
    """{código: CNPJ} do cadastro da CVM, que só traz os códigos de 2018 em diante."""
    codigos = {}
    for ano in range(2018, ano_final + 1):
        with zipfile.ZipFile(pasta / f"fca_cia_aberta_{ano}.zip") as z:
            for r in _linhas(z, f"fca_cia_aberta_valor_mobiliario_{ano}.csv"):
                codigos[(r["Codigo_Negociacao"] or "").strip().upper()] = r["CNPJ_Companhia"]
    return codigos


def _cnpj(ticker: str, tickers: list[str], baixados: Baixados, por_codigo_cvm: dict[str, str],
          do_cadastro: dict[str, str]) -> str | None:
    if ticker[:4] in CNPJ_A_MAO:
        return CNPJ_A_MAO[ticker[:4]]
    for t in (ticker, *tickers):
        e = baixados.empresas.get(t[:4])
        if e and (cnpj := por_codigo_cvm.get(str(e["codeCVM"]).strip().lstrip("0"))):
            return cnpj
    return next((do_cadastro[t] for t in (ticker, *tickers) if t in do_cadastro), None)
