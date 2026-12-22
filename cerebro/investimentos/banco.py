"""Carteira de longo prazo: tabelas, gravação e leitura (banco data/pessoal.db, prefixo inv_).

Regras de guarda:
- Dinheiro em CENTAVOS (inteiro). `valor` da operação = quantidade x preço, em centavos.
- Preço unitário também em centavos (R$ 25,50 -> 2550).
- Quantidade como número (aceita fração para Tesouro/renda fixa).
- Datas em texto ISO (AAAA-MM-DD).
- `chave` existe só nas linhas vindas de importação: é o que impede duplicar ao importar 2 vezes.
  Lançamentos manuais (site/Telegram) ficam com chave vazia.

Desdobramento/grupamento ainda NÃO é tratado: se uma ação desdobrar, lance uma operação de
ajuste (ou corrija a quantidade) até esse recurso existir.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Sao_Paulo")

TIPOS_ATIVO = ["Ações", "FII", "ETF", "BDR", "Renda fixa"]
TIPOS_PROVENTO = ["Dividendo", "JCP", "Rendimento", "Outros"]
CORRETORAS = ["XP", "Rico", "Nu Invest", "Clear", "BTG", "Inter", "Outra"]


def agora() -> str:
    return datetime.now(FUSO).isoformat(timespec="seconds")


def sem_acento(texto) -> str:
    t = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in t if not unicodedata.combining(c)).lower().strip()


def criar_tabelas(con: sqlite3.Connection) -> None:
    con.executescript("""
    CREATE TABLE IF NOT EXISTS inv_ativos (
        ticker TEXT PRIMARY KEY,
        nome   TEXT,
        tipo   TEXT NOT NULL DEFAULT 'Ações'
    );
    CREATE TABLE IF NOT EXISTS inv_operacoes (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        data       TEXT NOT NULL,
        ticker     TEXT NOT NULL,
        operacao   TEXT NOT NULL CHECK (operacao IN ('compra', 'venda')),
        quantidade REAL NOT NULL CHECK (quantidade > 0),
        preco      INTEGER NOT NULL,
        valor      INTEGER NOT NULL,
        taxas      INTEGER NOT NULL DEFAULT 0,
        corretora  TEXT,
        origem     TEXT NOT NULL DEFAULT 'manual',
        chave      TEXT UNIQUE,
        criado_em  TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS inv_operacoes_ticker ON inv_operacoes (ticker, data);
    CREATE TABLE IF NOT EXISTS inv_proventos (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        data       TEXT NOT NULL,
        ticker     TEXT,
        tipo       TEXT NOT NULL,
        valor      INTEGER NOT NULL,
        quantidade REAL,
        corretora  TEXT,
        origem     TEXT NOT NULL DEFAULT 'manual',
        chave      TEXT UNIQUE,
        criado_em  TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS inv_proventos_data ON inv_proventos (data);
    CREATE TABLE IF NOT EXISTS inv_cotacoes (
        ticker        TEXT PRIMARY KEY,
        data          TEXT,
        preco         INTEGER,
        fonte         TEXT,
        tentativa_em  TEXT,
        erro          TEXT
    );
    -- preço de fechamento da época (reais), sem a correção por desdobramento do Yahoo
    CREATE TABLE IF NOT EXISTS inv_precos_dia (
        ticker     TEXT NOT NULL,
        data       TEXT NOT NULL,
        fechamento REAL NOT NULL,
        PRIMARY KEY (ticker, data)
    );
    -- dividendo: reais por cota (na cota de hoje); desdobramento: fator (2 = 1 cota virou 2)
    CREATE TABLE IF NOT EXISTS inv_eventos_cota (
        ticker TEXT NOT NULL,
        data   TEXT NOT NULL,
        tipo   TEXT NOT NULL CHECK (tipo IN ('dividendo', 'desdobramento')),
        valor  REAL NOT NULL,
        PRIMARY KEY (ticker, data, tipo)
    );
    -- foto diária do patrimônio, em centavos (cerebro/rotina_pessoal.py)
    CREATE TABLE IF NOT EXISTS pat_diario (
        data      TEXT PRIMARY KEY,
        contas    INTEGER NOT NULL,
        parcelas  INTEGER NOT NULL,
        cartoes   INTEGER NOT NULL,
        investido INTEGER NOT NULL,
        criado_em TEXT NOT NULL
    );
    """)


# ---------------------------------------------------------------- normalização
def normalizar_ticker(texto) -> str:
    """'bbas3f' -> 'BBAS3'; 'BBAS3 - BANCO DO BRASIL S/A' -> 'BBAS3'. Fracionário (F) vira o lote."""
    t = str(texto or "").strip().upper()
    t = re.split(r"\s+-\s+|\s", t, maxsplit=1)[0] if t else ""
    if re.fullmatch(r"[A-Z0-9]{4}\d{1,2}F", t):
        t = t[:-1]
    return t


def limpar_codigo(texto, tipo: str = "") -> str:
    """Ações/FII/ETF/BDR: código normalizado. Renda fixa: o nome escrito (ex.: TESOURO IPCA+ 2035)."""
    t = " ".join(str(texto or "").split()).upper()
    if tipo == "Renda fixa" or t.startswith("TESOURO") or " " in t:
        return t[:40]
    return normalizar_ticker(t)


def classificar(ticker: str, nome: str = "", tipo_informado: str = "", dica: str = "") -> str:
    """Escolhe o tipo do ativo. `tipo_informado` (escolhido pela pessoa) manda; `dica` (o que a
    fonte sugeriu, nem sempre certo) só desempata no fim."""
    n = sem_acento(nome)
    ti = sem_acento(tipo_informado)
    di = sem_acento(dica)
    if ti in ("renda fixa", "tesouro") or ticker.upper().startswith("TESOURO") or " " in ticker:
        return "Renda fixa"
    for t in TIPOS_ATIVO:
        if ti == sem_acento(t):
            return t
    if re.fullmatch(r"[A-Z]{4}3[1-5]", ticker):
        return "BDR"
    if " etf" in f" {n}" or n.endswith(" fdi") or " fdi " in f"{n} ":
        return "ETF"
    if "imob" in n or " fii" in f" {n}" or "fidc" in n or "fiagro" in n:
        return "FII"
    if " unt" in f" {n}" or n.endswith(" unit"):
        return "Ações"
    if ti == "fii" or di in ("fii", "fundos", "fundos mais negociados"):
        return "FII"
    if di in ("acoes", "acao"):
        return "Ações"
    if ticker.endswith("11"):
        return "FII"
    return "Ações"


def garantir_ativo(con, ticker: str, nome: str = "", tipo: str = "") -> None:
    """Cadastra o ativo se não existir; completa o nome se estava vazio."""
    tipo = tipo or classificar(ticker, nome)
    con.execute("INSERT INTO inv_ativos (ticker, nome, tipo) VALUES (?, ?, ?) "
                "ON CONFLICT(ticker) DO UPDATE SET nome = COALESCE(NULLIF(inv_ativos.nome, ''), excluded.nome)",
                (ticker, nome or None, tipo))


# ---------------------------------------------------------------- gravação
def registrar_operacao(con, data: str, ticker: str, operacao: str, quantidade: float, preco: int,
                       taxas: int = 0, corretora: str | None = None, tipo: str = "", nome: str = "",
                       origem: str = "manual", chave: str | None = None, valor: int | None = None) -> int | None:
    """Grava compra/venda. Devolve o id, ou None se a chave já existia (importação repetida)."""
    criar_tabelas(con)
    ticker = limpar_codigo(ticker, tipo)
    operacao = operacao.lower()
    if operacao not in ("compra", "venda"):
        raise ValueError("operação deve ser compra ou venda")
    if not ticker:
        raise ValueError("informe o código do ativo")
    if quantidade <= 0 or preco < 0 or (preco == 0 and operacao == "venda"):
        raise ValueError("quantidade e preço precisam ser maiores que zero")
    # compra com preço 0 = bonificação/desdobramento: aumenta as cotas sem mudar o custo
    if valor is None:
        valor = round(quantidade * preco)
    garantir_ativo(con, ticker, nome, tipo)
    cur = con.execute(
        "INSERT OR IGNORE INTO inv_operacoes (data, ticker, operacao, quantidade, preco, valor, taxas,"
        " corretora, origem, chave, criado_em) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (data, ticker, operacao, quantidade, preco, valor, taxas, corretora or None, origem, chave, agora()))
    con.commit()
    return cur.lastrowid if cur.rowcount else None


def registrar_provento(con, data: str, ticker: str | None, tipo: str, valor: int,
                       quantidade: float | None = None, corretora: str | None = None,
                       origem: str = "manual", chave: str | None = None) -> int | None:
    criar_tabelas(con)
    if valor <= 0:
        raise ValueError("o valor do provento precisa ser maior que zero")
    tipo = normalizar_tipo_provento(tipo)
    if ticker:
        ticker = normalizar_ticker(ticker)
        garantir_ativo(con, ticker)
    cur = con.execute(
        "INSERT OR IGNORE INTO inv_proventos (data, ticker, tipo, valor, quantidade, corretora, origem,"
        " chave, criado_em) VALUES (?,?,?,?,?,?,?,?,?)",
        (data, ticker or None, tipo, valor, quantidade, corretora or None, origem, chave, agora()))
    con.commit()
    return cur.lastrowid if cur.rowcount else None


def normalizar_tipo_provento(texto) -> str:
    t = sem_acento(texto)
    if "juros" in t or t == "jcp":
        return "JCP"
    if t.startswith("divid"):
        return "Dividendo"
    if t.startswith("rend"):
        return "Rendimento"
    return "Outros"


def normalizar_corretora(texto) -> str | None:
    t = sem_acento(texto)
    if not t:
        return None
    for chave, nome in (("xp", "XP"), ("rico", "Rico"), ("nu invest", "Nu Invest"), ("nu ", "Nu Invest"),
                        ("easynvest", "Nu Invest"), ("clear", "Clear"), ("btg", "BTG"), ("inter", "Inter")):
        if t == chave.strip() or t.startswith(chave):
            return nome
    return str(texto).strip()[:40]


def apagar_operacao(con, id_: int) -> bool:
    criar_tabelas(con)
    cur = con.execute("DELETE FROM inv_operacoes WHERE id = ?", (id_,))
    con.commit()
    return cur.rowcount > 0


def apagar_provento(con, id_: int) -> bool:
    criar_tabelas(con)
    cur = con.execute("DELETE FROM inv_proventos WHERE id = ?", (id_,))
    con.commit()
    return cur.rowcount > 0


# ---------------------------------------------------------------- leitura
def operacoes(con, ticker: str | None = None) -> list[sqlite3.Row]:
    criar_tabelas(con)
    sql = ("SELECT o.*, a.nome, a.tipo FROM inv_operacoes o LEFT JOIN inv_ativos a USING (ticker)")
    args: tuple = ()
    if ticker:
        sql += " WHERE o.ticker = ?"
        args = (ticker,)
    return con.execute(sql + " ORDER BY o.data DESC, o.id DESC", args).fetchall()


def proventos(con) -> list[sqlite3.Row]:
    criar_tabelas(con)
    return con.execute("SELECT * FROM inv_proventos ORDER BY data DESC, id DESC").fetchall()
