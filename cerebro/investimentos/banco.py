"""Carteira de longo prazo: tabelas, gravação e leitura (banco data/pessoal.db, prefixo inv_).

Regras de guarda:
- Dinheiro em CENTAVOS (inteiro). `valor` da operação = quantidade x preço, em centavos.
- Preço unitário também em centavos (R$ 25,50 -> 2550).
- Quantidade como número (aceita fração para Tesouro/renda fixa).
- Datas em texto ISO (AAAA-MM-DD).
- `chave` existe só nas linhas vindas de importação: é o que impede duplicar ao importar 2 vezes.
  Lançamentos manuais (site/Telegram) ficam com chave vazia.

Desdobramento, bonificação e grupamento ficam em inv_desdobramentos e não são operações: guardam só o dia e o fator.
Quem anda pelas operações (carteira.percorrer) aplica o fator às cotas que havia na véspera, sem mexer no custo nem no
saldo da corretora. Assim a quantidade se corrige sozinha quando uma operação antiga muda. Compra sem custo perto da
data (lançada à mão ou vinda da planilha) vale no lugar do automático. A cada leitura, se as operações deixam dúvida de
que o evento já está na quantidade, ele fica suspenso e a tela avisa. Quem confere e lança é desdobramentos.py.

Saldo da corretora: operação ou provento gravado com `conta_id` também cria um lançamento nessa
conta (origem 'investimento', que não conta como receita nem despesa). Apagar a operação apaga o
lançamento junto, e o dinheiro volta. Importação nunca informa a conta.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from contextlib import nullcontext
from datetime import date, datetime
from zoneinfo import ZoneInfo

from comum.dinheiro import quantidade_br

FUSO = ZoneInfo("America/Sao_Paulo")

TIPOS_ATIVO = ["Ações", "FII", "ETF", "BDR", "Renda fixa"]
NOMES_TIPO = {"FII": "Fundos imobiliários"}           # como aparece na tela, quando não é o próprio tipo
TIPOS_PROVENTO = ["Dividendo", "JCP", "Rendimento", "Outros"]
CORRETORAS = ["XP", "Rico", "Nu Invest", "Clear", "BTG", "Inter", "Outra"]

# o que se aceita digitar no site e no Telegram (a importação guarda o que veio no arquivo)
DATA_MINIMA = "1990-01-01"
LIMITE_VALOR = 100_000_000_000          # centavos: R$ 1 bilhão
LIMITE_COTAS = 1_000_000_000


class ErroCampo(ValueError):
    """Recusa com o motivo em português simples e o nome do campo que precisa de correção."""

    def __init__(self, campo: str, motivo: str):
        super().__init__(motivo)
        self.campo = campo


def agora() -> str:
    return datetime.now(FUSO).isoformat(timespec="seconds")


def sem_acento(texto) -> str:
    t = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in t if not unicodedata.combining(c)).lower().strip()


def criar_tabelas(con: sqlite3.Connection) -> None:
    # no meio de uma importação as tabelas já existem, e executescript gravaria metade dela
    if con.in_transaction and con.execute("SELECT 1 FROM sqlite_master WHERE name = 'inv_emprestimos'").fetchone():
        return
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
        erro          TEXT,
        preco_em      TEXT      -- quando o preço da bolsa chegou (a tentativa que falha não muda)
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
    -- desdobramento, bonificação e grupamento que o site conferiu (regras no alto deste arquivo)
    CREATE TABLE IF NOT EXISTS inv_desdobramentos (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        ticker     TEXT NOT NULL,
        data_yahoo TEXT NOT NULL,           -- a data que o Yahoo informou
        data       TEXT NOT NULL,           -- primeiro dia na quantidade nova, já conferido
        fator      REAL NOT NULL,           -- 2 = uma cota virou duas; 0,1 = dez viraram uma
        situacao   TEXT NOT NULL CHECK (situacao IN ('pendente', 'lancado', 'desfeito')),
        especie    TEXT,                    -- desdobramento, bonificacao ou grupamento
        prova      TEXT,                    -- b3 (lista oficial), preco (salto do fechamento oficial) ou pessoa (confirmou no site)
        motivo     TEXT,                    -- por que ficou pendente
        criado_em  TEXT NOT NULL,
        avisado_em TEXT,                    -- mensagem no Telegram
        visto_em   TEXT,                    -- "Entendi" no site
        suspenso_em TEXT,                   -- mensagem de que saiu da conta por causa de uma dúvida
        confirmado_ate INTEGER,             -- última operação que existia quando a pessoa confirmou
        UNIQUE (ticker, data_yahoo)
    );
    -- saídas de ações sem preço vistas na Movimentação da B3 (empréstimo): a devolução pode vir só no arquivo seguinte
    CREATE TABLE IF NOT EXISTS inv_emprestimos (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        ticker       TEXT NOT NULL,
        data         TEXT NOT NULL,         -- dia da saída (liquidação)
        quantidade   REAL NOT NULL,
        ordem        INTEGER NOT NULL,      -- 1, 2... para saídas iguais no mesmo dia
        certo        INTEGER NOT NULL DEFAULT 0,    -- 1 = havia linha de empréstimo por perto
        devolvido_em TEXT,
        perguntado_em TEXT,                 -- entrada maior que virou dúvida: depois desse dia, só uma igual levanta outra
        UNIQUE (ticker, data, quantidade, ordem)
    );
    -- avisos de desdobramento e grupamento que a pessoa mandou não mostrar mais
    CREATE TABLE IF NOT EXISTS inv_avisos_dispensados (
        ticker    TEXT NOT NULL,
        data      TEXT NOT NULL,
        criado_em TEXT NOT NULL,
        PRIMARY KEY (ticker, data)
    );
    -- foto diária do patrimônio, em centavos (cerebro/rotina_pessoal.py)
    CREATE TABLE IF NOT EXISTS pat_diario (
        data      TEXT PRIMARY KEY,
        contas    INTEGER NOT NULL,
        parcelas  INTEGER NOT NULL,
        cartoes   INTEGER NOT NULL,
        investido INTEGER NOT NULL,   -- valor de MERCADO (em carteira.totais, 'investido' é o custo)
        criado_em TEXT NOT NULL
    );
    -- partes da foto que não puderam ser calculadas ou guardadas: em pat_diario elas ficam com 0
    CREATE TABLE IF NOT EXISTS pat_diario_faltou (
        data  TEXT NOT NULL,
        parte TEXT NOT NULL CHECK (parte IN ('contas', 'parcelas', 'cartoes', 'investido')),
        PRIMARY KEY (data, parte)
    );
    """)
    if "preco_em" not in {r[1] for r in con.execute("PRAGMA table_info(inv_cotacoes)")}:
        try:
            con.execute("ALTER TABLE inv_cotacoes ADD COLUMN preco_em TEXT")
        except sqlite3.OperationalError as e:
            # o site e o Telegram podem abrir o banco juntos: o outro criou primeiro
            if "duplicate column" not in str(e):
                raise


# ---------------------------------------------------------------- normalização
def normalizar_ticker(texto) -> str:
    """'bbas3f' -> 'BBAS3'; 'BBAS3 - BANCO DO BRASIL S/A' -> 'BBAS3'. Fracionário (F) vira o lote."""
    t = str(texto or "").strip().upper()
    t = re.split(r"\s+-\s+|\s", t, maxsplit=1)[0] if t else ""
    if re.fullmatch(r"[A-Z0-9]{4}\d{1,2}F", t):
        t = t[:-1]
    return t


# "BBAS3 - BANCO DO BRASIL S/A", como a B3 escreve. Só os finais de ação, BDR e fundo: "CDB108 - BANCO" é renda fixa
CODIGO_E_NOME = re.compile(r"([A-Z][A-Z0-9][A-Z]{2}(?:[3-8]|11|3[1-9])F?) [-–—] .+")


def limpar_codigo(texto, tipo: str = "") -> str:
    """Ações/FII/ETF/BDR: código normalizado. Renda fixa: o nome escrito (ex.: TESOURO IPCA+ 2035)."""
    t = " ".join(str(texto or "").split()).upper()
    if tipo != "Renda fixa" and (junto := CODIGO_E_NOME.fullmatch(t)):
        return normalizar_ticker(junto[1])
    if tipo == "Renda fixa" or t.startswith("TESOURO") or " " in t:
        return t[:40]
    return normalizar_ticker(t)


def codigo_do_ativo(con, texto, tipo: str = "") -> str:
    """Nome de um ativo já cadastrado vale como está escrito lá; o resto passa por limpar_codigo."""
    t = " ".join(str(texto or "").split()).upper()
    cadastrado = next((r["ticker"] for r in con.execute("SELECT ticker FROM inv_ativos") if r["ticker"].upper() == t), None)
    return cadastrado or limpar_codigo(t, tipo)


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


# ---------------------------------------------------------------- saldo da corretora
# O vínculo fica no lançamento porque os números de operação e provento nunca se repetem
# (AUTOINCREMENT), e os de lançamento podem ser reaproveitados depois de apagados.
COLUNAS_VINCULO = ("inv_operacao_id", "inv_provento_id")


def _colunas_lancamentos(con) -> set[str]:
    return {r[1] for r in con.execute("PRAGMA table_info(fin_lancamentos)")}


def _preparar_conta(con, conta_id: int) -> None:
    """Garante as tabelas e colunas do vínculo e confere a conta (antes de gravar qualquer coisa)."""
    from cerebro.financas import banco as fin
    fin.criar_tabelas(con)
    for coluna in COLUNAS_VINCULO:
        if coluna in _colunas_lancamentos(con):
            continue
        try:
            con.execute(f"ALTER TABLE fin_lancamentos ADD COLUMN {coluna} INTEGER")
        except sqlite3.OperationalError as e:
            # o site e o Telegram podem abrir o banco juntos: o outro criou primeiro
            if "duplicate column" not in str(e):
                raise
    con.commit()
    conta = fin.conta(con, conta_id)
    if conta is None:
        raise ValueError("conta não encontrada")
    if conta["tipo"] == "cartao":
        raise ValueError("escolha uma conta corrente ou corretora, não um cartão")


def _movimentar_conta(con, conta_id: int, data: str, descricao: str, valor: int, coluna: str,
                      id_: int) -> None:
    """Põe (valor positivo) ou tira (negativo) dinheiro da conta, sem commit."""
    from cerebro.financas import banco as fin
    if valor == 0:          # bonificação: não há dinheiro envolvido
        return
    lid = fin.lancar(con, data, descricao, abs(valor), "receita" if valor > 0 else "despesa", conta_id,
                     categoria="Investimentos", origem="investimento", commit=False)
    con.execute(f"UPDATE fin_lancamentos SET {coluna} = ? WHERE id = ?", (id_, lid))


def _apagar(con, tabela: str, coluna: str, id_: int) -> bool:
    criar_tabelas(con)
    with con:
        if coluna in _colunas_lancamentos(con):
            con.execute(f"DELETE FROM fin_lancamentos WHERE {coluna} = ?", (id_,))
        cur = con.execute(f"DELETE FROM {tabela} WHERE id = ?", (id_,))
    return cur.rowcount > 0


# ---------------------------------------------------------------- conferência do que foi digitado
def conferir_data(texto) -> str:
    """Data de operação ou provento em AAAA-MM-DD: de 1990 até hoje."""
    try:
        dia = date.fromisoformat(str(texto or "").strip()).isoformat()
    except ValueError:
        raise ErroCampo("data", "essa data não existe, confira o dia, o mês e o ano") from None
    if dia < DATA_MINIMA:
        raise ErroCampo("data", "a data precisa ser de 1990 para cá, confira o ano")
    if dia > agora()[:10]:
        raise ErroCampo("data", "a data não pode ser no futuro")
    return dia


def conferir_valor(valor: int, campo: str, nome: str) -> None:
    if valor > LIMITE_VALOR:
        raise ErroCampo(campo, f"{nome} passou do limite de R$ 1 bilhão, confira se sobrou algum zero")


def _conferir_venda(con, data: str, ticker: str, quantidade: float, corretora: str | None) -> None:
    """Recusa venda acima do que havia no dia, ou que faltaria para uma venda já lançada depois."""
    from cerebro.investimentos import carteira
    p = next((p for p in carteira.calcular(con, incluir_zeradas=True) if p.ticker == ticker), None)
    dia = f"{data[8:10]}/{data[5:7]}/{data[:4]}"
    tinha = p.quantidade_em(data) if p else 0.0
    if tinha <= 0:
        raise ErroCampo("quantidade", f"você não tinha {ticker} em {dia}")
    cotas = lambda q: f"{quantidade_br(q)} {'cota' if q == 1 else 'cotas'}"      # noqa: E731
    if quantidade > tinha + 1e-9:
        raise ErroCampo("quantidade", f"você tinha {cotas(tinha)} de {ticker} em {dia}, não dá para vender {quantidade_br(quantidade)}")
    if any(d > data for d, _ in p.ajustes):         # as cotas de depois não são as mesmas desta data
        livre = carteira.maior_venda(con, data, ticker, quantidade, corretora)
    else:
        livre = min([tinha, *(q for d, q in p.historico if d > data)])
    if quantidade > livre + 1e-9:
        pode = f"dá para vender no máximo {cotas(livre)} nessa data" if livre > 0 else "não sobra nenhuma para vender nessa data"
        raise ErroCampo("quantidade", f"você tinha {cotas(tinha)} de {ticker} em {dia}, mas elas já foram vendidas depois: {pode}")


# ---------------------------------------------------------------- gravação
def registrar_operacao(con, data: str, ticker: str, operacao: str, quantidade: float, preco: int,
                       taxas: int = 0, corretora: str | None = None, tipo: str = "", nome: str = "",
                       origem: str = "manual", chave: str | None = None, valor: int | None = None,
                       conta_id: int | None = None, commit: bool = True) -> int | None:
    """Grava compra/venda. Devolve o id, ou None se a chave já existia (importação repetida).

    Com `conta_id`, a compra tira valor + taxas da conta e a venda põe valor - taxas.
    Sem `chave` foi digitada: data, limites e posição são conferidos (ErroCampo diz o que corrigir)."""
    criar_tabelas(con)
    digitada = chave is None
    operacao = operacao.lower()
    if operacao not in ("compra", "venda"):
        raise ErroCampo("operacao", "escolha compra ou venda")
    if digitada:
        data = conferir_data(data)
    ticker = codigo_do_ativo(con, ticker, tipo)
    if not ticker:
        raise ErroCampo("ticker", "escreva o código do ativo")
    if not quantidade > 0:
        raise ErroCampo("quantidade", "a quantidade precisa ser maior que zero")
    if digitada and quantidade > LIMITE_COTAS:
        raise ErroCampo("quantidade", "a quantidade passou do limite de 1 bilhão, confira se sobrou algum zero")
    # compra com preço 0 = bonificação/desdobramento: aumenta as cotas sem mudar o custo
    if preco < 0:
        raise ErroCampo("preco", "o preço não pode ser negativo")
    if preco == 0 and operacao == "venda":
        raise ErroCampo("preco", "o preço da venda precisa ser maior que zero")
    if digitada:
        conferir_valor(preco, "preco", "o preço")
    if valor is None:
        valor = round(quantidade * preco)
    if digitada:
        conferir_valor(valor, "quantidade", "quantidade x preço")
        if taxas < 0:
            raise ErroCampo("taxas", "as taxas não podem ser negativas")
        conferir_valor(taxas, "taxas", "o valor das taxas")
        if operacao == "venda":
            _conferir_venda(con, data, ticker, quantidade, corretora or None)
    if conta_id is not None:
        _preparar_conta(con, conta_id)
    with con if commit else nullcontext():       # operação e saldo da conta: grava os dois ou nenhum
        garantir_ativo(con, ticker, nome, tipo)
        cur = con.execute(
            "INSERT OR IGNORE INTO inv_operacoes (data, ticker, operacao, quantidade, preco, valor, taxas,"
            " corretora, origem, chave, criado_em) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (data, ticker, operacao, quantidade, preco, valor, taxas, corretora or None, origem, chave,
             agora()))
        id_ = cur.lastrowid if cur.rowcount else None
        if id_ and conta_id is not None:
            _movimentar_conta(con, conta_id, data, f"{operacao.capitalize()} de {ticker}",
                              -(valor + taxas) if operacao == "compra" else valor - taxas,
                              "inv_operacao_id", id_)
    return id_


def registrar_provento(con, data: str, ticker: str | None, tipo: str, valor: int,
                       quantidade: float | None = None, corretora: str | None = None,
                       origem: str = "manual", chave: str | None = None,
                       conta_id: int | None = None, commit: bool = True) -> int | None:
    """Grava um provento recebido. Com `conta_id`, o dinheiro entra nessa conta.
    Sem `chave` foi digitado: data e valor são conferidos."""
    criar_tabelas(con)
    if valor <= 0:
        raise ErroCampo("valor", "o valor precisa ser maior que zero")
    if chave is None:
        conferir_valor(valor, "valor", "o valor")
        data = conferir_data(data)
    tipo = normalizar_tipo_provento(tipo)
    if conta_id is not None:
        _preparar_conta(con, conta_id)
    with con if commit else nullcontext():
        if ticker:
            ticker = codigo_do_ativo(con, ticker)
            garantir_ativo(con, ticker)
        cur = con.execute(
            "INSERT OR IGNORE INTO inv_proventos (data, ticker, tipo, valor, quantidade, corretora, origem,"
            " chave, criado_em) VALUES (?,?,?,?,?,?,?,?,?)",
            (data, ticker or None, tipo, valor, quantidade, corretora or None, origem, chave, agora()))
        id_ = cur.lastrowid if cur.rowcount else None
        if id_ and conta_id is not None:
            _movimentar_conta(con, conta_id, data, f"{tipo} de {ticker or 'ativo não informado'}", valor,
                              "inv_provento_id", id_)
    return id_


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


NOMES_CORRETORA = re.compile(r"\b(?:(?P<XP>xp)|(?P<Rico>rico)|(?P<Nu>nu|nuinvest|easynvest)|(?P<Clear>clear)|(?P<BTG>btg)|(?P<Inter>inter))\b")


def corretora_da_lista(texto) -> str:
    """O primeiro nome conhecido em qualquer lugar do texto ("BANCO INTER S/A", "RICO INVESTIMENTOS - GRUPO XP"), ou vazio."""
    m = NOMES_CORRETORA.search(sem_acento(texto))
    return m.lastgroup if m else ""


def dispensar_desdobramento(con, ticker: str, data: str) -> None:
    """Não avisa mais do desdobramento ou grupamento desse ativo nessa data. O que estava suspenso fica desfeito: sem
    isso ele voltaria sozinho quando a dúvida acabasse."""
    criar_tabelas(con)
    con.execute("UPDATE inv_desdobramentos SET situacao = 'desfeito' WHERE ticker = ? AND situacao = 'lancado' AND ? IN (data, data_yahoo)",
                (ticker, data))
    con.execute("INSERT OR IGNORE INTO inv_avisos_dispensados VALUES (?, ?, ?)", (ticker, data, agora()))
    con.commit()


def mostrar_desdobramento(con, ticker: str, datas) -> bool:
    """Desfaz o "Dispensar". `datas`: todas as que o evento já teve."""
    criar_tabelas(con)
    n = sum(con.execute("DELETE FROM inv_avisos_dispensados WHERE ticker = ? AND data = ?", (ticker, d)).rowcount for d in datas)
    con.commit()
    return n > 0


def apagar_operacao(con, id_: int) -> bool:
    """Apaga a operação e devolve o dinheiro à conta, se ela tinha mexido no saldo.
    ValueError se é uma compra e, sem ela, faltariam cotas para uma venda já lançada."""
    from cerebro.investimentos import carteira
    venda = carteira.venda_que_depende(con, id_)
    if venda:
        dia = f"{venda['data'][8:10]}/{venda['data'][5:7]}/{venda['data'][:4]}"
        raise ValueError(f"Não apaguei: a venda nº {venda['id']} de {venda['ticker']}, de {dia}, usa cotas desta "
                         "operação. Apague a venda primeiro.")
    return _apagar(con, "inv_operacoes", "inv_operacao_id", id_)


def apagar_provento(con, id_: int) -> bool:
    return _apagar(con, "inv_proventos", "inv_provento_id", id_)


# ---------------------------------------------------------------- leitura
def operacoes(con, ticker: str | None = None, de: str | None = None, ate: str | None = None) -> list[sqlite3.Row]:
    """Da mais nova para a mais antiga; `de` e `ate` (inclusos) limitam a data."""
    criar_tabelas(con)
    sql = ("SELECT o.*, a.nome, a.tipo FROM inv_operacoes o LEFT JOIN inv_ativos a USING (ticker) "
           "WHERE o.data BETWEEN ? AND ?")
    args = [de or "", ate or "9999-99"]
    if ticker:
        sql += " AND o.ticker = ?"
        args.append(ticker)
    return con.execute(sql + " ORDER BY o.data DESC, o.id DESC", args).fetchall()


def proventos(con) -> list[sqlite3.Row]:
    criar_tabelas(con)
    return con.execute("SELECT * FROM inv_proventos ORDER BY data DESC, id DESC").fetchall()
