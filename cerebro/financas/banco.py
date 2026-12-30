"""Finanças pessoais: contas, categorias, lançamentos e regras de categoria.

Tudo no banco data/pessoal.db (tabelas com prefixo fin_). Valores em CENTAVOS,
sempre POSITIVOS no lançamento; o tipo (receita, despesa, transferência) diz o sinal.
Nunca guardamos senha de banco, número de cartão ou CPF: só o apelido da conta.
"""

from __future__ import annotations

import calendar
import re
import sqlite3
import unicodedata
from contextlib import contextmanager, nullcontext
from datetime import date, datetime
from zoneinfo import ZoneInfo

from comum.dinheiro import limitar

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


DATA_MINIMA, DATA_MAXIMA = "2000-01-01", "2100-12-31"


class ForaDoLimite(ValueError):
    """Data ou quantidade que existe, mas não faz sentido aqui. A mensagem já diz o que fazer."""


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


def no_limite(data: str) -> str:
    """Data ou mês já gravado, trazido para entre 2000 e 2100: sem isso, um ano 9999 derruba as contas de mês."""
    return min(max(data, DATA_MINIMA[:len(data)]), DATA_MAXIMA[:len(data)])


def validar_data(texto: str) -> str:
    """Aceita 'AAAA-MM-DD' ou 'DD/MM/AAAA', de 2000 a 2100; devolve ISO."""
    t = (texto or "").strip()
    if re.fullmatch(r"\d{2}/\d{2}/\d{4}", t):
        t = f"{t[6:10]}-{t[3:5]}-{t[0:2]}"
    data = date.fromisoformat(t).isoformat()
    if data != no_limite(data):
        raise ForaDoLimite("A data precisa estar entre 2000 e 2100. Confira o ano.")
    return data


def validar_mes(texto: str) -> str:
    """Aceita só 'AAAA-MM', de 2000 a 2100."""
    t = (texto or "").strip()
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", t, flags=re.ASCII):
        raise ValueError("Mês inválido: use AAAA-MM.")
    if t != no_limite(t):
        raise ForaDoLimite("O mês precisa estar entre 2000 e 2100. Confira o ano.")
    return t


def dia_no_mes(mes: str, dia: int) -> str:
    """Data do dia naquele mês; dia que não existe (31 em fevereiro) vira o último do mês."""
    a, m = int(mes[:4]), int(mes[5:7])
    return date(a, m, min(max(int(dia), 1), calendar.monthrange(a, m)[1])).isoformat()


# ---------------------------------------------------------------- tabelas
# Colunas criadas depois que o banco já estava em uso: (tabela, coluna, tipo).
COLUNAS_NOVAS = [
    ("fin_contas", "dia_fechamento", "INTEGER"),      # só cartão
    ("fin_contas", "dia_vencimento", "INTEGER"),      # só cartão
    ("fin_contas", "fatura_desde", "TEXT"),           # AAAA-MM: antes disso não existe fatura
    ("fin_lancamentos", "fixa_id", "INTEGER REFERENCES fin_fixas(id) ON DELETE SET NULL"),
    ("fin_lancamentos", "ref_mes", "TEXT"),           # AAAA-MM da parcela, conta fixa ou fatura
    ("fin_dividas", "chave_importacao", "TEXT"),      # linha da planilha de onde a dívida veio
    # juros, para simular a quitação (ver quitacao.py); vazio: a pessoa não informou
    ("fin_dividas", "juros_origem", "TEXT"),          # taxa, emprestado ou banco
    ("fin_dividas", "juros_informado", "INTEGER"),    # centavos emprestados ou vistos no banco
    ("fin_dividas", "juros_data", "TEXT"),            # dia em que viu o valor no banco
    ("fin_dividas", "juros_mes", "REAL"),             # taxa ao mês em fração: 0,0178 = 1,78%
]


def _criar_colunas_novas(con: sqlite3.Connection) -> None:
    for tabela, coluna, tipo in COLUNAS_NOVAS:
        if coluna in {r[1] for r in con.execute(f"PRAGMA table_info({tabela})")}:
            continue
        try:
            con.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}")
        except sqlite3.OperationalError as e:
            # o site e o Telegram podem abrir o banco juntos: o outro criou primeiro
            if "duplicate column" not in str(e):
                raise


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
    CREATE TABLE IF NOT EXISTS fin_fixas (
        id INTEGER PRIMARY KEY,
        descricao TEXT NOT NULL,
        valor INTEGER NOT NULL,
        dia INTEGER NOT NULL,
        conta_id INTEGER REFERENCES fin_contas(id),
        categoria TEXT NOT NULL DEFAULT 'Outros',
        mes_inicio TEXT NOT NULL,
        mes_fim TEXT
    );
    CREATE TABLE IF NOT EXISTS fin_fixas_mes (
        fixa_id INTEGER NOT NULL REFERENCES fin_fixas(id) ON DELETE CASCADE,
        mes TEXT NOT NULL,
        valor INTEGER NOT NULL,
        PRIMARY KEY (fixa_id, mes)
    );
    CREATE TABLE IF NOT EXISTS fin_pagamentos (
        id INTEGER PRIMARY KEY,
        origem TEXT NOT NULL CHECK (origem IN ('parcela', 'fixa', 'fatura')),
        ref_id INTEGER NOT NULL,
        mes TEXT NOT NULL,
        lancamento_id INTEGER NOT NULL REFERENCES fin_lancamentos(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS fin_pagamento_criados (
        pagamento_id INTEGER NOT NULL REFERENCES fin_pagamentos(id) ON DELETE CASCADE,
        lancamento_id INTEGER NOT NULL
    );
    -- Parcelas pagas de uma vez, antes do vencimento: sempre as últimas em aberto. Sem o gasto, a linha some.
    CREATE TABLE IF NOT EXISTS fin_quitacoes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,           -- número não se repete: o "Desfazer" de uma tela velha erraria
        divida_id INTEGER NOT NULL REFERENCES fin_dividas(id) ON DELETE CASCADE,
        lancamento_id INTEGER NOT NULL UNIQUE REFERENCES fin_lancamentos(id) ON DELETE CASCADE,
        parcelas INTEGER NOT NULL,
        faltava INTEGER NOT NULL,                       -- soma cheia dessas parcelas no dia
        criou INTEGER NOT NULL DEFAULT 1                -- 0: o gasto já existia (veio do extrato)
    );
    -- Linhas de extrato já vistas que não cabem em fin_lancamentos.chave_importacao:
    -- a outra ponta de uma transferência, ou (sem lancamento_id) o crédito de um pagamento
    -- no cartão que ainda não tem a saída da conta corrente.
    CREATE TABLE IF NOT EXISTS fin_extrato_visto (
        chave TEXT PRIMARY KEY,
        lancamento_id INTEGER REFERENCES fin_lancamentos(id) ON DELETE CASCADE,
        conta_id INTEGER NOT NULL REFERENCES fin_contas(id),
        data TEXT NOT NULL,
        valor INTEGER NOT NULL
    );
    """)
    _criar_colunas_novas(con)
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS fin_dividas_chave ON fin_dividas(chave_importacao)")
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


def soma(expressao: str, de: str = "") -> str:
    """SQL que soma centavos; com `de`, numa subconsulta. O SUM do SQLite para tudo com erro quando a soma não
    cabe em 64 bits, e um valor absurdo já gravado deixaria a pessoa sem a tela em que ele se apaga."""
    total = f"CAST(TOTAL({expressao}) AS INTEGER)"
    return f"(SELECT {total} {de})" if de else total


@contextmanager
def sessao(caminho=None):
    """`with sessao() as con:` abre, garante as tabelas e fecha no fim."""
    con = abrir(caminho)
    try:
        yield con
    finally:
        con.close()


@contextmanager
def transacao(con):
    """Grava tudo ou nada. Trava antes de ler: dois cliques juntos não pagam duas vezes."""
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")
    with con:
        yield


# ---------------------------------------------------------------- contas
def _ler_conta(r) -> dict:
    c = dict(r)
    return {**c, "fatura_desde": no_limite(c["fatura_desde"])} if c["fatura_desde"] else c


def tem_lancamento_futuro(con) -> bool:
    """O saldo das contas em uso (sem os cartões) já conta algo com data depois de hoje? A tela avisa quando sim."""
    return bool(con.execute("""
        SELECT 1 FROM fin_lancamentos l JOIN fin_contas c
            ON c.id = l.conta_id OR (l.tipo = 'transferencia' AND c.id = l.conta_destino_id)
        WHERE l.data > ? AND c.ativa = 1 AND c.tipo <> 'cartao' LIMIT 1""", (hoje().isoformat(),)).fetchone())


def contas(con, so_ativas: bool = True, ate: str = "9999-12-31") -> list[dict]:
    """Contas com o saldo atual (saldo inicial + lançamentos com data até `ate`)."""
    filtro = "WHERE c.ativa = 1" if so_ativas else ""
    linhas = con.execute(f"""
        SELECT c.*, c.saldo_inicial
            + {soma("CASE WHEN l.tipo = 'receita' THEN l.valor ELSE -l.valor END",
                    "FROM fin_lancamentos l WHERE l.conta_id = c.id AND l.data <= :ate")}
            + {soma("l.valor", "FROM fin_lancamentos l WHERE l.tipo = 'transferencia' AND l.conta_destino_id = c.id "
                    "AND l.data <= :ate")}
            AS saldo
        FROM fin_contas c {filtro} ORDER BY c.id""", {"ate": ate}).fetchall()
    return [_ler_conta(r) for r in linhas]


def saldo_ate_hoje(con, conta_id: int) -> int:
    """O que o banco mostraria agora: sem os lançamentos com data depois de hoje."""
    return next(c["saldo"] for c in contas(con, so_ativas=False, ate=hoje().isoformat()) if c["id"] == conta_id)


def acertar_saldo(con, conta_id: int, informado: int) -> None:
    """Muda o saldo inicial para o saldo de hoje ser o `informado`. Não fecha a transação de quem chamou."""
    inicial = conta(con, conta_id)["saldo_inicial"] + limitar(informado) - saldo_ate_hoje(con, conta_id)
    con.execute("UPDATE fin_contas SET saldo_inicial = ? WHERE id = ?", (limitar(inicial), conta_id))


def conta(con, conta_id: int) -> dict | None:
    r = con.execute("SELECT * FROM fin_contas WHERE id = ?", (conta_id,)).fetchone()
    return _ler_conta(r) if r else None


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
                 ativa: bool = True, dia_fechamento: int | None = None, dia_vencimento: int | None = None,
                 fatura_desde: str | None = None, limpar_fatura: bool = False) -> int:
    """Dias e mês da fatura só valem para cartão. Ao editar, None mantém o que já estava gravado;
    `limpar_fatura` apaga os três, e o cartão deixa de ter fatura."""
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("Dê um nome para a conta.")
    limitar(saldo_inicial)
    if tipo not in TIPOS_CONTA:
        raise ValueError("Tipo de conta inválido.")
    for dia in (dia_fechamento, dia_vencimento):
        if dia is not None and not 1 <= int(dia) <= 31:
            raise ValueError("Dia de fechamento e de vencimento entre 1 e 31.")
    fatura = (dia_fechamento, dia_vencimento, None if fatura_desde is None else validar_mes(fatura_desde))
    if (dia_fechamento or dia_vencimento) and not fatura_desde:
        atual = conta(con, conta_id) if conta_id else None
        if not (atual and atual["fatura_desde"]):
            raise ValueError("Informe o mês da primeira fatura do cartão, para compras antigas não "
                             "aparecerem como atrasadas.")
    if conta_id:
        if limpar_fatura:
            fatura = (None, None, None)
            con.execute("UPDATE fin_contas SET dia_fechamento=NULL, dia_vencimento=NULL, fatura_desde=NULL "
                        "WHERE id=?", (conta_id,))
        con.execute("UPDATE fin_contas SET nome=?, tipo=?, saldo_inicial=?, ativa=?, "
                    "dia_fechamento=COALESCE(?, dia_fechamento), dia_vencimento=COALESCE(?, dia_vencimento), "
                    "fatura_desde=COALESCE(?, fatura_desde) WHERE id=?",
                    (nome, tipo, saldo_inicial, int(ativa), *fatura, conta_id))
    else:
        conta_id = con.execute("INSERT INTO fin_contas (nome, tipo, saldo_inicial, dia_fechamento, "
                               "dia_vencimento, fatura_desde) VALUES (?, ?, ?, ?, ?, ?)",
                               (nome, tipo, saldo_inicial, *fatura)).lastrowid
    con.commit()
    return conta_id


def conta_padrao(con) -> dict:
    """Conta usada quando o lançamento não diz qual: a primeira conta corrente ativa."""
    cs = contas(con)
    if not cs:
        raise ValueError("Nenhuma conta cadastrada.")
    return next((c for c in cs if c["tipo"] == "corrente"), cs[0])


def cartao_por_extenso(nome: str) -> str:
    """'Roxinho' -> 'cartão Roxinho'; 'Cartão Azul' fica como está."""
    return nome if normalizar(nome).startswith("cartao") else f"cartão {nome}"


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
           chave_importacao: str | None = None, commit: bool = True,
           fixa_id: int | None = None, ref_mes: str | None = None) -> int:
    """`ref_mes` (AAAA-MM) diz de qual mês é a parcela, conta fixa ou fatura que este lançamento paga.

    Transferência digitada à mão (site ou Telegram) para um cartão também lança as parcelas da fatura
    que ela quitou. Com `commit=False`, quem chama fecha a transação.
    """
    if tipo not in TIPOS_LANC:
        raise ValueError("Tipo inválido: use receita, despesa ou transferência.")
    valor = limitar(int(valor))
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
    with transacao(con) if commit else nullcontext():
        lid = con.execute(
            "INSERT INTO fin_lancamentos (data, descricao, valor, tipo, categoria, conta_id, "
            "conta_destino_id, divida_id, origem, chave_importacao, fixa_id, ref_mes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (validar_data(data), (descricao or "").strip(), valor, tipo, categoria, conta_id,
             conta_destino_id, divida_id, origem, chave_importacao, fixa_id,
             validar_mes(ref_mes) if ref_mes else None)).lastrowid
        if tipo == "transferencia" and origem in ("manual", "telegram"):
            from cerebro.financas import apagar      # aqui dentro: apagar também importa este módulo
            apagar.registrar_transferencia(con, lid)
    return lid


def lancamento(con, lid: int) -> dict | None:
    r = con.execute("""SELECT l.*, c.nome AS conta, d.nome AS conta_destino FROM fin_lancamentos l
                       JOIN fin_contas c ON c.id = l.conta_id
                       LEFT JOIN fin_contas d ON d.id = l.conta_destino_id WHERE l.id = ?""", (lid,)).fetchone()
    return dict(r) if r else None


def quitacao_do_lancamento(con, lid: int) -> dict | None:
    """A quitação de dívida que este gasto pagou, com o nome da dívida."""
    r = con.execute("SELECT q.*, d.descricao AS divida FROM fin_quitacoes q JOIN fin_dividas d ON d.id = q.divida_id "
                    "WHERE q.lancamento_id = ?", (lid,)).fetchone()
    return dict(r) if r else None


def editar(con, lid: int, data: str, descricao: str, valor: int, tipo: str, conta_id: int,
           categoria: str | None, conta_destino_id: int | None = None) -> None:
    """`ref_mes`, dívida e conta fixa não mudam: a parcela paga continua sendo a mesma.

    Num pagamento de fatura, valor, tipo e contas não podem mudar: as parcelas criadas junto ficariam erradas.
    """
    from cerebro.financas import apagar              # aqui dentro: apagar também importa este módulo
    with transacao(con):
        atual = lancamento(con, lid)
        if not atual:
            raise ValueError("Lançamento não encontrado.")
        if limitar(int(valor)) <= 0:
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
        novo = {"data": validar_data(data), "valor": int(valor), "tipo": tipo, "conta_id": int(conta_id),
                "conta_destino_id": int(conta_destino_id) if conta_destino_id else None}
        mudou = {k for k, v in novo.items() if v != atual[k]}
        pagamentos = apagar.pagamentos_do_lancamento(con, lid)
        if pagamentos and ("tipo" in mudou or (pagamentos[0]["origem"] == "fatura" and mudou - {"data"})):
            raise ValueError("Este lançamento é de um pagamento. Para mudar valor, tipo ou conta, desfaça o "
                             "pagamento primeiro (apague o lançamento) e pague de novo.")
        quitacao = quitacao_do_lancamento(con, lid)
        if quitacao and "tipo" in mudou:
            raise ValueError("Este gasto é a quitação de uma dívida. Para mudar o tipo, desfaça a quitação primeiro.")
        if quitacao and "data" in mudou:
            from cerebro.financas import dividas, quitacao as quitacoes
            quitacoes.conferir_dia(dividas.obter(con, quitacao["divida_id"]), novo["data"])
        if (atual["divida_id"] or quitacao) and "conta_id" in mudou and (conta(con, conta_id) or {}).get("tipo") == "cartao":
            raise ValueError("Uma parcela já paga não pode mudar para um cartão. Escolha uma conta corrente "
                             "ou carteira.")
        con.execute("UPDATE fin_lancamentos SET data=?, descricao=?, valor=?, tipo=?, categoria=?, "
                    "conta_id=?, conta_destino_id=? WHERE id=?",
                    (novo["data"], (descricao or "").strip(), novo["valor"], tipo, categoria,
                     novo["conta_id"], novo["conta_destino_id"], lid))
        if tipo == "transferencia" and mudou and not pagamentos:
            apagar.registrar_transferencia(con, lid)


def _recusar_se_de_investimento(con, lanc: dict) -> None:
    """Dinheiro de compra, venda ou provento só sai junto com a operação, senão a carteira e o saldo discordam."""
    for coluna, tabela, nome, prefixo in (("inv_operacao_id", "inv_operacoes", "da operação", ""),
                                          ("inv_provento_id", "inv_proventos", "do provento", "p")):
        numero = lanc.get(coluna) if lanc["origem"] == "investimento" else None
        if numero and con.execute(f"SELECT 1 FROM {tabela} WHERE id = ?", (numero,)).fetchone():
            raise ValueError(f"Este dinheiro veio {nome} nº {numero} de Investimentos. "
                             f"Para apagar os dois juntos: /desfazerinv {prefixo}{numero}")


def excluir(con, lid: int) -> dict | None:
    """Apaga o lançamento e devolve o que foi apagado (None se não existia).

    Se ele é de um pagamento, desfaz o pagamento inteiro; `pagamento` diz de quê (parcela, fixa, fatura, quitacao).
    A quitação de uma dívida é desfeita pelo próprio banco de dados (`ON DELETE CASCADE`).
    ValueError se é o dinheiro de uma operação de Investimentos.
    """
    from cerebro.financas import apagar              # aqui dentro: apagar também importa este módulo
    with transacao(con):
        atual = lancamento(con, lid)
        if not atual:
            return None
        _recusar_se_de_investimento(con, atual)
        quitacao, pagamentos = quitacao_do_lancamento(con, lid), apagar.pagamentos_do_lancamento(con, lid)
        for p in pagamentos:
            apagar.remover(con, p["id"])
        con.execute("DELETE FROM fin_lancamentos WHERE id = ?", (lid,))
    return {**atual, "pagamento": pagamentos[0]["origem"] if pagamentos else "quitacao" if quitacao else None}


def lancamentos_mes(con, mes: str) -> list[dict]:
    linhas = con.execute("""SELECT l.*, c.nome AS conta, d.nome AS conta_destino FROM fin_lancamentos l
                            JOIN fin_contas c ON c.id = l.conta_id
                            LEFT JOIN fin_contas d ON d.id = l.conta_destino_id
                            WHERE substr(l.data, 1, 7) = ? ORDER BY l.data DESC, l.id DESC""", (mes,))
    return [dict(r) for r in linhas]


def totais_mes(con, mes: str) -> dict:
    r = con.execute(f"""SELECT {soma("CASE WHEN tipo='receita' THEN valor END")} AS receitas,
                              {soma("CASE WHEN tipo='despesa' THEN valor END")} AS despesas
                       FROM fin_lancamentos WHERE substr(data, 1, 7) = ?
                         AND origem <> 'investimento'""", (mes,)).fetchone()
    return {"receitas": r["receitas"], "despesas": r["despesas"], "sobra": r["receitas"] - r["despesas"]}


def por_categoria(con, mes: str) -> list[dict]:
    """Despesas do mês somadas por categoria, da maior para a menor, com % do total."""
    linhas = [dict(r) for r in con.execute(
        f"""SELECT categoria, {soma("valor")} AS total, COUNT(*) AS qtd FROM fin_lancamentos
           WHERE tipo = 'despesa' AND origem <> 'investimento' AND substr(data, 1, 7) = ?
           GROUP BY categoria ORDER BY total DESC""",
        (mes,))]
    total = sum(x["total"] for x in linhas) or 1
    for x in linhas:
        x["pct"] = 100 * x["total"] / total
    return linhas
