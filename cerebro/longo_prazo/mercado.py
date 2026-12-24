"""Banco dos dados públicos de mercado do robô de longo prazo: data/longo_prazo.db.

Só dado público (CVM, B3). As escolhas do Brendon ficam em data/pessoal.db.
Valores em reais; datas em texto ISO (AAAA-MM-DD). NULL = sem dado.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path

from comum import config, pessoal_db
from comum.config import RAIZ
from comum.estado import FUSO

CAMINHO_PADRAO = RAIZ / "data" / "longo_prazo.db"

PERIODOS = ("dias_fora_da_lista", "dias_sem_repetir", "dias_guardar_selos", "dias_fonte_fora", "dias_fato_novo",
            "dias_selo_novo", "pregoes_sem_preco")
DIAS_DE_HISTORIA = 60           # de selos, que os avisos olham para achar o que mudou

TABELAS = """
CREATE TABLE IF NOT EXISTS lp_empresas (
    cnpj TEXT PRIMARY KEY, nome TEXT, setor TEXT,
    tipo TEXT NOT NULL,                 -- comum | financeira | fii
    recuperacao_judicial INTEGER);      -- 1 também em recuperação extrajudicial, falência ou liquidação
                                        -- (judicial ou não); 0 nas demais; NULL = não informado
CREATE TABLE IF NOT EXISTS lp_codigos (
    ticker TEXT PRIMARY KEY, cnpj TEXT NOT NULL,
    acoes_por_papel INTEGER);           -- 1; na unit, a soma; NULL se ilegível ou exceção (cvm.UNITS_SEM_CONTA)
CREATE TABLE IF NOT EXISTS lp_balancos (
    cnpj TEXT, fim TEXT, meses INTEGER,
    versao INTEGER NOT NULL,            -- 0 = veio como "ano anterior" de outro documento
    lucro REAL, patrimonio REAL,        -- parte do controlador; tudo NULL se a escala for duvidosa
    ebit REAL,
    depreciacao REAL,                   -- como na CVM: negativa
    divida_bruta REAL, caixa REAL, receita REAL,
    PRIMARY KEY (cnpj, fim, meses));
CREATE TABLE IF NOT EXISTS lp_acoes (
    cnpj TEXT, fim TEXT,
    quantidade REAL,                    -- sem as da tesouraria; NULL se a escala for duvidosa
    PRIMARY KEY (cnpj, fim));
-- Cada balanço como a empresa entregou. lp_balancos e lp_acoes são refeitas a partir daqui (coleta/cvm.py):
-- assim o resultado não depende da ordem em que os arquivos chegam.
CREATE TABLE IF NOT EXISTS lp_documentos (
    cnpj TEXT, data TEXT, tipo TEXT,    -- dfp | itr
    versao INTEGER NOT NULL,
    em_unidades INTEGER NOT NULL,       -- escala declarada: 1 = UNIDADE, 0 = MIL
    acoes_informadas REAL,
    acoes_pelo_lucro TEXT NOT NULL,     -- JSON: lucro ÷ lucro por ação de cada período
    periodos TEXT NOT NULL,             -- JSON: [fim, meses, é do próprio período, os 7 valores]
    PRIMARY KEY (cnpj, data, tipo));
CREATE TABLE IF NOT EXISTS lp_cadastro_origem (
    chave TEXT PRIMARY KEY,             -- cnpj da empresa ou código do papel
    origem TEXT NOT NULL);              -- data e versão do cadastro lido: o mais velho não apaga o novo
CREATE TABLE IF NOT EXISTS lp_fii_mes (
    cnpj TEXT, mes TEXT,                -- AAAA-MM
    isin TEXT, vp_cota REAL, cotas REAL, segmento TEXT,
    PRIMARY KEY (cnpj, mes));
CREATE TABLE IF NOT EXISTS lp_fatos (
    protocolo TEXT PRIMARY KEY, cnpj TEXT, data TEXT, assunto TEXT, link TEXT,
    resumo TEXT, peso TEXT);            -- os dois últimos são da IA
CREATE INDEX IF NOT EXISTS lp_fatos_empresa ON lp_fatos (cnpj, data);
CREATE TABLE IF NOT EXISTS lp_fontes (
    fonte TEXT PRIMARY KEY, ultima_ok TEXT, dados_ate TEXT,
    falhas_seguidas INTEGER NOT NULL DEFAULT 0, erro TEXT, ultima_falha TEXT);
CREATE TABLE IF NOT EXISTS lp_arquivos (
    url TEXT PRIMARY KEY,               -- arquivo da CVM que já entrou no banco
    marca TEXT NOT NULL,                -- versão informada pelo site; '' = o site não informou
    leitura INTEGER NOT NULL,           -- rotina.VERSAO_LEITURA de quando foi lido
    baixado_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lp_selos (
    data TEXT, ticker TEXT,
    nome TEXT, tipo TEXT, setor TEXT,   -- como estavam no dia
    nivel TEXT NOT NULL, nota REAL,
    itens TEXT NOT NULL, alertas TEXT NOT NULL, indicadores TEXT NOT NULL,  -- JSON
    PRIMARY KEY (data, ticker));
CREATE INDEX IF NOT EXISTS lp_selos_papel ON lp_selos (ticker, data);
CREATE TABLE IF NOT EXISTS lp_ia_uso (  -- um pedido à IA por linha; custo em dólares
    id INTEGER PRIMARY KEY, quando TEXT NOT NULL,
    mes TEXT NOT NULL,                  -- AAAA-MM
    assunto TEXT NOT NULL,              -- fato:protocolo | empresa:código | carteira
    lidos INTEGER NOT NULL, escritos INTEGER NOT NULL,      -- tokens; o pior caso enquanto não há resposta
    custo REAL NOT NULL);
CREATE TABLE IF NOT EXISTS lp_ia_textos (
    chave TEXT PRIMARY KEY,             -- como o assunto
    texto TEXT NOT NULL,                -- JSON; '' = foi pedido e não serviu
    dados_hash TEXT NOT NULL,           -- dos dados enviados: o texto só é refeito se eles mudarem
    criado_em TEXT NOT NULL,
    selo TEXT);                         -- nível que o texto da empresa explica
CREATE TABLE IF NOT EXISTS lp_ia_tentativas (       -- fatos que falharam; saem daqui quando dão certo
    protocolo TEXT PRIMARY KEY,
    ultima TEXT NOT NULL,               -- dia da última tentativa
    noites INTEGER NOT NULL DEFAULT 0,  -- ruins por culpa do próprio fato, neste ciclo
    ciclos INTEGER NOT NULL DEFAULT 0,
    contada TEXT, volta TEXT,           -- dia da última noite contada; dia em que pode tentar de novo
    documento TEXT);                    -- JSON do texto já lido do PDF, para não baixar de novo
CREATE TABLE IF NOT EXISTS lp_ia_estado (
    chave TEXT PRIMARY KEY,             -- problema | limite | aviso_limite | aviso_acesso
    valor TEXT NOT NULL,                -- chave_invalida ou sem_credito; nos outros, o mês (AAAA-MM)
    quando TEXT NOT NULL);
"""


def conectar(caminho: Path | str | None = None) -> sqlite3.Connection:
    con = pessoal_db.conectar(caminho or CAMINHO_PADRAO)
    con.executescript(TABELAS)
    return con


def carregar_periodos(pasta: Path | None = None) -> dict[str, int]:
    """Seção `rotina` de config/longo_prazo.yaml: prazos para guardar, mostrar e avisar."""
    periodos = config._ler_yaml(pasta or config.PASTA_CONFIG, "longo_prazo.yaml").get("rotina")
    periodos = periodos if isinstance(periodos, dict) else {}
    ruins = [c for c in PERIODOS if type(periodos.get(c)) is not int or periodos[c] <= 0]
    if ruins:
        raise config.ErroConfiguracao(
            f"longo_prazo.yaml: em rotina, precisa ser número inteiro maior que zero: {', '.join(ruins)}")
    if periodos["dias_guardar_selos"] < DIAS_DE_HISTORIA:
        raise config.ErroConfiguracao(
            f"longo_prazo.yaml: em rotina, dias_guardar_selos precisa ser no mínimo {DIAS_DE_HISTORIA}")
    return periodos


# ---------- estado das fontes ----------

def fonte_ok(con: sqlite3.Connection, fonte: str, dados_ate: str) -> None:
    agora = datetime.now(FUSO).isoformat(timespec="seconds")
    with con:
        con.execute(
            "INSERT INTO lp_fontes (fonte, ultima_ok, dados_ate) VALUES (?, ?, ?) "
            "ON CONFLICT(fonte) DO UPDATE SET ultima_ok=excluded.ultima_ok, dados_ate=excluded.dados_ate, "
            "falhas_seguidas=0, erro=NULL, ultima_falha=NULL", (fonte, agora, dados_ate))


def fonte_falhou(con: sqlite3.Connection, fonte: str, erro: str, hoje: date | None = None) -> int:
    """Anota a falha e devolve quantos dias seguidos a fonte falhou (conta uma por dia)."""
    dia = (hoje or datetime.now(FUSO).date()).isoformat()
    with con:
        con.execute(
            "INSERT INTO lp_fontes (fonte, falhas_seguidas, erro, ultima_falha) VALUES (?, 1, ?, ?) "
            "ON CONFLICT(fonte) DO UPDATE SET erro=excluded.erro, ultima_falha=excluded.ultima_falha, "
            "falhas_seguidas=falhas_seguidas + (lp_fontes.ultima_falha IS NOT excluded.ultima_falha)",
            (fonte, erro, dia))
    return con.execute("SELECT falhas_seguidas FROM lp_fontes WHERE fonte=?", (fonte,)).fetchone()[0]


def fontes(con: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    return {r["fonte"]: r for r in con.execute("SELECT * FROM lp_fontes")}
