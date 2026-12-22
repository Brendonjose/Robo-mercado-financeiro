"""Finanças pessoais: contas, categorias, lançamentos e regras de categoria.

Tudo no banco data/pessoal.db (tabelas com prefixo fin_). Valores em CENTAVOS,
sempre POSITIVOS no lançamento; o tipo (receita, despesa, transferência) diz o sinal.
Nunca guardamos senha de banco, número de cartão ou CPF: só o apelido da conta.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Sao_Paulo")

TIPOS_CONTA = {"corrente": "Conta corrente", "cartao": "Cartão de crédito", "carteira": "Carteira / corretora"}
TIPOS_LANC = {"despesa": "Despesa", "receita": "Receita", "transferencia": "Transferência"}

CONTAS_PADRAO = [("Bradesco", "corrente"), ("Nubank", "corrente"), ("Itaú", "corrente"),
                 ("Rico", "carteira"), ("XP", "carteira"), ("Mercado Pago", "carteira")]

CATEGORIAS_PADRAO = [
    ("Mercado", "despesa"), ("Alimentação fora", "despesa"), ("Transporte", "despesa"),
    ("Moradia", "despesa"), ("Contas da casa", "despesa"), ("Saúde", "despesa"),
    ("Educação", "despesa"), ("Lazer", "despesa"), ("Compras", "despesa"),
    ("Assinaturas", "despesa"), ("Dívidas e parcelas", "despesa"), ("Impostos e taxas", "despesa"),
    ("Salário", "receita"), ("Renda extra", "receita"), ("Rendimentos", "receita"),
    ("Outros", "ambos"),
]

# palavra-chave (sem acento, minúscula) -> categoria. Editável na página de importação.
REGRAS_PADRAO = {
    "Mercado": ["mercado", "supermercado", "atacadao", "assai", "carrefour", "pao de acucar",
                "hortifruti", "sacolao", "atacarejo"],
    "Alimentação fora": ["ifood", "restaurante", "lanchonete", "padaria", "pizza", "burger",
                         "mcdonalds", "lanche", "almoco", "jantar", "cafe"],
    "Transporte": ["uber", "99app", "99 pop", "posto", "combustivel", "gasolina", "shell",
                   "ipiranga", "estacionamento", "pedagio", "sem parar", "onibus", "metro"],
    "Moradia": ["aluguel", "condominio", "iptu"],
    "Contas da casa": ["energia", "luz", "enel", "cemig", "copel", "agua", "sabesp", "internet",
                       "vivo", "claro", "tim", "oi", "gas"],
    "Saúde": ["farmacia", "drogaria", "droga raia", "drogasil", "unimed", "hospital", "clinica",
              "consulta", "dentista", "exame"],
    "Educação": ["escola", "curso", "faculdade", "udemy", "livro", "livraria"],
    "Lazer": ["cinema", "show", "ingresso", "viagem", "hotel", "bar"],
    "Assinaturas": ["netflix", "spotify", "amazon prime", "disney", "youtube", "icloud", "google one"],
    "Compras": ["amazon", "mercado livre", "shopee", "magalu", "americanas", "loja"],
    "Impostos e taxas": ["iof", "tarifa", "anuidade", "darf", "imposto"],
    "Salário": ["salario", "pagamento de salario", "folha"],
    "Rendimentos": ["rendimento", "dividendo", "juros sobre capital"],
}


# ---------------------------------------------------------------- utilidades
def hoje() -> date:
    return datetime.now(FUSO).date()


def mes_atual() -> str:
    return hoje().strftime("%Y-%m")


def normalizar(texto: str) -> str:
    """'Itaú Unibanco' -> 'itau unibanco' (sem acento, minúsculo, espaços simples)."""
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", t.lower()).strip()


def somar_meses(mes: str, n: int) -> str:
    """'2026-12' + 1 -> '2027-01'."""
    a, m = int(mes[:4]), int(mes[5:7])
    total = a * 12 + (m - 1) + n
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def validar_data(texto: str) -> str:
    """Aceita 'AAAA-MM-DD' ou 'DD/MM/AAAA'; devolve ISO."""
    t = (texto or "").strip()
    if re.fullmatch(r"\d{2}/\d{2}/\d{4}", t):
        t = f"{t[6:10]}-{t[3:5]}-{t[0:2]}"
    return date.fromisoformat(t).isoformat()


# ---------------------------------------------------------------- tabelas
def criar_tabelas(con: sqlite3.Connection) -> None:
    con.executescript("""
    CREATE TABLE IF NOT EXISTS fin_contas (
        id INTEGER PRIMARY KEY,
        nome TEXT NOT NULL UNIQUE,
        tipo TEXT NOT NULL DEFAULT 'corrente',
        saldo_inicial INTEGER NOT NULL DEFAULT 0,
        ativa INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS fin_categorias (
        id INTEGER PRIMARY KEY,
        nome TEXT NOT NULL UNIQUE,
        tipo TEXT NOT NULL DEFAULT 'despesa'
    );
    CREATE TABLE IF NOT EXISTS fin_regras (
        id INTEGER PRIMARY KEY,
        palavra TEXT NOT NULL UNIQUE,
        categoria TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS fin_dividas (
        id INTEGER PRIMARY KEY,
        descricao TEXT NOT NULL,
        data_inicio TEXT NOT NULL,
        valor_parcela INTEGER NOT NULL,
        qtd_parcelas INTEGER NOT NULL,
        pagas_inicio INTEGER NOT NULL DEFAULT 0,
        dia_vencimento INTEGER NOT NULL DEFAULT 10,
        conta_id INTEGER REFERENCES fin_contas(id),
        criado_em TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS fin_lancamentos (
        id INTEGER PRIMARY KEY,
        data TEXT NOT NULL,
        descricao TEXT NOT NULL DEFAULT '',
        valor INTEGER NOT NULL CHECK (valor >= 0),
        tipo TEXT NOT NULL CHECK (tipo IN ('receita', 'despesa', 'transferencia')),
        categoria TEXT NOT NULL DEFAULT 'Outros',
        conta_id INTEGER NOT NULL REFERENCES fin_contas(id),
        conta_destino_id INTEGER REFERENCES fin_contas(id),
        divida_id INTEGER REFERENCES fin_dividas(id) ON DELETE SET NULL,
        origem TEXT NOT NULL DEFAULT 'manual',
        chave_importacao TEXT UNIQUE,
        criado_em TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX IF NOT EXISTS fin_lanc_data ON fin_lancamentos(data);
    CREATE INDEX IF NOT EXISTS fin_lanc_divida ON fin_lancamentos(divida_id);
    """)
    if not con.execute("SELECT 1 FROM fin_contas LIMIT 1").fetchone():
        con.executemany("INSERT INTO fin_contas (nome, tipo) VALUES (?, ?)", CONTAS_PADRAO)
    if not con.execute("SELECT 1 FROM fin_categorias LIMIT 1").fetchone():
        con.executemany("INSERT INTO fin_categorias (nome, tipo) VALUES (?, ?)", CATEGORIAS_PADRAO)
    if not con.execute("SELECT 1 FROM fin_regras LIMIT 1").fetchone():
        con.executemany("INSERT OR IGNORE INTO fin_regras (palavra, categoria) VALUES (?, ?)",
                        [(p, c) for c, ps in REGRAS_PADRAO.items() for p in ps])
    con.commit()


def abrir(caminho=None) -> sqlite3.Connection:
    """Conecta no banco pessoal (lendo o caminho padrão NA HORA) e garante as tabelas."""
    from comum import pessoal_db
    con = pessoal_db.conectar(caminho or pessoal_db.CAMINHO_PADRAO)
    criar_tabelas(con)
    return con


@contextmanager
def sessao(caminho=None):
    """`with sessao() as con:` abre, garante as tabelas e fecha no fim."""
    con = abrir(caminho)
    try:
        yield con
    finally:
        con.close()


# ---------------------------------------------------------------- contas
def contas(con, so_ativas: bool = True) -> list[dict]:
    """Contas com o saldo atual (saldo inicial + lançamentos)."""
    filtro = "WHERE c.ativa = 1" if so_ativas else ""
    linhas = con.execute(f"""
        SELECT c.*, c.saldo_inicial
            + COALESCE((SELECT SUM(CASE WHEN l.tipo = 'receita' THEN l.valor ELSE -l.valor END)
                        FROM fin_lancamentos l WHERE l.conta_id = c.id), 0)
            + COALESCE((SELECT SUM(l.valor) FROM fin_lancamentos l
                        WHERE l.tipo = 'transferencia' AND l.conta_destino_id = c.id), 0) AS saldo
        FROM fin_contas c {filtro} ORDER BY c.id""").fetchall()
    return [dict(r) for r in linhas]


def conta(con, conta_id: int) -> dict | None:
    r = con.execute("SELECT * FROM fin_contas WHERE id = ?", (conta_id,)).fetchone()
    return dict(r) if r else None


def achar_conta(con, texto: str) -> dict | None:
    """Acha a conta pelo nome digitado ('itau', 'mercado pago', 'nu')."""
    alvo = normalizar(texto)
    if not alvo:
        return None
    todas = contas(con)
    for c in todas:
        if normalizar(c["nome"]) == alvo:
            return c
    for c in todas:
        if normalizar(c["nome"]).startswith(alvo) and len(alvo) >= 2:
            return c
    return None


def salvar_conta(con, nome: str, tipo: str, saldo_inicial: int, conta_id: int | None = None,
                 ativa: bool = True) -> int:
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("Dê um nome para a conta.")
    if tipo not in TIPOS_CONTA:
        raise ValueError("Tipo de conta inválido.")
    if conta_id:
        con.execute("UPDATE fin_contas SET nome=?, tipo=?, saldo_inicial=?, ativa=? WHERE id=?",
                    (nome, tipo, saldo_inicial, int(ativa), conta_id))
    else:
        conta_id = con.execute("INSERT INTO fin_contas (nome, tipo, saldo_inicial) VALUES (?, ?, ?)",
                               (nome, tipo, saldo_inicial)).lastrowid
    con.commit()
    return conta_id


def conta_padrao(con) -> dict:
    """Conta usada quando o lançamento não diz qual: a primeira conta corrente ativa."""
    cs = contas(con)
    if not cs:
        raise ValueError("Nenhuma conta cadastrada.")
    return next((c for c in cs if c["tipo"] == "corrente"), cs[0])


# ---------------------------------------------------------------- categorias e regras
def categorias(con, tipo: str | None = None) -> list[str]:
    if tipo in ("despesa", "receita"):
        q = con.execute("SELECT nome FROM fin_categorias WHERE tipo IN (?, 'ambos') ORDER BY id", (tipo,))
    else:
        q = con.execute("SELECT nome FROM fin_categorias ORDER BY id")
    return [r["nome"] for r in q]


def regras(con) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM fin_regras ORDER BY categoria, palavra")]


def salvar_regra(con, palavra: str, categoria: str) -> None:
    p = normalizar(palavra)
    if not p:
        raise ValueError("Escreva a palavra-chave.")
    if categoria not in categorias(con):
        raise ValueError("Categoria inexistente.")
    con.execute("INSERT INTO fin_regras (palavra, categoria) VALUES (?, ?) "
                "ON CONFLICT(palavra) DO UPDATE SET categoria = excluded.categoria", (p, categoria))
    con.commit()


def excluir_regra(con, regra_id: int) -> None:
    con.execute("DELETE FROM fin_regras WHERE id = ?", (regra_id,))
    con.commit()


def categorizar(con, descricao: str, tipo: str = "despesa") -> str:
    """Categoria pela palavra-chave que aparece na descrição (a mais longa ganha); senão 'Outros'."""
    texto = f" {re.sub(r'[^a-z0-9]+', ' ', normalizar(descricao))} "
    validas = set(categorias(con, tipo))
    # o próprio nome da categoria também vale ("mercado", "saude")
    candidatos = [(normalizar(c), c) for c in validas] + \
                 [(r["palavra"], r["categoria"]) for r in regras(con) if r["categoria"] in validas]
    melhor = None
    for palavra, cat in candidatos:
        if f" {palavra} " in texto and (melhor is None or len(palavra) > len(melhor[0])):
            melhor = (palavra, cat)
    return melhor[1] if melhor else "Outros"


# ---------------------------------------------------------------- lançamentos
def lancar(con, data: str, descricao: str, valor: int, tipo: str, conta_id: int,
           categoria: str | None = None, conta_destino_id: int | None = None,
           divida_id: int | None = None, origem: str = "manual",
           chave_importacao: str | None = None, commit: bool = True) -> int:
    if tipo not in TIPOS_LANC:
        raise ValueError("Tipo inválido: use receita, despesa ou transferência.")
    valor = int(valor)
    if valor <= 0:
        raise ValueError("O valor precisa ser maior que zero.")
    if not conta(con, conta_id):
        raise ValueError("Conta inexistente.")
    if tipo == "transferencia":
        if not conta_destino_id or int(conta_destino_id) == int(conta_id):
            raise ValueError("Na transferência escolha uma conta de destino diferente da origem.")
        categoria = "Transferência"
    else:
        conta_destino_id = None
        categoria = categoria or categorizar(con, descricao, tipo)
    lid = con.execute(
        "INSERT INTO fin_lancamentos (data, descricao, valor, tipo, categoria, conta_id, "
        "conta_destino_id, divida_id, origem, chave_importacao) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (validar_data(data), (descricao or "").strip(), valor, tipo, categoria, conta_id,
         conta_destino_id, divida_id, origem, chave_importacao)).lastrowid
    if commit:
        con.commit()
    return lid


def lancamento(con, lid: int) -> dict | None:
    r = con.execute("""SELECT l.*, c.nome AS conta, d.nome AS conta_destino FROM fin_lancamentos l
                       JOIN fin_contas c ON c.id = l.conta_id
                       LEFT JOIN fin_contas d ON d.id = l.conta_destino_id WHERE l.id = ?""", (lid,)).fetchone()
    return dict(r) if r else None


def editar(con, lid: int, data: str, descricao: str, valor: int, tipo: str, conta_id: int,
           categoria: str | None, conta_destino_id: int | None = None) -> None:
    atual = lancamento(con, lid)
    if not atual:
        raise ValueError("Lançamento não encontrado.")
    if int(valor) <= 0:
        raise ValueError("O valor precisa ser maior que zero.")
    if tipo not in TIPOS_LANC:
        raise ValueError("Tipo inválido.")
    if tipo == "transferencia":
        if not conta_destino_id or int(conta_destino_id) == int(conta_id):
            raise ValueError("Na transferência escolha uma conta de destino diferente da origem.")
        categoria = "Transferência"
    else:
        conta_destino_id = None
        categoria = categoria or categorizar(con, descricao, tipo)
    con.execute("UPDATE fin_lancamentos SET data=?, descricao=?, valor=?, tipo=?, categoria=?, "
                "conta_id=?, conta_destino_id=? WHERE id=?",
                (validar_data(data), (descricao or "").strip(), int(valor), tipo, categoria,
                 conta_id, conta_destino_id, lid))
    con.commit()


def excluir(con, lid: int) -> dict | None:
    """Apaga o lançamento e devolve o que foi apagado (None se não existia)."""
    atual = lancamento(con, lid)
    if atual:
        con.execute("DELETE FROM fin_lancamentos WHERE id = ?", (lid,))
        con.commit()
    return atual


def lancamentos_mes(con, mes: str) -> list[dict]:
    linhas = con.execute("""SELECT l.*, c.nome AS conta, d.nome AS conta_destino FROM fin_lancamentos l
                            JOIN fin_contas c ON c.id = l.conta_id
                            LEFT JOIN fin_contas d ON d.id = l.conta_destino_id
                            WHERE substr(l.data, 1, 7) = ? ORDER BY l.data DESC, l.id DESC""", (mes,))
    return [dict(r) for r in linhas]


def totais_mes(con, mes: str) -> dict:
    r = con.execute("""SELECT COALESCE(SUM(CASE WHEN tipo='receita' THEN valor END), 0) AS receitas,
                              COALESCE(SUM(CASE WHEN tipo='despesa' THEN valor END), 0) AS despesas
                       FROM fin_lancamentos WHERE substr(data, 1, 7) = ?
                         AND origem <> 'investimento'""", (mes,)).fetchone()
    return {"receitas": r["receitas"], "despesas": r["despesas"], "sobra": r["receitas"] - r["despesas"]}


def por_categoria(con, mes: str) -> list[dict]:
    """Despesas do mês somadas por categoria, da maior para a menor, com % do total."""
    linhas = [dict(r) for r in con.execute(
        """SELECT categoria, SUM(valor) AS total, COUNT(*) AS qtd FROM fin_lancamentos
           WHERE tipo = 'despesa' AND origem <> 'investimento' AND substr(data, 1, 7) = ?
           GROUP BY categoria ORDER BY total DESC""",
        (mes,))]
    soma = sum(x["total"] for x in linhas) or 1
    for x in linhas:
        x["pct"] = 100 * x["total"] / soma
    return linhas
