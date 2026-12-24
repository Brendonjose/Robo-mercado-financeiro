"""Dividendos por papel, juntando o Yahoo e a lista oficial da B3. Nenhuma das duas é completa sozinha.

O perigo é contar duas vezes, porque cada fonte fala do seu jeito:
- a B3 dá o último dia com direito e o valor da época; o Yahoo, o primeiro dia sem direito e o valor na
  quantidade de hoje, com os pagamentos do mesmo dia somados;
- por isso o valor da B3 é levado ao pregão seguinte e à quantidade de hoje antes de comparar.
Se o Yahoo somou só parte das parcelas do dia, vale a lista da B3, que é a oficial. Nas outras diferenças fica o
menor: melhor um selo exigente do que um preço justo inflado.
Devolução de capital não é dividendo: a linha fica marcada, fora da conta.
A resposta de cada fonte fica guardada: se uma cai, a outra é juntada com o que já se tinha dela.
Pagamento passado não some: se a resposta nova não o traz mais, ele fica, com aviso no log. A fonte só pode corrigir
o valor ou a data. Passado quer dizer: já era passado na leitura anterior. O que ainda ia acontecer pode ter sido
cancelado ou adiado antes da data, e aí sai.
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
NOITES_POR_NOME = 20            # o nome de pregão de todas as empresas é conferido em tantas noites (um mês)
DIAS_ENTRE_NOMES = 14           # e o de cada uma, no máximo uma vez a cada tantos dias
PARTE_MINIMA = 0.5              # das empresas pedidas à B3; se menos que isso responde, a fonte está com problema
MESMO_VALOR = 0.02              # diferença até 2% é arredondamento
PARTE_DAS_PARCELAS = 0.01       # idem, para reconhecer que o Yahoo somou só parte das parcelas
DIAS_PERTO = 5                  # datas a até tantos dias: o mesmo pagamento, com feriado ou erro de data no meio
DIAS_LONGE = 45                 # idem, mas só se o valor for o mesmo e não se repetir em outro pagamento
DIAS_MESMO_MES = 20             # mesmo valor a até tantos dias não chega a ser o mês seguinte de quem paga todo mês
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
    ultima_ok TEXT NOT NULL,
    nome_em TEXT);                      -- quando o nome foi conferido
"""
COLUNAS_NOVAS = {               # de lp_dividendos, que o servidor já tem
    "fonte": "TEXT",            # yahoo | b3 | ambas; NULL = de antes da B3 (é do Yahoo)
    "valor_yahoo": "REAL", "valor_b3": "REAL",      # o total de cada fonte, na quantidade de hoje
    "capital": "REAL"}          # devolução de capital do dia, que não está em `valor`


def criar_tabelas(con: sqlite3.Connection) -> None:
    con.executescript(TABELAS)
    _criar_colunas(con, "lp_dividendos", COLUNAS_NOVAS)
    _criar_colunas(con, "lp_b3_empresas", {"nome_em": "TEXT"})


def _criar_colunas(con: sqlite3.Connection, tabela: str, colunas: dict[str, str]) -> None:
    existem = {r[1] for r in con.execute(f"PRAGMA table_info({tabela})")}
    for coluna, tipo in colunas.items():
        if coluna in existem:
            continue
        try:
            con.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}")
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


def _sumiram(antes: dict[str, float], agora: dict[str, float], ultima_ok: str) -> list[str]:
    """Datas que já eram passadas na leitura anterior e a resposta nova perdeu.

    A que só mudou de dia não entra: o pagamento ficaria duas vezes."""
    ganhos = {d: v - antes.get(d, 0) for d, v in agora.items()}

    def mudou_de_dia(dia: str) -> bool:
        valor = antes[dia]
        unico = sum(_iguais(v, valor) for v in antes.values()) == 1
        for d, ganho in ganhos.items():
            nova, mesmo, dias = d not in antes, _iguais(ganho, valor), _distancia(d, dia)
            if dias <= DIAS_PERTO and (nova or mesmo):
                return True
            if nova and mesmo and dias <= (DIAS_LONGE if unico else DIAS_MESMO_MES):
                return True
        return False

    return [d for d in sorted(antes) if d < ultima_ok and d not in agora and not mudou_de_dia(d)]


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


def _ultima_ok(con: sqlite3.Connection, tabela: str, chave: str, qual: str) -> str:
    """Dia da leitura anterior que deu certo; vazio se é a primeira."""
    r = con.execute(f"SELECT ultima_ok FROM {tabela} WHERE {chave} = ?", (qual,)).fetchone()
    return r[0] if r else ""


def _do_yahoo(guardados: Iterable[sqlite3.Row]) -> dict[str, float]:
    return {r["data"]: r["valor_yahoo"] if r["fonte"] else r["valor"] for r in guardados if r["fonte"] != "b3"}


def _quantidade(desdobramentos: dict[str, float], dia: str) -> float:
    """Quantos papéis de hoje vale cada papel daquele dia."""
    return math.prod(f for quando, f in desdobramentos.items() if quando > dia)


def gravar_do_yahoo(con: sqlite3.Connection, ticker: str, hoje: date, pagos: dict[str, float],
                    desdobramentos: dict[str, float]) -> None:
    """Troca o que veio do Yahoo e junta com a B3. O que já passou e a resposta não traz mais fica guardado.

    Resposta que perdeu pagamentos também não serve para apagar desdobramento. Quem chama abre a transação."""
    desde = inicio(hoje)
    velhos = {d: f for d, f in con.execute("SELECT data, fator FROM lp_desdobramentos WHERE ticker = ? AND data >= ?",
                                           (ticker, desde))}
    todos = desdobramentos | {d: f for d, f in velhos.items() if not any(
        _distancia(d, novo) <= DIAS_PERTO for novo in desdobramentos)}
    antes = {d: v * _quantidade(velhos, d) / _quantidade(todos, d) for d, v in _do_yahoo(con.execute(
        "SELECT * FROM lp_dividendos WHERE ticker = ? AND data >= ?", (ticker, desde))).items()}
    sumiram = _sumiram(antes, pagos, _ultima_ok(con, "lp_dividendos_busca", "ticker", ticker))
    if sumiram:
        log.warning("%s: o Yahoo não traz mais os pagamentos de %s; ficam os guardados", ticker, ", ".join(sumiram))
    if sumiram or not (pagos or desdobramentos):
        desdobramentos = todos
    con.execute("DELETE FROM lp_desdobramentos WHERE ticker = ?", (ticker,))
    con.executemany("INSERT INTO lp_desdobramentos VALUES (?, ?, ?)", [(ticker, d, f) for d, f in desdobramentos.items()])
    gravar(con, ticker, hoje, pagos | {d: antes[d] for d in sumiram})


def gravar(con: sqlite3.Connection, ticker: str, hoje: date, yahoo: dict[str, float] | None = None) -> None:
    """Refaz lp_dividendos do papel: o Yahoo (sem `yahoo`, o que já estava guardado) com a B3 guardada.

    Usa os desdobramentos já gravados. Quem chama abre a transação."""
    antes = {r["data"]: r for r in con.execute("SELECT * FROM lp_dividendos WHERE ticker = ?", (ticker,))}
    if yahoo is None:
        yahoo = _do_yahoo(antes.values())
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

def _com_os_que_sumiram(con: sqlite3.Connection, raiz: str, pagos: b3_dividendos.Pagamentos,
                        desde: str) -> b3_dividendos.Pagamentos:
    """A lista nova mais os que ela perdeu e que já eram passados na leitura anterior."""
    antes = {(classe, dia): Anuncio(tuple((v, bool(d)) for v, d in json.loads(parcelas)), bool(tinha_preco))
             for classe, dia, parcelas, tinha_preco in con.execute(
                 "SELECT classe, data_com, parcelas, tinha_preco FROM lp_dividendos_b3 "
                 "WHERE raiz = ? AND data_com >= ?", (raiz, desde))}
    ultima_ok = _ultima_ok(con, "lp_b3_empresas", "raiz", raiz)
    if not pagos and any(dia < ultima_ok for _, dia in antes):
        raise b3_dividendos.ErroB3("a lista veio vazia")
    ficam = {}
    for classe in sorted({c for c, _ in antes}):
        velhos, novos = ({d: _total(a) for (c, d), a in lista.items() if c == classe} for lista in (antes, pagos))
        if sumiram := _sumiram(velhos, novos, ultima_ok):
            log.warning("%s (%s): a B3 não traz mais os pagamentos de %s; ficam os guardados", raiz, classe,
                        ", ".join(sumiram))
            ficam |= {(classe, d): antes[classe, d] for d in sumiram}
    return pagos | ficam


def _guardar(con: sqlite3.Connection, raiz: str, nome: str, nome_em: str | None, pagos: b3_dividendos.Pagamentos,
             desde: str, hoje: date) -> None:
    """Troca a lista da empresa e refaz os papéis dela."""
    pagos = _com_os_que_sumiram(con, raiz, pagos, desde)
    with con:
        con.execute("DELETE FROM lp_dividendos_b3 WHERE raiz = ?", (raiz,))
        con.executemany("INSERT INTO lp_dividendos_b3 VALUES (?, ?, ?, ?, ?)",
                        [(raiz, classe, dia, json.dumps(a.parcelas), a.tinha_preco) for (classe, dia), a in pagos.items()])
        con.execute("INSERT OR REPLACE INTO lp_b3_empresas (raiz, nome, ultima_ok, nome_em) VALUES (?, ?, ?, ?)",
                    (raiz, nome, hoje.isoformat(), nome_em))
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


def _nomes_da_vez(conferidos: dict[str, str], da_vez: Iterable[str], quantas: int, hoje: date) -> set[str]:
    """Das empresas de hoje, as que estão há mais tempo sem conferir o nome: um vinte avos do total por noite."""
    limite = (hoje - timedelta(days=DIAS_ENTRE_NOMES)).isoformat()
    velhos = sorted((r for r in da_vez if r in conferidos and conferidos[r] <= limite), key=lambda r: (conferidos[r], r))
    return set(velhos[:math.ceil(quantas / NOITES_POR_NOME)])


def _buscar(raiz: str, nome: str, atual: str, desde: str, baixar: b3_dividendos.Baixar,
            pausa: float) -> tuple[str, b3_dividendos.Pagamentos]:
    """Pelo nome atual. Se ele ainda não tem lista, pelo que já se usava."""
    achado, pagos = b3_dividendos.buscar(raiz, atual, desde, baixar, pausa)
    if not pagos and atual != nome:
        return b3_dividendos.buscar(raiz, nome, desde, baixar, pausa)
    return achado, pagos


def atualizar_da_b3(con: sqlite3.Connection, tickers: Iterable[str], prioritarios: Collection[str], hoje: date,
                    baixar: b3_dividendos.Baixar = b3_dividendos.baixar, pausa: float = b3_dividendos.PAUSA) -> int:
    """Pede à B3 as empresas da vez e junta com o Yahoo. Devolve quantas responderam.

    RuntimeError com 10 falhas seguidas, se menos da metade respondeu ou se nenhum nome pôde ser conferido;
    o que já estava guardado e o que chegou ficam."""
    raizes = {t[:4] for t in tickers if t[4:] in CLASSES}
    prioritarias = raizes & {t[:4] for t in prioritarios if t[4:] in CLASSES}
    empresas = {r["raiz"]: r for r in con.execute("SELECT * FROM lp_b3_empresas")}
    da_vez = _da_vez({r: e["ultima_ok"] for r, e in empresas.items()}, raizes, prioritarias, hoje)
    desde = (date.fromisoformat(inicio(hoje)) - timedelta(days=10)).isoformat()     # a data-com vem antes
    conferir = _nomes_da_vez({r: e["nome_em"] or "" for r, e in empresas.items()}, da_vez, len(raizes), hoje)
    ok, seguidas, sem_nome = 0, 0, 0
    for raiz in da_vez:
        try:
            nome, nome_em = (empresas[raiz]["nome"], empresas[raiz]["nome_em"]) if raiz in empresas else (
                None, hoje.isoformat())
            atual = nome
            if raiz in conferir:
                try:
                    atual, nome_em = b3_dividendos.nome_de_pregao(raiz, baixar, pausa), hoje.isoformat()
                except Exception as e:      # a lista ainda pode vir pelo nome de sempre
                    log.warning("Nome de %s na B3 não foi conferido: %s", raiz, e)
                    sem_nome += 1
            achado, pagos = _buscar(raiz, nome, atual, desde, baixar, pausa)
            _guardar(con, raiz, achado, nome_em, pagos, desde, hoje)
            ok, seguidas = ok + 1, 0
        except Exception as e:          # rede, formato e banco: uma empresa não impede as outras
            log.warning("Dividendos de %s na B3 falharam: %s", raiz, e)
            seguidas += 1
            if seguidas == FALHAS_SEGUIDAS_MAX:
                raise RuntimeError(f"{seguidas} falhas seguidas, busca interrompida; última: {e}") from e
    if ok < PARTE_MINIMA * len(da_vez):
        raise RuntimeError(f"só {ok} de {len(da_vez)} empresas responderam")
    if conferir and sem_nome == len(conferir):
        raise RuntimeError("as listas vieram, mas nenhum nome de empresa pôde ser conferido")
    log.info("B3: %d de %d empresas", ok, len(da_vez))
    return ok
