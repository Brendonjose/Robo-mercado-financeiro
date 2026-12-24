"""Dividendos por papel, juntando o Yahoo e a lista oficial da B3. Nenhuma das duas é completa sozinha.

O perigo é contar duas vezes, porque cada fonte fala do seu jeito:
- a B3 dá o último dia com direito e o valor da época; o Yahoo, o primeiro dia sem direito e o valor na
  quantidade de hoje, com os pagamentos do mesmo dia somados;
- por isso o valor da B3 é levado ao pregão seguinte e à quantidade de hoje antes de comparar.
Se o Yahoo somou só parte das parcelas do dia, vale a lista da B3, que é a oficial. Nas outras diferenças fica o
menor: melhor um selo exigente do que um preço justo inflado.
Devolução de capital não é dividendo: a linha fica marcada, fora da conta.
A resposta de cada fonte fica guardada: se uma cai, a outra é juntada com o que já se tinha dela.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import combinations

from cerebro.coleta import b3_dividendos
from cerebro.coleta.b3_dividendos import Anuncio
from comum.calendario import tem_pregao

log = logging.getLogger("longo_prazo.dividendos")

ANOS_FECHADOS = 5               # de dividendos, além do ano atual
FALHAS_SEGUIDAS_MAX = 10
DIAS_ENTRE_BUSCAS = 7           # na B3, para quem não está na carteira nem na lista do mês
NOITES_POR_SEMANA = 5
MESMO_VALOR = 0.02              # diferença até 2% é arredondamento
PARTE_DAS_PARCELAS = 0.01       # idem, para reconhecer que o Yahoo somou só parte das parcelas
DIAS_PERTO = 5                  # datas a até tantos dias: o mesmo pagamento, com feriado ou erro de data no meio
DIAS_LONGE = 45                 # idem, mas só se o valor for o mesmo e não se repetir em outro pagamento
CLASSES = {"3": "ON", "4": "PN", "5": "PNA", "6": "PNB", "7": "PNC", "8": "PND", "11": "UNT"}

TABELAS = """
CREATE TABLE IF NOT EXISTS lp_dividendos (
    ticker TEXT, data TEXT,             -- primeiro dia sem direito
    valor REAL,                         -- o que conta como dividendo, por papel, na quantidade de hoje
    PRIMARY KEY (ticker, data));
CREATE TABLE IF NOT EXISTS lp_dividendos_b3 (
    raiz TEXT, classe TEXT,             -- 4 letras do código; ON, PN, PNA, UNT...
    data_com TEXT,                      -- último dia com direito
    parcelas TEXT NOT NULL,             -- JSON: [valor anunciado, sem descontar desdobramento; se devolve capital]
    tinha_preco INTEGER NOT NULL,       -- 0 = o papel ainda não era negociado
    PRIMARY KEY (raiz, classe, data_com));
CREATE TABLE IF NOT EXISTS lp_b3_empresas (
    raiz TEXT PRIMARY KEY, nome TEXT NOT NULL,      -- nome de pregão
    ultima_ok TEXT NOT NULL);
"""
COLUNAS_NOVAS = {               # de lp_dividendos, que o servidor já tem
    "fonte": "TEXT",            # yahoo | b3 | ambas; NULL = de antes da B3 (é do Yahoo)
    "valor_yahoo": "REAL", "valor_b3": "REAL",      # o total de cada fonte, na quantidade de hoje
    "capital": "REAL"}          # devolução de capital do dia, que não está em `valor`


def criar_tabelas(con: sqlite3.Connection) -> None:
    con.executescript(TABELAS)
    existem = {r[1] for r in con.execute("PRAGMA table_info(lp_dividendos)")}
    for coluna, tipo in COLUNAS_NOVAS.items():
        if coluna in existem:
            continue
        try:
            con.execute(f"ALTER TABLE lp_dividendos ADD COLUMN {coluna} {tipo}")
        except sqlite3.OperationalError as e:
            # o site e a rotina podem abrir o banco juntos: o outro criou primeiro
            if "duplicate column" not in str(e):
                raise


# ---------- junção ----------

@dataclass(frozen=True)
class Pagamento:
    data: str
    valor: float
    fonte: str
    valor_yahoo: float | None
    valor_b3: float | None
    capital: float | None = None
    na_duvida: bool = False     # os valores não batem e ficou o menor


def _iguais(a: float, b: float, tolerancia: float = MESMO_VALOR) -> bool:
    return abs(a - b) <= tolerancia * max(a, b)


def _total(anuncio: Anuncio, devolucao: bool | None = None) -> float:
    return sum(v for v, d in anuncio.parcelas if devolucao is None or d == devolucao)


def _somou_so_parte(yahoo: float, anuncio: Anuncio) -> bool:
    """O valor do Yahoo é a soma de algumas das parcelas da B3, mas não de todas."""
    valores = [v for v, _ in anuncio.parcelas]
    somas = {round(sum(c), 9) for n in range(1, len(valores)) for c in combinations(valores, n)}
    return any(_iguais(yahoo, s, PARTE_DAS_PARCELAS) for s in somas)


def _que_conta(yahoo: float, anuncio: Anuncio) -> tuple[float, bool]:
    """(dividendo do dia, se ficou o menor por dúvida), do que as duas fontes dizem do mesmo dia."""
    dividendo, total = _total(anuncio, devolucao=False), _total(anuncio)
    if dividendo and _iguais(yahoo, dividendo):
        return yahoo, False
    if _iguais(yahoo, total) or _somou_so_parte(yahoo, anuncio):
        return dividendo, False
    if not dividendo:           # a B3 só tem a devolução, e o valor é outro: o dividendo é só do Yahoo
        return yahoo, False
    return min(yahoo, dividendo), True


def _distancia(a: str, b: str) -> int:
    return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)


def _parear(yahoo: dict[str, float], anuncios: dict[str, Anuncio]) -> dict[str, str]:
    """{data no Yahoo: data na B3} dos pagamentos que são o mesmo. Primeiro a data igual, depois a mais perto."""
    b3 = {d: _total(a) for d, a in anuncios.items()}
    pares = {d: d for d in yahoo if d in b3}

    def casar(serve, dias_max: int) -> None:
        candidatos = sorted((_distancia(y, b), y, b) for y in yahoo if y not in pares
                            for b in b3 if b not in pares.values() and _distancia(y, b) <= dias_max)
        for _, y, b in candidatos:
            if y not in pares and b not in pares.values() and serve(y, b):
                pares[y] = b

    def valor_unico(y: str, b: str) -> bool:
        outros = [v for d, v in yahoo.items() if d != y] + [v for d, v in b3.items() if d != b]
        return _iguais(yahoo[y], b3[b]) and not any(_iguais(v, b3[b]) for v in outros)

    def nao_e_so_devolucao(y: str, b: str) -> bool:
        return _total(anuncios[b], devolucao=False) > 0 or _iguais(yahoo[y], b3[b])

    casar(nao_e_so_devolucao, DIAS_PERTO)
    casar(valor_unico, DIAS_LONGE)
    return pares


def juntar(yahoo: dict[str, float], b3: dict[str, Anuncio]) -> list[Pagamento]:
    """Cada pagamento uma vez só. As duas entradas por data sem direito e na quantidade de hoje.

    Só na B3 e de antes de o papel ser negociado: fica de fora (era de outros donos, ou a data está errada)."""
    pares = _parear(yahoo, b3)
    saida = []
    for dia, valor in yahoo.items():
        if dia not in pares:
            saida.append(Pagamento(dia, valor, "yahoo", valor, None))
            continue
        anuncio = b3[pares[dia]]
        certo, na_duvida = _que_conta(valor, anuncio)
        saida.append(Pagamento(dia, certo, "ambas", valor, _total(anuncio), _total(anuncio, True) or None, na_duvida))
    saida += [Pagamento(dia, _total(a, False), "b3", None, _total(a), _total(a, True) or None) for dia, a in b3.items()
              if dia not in pares.values() and a.tinha_preco]
    return sorted(saida, key=lambda p: p.data)


# ---------- leitura e gravação ----------

def _pregao_seguinte(dia: date) -> date:
    """A B3 não abre no último dia útil do ano, mesmo quando ele não é 31/12."""
    def fechada(d: date) -> bool:
        fim = date(d.year, 12, 31)
        return not tem_pregao(d) or d == fim - timedelta(days=max(0, fim.weekday() - 4))
    dia += timedelta(days=1)
    while fechada(dia):
        dia += timedelta(days=1)
    return dia


def inicio(hoje: date) -> str:
    return f"{hoje.year - ANOS_FECHADOS}-01-01"


def _da_b3(con: sqlite3.Connection, ticker: str, hoje: date) -> dict[str, Anuncio]:
    """{data sem direito: anúncio, com os valores na quantidade de hoje}. O que ainda dá direito não entra."""
    desdobramentos = con.execute("SELECT data, fator FROM lp_desdobramentos WHERE ticker = ?", (ticker,)).fetchall()
    pagos: dict[str, Anuncio] = {}
    for data_com, parcelas, tinha_preco in con.execute(
            "SELECT data_com, parcelas, tinha_preco FROM lp_dividendos_b3 WHERE raiz = ? AND classe = ?",
            (ticker[:4], CLASSES.get(ticker[4:]))):
        dia = _pregao_seguinte(date.fromisoformat(data_com)).isoformat()
        if not inicio(hoje) <= dia <= hoje.isoformat():
            continue
        fator = math.prod(f for quando, f in desdobramentos if quando > data_com)
        antes = pagos.get(dia, Anuncio((), False))
        pagos[dia] = Anuncio((*antes.parcelas, *((v / fator, bool(d)) for v, d in json.loads(parcelas))),
                             antes.tinha_preco or bool(tinha_preco))
    return pagos


def gravar(con: sqlite3.Connection, ticker: str, hoje: date, yahoo: dict[str, float] | None = None) -> None:
    """Refaz lp_dividendos do papel: o Yahoo (sem `yahoo`, o que já estava guardado) com a B3 guardada.

    Usa os desdobramentos já gravados. Quem chama abre a transação."""
    antes = {r["data"]: r for r in con.execute("SELECT * FROM lp_dividendos WHERE ticker = ?", (ticker,))}
    if yahoo is None:
        yahoo = {d: r["valor_yahoo"] if r["fonte"] else r["valor"] for d, r in antes.items() if r["fonte"] != "b3"}
    pagos = juntar(yahoo, _da_b3(con, ticker, hoje))
    con.execute("DELETE FROM lp_dividendos WHERE ticker = ?", (ticker,))
    con.executemany("INSERT INTO lp_dividendos (ticker, data, valor, fonte, valor_yahoo, valor_b3, capital) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [(ticker, p.data, p.valor, p.fonte, p.valor_yahoo, p.valor_b3, p.capital) for p in pagos])
    for p in pagos:
        if not p.na_duvida:
            continue
        r = antes.get(p.data)
        if r is None or (r["valor_yahoo"], r["valor_b3"]) != (p.valor_yahoo, p.valor_b3):      # avisa uma vez só
            log.warning("%s em %s: %.6f no Yahoo e %.6f na B3; fica o menor", ticker, p.data, p.valor_yahoo, p.valor_b3)


# ---------- busca na B3 ----------

def _guardar(con: sqlite3.Connection, raiz: str, nome: str, pagos: b3_dividendos.Pagamentos, desde: str,
             hoje: date) -> None:
    """Troca a lista da empresa e refaz os papéis dela. Lista que perdeu uma classe inteira é suspeita: não troca."""
    antes = {r[0] for r in con.execute("SELECT DISTINCT classe FROM lp_dividendos_b3 WHERE raiz = ? AND data_com >= ?",
                                       (raiz, desde))}
    if sumiram := antes - {classe for classe, _ in pagos}:
        raise b3_dividendos.ErroB3(f"sumiram os pagamentos de {', '.join(sorted(sumiram))}")
    with con:
        con.execute("DELETE FROM lp_dividendos_b3 WHERE raiz = ?", (raiz,))
        con.executemany("INSERT INTO lp_dividendos_b3 VALUES (?, ?, ?, ?, ?)",
                        [(raiz, classe, dia, json.dumps(a.parcelas), a.tinha_preco) for (classe, dia), a in pagos.items()])
        con.execute("INSERT OR REPLACE INTO lp_b3_empresas VALUES (?, ?, ?)", (raiz, nome, hoje.isoformat()))
        # sem resposta do Yahoo não se sabe se desdobrou: o papel espera, com a lista já guardada
        for (ticker,) in con.execute("SELECT ticker FROM lp_dividendos_busca WHERE substr(ticker, 1, 4) = ?",
                                     (raiz,)).fetchall():
            if ticker[4:] in CLASSES:
                gravar(con, ticker, hoje)


def _da_vez(feitas: dict[str, str], raizes: Collection[str], prioritarias: Collection[str], hoje: date) -> list[str]:
    """Empresas a pedir hoje: as prioritárias, as que nunca vieram e as mais atrasadas das outras, um quinto por noite."""
    limite = (hoje - timedelta(days=DIAS_ENTRE_BUSCAS)).isoformat()
    todo_dia = sorted(r for r in prioritarias if feitas.get(r) != hoje.isoformat())
    outras = [r for r in raizes if r not in prioritarias]
    novas = sorted(r for r in outras if r not in feitas)
    velhas = sorted((r for r in outras if r in feitas and feitas[r] <= limite), key=lambda r: (feitas[r], r))
    return todo_dia + novas + velhas[:math.ceil(len(outras) / NOITES_POR_SEMANA)]


def atualizar_da_b3(con: sqlite3.Connection, tickers: Iterable[str], prioritarios: Collection[str], hoje: date,
                    baixar: b3_dividendos.Baixar = b3_dividendos.baixar, pausa: float = b3_dividendos.PAUSA) -> int:
    """Pede à B3 as empresas da vez e junta com o Yahoo. Devolve quantas responderam.

    RuntimeError com 10 falhas seguidas ou se nenhuma respondeu; o que já estava guardado fica."""
    raizes = {t[:4] for t in tickers if t[4:] in CLASSES}
    prioritarias = raizes & {t[:4] for t in prioritarios if t[4:] in CLASSES}
    empresas = {r["raiz"]: r for r in con.execute("SELECT * FROM lp_b3_empresas")}
    da_vez = _da_vez({r: e["ultima_ok"] for r, e in empresas.items()}, raizes, prioritarias, hoje)
    desde = (date.fromisoformat(inicio(hoje)) - timedelta(days=10)).isoformat()     # a data-com vem antes
    ok, seguidas = 0, 0
    for raiz in da_vez:
        try:
            nome = empresas[raiz]["nome"] if raiz in empresas else None
            _guardar(con, raiz, *b3_dividendos.buscar(raiz, nome, desde, baixar, pausa), desde, hoje)
            ok, seguidas = ok + 1, 0
        except Exception as e:          # rede, formato e banco: uma empresa não impede as outras
            log.warning("Dividendos de %s na B3 falharam: %s", raiz, e)
            seguidas += 1
            if seguidas == FALHAS_SEGUIDAS_MAX:
                raise RuntimeError(f"{seguidas} falhas seguidas, busca interrompida; última: {e}") from e
    if da_vez and not ok:
        raise RuntimeError(f"nenhuma das {len(da_vez)} empresas respondeu")
    log.info("B3: %d de %d empresas", ok, len(da_vez))
    return ok
