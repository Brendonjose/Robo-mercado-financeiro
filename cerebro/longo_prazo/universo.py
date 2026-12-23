"""Papéis que o robô de longo prazo avalia: ações e FIIs com preço, volume e dividendos.

- Preço e volume vêm dos arquivos da B3 já guardados pela coleta (cotahist).
- Entram os papéis com negociação suficiente (config/longo_prazo.yaml) e tudo o que está na carteira.
- Ação liga na empresa pelo código (cadastro da CVM); FII liga no fundo pelo ISIN, que é o
  "documento de identidade" do papel. Na dúvida, fica sem ligação: melhor sem dado do que com dado errado.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

import pandas as pd

from cerebro.coleta import cotahist
from cerebro.investimentos.historico import Busca, buscar_yahoo
from comum import config

log = logging.getLogger("longo_prazo.universo")

ANOS_FECHADOS = 5               # de dividendos, além do ano atual
PREFIXO_HOLDING = "Emp. Adm. Part. - "
FALHAS_SEGUIDAS_MAX = 10        # daí em diante o problema é o Yahoo, não o papel
VEZES_O_PRECO = 3               # cota patrimonial até 3x acima ou abaixo do preço é plausível

TABELAS = """
CREATE TABLE IF NOT EXISTS lp_mercado (
    ticker TEXT PRIMARY KEY,
    tipo TEXT NOT NULL,                 -- acao | fii
    nome TEXT, isin TEXT,               -- como vêm da B3
    data TEXT, preco REAL,              -- último fechamento, sem ajuste
    volume_medio REAL);                 -- reais por pregão; NULL = poucos pregões guardados
CREATE TABLE IF NOT EXISTS lp_dividendos (
    ticker TEXT, data TEXT,             -- data-com
    valor REAL,                         -- por papel, na quantidade de hoje (desdobramento já descontado)
    PRIMARY KEY (ticker, data));
CREATE TABLE IF NOT EXISTS lp_desdobramentos (
    ticker TEXT, data TEXT,
    fator REAL NOT NULL CHECK (fator > 0),  -- papéis novos por antigo: 2 = 1 virou 2; 0,1 = 10 viraram 1
    PRIMARY KEY (ticker, data));
CREATE TABLE IF NOT EXISTS lp_dividendos_busca (
    ticker TEXT PRIMARY KEY,            -- está aqui e não tem dividendo = não pagou; fora daqui = sem dado
                                        -- (vale igual para os desdobramentos: é a mesma busca)
    ultima_ok TEXT NOT NULL);
"""


@dataclass(frozen=True)
class Papel:
    """None = sem dado."""

    ticker: str
    cnpj: str | None                    # None em BDR, ETF e no que não foi achado na CVM
    nome: str
    tipo: str                           # comum | financeira | fii; sem cadastro na CVM fica "comum"
    setor: str | None
    acoes_por_papel: int | None         # None também quando a composição da unit é ilegível
    preco: float | None
    data_preco: str | None
    volume_medio: float | None
    liquido: bool


def criar_tabelas(con: sqlite3.Connection) -> None:
    con.executescript(TABELAS)


def _negociacao() -> dict:
    limites = config._ler_yaml(config.PASTA_CONFIG, "longo_prazo.yaml").get("negociacao") or {}
    campos = ("volume_min_dia", "pregoes_media", "pregoes_min", "dias_parado_max")
    ruins = [c for c in campos if type(limites.get(c)) not in (int, float) or limites[c] <= 0]
    if ruins:
        raise config.ErroConfiguracao(
            f"longo_prazo.yaml: em negociacao, precisa ser número maior que zero: {', '.join(ruins)}")
    quebrados = [c for c in ("pregoes_media", "pregoes_min") if type(limites[c]) is not int]
    if quebrados:
        raise config.ErroConfiguracao(
            f"longo_prazo.yaml: em negociacao, precisa ser número inteiro: {', '.join(quebrados)}")
    return limites


# ---------- preço e volume ----------

def _resumir(df: pd.DataFrame, limites: dict) -> list[tuple]:
    """(ticker, nome, isin, data, preço, volume médio). Dia sem negócio conta como zero na média."""
    pregoes = sorted(df["data"].unique())[-limites["pregoes_media"]:]
    volumes = df[df["data"].isin(pregoes)].groupby("ticker")["volume"].sum()
    basta = len(pregoes) >= limites["pregoes_min"]
    ultimos = df.sort_values("data").drop_duplicates("ticker", keep="last")
    return [(r.ticker, r.nome, r.isin, r.data.date().isoformat(), float(r.fechamento),
             float(volumes.get(r.ticker, 0)) / len(pregoes) if basta else None)
            for r in ultimos.itertuples()]


def atualizar_precos(con: sqlite3.Connection, pasta_acoes: Path = cotahist.PASTA_PRECOS,
                     pasta_fiis: Path = cotahist.PASTA_FIIS) -> int:
    """Refaz lp_mercado com os arquivos da B3 já guardados (só lê). Devolve quantos papéis gravou."""
    criar_tabelas(con)
    limites, gravados = _negociacao(), 0
    for tipo, pasta in (("acao", pasta_acoes), ("fii", pasta_fiis)):
        ultima = cotahist.ultima_data(pasta)
        if ultima is None:
            log.warning("Sem preços guardados em %s", pasta)
            continue
        linhas = _resumir(cotahist.carregar([ultima.year - 1, ultima.year], pasta), limites)
        with con:
            con.execute("DELETE FROM lp_mercado WHERE tipo = ?", (tipo,))
            con.executemany("INSERT OR REPLACE INTO lp_mercado (tipo, ticker, nome, isin, data, preco, volume_medio) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?)", [(tipo, *linha) for linha in linhas])
        gravados += len(linhas)
    return gravados


# ---------- ligação do FII com a CVM ----------

class _Fundos:
    """Acha o CNPJ do fundo pelo ISIN. Alguns fundos informam à CVM o ISIN de outro."""

    def __init__(self, con: sqlite3.Connection):
        self.por_isin, self.por_raiz = defaultdict(set), defaultdict(set)
        isins, self.cotas = {}, {}
        for cnpj, isin, vp in con.execute("SELECT cnpj, isin, vp_cota FROM lp_fii_mes ORDER BY mes"):
            if isin:
                isins[cnpj] = isin              # vale o do mês mais novo
            if vp:
                self.cotas[cnpj] = vp
        for cnpj, isin in isins.items():
            self.por_isin[isin].add(cnpj)
            self.por_raiz[isin[2:6]].add(cnpj)

    def achar(self, ticker: str, isin: str, preco: float) -> str | None:
        candidatos = self.por_isin.get(isin, set())
        if len(candidatos) > 1:
            # ISIN repetido: só desempata se todos informarem a cota e uma única for plausível
            if not all(c in self.cotas for c in candidatos):
                return None
            candidatos = {c for c in candidatos if self._plausivel(c, preco)}
        elif not candidatos and ticker.endswith("11"):  # 12 a 16 são recibos e direitos, não a cota
            candidatos = self.por_raiz.get(ticker[:4], set())
        return next(iter(candidatos)) if len(candidatos) == 1 else None

    def avisar_se_longe(self, p: Papel) -> None:
        """Só anota no log: fundo em crise também negocia muito abaixo da cota patrimonial."""
        if p.cnpj in self.cotas and not self._plausivel(p.cnpj, p.preco):
            log.warning("%s: preço %.2f longe da cota patrimonial %.2f do fundo %s; confira a ligação",
                        p.ticker, p.preco, self.cotas[p.cnpj], p.cnpj)

    def _plausivel(self, cnpj: str, preco: float) -> bool:
        return 1 / VEZES_O_PRECO <= self.cotas[cnpj] / preco <= VEZES_O_PRECO


# ---------- papéis ----------

def papeis(con: sqlite3.Connection, da_carteira: Iterable[str] = ()) -> list[Papel]:
    """Papéis com negociação suficiente mais os da carteira, em ordem de código."""
    criar_tabelas(con)
    limites, fundos = _negociacao(), _Fundos(con)
    mercado = {r["ticker"]: r for r in con.execute("SELECT * FROM lp_mercado")}
    codigos = {r["ticker"]: r for r in con.execute("SELECT * FROM lp_codigos")}
    empresas = {r["cnpj"]: r for r in con.execute("SELECT * FROM lp_empresas")}
    parado_desde = {tipo: (date.fromisoformat(ultima) - timedelta(days=limites["dias_parado_max"])).isoformat()
                    for tipo, ultima in con.execute("SELECT tipo, MAX(data) FROM lp_mercado GROUP BY tipo")}

    def montar(ticker: str) -> Papel:
        m, codigo = mercado.get(ticker), codigos.get(ticker)
        fii = m is not None and m["tipo"] == "fii"
        if fii:
            cnpj, acoes = fundos.achar(ticker, m["isin"], m["preco"]), 1
        else:
            cnpj, acoes = (codigo["cnpj"], codigo["acoes_por_papel"]) if codigo else (None, None)
        empresa = empresas.get(cnpj)
        volume = m["volume_medio"] if m else None
        return Papel(
            ticker=ticker, cnpj=cnpj, acoes_por_papel=acoes,
            nome=(empresa and empresa["nome"]) or (m and m["nome"]) or ticker,
            tipo="fii" if fii else empresa["tipo"] if empresa else "comum",
            setor=((empresa and empresa["setor"]) or "").removeprefix(PREFIXO_HOLDING) or None,
            preco=m["preco"] if m else None, data_preco=m["data"] if m else None, volume_medio=volume,
            liquido=(volume is not None and volume >= limites["volume_min_dia"]
                     and m["data"] >= parado_desde[m["tipo"]]))

    carteira = {t.strip().upper() for t in da_carteira}
    todos = (montar(t) for t in sorted(set(mercado) | carteira))
    escolhidos = [p for p in todos if p.liquido or p.ticker in carteira]
    for p in escolhidos:
        fundos.avisar_se_longe(p)
    return escolhidos


# ---------- dividendos ----------

def atualizar_dividendos(con: sqlite3.Connection, tickers: Iterable[str], buscar: Busca = buscar_yahoo,
                         pausa: float = 0.3) -> dict:
    """Pagamentos por papel e desdobramentos dos 5 últimos anos fechados e do atual.

    Devolve {"ok": n, "falhou": [tickers sem atualizar], "fonte_fora": bool}. Depois de 10 falhas
    seguidas para e marca fonte_fora; os dados antigos ficam.
    Troca tudo do papel a cada busca: correção ou desdobramento muda também os pagamentos antigos."""
    criar_tabelas(con)
    hoje = date.today()
    desde = f"{hoje.year - ANOS_FECHADOS}-01-01"
    tickers = list(tickers)
    ok, falhou, seguidas = 0, [], 0
    for n, ticker in enumerate(tickers):
        if n:
            time.sleep(pausa)
        try:
            r = buscar(ticker, desde)
            if not r["precos"]:         # o Yahoo responde vazio quando falha: não é "não pagou"
                raise ValueError("o Yahoo não devolveu preços")
            with con:
                con.execute("DELETE FROM lp_dividendos WHERE ticker = ?", (ticker,))
                con.executemany("INSERT INTO lp_dividendos VALUES (?, ?, ?)",
                                [(ticker, d, v) for d, v in r["dividendos"]])
                con.execute("DELETE FROM lp_desdobramentos WHERE ticker = ?", (ticker,))
                con.executemany("INSERT INTO lp_desdobramentos VALUES (?, ?, ?)",
                                [(ticker, d, f) for d, f in r["desdobramentos"]])
                con.execute("INSERT OR REPLACE INTO lp_dividendos_busca VALUES (?, ?)", (ticker, hoje.isoformat()))
            ok, seguidas = ok + 1, 0
        except Exception as e:          # rede e yfinance levantam vários tipos de erro
            log.warning("Dividendos de %s falharam: %s", ticker, e)
            falhou.append(ticker)
            seguidas += 1
            if seguidas == FALHAS_SEGUIDAS_MAX:
                log.error("Dividendos: %d falhas seguidas, busca interrompida (Yahoo fora do ar?)", seguidas)
                return {"ok": ok, "falhou": falhou + tickers[n + 1:], "fonte_fora": True}
    return {"ok": ok, "falhou": falhou, "fonte_fora": False}
