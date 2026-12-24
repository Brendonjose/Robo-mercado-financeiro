"""Histórico diário oficial da B3 (arquivos COTAHIST).

- Anos completos: arquivo anual COTAHIST_AAAAAA.ZIP (baixado uma vez só).
- Dias recentes: arquivos diários COTAHIST_DDDMMAAAA.ZIP (só os que faltam).
- Guarda só ações do mercado à vista, lote padrão (código BDI 02, mercado 010),
  dos tipos ON, PN, PNA, PNB... e UNT. BDRs (DRN) e ETFs (CI) ficam de fora.
- Os FIIs (código BDI 12, tipo CI) vão para outra pasta, que o robô trader não lê.
- Papéis da LISTA SEPARADA (recuperação judicial/extrajudicial, intervenção...; BDI 05 a 09
  e 11) também vão para outra pasta: servem só para acompanhar o preço de quem o robô já
  tem. Não entram no treino, no universo nem nas compras.
- Preços em reais, SEM ajuste de proventos (preço "cru", o que vale na ordem).

Layout oficial: "SeriesHistoricas_Layout.pdf" da B3.
"""

from __future__ import annotations

import io
import logging
import re
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

import pandas as pd

from comum.config import RAIZ
from comum.rede import ErroDownload, baixar, baixar_para_arquivo

log = logging.getLogger("coleta.cotahist")

URL_BASE = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/"
PASTA_PRECOS = RAIZ / "data" / "precos" / "b3_bruto"
PASTA_FIIS = RAIZ / "data" / "precos" / "fii_bruto"
PASTA_ESPECIAL = RAIZ / "data" / "precos" / "b3_especial"
PASTA_TEMP = RAIZ / "data" / "temp"
ANO_INICIAL = 2010
DIAS_FIIS = 130         # dias corridos na primeira carga: cerca de 90 pregões

DIAS_ESPECIAL = 45      # dias corridos: cobre com folga o prazo de uma operação
ESPERA_COM_PRESSA = 20  # segundos sem resposta da B3 até desistir de um arquivo
BDI_ESPECIAL = (b"05", b"06", b"07", b"08", b"09", b"11")

# posições (início, fim) no padrão do Python: a coluna 1 do layout é o índice 0
CAMPOS = {
    "data": (2, 10), "codbdi": (10, 12), "ticker": (12, 24), "tpmerc": (24, 27),
    "nome": (27, 39), "especi": (39, 49),
    "abertura": (56, 69), "maxima": (69, 82), "minima": (82, 95),
    "media": (95, 108), "fechamento": (108, 121),
    "negocios": (147, 152), "quantidade": (152, 170), "volume": (170, 188),
    "fatcot": (210, 217), "isin": (230, 242),
}
PRECOS = ["abertura", "maxima", "minima", "media", "fechamento"]
COLUNAS = ["data", "ticker", "nome", "especi", "isin", *PRECOS,
           "negocios", "quantidade", "volume"]


TIPO_ACAO = re.compile(r"^(ON|PN[A-H]?|UNT)\b")
COTA_FII = re.compile(r"^CI\b")


def eh_acao(especi: str) -> bool:
    """True para ações brasileiras (ON, PN, PNA..., UNT); False para BDR, ETF etc."""
    return bool(TIPO_ACAO.match(especi))


def eh_cota_fii(especi: str) -> bool:
    """True para cota de fundo imobiliário; False para direito de subscrição (DIR)."""
    return bool(COTA_FII.match(especi))


def _campo(linha: bytes, nome: str) -> str:
    i, f = CAMPOS[nome]
    return linha[i:f].decode("latin-1").strip()


def ler_linhas(linhas: Iterable[bytes], fiis: bool = False, especial: bool = False) -> pd.DataFrame:
    """Converte linhas do COTAHIST em tabela: ações à vista em lote padrão, ou só FIIs,
    ou só ações da lista separada (recuperação judicial etc.)."""
    codigos, serve = ((b"12",), eh_cota_fii) if fiis else (BDI_ESPECIAL if especial else (b"02",), eh_acao)
    registros = []
    for linha in linhas:
        if linha[:2] != b"01" or linha[10:12] not in codigos or linha[24:27] != b"010":
            continue
        if not serve(_campo(linha, "especi")):
            continue
        fatcot = int(_campo(linha, "fatcot") or 1) or 1
        r = {
            "data": _campo(linha, "data"),
            "ticker": _campo(linha, "ticker"),
            "nome": _campo(linha, "nome"),
            "especi": _campo(linha, "especi"),
            "isin": _campo(linha, "isin"),
            "negocios": int(_campo(linha, "negocios")),
            "quantidade": int(_campo(linha, "quantidade")),
            "volume": int(_campo(linha, "volume")) / 100,
        }
        for p in PRECOS:  # 2 casas decimais; preço é por lote de 'fatcot' ações
            r[p] = int(_campo(linha, p)) / 100 / fatcot
        registros.append(r)

    df = pd.DataFrame(registros, columns=COLUNAS)
    df["data"] = pd.to_datetime(df["data"], format="%Y%m%d")
    return df.sort_values(["data", "ticker"]).reset_index(drop=True)


def ler_zip(origem: Path | bytes, fiis: bool = False, especial: bool = False) -> pd.DataFrame:
    """Lê um ZIP do COTAHIST linha a linha (sem descompactar tudo na memória)."""
    arquivo = zipfile.ZipFile(io.BytesIO(origem) if isinstance(origem, bytes) else origem)
    with arquivo, arquivo.open(arquivo.namelist()[0]) as txt:
        return ler_linhas(txt, fiis, especial)


# ---------- armazenamento ----------

def caminho_ano(ano: int, pasta: Path = PASTA_PRECOS) -> Path:
    return pasta / f"{ano}.parquet"


def salvar_ano(df: pd.DataFrame, ano: int, pasta: Path = PASTA_PRECOS) -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    df = df.drop_duplicates(["data", "ticker"], keep="last").sort_values(["data", "ticker"])
    temporario = caminho_ano(ano, pasta).with_suffix(".parcial")
    df.to_parquet(temporario, index=False)
    temporario.replace(caminho_ano(ano, pasta))


def acrescentar(df_novo: pd.DataFrame, pasta: Path = PASTA_PRECOS) -> None:
    """Junta dias novos aos arquivos de cada ano, sem duplicar."""
    for ano, parte in df_novo.groupby(df_novo["data"].dt.year):
        existente = caminho_ano(ano, pasta)
        if existente.exists():
            parte = pd.concat([pd.read_parquet(existente), parte], ignore_index=True)
        salvar_ano(parte, int(ano), pasta)


def carregar(anos: Iterable[int] | None = None, pasta: Path = PASTA_PRECOS) -> pd.DataFrame:
    arquivos = sorted(pasta.glob("*.parquet"))
    if anos is not None:
        anos = set(anos)
        arquivos = [a for a in arquivos if int(a.stem) in anos]
    if not arquivos:
        return pd.DataFrame(columns=COLUNAS)
    return pd.concat([pd.read_parquet(a) for a in arquivos], ignore_index=True)


def fechamentos(ticker: str, anos: Iterable[int]) -> dict[str, float]:
    """{dia: preço como foi negociado} de um papel só, para caber no servidor pequeno.
    O papel está na pasta das ações ou na dos FIIs, nunca nas duas."""
    anos = list(anos)
    for pasta in (PASTA_PRECOS, PASTA_FIIS):
        linhas: dict[str, float] = {}
        for arquivo in (caminho_ano(ano, pasta) for ano in anos):
            if arquivo.exists():
                df = pd.read_parquet(arquivo, columns=["data", "fechamento"], filters=[("ticker", "==", ticker)])
                linhas |= {d.date().isoformat(): float(v) for d, v in zip(df["data"], df["fechamento"])}
        if linhas:
            return linhas
    return {}


def ultima_data(pasta: Path = PASTA_PRECOS) -> date | None:
    arquivos = sorted(pasta.glob("*.parquet"), key=lambda a: int(a.stem))
    if not arquivos:
        return None
    return pd.read_parquet(arquivos[-1], columns=["data"])["data"].max().date()


# ---------- atualização ----------

def baixar_ano(ano: int, pasta: Path = PASTA_PRECOS) -> int:
    zip_ = PASTA_TEMP / f"COTAHIST_A{ano}.ZIP"
    log.info("Baixando arquivo anual %d da B3...", ano)
    baixar_para_arquivo(f"{URL_BASE}COTAHIST_A{ano}.ZIP", zip_, timeout=600)
    df = ler_zip(zip_)
    salvar_ano(df, ano, pasta)
    zip_.unlink(missing_ok=True)
    log.info("Ano %d: %d linhas, %d ações", ano, len(df), df["ticker"].nunique())
    return len(df)


_ZIPS: dict[date, bytes | None] = {}      # últimos arquivos baixados


def _zip_do_dia(dia: date, **opcoes) -> bytes | None:
    """Fica na memória para ações, lista separada e FIIs usarem o mesmo arquivo sem baixar de novo."""
    if dia not in _ZIPS:
        conteudo = baixar(f"{URL_BASE}COTAHIST_D{dia:%d%m%Y}.ZIP", aceitar_404=True, **opcoes)
        while len(_ZIPS) >= 10:
            del _ZIPS[next(iter(_ZIPS))]
        _ZIPS[dia] = conteudo
    return _ZIPS[dia]


def baixar_dia(dia: date, fiis: bool = False) -> pd.DataFrame | None:
    """Arquivo de um pregão. None se não existir (fim de semana, feriado, ainda não publicado)."""
    conteudo = _zip_do_dia(dia)
    return None if conteudo is None else ler_zip(conteudo, fiis)


def dias_uteis(inicio: date, fim: date) -> list[date]:
    dias, d = [], inicio
    while d <= fim:
        if d.weekday() < 5:
            dias.append(d)
        d += timedelta(days=1)
    return dias


def atualizar(hoje: date | None = None, ano_inicial: int = ANO_INICIAL,
              pasta: Path = PASTA_PRECOS) -> dict:
    """Deixa o histórico em dia. Devolve um resumo do que foi feito."""
    hoje = hoje or date.today()
    resumo = {"anos_baixados": [], "dias_baixados": [], "dias_sem_arquivo": []}

    # 1) anos que ainda não existem no disco (inclui o ano atual na primeira vez)
    for ano in range(ano_inicial, hoje.year + 1):
        if not caminho_ano(ano, pasta).exists():
            baixar_ano(ano, pasta)
            resumo["anos_baixados"].append(ano)

    # 2) pregões que faltam depois da última data salva
    ultima = ultima_data(pasta)
    if ultima is not None:
        for dia in dias_uteis(ultima + timedelta(days=1), hoje):
            df = baixar_dia(dia)
            if df is None or df.empty:
                resumo["dias_sem_arquivo"].append(dia.isoformat())
                continue
            acrescentar(df, pasta)
            resumo["dias_baixados"].append(dia.isoformat())
            log.info("Pregão %s: %d ações", dia, len(df))

    resumo["ultima_data"] = str(ultima_data(pasta))
    return resumo


def atualizar_fiis(hoje: date | None = None, pasta: Path = PASTA_FIIS) -> dict:
    """Pregões que faltam na pasta dos FIIs. Na primeira vez, só os últimos 90, sem baixar anos inteiros."""
    hoje = hoje or date.today()
    ultima, inicio = ultima_data(pasta), hoje - timedelta(days=DIAS_FIIS)
    if ultima is not None:
        inicio = max(inicio, ultima + timedelta(days=1))
    baixados, sem_arquivo = [], []
    for dia in dias_uteis(inicio, hoje):
        df = baixar_dia(dia, fiis=True)
        if df is None or df.empty:
            sem_arquivo.append(dia.isoformat())
            continue
        acrescentar(df, pasta)
        baixados.append(dia.isoformat())
    ultima = ultima_data(pasta)
    log.info("FIIs: %d pregão(ões) novo(s), dados até %s", len(baixados), ultima)
    return {"dias_baixados": baixados, "dias_sem_arquivo": sem_arquivo,
            "ultima_data": ultima and ultima.isoformat()}


def atualizar_especial(hoje: date | None = None, pasta: Path = PASTA_ESPECIAL, pasta_precos: Path = PASTA_PRECOS,
                       limite_s: float | None = None) -> dict:
    """Lista separada dos últimos 45 dias, nos pregões que o robô já tem, do mais recente para o mais antigo.
    Com limite_s (segundos), tem pressa: cada arquivo tem uma tentativa só, para na primeira falha ou quando o
    tempo acaba, e devolve quantos pregões ainda faltam, em vez de dar erro."""
    hoje = hoje or date.today()
    inicio = hoje - timedelta(days=DIAS_ESPECIAL)

    def dias(p: Path) -> set[date]:
        df = carregar(range(inicio.year, hoje.year + 1), p)
        return {d.date() for d in df["data"].unique()} if len(df) else set()

    faltam = sorted((d for d in dias(pasta_precos) - dias(pasta) if inicio <= d <= hoje), reverse=True)
    fim = None if limite_s is None else time.monotonic() + limite_s
    baixados = []
    for dia in faltam:
        if fim is not None and time.monotonic() >= fim:
            break
        try:
            conteudo = _zip_do_dia(dia) if fim is None else _zip_do_dia(dia, tentativas=1, timeout=ESPERA_COM_PRESSA)
        except ErroDownload as e:
            if fim is None:
                raise
            log.warning("Lista separada: %s", e)
            break
        if conteudo is not None:
            acrescentar(ler_zip(conteudo, especial=True), pasta)
            baixados.append(dia.isoformat())
    restam = len(faltam) - len(baixados)
    log.info("Lista separada: %d pregão(ões) novo(s), faltam %d", len(baixados), restam)
    return {"dias_baixados": baixados, "faltam": restam}
