"""Avisos do meio do mês: no máximo um por dia, e só do que importa (desenho, seção 3.4).

- alerta grave novo em papel da carteira ou da lista do mês;
- selo que caiu e ficou assim por 3 pregões seguidos (carteira e lista), menos quando o único motivo é um alerta já avisado;
- fato relevante novo de empresa da carteira;
- fonte de dados que falha há 3 dias (config/longo_prazo.yaml, seção rotina).

O que já foi dito fica em lp_avisos, no banco pessoal: diz quais papéis o Brendon tem. Se o Telegram não aceitar a mensagem, nada é anotado e ela
tenta de novo na noite seguinte.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable, Collection

from cerebro.longo_prazo import analise, mercado
from cerebro.longo_prazo.selo import NIVEIS

PREGOES_CAIDO = 3
MAXIMO_LINHAS = 7
LETRAS = 220                # por linha
FATOS_CONHECIDOS = "fatos:inicio"
FONTE_FATOS = "CVM (fatos relevantes)"

TABELAS = """
CREATE TABLE IF NOT EXISTS lp_avisos (
    chave TEXT PRIMARY KEY,             -- alerta:, selo:, fato:, fonte: ou dia:
    criado_em TEXT NOT NULL);
"""


@dataclass(frozen=True)
class Novidade:
    chave: str
    quem: str
    texto: str
    causas: tuple[str, ...] = ()        # chaves dos alertas, quando só eles explicam a queda do selo


def criar_tabelas(con_pessoal: sqlite3.Connection) -> None:
    con_pessoal.executescript(TABELAS)


def _br(dia: str, ano: bool = False) -> str:
    return f"{dia[8:10]}/{dia[5:7]}" + (f"/{dia[:4]}" if ano else "")


def _curto(texto: str) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= LETRAS else texto[:LETRAS - 1].rstrip() + "…"


def _dias_antes(hoje: date, dias: int) -> str:
    return (hoje - timedelta(days=dias)).isoformat()


# ---------- selos ----------

def _historia(con: sqlite3.Connection, ticker: str, hoje: date) -> list[dict]:
    """Um selo por pregão, do mais antigo ao mais novo: rodada em feriado substitui a do pregão anterior."""
    por_pregao = {}
    for r in con.execute("SELECT data, nivel, itens, alertas, json_extract(indicadores, '$.pregao') AS pregao "
                         "FROM lp_selos WHERE ticker = ? AND data BETWEEN ? AND ? ORDER BY data",
                         (ticker, _dias_antes(hoje, mercado.DIAS_DE_HISTORIA), hoje.isoformat())):
        por_pregao[r["pregao"]] = dict(r) | {"itens": json.loads(r["itens"]), "alertas": json.loads(r["alertas"])}
    return sorted(por_pregao.values(), key=lambda s: s["data"])


def _alertas_novos(ticker: str, historia: list[dict], desde: str) -> list[Novidade]:
    novos = []
    for alerta in historia[-1]["alertas"] if historia else ():
        inicio = len(historia) - 1
        while inicio and alerta in historia[inicio - 1]["alertas"]:
            inicio -= 1
        # sem selo de antes, ou antes sem dados: não se sabe se é novo
        if inicio and historia[inicio - 1]["nivel"] != "sem_dados" and historia[inicio]["data"] >= desde:
            novos.append(Novidade(f"alerta:{ticker}:{alerta}", ticker, f"{ticker}: alerta grave novo. {alerta}."))
    return novos


def _queda(ticker: str, historia: list[dict], desde: str) -> list[Novidade]:
    """A última queda confirmada, se ainda vale. Dia sem dados não conta: não é queda nem volta.

    Diz o melhor nível dos 3 pregões, que é o que durou. Dali em diante se compara com ele: quem
    continuar abaixo por 3 pregões caiu de novo."""
    com_dados = [s for s in historia if s["nivel"] != "sem_dados"]
    if not com_dados:
        return []
    base, abaixo, queda = com_dados[0], [], None
    for s in com_dados[1:]:
        if not analise._caiu(base["nivel"], s["nivel"]):
            base, abaixo = s, []
            continue
        abaixo.append(s)
        if len(abaixo) == PREGOES_CAIDO:
            durou = min(reversed(range(PREGOES_CAIDO)), key=lambda n: NIVEIS.index(abaixo[n]["nivel"]))
            assim = "assim" if len({a["nivel"] for a in abaixo}) == 1 else "assim ou pior"
            queda = (base, abaixo[durou], s["data"], assim)
            base, abaixo = abaixo[durou], abaixo[durou + 1:]
    if not queda or queda[2] < desde or not analise._caiu(queda[0]["nivel"], com_dados[-1]["nivel"]):
        return []
    antes, agora, _, assim = queda
    nomes = analise.NOME_NIVEL
    return [Novidade(f"selo:{ticker}:{agora['nivel']}", ticker,
                     f"{ticker}: o selo caiu de {nomes[antes['nivel']]} para {nomes[agora['nivel']]} e ficou {assim} "
                     f"por {PREGOES_CAIDO} pregões. {analise._motivos(antes, agora)}.",
                     tuple(f"alerta:{ticker}:{a}" for a in analise.so_alertas_novos(antes, agora)))]


# ---------- fatos e fontes ----------

def _fatos(con: sqlite3.Connection, desde: str, hoje: date, da_carteira: Collection[str]) -> list[Novidade]:
    fatos, tickers = {}, defaultdict(list)
    for r in con.execute("SELECT protocolo, data, assunto, ticker FROM lp_fatos JOIN lp_codigos USING (cnpj) "
                         "WHERE data BETWEEN ? AND ? ORDER BY data DESC, protocolo, ticker",
                         (desde, hoje.isoformat())):
        if r["ticker"] in da_carteira:              # ON e PN da mesma empresa: um aviso só
            fatos[r["protocolo"]] = r
            tickers[r["protocolo"]].append(r["ticker"])
    return [Novidade(f"fato:{p}", ", ".join(tickers[p]),
                     f"{', '.join(tickers[p])}: fato relevante de {_br(r['data'])}: {r['assunto'] or 'sem assunto'}")
            for p, r in fatos.items()]


def _fontes(con: sqlite3.Connection, dias_fora: int) -> list[Novidade]:
    novos = []
    for nome, f in mercado.fontes(con).items():
        dias = f["falhas_seguidas"]
        if dias >= dias_fora:
            ate = f", até {_br(f['dados_ate'], ano=True)}" if f["dados_ate"] else ""
            novos.append(Novidade(f"fonte:{nome}", nome, f"{nome}: sem atualizar há {dias} dia{'s' * (dias > 1)}. "
                                                         f"Uso os últimos dados que tenho{ate}."))
    return novos


# ---------- o aviso do dia ----------

def _novidades(con: sqlite3.Connection, con_pessoal: sqlite3.Connection, hoje: date,
               da_carteira: Collection[str] | None, da_lista: Collection[str], periodos: dict) -> list[Novidade]:
    ditos = dict(con_pessoal.execute("SELECT chave, criado_em FROM lp_avisos").fetchall())
    if f"dia:{hoje.isoformat()}" in ditos:
        return []
    # o mesmo alerta ou a mesma queda pode ir e voltar perto do limite: não repete por um tempo
    desde, repetir_antes = _dias_antes(hoje, periodos["dias_selo_novo"]), _dias_antes(hoje, periodos["dias_sem_repetir"])
    alertas, quedas = [], []
    for ticker in sorted({*(da_carteira or ()), *da_lista}):
        historia = _historia(con, ticker, hoje)
        alertas += _alertas_novos(ticker, historia, desde)
        quedas += _queda(ticker, historia, desde)

    def recente(chave: str) -> bool:
        return ditos.get(chave, "") >= repetir_antes
    novas = [n for n in alertas + quedas
             if not recente(n.chave) and not (n.causas and all(map(recente, n.causas)))]
    if FATOS_CONHECIDOS in ditos:                   # na primeira noite, todos são antigos
        desde = _dias_antes(hoje, periodos["dias_fato_novo"])
        novas += [n for n in _fatos(con, desde, hoje, da_carteira or ()) if n.chave not in ditos]
    return novas + [n for n in _fontes(con, periodos["dias_fonte_fora"]) if n.chave not in ditos]


def _texto(novidades: list[Novidade], hoje: date) -> str:
    linhas = [f"📌 Longo prazo: novidades de {_br(hoje.isoformat())}"]
    linhas += [f"• {_curto(n.texto)}" for n in novidades[:MAXIMO_LINHAS]]
    resto = novidades[MAXIMO_LINHAS:]
    if resto:
        linhas.append(_curto(f"E mais {len(resto)}: {', '.join(dict.fromkeys(n.quem for n in resto))}"))
    return "\n".join(linhas)


def montar(con: sqlite3.Connection, con_pessoal: sqlite3.Connection, hoje: date, da_carteira: set[str] | None,
           da_lista: set[str]) -> str | None:
    """O aviso de hoje, ou None se não há nada novo ou se o de hoje já saiu. Não anota nada."""
    criar_tabelas(con_pessoal)
    novidades = _novidades(con, con_pessoal, hoje, da_carteira, da_lista, mercado.carregar_periodos())
    return _texto(novidades, hoje) if novidades else None


def _fatos_sem_novidade(con: sqlite3.Connection, con_pessoal: sqlite3.Connection, desde: str, hoje: date,
                        da_carteira: Collection[str]) -> set[str]:
    """Na primeira noite, todos os fatos; depois, os de empresas fora da carteira (se o Brendon comprar
    uma delas, o que saiu antes não vira aviso). A primeira noite só vale com a lista de todos os anos lida."""
    fonte = mercado.fontes(con).get(FONTE_FATOS)
    if not fonte or not fonte["ultima_ok"]:
        return set()
    primeira = not con_pessoal.execute("SELECT 1 FROM lp_avisos WHERE chave = ?", (FATOS_CONHECIDOS,)).fetchone()
    esperando = set() if primeira else {n.chave for n in _fatos(con, desde, hoje, da_carteira)}
    recentes = {f"fato:{r[0]}" for r in con.execute("SELECT protocolo FROM lp_fatos WHERE data >= ?", (desde,))}
    return {FATOS_CONHECIDOS} | (recentes - esperando)


def enviar_do_dia(con: sqlite3.Connection, con_pessoal: sqlite3.Connection, hoje: date, da_carteira: set[str] | None,
                  da_lista: set[str], enviar: Callable[[str], bool]) -> bool:
    """Manda o aviso do dia, se houver, e anota o que foi dito. Devolve se mandou.

    `da_carteira` None = não deu para ler: avisa da lista e das fontes, e os fatos esperam."""
    criar_tabelas(con_pessoal)
    periodos = mercado.carregar_periodos()
    novidades = _novidades(con, con_pessoal, hoje, da_carteira, da_lista, periodos)
    mandou = bool(novidades) and enviar(_texto(novidades, hoje))
    ditas = {f"dia:{hoje.isoformat()}", *(n.chave for n in novidades)} if mandou else set()
    conhecidos = set() if da_carteira is None else _fatos_sem_novidade(
        con, con_pessoal, _dias_antes(hoje, periodos["dias_fato_novo"]), hoje, da_carteira)
    voltaram = [f"fonte:{nome}" for nome, f in mercado.fontes(con).items() if not f["falhas_seguidas"]]
    with con_pessoal:
        con_pessoal.executemany("INSERT OR REPLACE INTO lp_avisos VALUES (?, ?)", [(c, hoje.isoformat()) for c in ditas])
        con_pessoal.executemany("INSERT OR IGNORE INTO lp_avisos VALUES (?, ?)",
                                [(c, hoje.isoformat()) for c in conhecidos])
        # a fonte que voltou pode ser avisada de novo se cair outra vez
        con_pessoal.executemany("DELETE FROM lp_avisos WHERE chave = ?", [(c,) for c in voltaram])
    return mandou
