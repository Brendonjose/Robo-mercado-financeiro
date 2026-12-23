"""Dados abertos da CVM: cadastro, balanços (DFP e ITR), informe mensal dos FIIs e fatos relevantes.

- Cada arquivo é um ZIP com CSVs (latin-1, separados por ';'), lidos linha a linha:
  o servidor tem 2 GB e os CSVs de um ano passam de 300 MB.
- Primeiro lê o ZIP inteiro, depois grava de uma vez: arquivo quebrado não estraga o que já existe.
- DFP = balanço do ano; ITR = do trimestre; FCA = cadastro; IPE = comunicados.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import sqlite3
import unicodedata
import zipfile
import zlib
from contextlib import contextmanager
from functools import lru_cache
from operator import itemgetter
from typing import Callable, Iterator

from comum import rede

log = logging.getLogger("coleta.cvm")

URL_BASE = "https://dados.cvm.gov.br/dados/"
URL_CIA = URL_BASE + "CIA_ABERTA/DOC/{tipo}/DADOS/{nome}.zip"
URL_FII = URL_BASE + "FII/DOC/INF_MENSAL/DADOS/{nome}.zip"

SETORES_FINANCEIROS = ("banco", "segurador", "intermediacao financeira")
SITUACOES_GRAVES = ("recuperacao judicial", "recuperacao extrajudicial", "falencia", "liquidacao")
# Units em que somar as ações pode dar lucro e patrimônio por papel errados: ficam sem dado.
UNITS_SEM_CONTA = {
    "IGTI11": "a preferencial pode ter direito econômico diferente da ordinária (não verificado)",
}
TICKER = re.compile(r"[A-Z][A-Z0-9]{3}(?:[3-8]|11)")
ISIN = re.compile(r"BR[A-Z][A-Z0-9]{3,9}")
PARTE_DA_UNIT = re.compile(
    r"(\d+)\s*(?:ons?|pn[a-h]?s?|ac(?:ao|oes) (?:ordinarias?|preferencia(?:l|is))|[a-z][a-z0-9]{3}[3-8])")

# quantidade de ações: quanto (lucro ÷ lucro por ação) pode diferir da quantidade informada
CONFERE = (0.2, 5)
EM_MILHARES = (200, 5000)
PATRIMONIO_POR_ACAO_DUVIDOSO = 100      # acima disso, sem nada que confirme, a quantidade deve estar em milhares

Baixar = Callable[[str], "bytes | None"]


class ErroCVM(Exception):
    """Arquivo da CVM ausente, quebrado ou em formato diferente do esperado."""


def _baixar(url: str) -> bytes | None:
    return rede.baixar(url, timeout=600, aceitar_404=True)


# ---------- leitura dos arquivos ----------

@contextmanager
def _abrir(url: str, baixar: Baixar) -> Iterator[zipfile.ZipFile | None]:
    """Baixa e abre o ZIP. Entrega None se o arquivo ainda não foi publicado."""
    conteudo = baixar(url)
    if conteudo is None:
        log.warning("Ainda não publicado: %s", url)
        yield None
        return
    try:
        with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
            yield z
    except (zipfile.BadZipFile, zlib.error, EOFError, csv.Error) as e:
        raise ErroCVM(f"{url}: arquivo quebrado ({e})") from e


def _ler(z: zipfile.ZipFile, arquivo: str, colunas: str) -> Iterator[tuple[str, ...]]:
    """Linhas do CSV, uma a uma, só com as colunas pedidas. As aspas são texto comum nesses arquivos."""
    if arquivo not in z.namelist():
        raise ErroCVM(f"{arquivo}: não está no ZIP")
    with z.open(arquivo) as bruto:
        linhas = csv.reader(io.TextIOWrapper(bruto, "latin-1", newline=""), delimiter=";", quoting=csv.QUOTE_NONE)
        cabecalho = next(linhas, [])
        faltam = set(colunas.split()) - set(cabecalho)
        if faltam:
            raise ErroCVM(f"{arquivo}: faltam as colunas {', '.join(sorted(faltam))}")
        escolher = itemgetter(*(cabecalho.index(c) for c in colunas.split()))
        for linha in linhas:
            if len(linha) == len(cabecalho):
                yield escolher(linha)


@lru_cache(maxsize=4096)
def _simples(texto: str) -> str:
    """Minúsculas e sem acento, para comparar descrições."""
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower().strip()


def _numero(texto: str) -> float | None:
    try:
        return float(texto)
    except ValueError:
        return None


def _exigir_algum(achou: bool, o_que: str) -> None:
    if not achou:
        raise ErroCVM(f"{o_que}: nenhum arquivo publicado")


# ---------- cadastro (FCA) ----------

def acoes_da_unit(composicao: str) -> int | None:
    """'1 ON / 2 PN' -> 3. None se alguma parte não for claramente uma quantidade de ações."""
    texto = re.sub(r"\([^)]*\)", " ", _simples(composicao))
    partes = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"[+/,&]|\be\b", texto)]
    achados = [PARTE_DA_UNIT.fullmatch(p) for p in partes]
    if len(partes) < 2 or not all(achados):
        return None
    quantidades = [int(a[1]) for a in achados]
    return sum(quantidades) if all(quantidades) else None


def _tipo(setor: str) -> str:
    return "financeira" if any(s in _simples(setor) for s in SETORES_FINANCEIROS) else "comum"


def _recuperacao(situacao: str) -> int | None:
    """1 em recuperação (judicial ou não), falência ou liquidação; None se a empresa não informou."""
    return int(any(s in _simples(situacao) for s in SITUACOES_GRAVES)) if situacao.strip() else None


def _papeis(linhas) -> dict[str, tuple]:
    """Código -> (cnpj, ações por papel). A data de fim não descarta: a CVM traz datas erradas
    (RAIZ4, CEAB3). Ela só desempata quando duas empresas informam o mesmo código."""
    papeis: dict[str, tuple] = {}
    for cnpj, data, versao, valor, codigo, composicao, fim in linhas:
        especie, ticker = _simples(valor), codigo.strip().upper()
        unit = especie == "units"
        if not (unit or especie in ("acoes ordinarias", "acoes preferenciais")) or not TICKER.fullmatch(ticker):
            continue
        ordem = (not fim.strip(), data, int(versao))
        if ticker not in papeis or ordem >= papeis[ticker][0]:
            acoes = acoes_da_unit(composicao) if unit else 1
            papeis[ticker] = (ordem, cnpj, None if ticker in UNITS_SEM_CONTA else acoes)
    return {t: p[1:] for t, p in papeis.items()}


def atualizar_cadastro(con: sqlite3.Connection, ano: int, baixar: Baixar = _baixar) -> int:
    """Empresas e códigos de negociação. Devolve quantas linhas gravou."""
    nome = f"fca_cia_aberta_{ano}"
    with _abrir(URL_CIA.format(tipo="FCA", nome=nome), baixar) as z:
        _exigir_algum(z is not None, f"cadastro da CVM de {ano}")
        empresas: dict[str, tuple] = {}
        for cnpj, data, versao, empresa, setor, situacao in _ler(
                z, f"fca_cia_aberta_geral_{ano}.csv",
                "CNPJ_Companhia Data_Referencia Versao Nome_Empresarial Setor_Atividade Situacao_Emissor"):
            ordem = (data, int(versao))
            if cnpj not in empresas or ordem >= empresas[cnpj][0]:
                empresas[cnpj] = (ordem, empresa.strip(), setor.strip(), _tipo(setor), _recuperacao(situacao))
        papeis = _papeis(_ler(
            z, f"fca_cia_aberta_valor_mobiliario_{ano}.csv",
            "CNPJ_Companhia Data_Referencia Versao Valor_Mobiliario Codigo_Negociacao Composicao_BDR_Unit "
            "Data_Fim_Negociacao"))
    with con:
        con.executemany("INSERT OR REPLACE INTO lp_empresas VALUES (?, ?, ?, ?, ?)",
                        [(cnpj, *e[1:]) for cnpj, e in empresas.items()])
        con.executemany("INSERT OR REPLACE INTO lp_codigos VALUES (?, ?, ?)",
                        [(ticker, *p) for ticker, p in papeis.items()])
    return len(empresas) + len(papeis)


# ---------- balanços (DFP e ITR) ----------

Contas = dict[str, tuple[str, float]]       # código da conta -> (descrição simples, valor em reais)


def _interessa(conta: str, descricao: str) -> bool:
    if conta in ("3.01", "3.05", "2.01.04", "2.02.01", "1.01.01", "1.01.02", "7.04.01"):
        return True
    if conta.startswith("3.99.01."):
        return True
    if len(conta) == 4:
        d = _simples(descricao)
        return (conta[0] == "2" and "patrimonio liquido" in d) or (
            conta[0] == "3" and "periodo" in d and "lucro" in d)
    return len(conta) == 7 and conta[0] in "23" and "controlador" in _simples(descricao)


def _valor(contas: Contas, conta: str, trecho: str = "") -> float | None:
    """Valor da conta, se a descrição tiver o trecho: em bancos o mesmo código é outra coisa."""
    descricao, valor = contas.get(conta, ("", None))
    return valor if trecho in descricao else None


def _soma(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a + b


def _parte_do_controlador(contas: Contas, grupo: str) -> float | None:
    """Lucro (grupo 3) ou patrimônio (grupo 2) dos donos da empresa, sem a fatia dos sócios das controladas."""
    totais = [c for c in contas if len(c) == 4 and c[0] == grupo and c not in ("3.01", "3.05")]
    if not totais:
        return None
    conta = max(totais)
    total, de_fora = contas[conta][1], 0.0
    for codigo, (descricao, valor) in contas.items():
        if len(codigo) == 7 and codigo.startswith(conta + "."):
            if "nao controlador" in descricao:
                de_fora = valor
            elif valor:
                return valor
    # no lucro, sem a parte do controlador vale o total; no patrimônio a CVM só traz a fatia de fora
    return total - de_fora if grupo == "2" else total


def _campos(contas: Contas) -> tuple:
    return (
        _parte_do_controlador(contas, "3"), _parte_do_controlador(contas, "2"),
        _valor(contas, "3.05", "antes do resultado financeiro"),
        _valor(contas, "7.04.01", "deprecia"),
        _soma(_valor(contas, "2.01.04", "emprestimo"), _valor(contas, "2.02.01", "emprestimo")),
        _soma(_valor(contas, "1.01.01", "caixa"), _valor(contas, "1.01.02", "aplicac")),
        _valor(contas, "3.01"))


def _meses(inicio: str, fim: str) -> int:
    return (int(fim[:4]) - int(inicio[:4])) * 12 + int(fim[5:7]) - int(inicio[5:7]) + 1


def _ler_documentos(z: zipfile.ZipFile, tipo: str, ano: int, grupo: str) -> dict[tuple, dict]:
    """{(cnpj, data do documento, versão): {(início, fim, é do próprio período): contas}}.

    No balanço patrimonial o início é "", porque ele é a foto de um dia."""
    documentos: dict[tuple, dict] = {}
    for parte in ("DRE", "DVA", "BPP", "BPA"):
        periodo = "DT_INI_EXERC" if parte in ("DRE", "DVA") else "DT_FIM_EXERC"
        linhas = _ler(z, f"{tipo}_cia_aberta_{parte}_{grupo}_{ano}.csv",
                      f"CD_CONTA DS_CONTA VL_CONTA ESCALA_MOEDA ORDEM_EXERC {periodo} DT_FIM_EXERC "
                      "CNPJ_CIA DT_REFER VERSAO")
        for conta, descricao, texto, escala, ordem, inicio, fim, cnpj, refer, versao in linhas:
            if not _interessa(conta, descricao):
                continue
            valor = _numero(texto)
            if valor is None:
                continue
            if escala == "MIL" and not conta.startswith("3.99"):    # lucro por ação já vem em reais
                valor *= 1000
            chave = ("" if periodo == "DT_FIM_EXERC" else inicio, fim, _simples(ordem) == "ultimo")
            documento = documentos.setdefault((cnpj, refer, int(versao)), {})
            documento.setdefault(chave, {})[conta] = (_simples(descricao), valor)
    return documentos


def _periodos(documento: dict) -> dict[tuple, Contas]:
    """Junta a cada período de resultado a foto do balanço patrimonial do último dia dele."""
    return {(inicio, fim, proprio): {**documento.get(("", fim, proprio), {}), **contas}
            for (inicio, fim, proprio), contas in documento.items() if inicio}


def _na_escala(informada: float, referencia: float) -> float | None:
    """A quantidade em unidades, se a referência confirmar uma das duas escalas. None = não confirma."""
    razao = abs(referencia) / informada
    if CONFERE[0] <= razao <= CONFERE[1]:
        return informada
    return informada * 1000 if EM_MILHARES[0] <= razao <= EM_MILHARES[1] else None


def _acoes_pelo_lucro(periodos: dict[tuple, Contas]) -> list[float]:
    """Lucro ÷ lucro por ação de cada período do documento, do mais longo ao mais curto."""
    achadas: dict[tuple, float] = {}
    for (inicio, fim, proprio), contas in periodos.items():
        lucro = _parte_do_controlador(contas, "3")
        por_acao = next((v for c, (_, v) in sorted(contas.items()) if c.startswith("3.99.01.") and v), None)
        if proprio and lucro and por_acao:
            achadas[_meses(inicio, fim), fim] = lucro / por_acao
    return [achadas[c] for c in sorted(achadas, reverse=True)]


def _quantidade(con: sqlite3.Connection, cnpj: str, fim: str, informada: float | None,
                pelo_lucro: list[float]) -> float | None:
    """Quantidade de ações, que às vezes vem em milhares. Confere com o lucro por ação e, sem ele,
    com a última quantidade conhecida da empresa. Se nada confirma e parece milhar: sem dado."""
    if not informada or informada < 0:
        return None
    conhecida = con.execute("SELECT quantidade FROM lp_acoes WHERE cnpj=? AND fim<? AND quantidade IS NOT NULL "
                            "ORDER BY fim DESC LIMIT 1", (cnpj, fim)).fetchone()
    for referencia in (*pelo_lucro, *(conhecida or ())):
        if (certa := _na_escala(informada, referencia)) is not None:
            return certa
    patrimonio = con.execute("SELECT patrimonio FROM lp_balancos WHERE cnpj=? AND fim=? AND patrimonio IS NOT NULL",
                             (cnpj, fim)).fetchone()
    if patrimonio and abs(patrimonio[0]) / informada > PATRIMONIO_POR_ACAO_DUVIDOSO:
        return None
    return informada


def _ler_balancos(z: zipfile.ZipFile, tipo: str, ano: int) -> tuple[list[tuple], list[tuple]]:
    """Linhas de lp_balancos e, de cada documento: (cnpj, data, versão, ações informadas, ações pelo lucro)."""
    documentos = _ler_documentos(z, tipo, ano, "ind")
    for doc, periodos in _ler_documentos(z, tipo, ano, "con").items():
        if any(valor for contas in periodos.values() for _, valor in contas.values()):
            documentos[doc] = periodos      # vale o consolidado, menos quando a empresa o entrega todo zerado
    informadas = {}
    for cnpj, refer, versao, total, tesouraria in _ler(
            z, f"{tipo}_cia_aberta_composicao_capital_{ano}.csv",
            "CNPJ_CIA DT_REFER VERSAO QT_ACAO_TOTAL_CAP_INTEGR QT_ACAO_TOTAL_TESOURO"):
        total_n = _numero(total)
        informadas[cnpj, refer, int(versao)] = None if total_n is None else total_n - (_numero(tesouraria) or 0)

    balancos, acoes = [], []
    for doc in sorted(documentos):              # versões em ordem: a maior é gravada por último
        cnpj, refer, versao = doc
        periodos = _periodos(documentos[doc])
        for (inicio, fim, proprio), contas in periodos.items():
            balancos.append((cnpj, fim, _meses(inicio, fim), versao if proprio else 0, *_campos(contas)))
        if doc in informadas:
            acoes.append((cnpj, refer, versao, informadas[doc], _acoes_pelo_lucro(periodos)))
    return balancos, acoes


def _gravar_balancos(con: sqlite3.Connection, balancos: list[tuple], acoes: list[tuple]) -> int:
    """A versão maior substitui a menor. O "ano anterior" tem versão 0: só preenche o que falta."""
    gravadas = 0
    with con:
        for linha in balancos:
            gravadas += con.execute(
                "INSERT INTO lp_balancos (cnpj, fim, meses, versao, lucro, patrimonio, ebit, depreciacao, "
                "divida_bruta, caixa, receita) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(cnpj, fim, meses) DO UPDATE SET versao=excluded.versao, lucro=excluded.lucro, "
                "patrimonio=excluded.patrimonio, ebit=excluded.ebit, depreciacao=excluded.depreciacao, "
                "divida_bruta=excluded.divida_bruta, caixa=excluded.caixa, receita=excluded.receita "
                "WHERE excluded.versao >= lp_balancos.versao", linha).rowcount
        for cnpj, fim, versao, informada, pelo_lucro in acoes:
            maior = con.execute("SELECT MAX(versao) FROM lp_balancos WHERE cnpj=? AND fim=?", (cnpj, fim)).fetchone()[0]
            if maior is None or versao >= maior:
                con.execute("INSERT OR REPLACE INTO lp_acoes VALUES (?, ?, ?)",
                            (cnpj, fim, _quantidade(con, cnpj, fim, informada, pelo_lucro)))
    return gravadas


def atualizar_balancos(con: sqlite3.Connection, anos: list[int], baixar: Baixar = _baixar) -> int:
    """Balanços do ano (DFP) e do trimestre (ITR). Devolve quantas linhas de balanço gravou."""
    gravadas, achou = 0, False
    for ano in sorted(anos):
        for tipo in ("dfp", "itr"):
            with _abrir(URL_CIA.format(tipo=tipo.upper(), nome=f"{tipo}_cia_aberta_{ano}"), baixar) as z:
                if z is None:
                    continue
                achou = True
                balancos, acoes = _ler_balancos(z, tipo, ano)
            gravadas += _gravar_balancos(con, balancos, acoes)
    _exigir_algum(achou, f"balanços da CVM de {anos}")
    return gravadas


# ---------- FIIs (informe mensal) ----------

def _ler_fiis(z: zipfile.ZipFile, ano: int) -> tuple[dict, dict]:
    """{(cnpj, mês): linha de lp_fii_mes} e {cnpj: (nome, segmento)} do mês mais novo."""
    valores = {(cnpj, data, versao): (_numero(vp), _numero(cotas)) for cnpj, data, versao, vp, cotas in _ler(
        z, f"inf_mensal_fii_complemento_{ano}.csv",
        "CNPJ_Fundo_Classe Data_Referencia Versao Valor_Patrimonial_Cotas Cotas_Emitidas")}
    informes = sorted(
        _ler(z, f"inf_mensal_fii_geral_{ano}.csv",
             "CNPJ_Fundo_Classe Data_Referencia Versao Nome_Fundo_Classe Codigo_ISIN Segmento_Atuacao"),
        key=lambda i: (i[1], int(i[2])))        # mês e versão em ordem: o mais novo fica
    meses, fundos = {}, {}
    for cnpj, data, versao, nome, isin, segmento in informes:
        isin, segmento = isin.strip().upper(), segmento.strip() or None
        vp, cotas = valores.get((cnpj, data, versao), (None, None))
        meses[cnpj, data[:7]] = (isin if ISIN.fullmatch(isin) else None, vp, cotas, segmento)
        fundos[cnpj] = (nome.strip(), segmento)
    return meses, fundos


def atualizar_fiis(con: sqlite3.Connection, anos: list[int], baixar: Baixar = _baixar) -> int:
    """Valor patrimonial da cota, mês a mês. Devolve quantos meses gravou."""
    gravadas, achou = 0, False
    for ano in sorted(anos):
        with _abrir(URL_FII.format(nome=f"inf_mensal_fii_{ano}"), baixar) as z:
            if z is None:
                continue
            achou = True
            meses, fundos = _ler_fiis(z, ano)
        with con:
            con.executemany("INSERT OR REPLACE INTO lp_fii_mes VALUES (?, ?, ?, ?, ?, ?)",
                            [(*chave, *m) for chave, m in meses.items()])
            con.executemany("INSERT OR REPLACE INTO lp_empresas VALUES (?, ?, ?, 'fii', NULL)",
                            [(cnpj, *f) for cnpj, f in fundos.items()])
        gravadas += len(meses)
    _exigir_algum(achou, f"informes de FII de {anos}")
    return gravadas


# ---------- fatos relevantes (IPE) ----------

def atualizar_fatos(con: sqlite3.Connection, ano: int, baixar: Baixar = _baixar) -> int:
    """Lista de fatos relevantes. O resumo e o peso dados pela IA ficam como estão."""
    nome = f"ipe_cia_aberta_{ano}"
    with _abrir(URL_CIA.format(tipo="IPE", nome=nome), baixar) as z:
        _exigir_algum(z is not None, f"fatos relevantes de {ano}")
        fatos = {protocolo: (protocolo, cnpj, data, assunto.strip(), link)
                 for categoria, protocolo, cnpj, data, assunto, link in _ler(
                     z, f"{nome}.csv",
                     "Categoria Protocolo_Entrega CNPJ_Companhia Data_Entrega Assunto Link_Download")
                 if categoria == "Fato Relevante"}
    with con:
        con.executemany(
            "INSERT INTO lp_fatos (protocolo, cnpj, data, assunto, link) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(protocolo) DO UPDATE SET cnpj=excluded.cnpj, data=excluded.data, "
            "assunto=excluded.assunto, link=excluded.link", fatos.values())
    return len(fatos)
