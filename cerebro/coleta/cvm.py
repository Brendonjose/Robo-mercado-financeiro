"""Dados abertos da CVM: cadastro, balanços (DFP e ITR), informe mensal dos FIIs e fatos relevantes.

- Cada arquivo é um ZIP com CSVs (latin-1, separados por ';'), lidos linha a linha:
  o servidor tem 2 GB e os CSVs de um ano passam de 300 MB.
- Primeiro lê o ZIP inteiro, depois grava de uma vez: arquivo quebrado não estraga o que já existe.
- DFP = balanço do ano; ITR = do trimestre; FCA = cadastro; IPE = comunicados.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
import sqlite3
import unicodedata
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from itertools import groupby
from operator import itemgetter
from typing import Callable, Iterable, Iterator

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
# Códigos que faltam ou estão errados no FCA de 2026: (cnpj, ações por papel). O que a empresa informa vale mais.
# Empresa conferida no FCA; código, nome e ISIN conferidos no COTAHIST de 2026.
CODIGOS_CORRIGIDOS = {
    "BPAC11": ("30.306.294/0001-45", 3),        # informa "000000", com a composição "1 ON E 2 PNA"
    "CSNA3": ("33.042.730/0001-04", 1),         # informa "4030"
    "CMIN3": ("08.902.291/0001-15", 1),         # informa "25585"
    "KLBN3": ("89.637.490/0001-45", 1),         # informa só a unit KLBN11 ("1 KLBN3 + 4 KLBN4")
    "KLBN4": ("89.637.490/0001-45", 1),
    "MBRF3": ("03.853.896/0001-40", 1),         # Marfrig: informa "ADR"
    "OBTC3": ("59.693.110/0001-29", 1),         # informa "OBTC"
    # Raízen, no lugar de RAIZ4 desde 03/11/2026 (comunicado de 03/11). Houve aumento de capital e troca de
    # classes depois do último balanço: fica ligado à empresa, mas sem conta por papel.
    "RAIZ55": ("33.453.598/0001-23", None),
}
TICKER = re.compile(r"[A-Z][A-Z0-9]{3}(?:[3-8]|11)")
ISIN = re.compile(r"BR[A-Z][A-Z0-9]{3,9}")
PARTE_DA_UNIT = re.compile(
    r"(\d+)\s*(?:ons?|pn[a-h]?s?|ac(?:ao|oes) (?:ordinarias?|preferencia(?:l|is))|[a-z][a-z0-9]{3}[3-8])")

# quanto uma conta de conferência pode diferir do número informado
CONFERE = (0.2, 5)
BATE_EM_CHEIO = (0.63, 1.58)
MIL_VEZES = (200, 5000)
FOLGA_POTENCIA = 0.2                    # em log10: 10x aceita de 6,3 a 15,8 vezes
# patrimônio por ação, em reais: acima do primeiro a quantidade pode estar em milhares e precisa de confirmação;
# acima do segundo, nem o lucro por ação basta, porque ele também pode ter vindo na escala errada
PATRIMONIO_POR_ACAO_DUVIDOSO = 100
PATRIMONIO_POR_ACAO_IMPOSSIVEL = 1000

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
        puladas = 0
        for linha in linhas:
            if len(linha) == len(cabecalho):
                yield escolher(linha)
            else:
                puladas += 1
        if puladas:
            log.warning("%s: %d linha(s) com número errado de colunas, puladas", arquivo, puladas)


@lru_cache(maxsize=4096)
def _simples(texto: str) -> str:
    """Minúsculas e sem acento, para comparar descrições."""
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower().strip()


def _numero(texto: str) -> float | None:
    try:
        return float(texto)
    except ValueError:
        return None


def _versao(texto: str) -> int:
    try:
        return int(texto)
    except ValueError as e:
        raise ErroCVM(f"versão inválida no arquivo da CVM: {texto!r}") from e


def _entre(valor: float, faixa: tuple[float, float]) -> bool:
    return faixa[0] <= valor <= faixa[1]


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
    """Código -> (origem, cnpj, ações por papel). A data de fim não descarta: a CVM traz datas erradas
    (RAIZ4, CEAB3). Ela só desempata quando duas empresas informam o mesmo código."""
    papeis: dict[str, tuple] = {}
    for cnpj, data, versao, valor, codigo, composicao, fim in linhas:
        especie, ticker = _simples(valor), codigo.strip().upper()
        unit = especie == "units"
        if not (unit or especie in ("acoes ordinarias", "acoes preferenciais")) or not TICKER.fullmatch(ticker):
            continue
        ordem = (not fim.strip(), data, _versao(versao))
        if ticker not in papeis or ordem >= papeis[ticker][0]:
            acoes = acoes_da_unit(composicao) if unit else 1
            papeis[ticker] = (ordem, cnpj, None if ticker in UNITS_SEM_CONTA else acoes)
    return {t: (_origem(*ordem[1:]), cnpj, acoes) for t, (ordem, cnpj, acoes) in papeis.items()}


def _origem(data: str, versao: int) -> str:
    return f"{data} v{versao:04d}"


def _mais_novos(con: sqlite3.Connection, linhas: dict[str, tuple]) -> list[tuple]:
    """De {chave: (origem, campos...)}, as linhas (chave, campos...) que não são mais velhas que as gravadas."""
    return [(chave, *campos) for chave, (origem, *campos) in linhas.items() if con.execute(
        "INSERT INTO lp_cadastro_origem VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET origem=excluded.origem "
        "WHERE excluded.origem >= lp_cadastro_origem.origem", (chave, origem)).rowcount]


def atualizar_cadastro(con: sqlite3.Connection, ano: int, baixar: Baixar = _baixar) -> int:
    """Empresas e códigos de negociação. Devolve quantas linhas gravou."""
    nome = f"fca_cia_aberta_{ano}"
    with _abrir(URL_CIA.format(tipo="FCA", nome=nome), baixar) as z:
        _exigir_algum(z is not None, f"cadastro da CVM de {ano}")
        empresas: dict[str, tuple] = {}
        for cnpj, data, versao, empresa, setor, situacao in _ler(
                z, f"fca_cia_aberta_geral_{ano}.csv",
                "CNPJ_Companhia Data_Referencia Versao Nome_Empresarial Setor_Atividade Situacao_Emissor"):
            ordem = (data, _versao(versao))
            if cnpj not in empresas or ordem >= empresas[cnpj][0]:
                empresas[cnpj] = (ordem, empresa.strip(), setor.strip(), _tipo(setor), _recuperacao(situacao))
        papeis = _papeis(_ler(
            z, f"fca_cia_aberta_valor_mobiliario_{ano}.csv",
            "CNPJ_Companhia Data_Referencia Versao Valor_Mobiliario Codigo_Negociacao Composicao_BDR_Unit "
            "Data_Fim_Negociacao"))
    empresas = {cnpj: (_origem(*e[0]), *e[1:]) for cnpj, e in empresas.items()}
    for ticker, (cnpj, acoes) in CODIGOS_CORRIGIDOS.items():
        if cnpj in empresas:
            papeis.setdefault(ticker, (empresas[cnpj][0], cnpj, acoes))
    with con:
        novas, novos = _mais_novos(con, empresas), _mais_novos(con, papeis)
        con.executemany("INSERT OR REPLACE INTO lp_empresas VALUES (?, ?, ?, ?, ?)", novas)
        con.executemany("INSERT OR REPLACE INTO lp_codigos VALUES (?, ?, ?)", novos)
    return len(novas) + len(novos)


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


Periodo = tuple[str, int, bool]             # (fim, meses, é do próprio período ou o "ano anterior")
VERSAO_DO_ANO_ANTERIOR = 0                  # só preenche o que falta


@dataclass
class Documento:
    """Um balanço como a empresa entregou, com a escala que ela declarou."""
    cnpj: str
    data: str
    tipo: str                               # dfp | itr
    versao: int
    em_unidades: bool                       # escala declarada: UNIDADE (True) ou MIL
    periodos: dict[Periodo, tuple]          # valores na ordem de _campos
    acoes_pelo_lucro: list[float]
    acoes_informadas: float | None = None

    @property
    def patrimonio(self) -> float | None:
        return next((v[1] for (fim, _, proprio), v in self.periodos.items()
                     if proprio and fim == self.data and v[1] is not None), None)


def _acoes_pelo_lucro(periodos: dict[tuple, Contas]) -> list[float]:
    """Lucro ÷ lucro por ação de cada período próprio, do mais longo ao mais curto."""
    achadas: dict[tuple, float] = {}
    for (inicio, fim, proprio), contas in periodos.items():
        lucro = _parte_do_controlador(contas, "3")
        por_acao = next((v for c, (_, v) in sorted(contas.items()) if c.startswith("3.99.01.") and v), None)
        if proprio and lucro and por_acao:
            achadas[_meses(inicio, fim), fim] = abs(lucro / por_acao)
    return [achadas[c] for c in sorted(achadas, reverse=True)]


def _tem_valor(contas: Contas) -> bool:
    return any(_campos(contas))


def _ler_documentos(z: zipfile.ZipFile, tipo: str, ano: int, grupo: str) -> dict[tuple, Documento]:
    lidos: dict[tuple, dict] = {}           # no balanço patrimonial o início é "": é a foto de um dia
    em_unidades = set()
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
            doc = (cnpj, refer, _versao(versao))
            if escala == "MIL":
                if not conta.startswith("3.99"):        # lucro por ação já vem em reais
                    valor *= 1000
            else:
                em_unidades.add(doc)
            chave = ("" if periodo == "DT_FIM_EXERC" else inicio, fim, _simples(ordem) == "ultimo")
            lidos.setdefault(doc, {}).setdefault(chave, {})[conta] = (_simples(descricao), valor)
    documentos = {}
    for doc, lido in lidos.items():
        periodos = _periodos(lido)
        cnpj, refer, versao = doc
        documentos[doc] = Documento(
            cnpj, refer, tipo, versao, doc in em_unidades,
            {(fim, _meses(inicio, fim), proprio): _campos(contas)
             for (inicio, fim, proprio), contas in periodos.items()},
            _acoes_pelo_lucro(periodos))
    return documentos


def _periodos(lido: dict) -> dict[tuple, Contas]:
    """Junta a cada período de resultado a foto do balanço patrimonial do último dia dele."""
    juntos = {(inicio, fim, proprio): {**lido.get(("", fim, proprio), {}), **contas}
              for (inicio, fim, proprio), contas in lido.items() if inicio}
    # ano anterior todo zerado é campo não preenchido, não é zero de verdade
    return {p: contas for p, contas in juntos.items() if p[2] or _tem_valor(contas)}


def _ler_balancos(z: zipfile.ZipFile, tipo: str, ano: int) -> list[Documento]:
    """Os documentos do arquivo, só a maior versão de cada um."""
    documentos = _ler_documentos(z, tipo, ano, "ind")
    for doc, consolidado in _ler_documentos(z, tipo, ano, "con").items():
        # vale o consolidado, menos quando a empresa entrega o período atual dele todo zerado
        if doc not in documentos or any(any(v) for p, v in consolidado.periodos.items() if p[2]):
            documentos[doc] = consolidado
    for cnpj, refer, versao, total, tesouraria in _ler(
            z, f"{tipo}_cia_aberta_composicao_capital_{ano}.csv",
            "CNPJ_CIA DT_REFER VERSAO QT_ACAO_TOTAL_CAP_INTEGR QT_ACAO_TOTAL_TESOURO"):
        doc, quantidade = (cnpj, refer, _versao(versao)), _numero(total)
        if doc in documentos and quantidade is not None:
            documentos[doc].acoes_informadas = quantidade - (_numero(tesouraria) or 0)
    maiores = {(d.cnpj, d.data): d for _, d in sorted(documentos.items(), key=lambda i: i[0])}
    return list(maiores.values())


# --- conferência: funções puras, que olham todos os documentos da empresa de uma vez ---

def _dinheiro_suspeito(doc: Documento) -> bool:
    """Declarou UNIDADE, mas o lucro por ação indica que escreveu em milhares."""
    if not doc.em_unidades or not doc.acoes_informadas or doc.acoes_informadas < 0:
        return False
    razoes = [doc.acoes_informadas / acoes for acoes in doc.acoes_pelo_lucro]
    return any(_entre(r, MIL_VEZES) for r in razoes) and not any(_entre(r, CONFERE) for r in razoes)


def _fator_do_dinheiro(doc: Documento, documentos: list[Documento]) -> int | None:
    """Quanto multiplicar os valores: 1, ou 1000 se o patrimônio do documento sem suspeita mais próximo confirmar.

    None = suspeito e sem confirmação."""
    if not _dinheiro_suspeito(doc):
        return 1
    dia = date.fromisoformat(doc.data)
    outros = [d for d in documentos if d.data != doc.data and d.patrimonio and not _dinheiro_suspeito(d)]
    if not outros or not doc.patrimonio:
        return None
    perto = min(outros, key=lambda d: (abs((date.fromisoformat(d.data) - dia).days), d.data, d.tipo))
    return 1000 if _entre(abs(perto.patrimonio / doc.patrimonio), MIL_VEZES) else None


def _corrigida(informada: float, pelo_lucro: list[float], conhecida: float | None, absurda: bool) -> float | None:
    """A quantidade informada com o erro de escala (10x, 1000x...) desfeito, ou None.

    O lucro por ação precisa apontar a potência de dez e o histórico, se houver, concordar. Sem histórico
    só vale o erro comum, de milhares, e se o patrimônio por ação for absurdo: o lucro por ação também erra."""
    for acoes in pelo_lucro:
        razao = acoes / informada
        potencia = round(math.log10(razao))
        if _entre(razao, MIL_VEZES):
            potencia = 3
        elif potencia == 0 or abs(math.log10(razao) - potencia) > FOLGA_POTENCIA:
            continue
        certa = informada * 10.0 ** potencia
        if conhecida is None:
            confirma = potencia == 3 and absurda
        else:
            confirma = _entre(conhecida / certa, CONFERE)
        if confirma:
            return certa
    return None


def _quantidade(informada: float, pelo_lucro: list[float], conhecida: float | None,
                patrimonio: float | None) -> float | None:
    """Quantidade de ações, que às vezes vem na escala errada. None = duvidosa.

    `conhecida` é a última quantidade aceita da empresa, de uma data anterior."""
    if informada <= 0:
        return None
    por_acao = abs(patrimonio or 0) / informada
    absurda, impossivel = por_acao > PATRIMONIO_POR_ACAO_DUVIDOSO, por_acao > PATRIMONIO_POR_ACAO_IMPOSSIVEL
    razoes = [acoes / informada for acoes in pelo_lucro]
    lucro_confirma = any(_entre(r, BATE_EM_CHEIO if absurda else CONFERE) for r in razoes)
    historico_confirma = conhecida is not None and _entre(conhecida / informada, CONFERE)
    if absurda and conhecida is not None and _entre(conhecida / informada, MIL_VEZES):
        if lucro_confirma and not impossivel:
            return None                     # um diz que está certa, o outro que está em milhares
        # vale mesmo com o lucro por ação também em milhares (CBAV3)
        aceita = not razoes or any(_entre(r, CONFERE) or _entre(r, MIL_VEZES) for r in razoes)
        return informada * 1000 if aceita else None
    if lucro_confirma and not impossivel:   # patrimônio alto por ação pode ser verdade (HAPV3, BAZA3)
        return informada
    if historico_confirma and not absurda:
        return informada
    if razoes:                              # o lucro por ação contradiz a quantidade
        return _corrigida(informada, pelo_lucro, conhecida, absurda)
    return informada if conhecida is None and not absurda else None


def _sem_campos_em_branco(valores: tuple) -> tuple:
    """Formulário entregue em branco chega como zero. Zero sozinho vale; o bloco inteiro zerado é falta de dado:
    lucro, EBIT e receita, ou patrimônio, dívida e caixa."""
    lucro, patrimonio, ebit, depreciacao, divida, caixa, receita = valores
    if not any(valores):
        return (None,) * len(valores)
    if not any((lucro, ebit, receita)):
        lucro = ebit = receita = None
    if not any((patrimonio, divida, caixa)):
        patrimonio = divida = caixa = None
    return lucro, patrimonio, ebit, depreciacao, divida, caixa, receita


def resolver(documentos: Iterable[Documento]) -> tuple[list[tuple], list[tuple], list[str]]:
    """De todos os documentos de uma empresa: linhas de lp_balancos, de lp_acoes e datas com valor duvidoso.

    Função pura: o resultado só depende do conjunto de documentos, não da ordem em que foram lidos."""
    documentos = sorted(documentos, key=lambda d: (d.data, d.versao, d.tipo == "dfp"))
    balancos: dict[tuple, tuple] = {}
    acoes: list[tuple] = []
    fatores = [_fator_do_dinheiro(doc, documentos) for doc in documentos]
    # primeiro o "ano anterior" (vale o do documento mais novo); depois os próprios, por cima (vale a maior versão)
    pares = list(zip(documentos, fatores))
    for so_proprios, lista in ((False, pares), (True, sorted(pares, key=lambda p: p[0].versao))):
        for doc, fator in lista:
            for (fim, meses, proprio), valores in doc.periodos.items():
                if proprio is so_proprios and (proprio or fator):
                    balancos[fim, meses] = (
                        doc.cnpj, fim, meses, doc.versao if proprio else VERSAO_DO_ANO_ANTERIOR,
                        *(None if v is None or fator is None else v * fator for v in _sem_campos_em_branco(valores)))
    conhecida = None
    for data, da_data in groupby(pares, key=lambda p: p[0].data):
        informados = [(d, f) for d, f in da_data if d.acoes_informadas is not None]
        if not informados:
            continue
        doc, fator = informados[-1]
        patrimonio = doc.patrimonio * fator if fator and doc.patrimonio is not None else None
        pelo_lucro = [a * fator for a in doc.acoes_pelo_lucro] if fator else []
        quantidade = _quantidade(doc.acoes_informadas, pelo_lucro, conhecida, patrimonio)
        acoes.append((doc.cnpj, data, quantidade))
        conhecida = quantidade or conhecida
    return list(balancos.values()), acoes, [d.data for d, f in pares if f is None]


# --- gravação ---

def _guardar(con: sqlite3.Connection, doc: Documento) -> int:
    """Guarda o documento como foi entregue. Devolve quantos períodos entraram (0 se já há versão maior)."""
    entrou = con.execute(
        "INSERT INTO lp_documentos VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(cnpj, data, tipo) DO UPDATE SET "
        "versao=excluded.versao, em_unidades=excluded.em_unidades, acoes_informadas=excluded.acoes_informadas, "
        "acoes_pelo_lucro=excluded.acoes_pelo_lucro, periodos=excluded.periodos "
        "WHERE excluded.versao >= lp_documentos.versao",
        (doc.cnpj, doc.data, doc.tipo, doc.versao, doc.em_unidades, doc.acoes_informadas,
         json.dumps(doc.acoes_pelo_lucro), json.dumps([[*p, *v] for p, v in doc.periodos.items()]))).rowcount
    return len(doc.periodos) if entrou else 0


def _guardados(con: sqlite3.Connection, cnpj: str) -> list[Documento]:
    return [Documento(r["cnpj"], r["data"], r["tipo"], r["versao"], bool(r["em_unidades"]),
                      {(p[0], p[1], p[2]): tuple(p[3:]) for p in json.loads(r["periodos"])},
                      json.loads(r["acoes_pelo_lucro"]), r["acoes_informadas"])
            for r in con.execute("SELECT * FROM lp_documentos WHERE cnpj=?", (cnpj,))]


def _refazer(con: sqlite3.Connection, cnpj: str) -> None:
    """Refaz as linhas da empresa a partir de tudo o que ela entregou."""
    balancos, acoes, duvidosas = resolver(_guardados(con, cnpj))
    if duvidosas:
        log.warning("%s em %s: valores parecem em milhares e não há como confirmar; ficam sem dado",
                    cnpj, ", ".join(duvidosas))
    con.execute("DELETE FROM lp_balancos WHERE cnpj=?", (cnpj,))
    con.execute("DELETE FROM lp_acoes WHERE cnpj=?", (cnpj,))
    con.executemany(
        "INSERT INTO lp_balancos (cnpj, fim, meses, versao, lucro, patrimonio, ebit, depreciacao, "
        "divida_bruta, caixa, receita) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", balancos)
    con.executemany("INSERT INTO lp_acoes VALUES (?, ?, ?)", acoes)


def atualizar_balancos(con: sqlite3.Connection, anos: list[int], baixar: Baixar = _baixar) -> int:
    """Balanços do ano (DFP) e do trimestre (ITR). Devolve quantos períodos guardou."""
    gravadas, achou = 0, False
    for ano in sorted(anos):
        for tipo in ("dfp", "itr"):
            with _abrir(URL_CIA.format(tipo=tipo.upper(), nome=f"{tipo}_cia_aberta_{ano}"), baixar) as z:
                if z is None:
                    continue
                achou = True
                documentos = _ler_balancos(z, tipo, ano)
            with con:
                gravadas += sum(_guardar(con, doc) for doc in documentos)
                for cnpj in sorted({doc.cnpj for doc in documentos}):
                    _refazer(con, cnpj)
    _exigir_algum(achou, f"balanços da CVM de {anos}")
    return gravadas


# ---------- FIIs (informe mensal) ----------

def _ler_fiis(z: zipfile.ZipFile, ano: int) -> tuple[dict, dict]:
    """{(cnpj, mês): linha de lp_fii_mes} e {cnpj: (origem, nome, segmento)} do mês mais novo."""
    valores = {(cnpj, data, versao): (_numero(vp), _numero(cotas)) for cnpj, data, versao, vp, cotas in _ler(
        z, f"inf_mensal_fii_complemento_{ano}.csv",
        "CNPJ_Fundo_Classe Data_Referencia Versao Valor_Patrimonial_Cotas Cotas_Emitidas")}
    informes = sorted(
        _ler(z, f"inf_mensal_fii_geral_{ano}.csv",
             "CNPJ_Fundo_Classe Data_Referencia Versao Nome_Fundo_Classe Codigo_ISIN Segmento_Atuacao"),
        key=lambda i: (i[1], _versao(i[2])))        # mês e versão em ordem: o mais novo fica
    meses, fundos = {}, {}
    for cnpj, data, versao, nome, isin, segmento in informes:
        isin, segmento = isin.strip().upper(), segmento.strip() or None
        vp, cotas = valores.get((cnpj, data, versao), (None, None))
        if vp is not None and vp <= 0:
            vp = None                           # cota não vale zero nem menos: não serve para comparar com o preço
        meses[cnpj, data[:7]] = (isin if ISIN.fullmatch(isin) else None, vp, cotas, segmento)
        fundos[cnpj] = (_origem(data, _versao(versao)), nome.strip(), segmento)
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
                            _mais_novos(con, fundos))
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
