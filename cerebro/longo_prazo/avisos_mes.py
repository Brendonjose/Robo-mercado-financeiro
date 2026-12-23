"""Avisos do meio do mês: no máximo um por dia, e só do que importa (desenho, seção 3.4).

- alerta grave novo em papel da carteira ou da lista do mês;
- selo que caiu e ficou assim por 3 pregões seguidos (carteira e lista);
- fato relevante novo de empresa da carteira;
- fonte de dados que falha há 3 dias (config/longo_prazo.yaml, seção rotina).

O que já foi dito fica em lp_avisos. Se o Telegram não aceitar a mensagem, nada é anotado e ela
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

PREGOES_CAIDO = 3
JANELA_FATOS = 15           # dias: a lista da CVM é semanal, então o fato chega atrasado
JANELA_SELOS = 10           # dias para ainda avisar, se o Telegram falhou
MAXIMO_LINHAS = 7
LETRAS = 220                # por linha
FATOS_CONHECIDOS = "fatos:inicio"


@dataclass(frozen=True)
class Novidade:
    chave: str
    quem: str
    texto: str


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
    """A última queda confirmada, se ainda vale. Dia sem dados não conta: não é queda nem volta."""
    com_dados = [s for s in historia if s["nivel"] != "sem_dados"]
    if not com_dados:
        return []
    base, abaixo, queda = com_dados[0], 0, None
    for s in com_dados[1:]:
        abaixo = abaixo + 1 if analise._caiu(base["nivel"], s["nivel"]) else 0
        if abaixo == PREGOES_CAIDO:
            queda = (base, s)
        if abaixo in (0, PREGOES_CAIDO):
            base, abaixo = s, 0
    if not queda or queda[1]["data"] < desde or not analise._caiu(queda[0]["nivel"], com_dados[-1]["nivel"]):
        return []
    antes, agora = queda
    nomes = analise.NOME_NIVEL
    return [Novidade(f"selo:{ticker}:{agora['nivel']}", ticker,
                     f"{ticker}: o selo caiu de {nomes[antes['nivel']]} para {nomes[agora['nivel']]} e ficou assim "
                     f"por {PREGOES_CAIDO} pregões. {analise._motivos(antes, agora)}.")]


# ---------- fatos e fontes ----------

def _fatos(con: sqlite3.Connection, hoje: date, da_carteira: Collection[str]) -> list[Novidade]:
    fatos, tickers = {}, defaultdict(list)
    for r in con.execute("SELECT protocolo, data, assunto, ticker FROM lp_fatos JOIN lp_codigos USING (cnpj) "
                         "WHERE data BETWEEN ? AND ? ORDER BY data DESC, protocolo, ticker",
                         (_dias_antes(hoje, JANELA_FATOS), hoje.isoformat())):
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

def _novidades(con: sqlite3.Connection, hoje: date, da_carteira: Collection[str],
               da_lista: Collection[str]) -> list[Novidade]:
    ditos = dict(con.execute("SELECT chave, criado_em FROM lp_avisos").fetchall())
    if f"dia:{hoje.isoformat()}" in ditos:
        return []
    periodos = mercado.carregar_periodos()
    # o mesmo alerta ou a mesma queda pode ir e voltar perto do limite: não repete por um tempo
    desde, repetir_antes = _dias_antes(hoje, JANELA_SELOS), _dias_antes(hoje, periodos["dias_sem_repetir"])
    alertas, quedas = [], []
    for ticker in sorted({*da_carteira, *da_lista}):
        historia = _historia(con, ticker, hoje)
        alertas += _alertas_novos(ticker, historia, desde)
        quedas += _queda(ticker, historia, desde)
    novas = [n for n in alertas + quedas if ditos.get(n.chave, "") < repetir_antes]
    if FATOS_CONHECIDOS in ditos:                   # na primeira noite, todos são antigos
        novas += [n for n in _fatos(con, hoje, da_carteira) if n.chave not in ditos]
    return novas + [n for n in _fontes(con, periodos["dias_fonte_fora"]) if n.chave not in ditos]


def _texto(novidades: list[Novidade], hoje: date) -> str:
    linhas = [f"📌 Longo prazo: novidades de {_br(hoje.isoformat())}"]
    linhas += [f"• {_curto(n.texto)}" for n in novidades[:MAXIMO_LINHAS]]
    resto = novidades[MAXIMO_LINHAS:]
    if resto:
        linhas.append(_curto(f"E mais {len(resto)}: {', '.join(dict.fromkeys(n.quem for n in resto))}"))
    return "\n".join(linhas)


def montar(con: sqlite3.Connection, hoje: date, da_carteira: set[str], da_lista: set[str]) -> str | None:
    """O aviso de hoje, ou None se não há nada novo ou se o de hoje já saiu. Só lê."""
    novidades = _novidades(con, hoje, da_carteira, da_lista)
    return _texto(novidades, hoje) if novidades else None


def _anotar(con: sqlite3.Connection, hoje: date, chaves: Collection[str]) -> None:
    con.executemany("INSERT OR REPLACE INTO lp_avisos VALUES (?, ?)", [(c, hoje.isoformat()) for c in chaves])


def _anotar_conhecidos(con: sqlite3.Connection, hoje: date, da_carteira: Collection[str]) -> None:
    """Fatos que não são novidade: na primeira noite, todos; depois, os de empresas fora da carteira
    (se o Brendon comprar uma delas, o que saiu antes não vira aviso)."""
    if not con.execute("SELECT 1 FROM lp_fatos LIMIT 1").fetchone():
        return
    primeira = not con.execute("SELECT 1 FROM lp_avisos WHERE chave = ?", (FATOS_CONHECIDOS,)).fetchone()
    da_carteira = set() if primeira else {n.chave for n in _fatos(con, hoje, da_carteira)}
    recentes = {f"fato:{r[0]}" for r in con.execute("SELECT protocolo FROM lp_fatos WHERE data >= ?",
                                                    (_dias_antes(hoje, JANELA_FATOS),))}
    con.executemany("INSERT OR IGNORE INTO lp_avisos VALUES (?, ?)",
                    [(c, hoje.isoformat()) for c in {FATOS_CONHECIDOS} | (recentes - da_carteira)])


def enviar_do_dia(con: sqlite3.Connection, hoje: date, da_carteira: set[str], da_lista: set[str],
                  enviar: Callable[[str], bool]) -> bool:
    """Manda o aviso do dia, se houver, e anota o que foi dito. Devolve se mandou."""
    novidades = _novidades(con, hoje, da_carteira, da_lista)
    mandou = bool(novidades) and enviar(_texto(novidades, hoje))
    with con:
        if mandou:
            _anotar(con, hoje, [f"dia:{hoje.isoformat()}", *(n.chave for n in novidades)])
        # a fonte que voltou pode ser avisada de novo se cair outra vez
        con.execute("DELETE FROM lp_avisos WHERE chave IN (SELECT 'fonte:' || fonte FROM lp_fontes "
                    "WHERE falhas_seguidas = 0)")
        _anotar_conhecidos(con, hoje, da_carteira)
    return mandou
