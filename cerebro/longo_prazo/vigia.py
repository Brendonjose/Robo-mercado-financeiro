"""Vigia do robô de longo prazo: percebe quando ele parou e diz qual arquivo está estragado.

A rotina da noite não consegue avisar que morreu; quem avisa é o ciclo, que roda de dia (ciclo.main). Cada problema é
avisado uma vez, e de novo só se for resolvido e voltar. O que já foi dito fica em lp_avisos, no banco pessoal.
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable

from cerebro.longo_prazo import avisos_mes, ia, indicadores, mercado, selo, universo
from comum.calendario import tem_pregao
from comum.config import ErroConfiguracao
from comum.datas import data_br

log = logging.getLogger("longo_prazo.vigia")

NOITES = 3                      # dias úteis seguidos sem a rotina da noite chegar ao fim
ABRE, FECHA = 9, 20
LIMITES, BANCO = "config/longo_prazo.yaml", "data/longo_prazo.db"
COMPLETA, PASSOU, DESDE = "rotina:completa", "vigia:passou", "vigia:desde"       # em lp_avisos, com o dia


@dataclass(frozen=True)
class Problema:
    tipo: str                   # config | banco
    texto: str


# ---------- o que está estragado ----------

def config_ruim() -> str | None:
    """O que há de errado no arquivo dos limites. Os valores dele não são segredo, mas o texto do arquivo não é repetido."""
    try:
        for ler in (selo.carregar_limites, indicadores.carregar_limites, mercado.carregar_periodos, ia._limites, universo._negociacao):
            ler()
    except Exception as erro:
        detalhe = str(erro).split(" Detalhe:")[0] if isinstance(erro, ErroConfiguracao) else "está mal escrito"
        return "o arquivo não foi encontrado" if "não encontrado" in detalhe else detalhe
    return None


def _banco_ruim() -> bool:
    """Ocupado ou sem espaço (OperationalError) não é estragado."""
    try:
        with closing(mercado.conectar()) as con:
            return con.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok"
    except sqlite3.OperationalError:
        return False
    except sqlite3.DatabaseError:
        return True


def problema() -> Problema | None:
    """Lê o banco inteiro: só para quando algo já deu erro."""
    if ruim := config_ruim():
        return Problema("config", f"O robô de longo prazo está parado: há um erro no arquivo {LIMITES} ({ruim.rstrip('.')}). "
                                  "Para consertar, siga o passo 6 do guia 15.")
    if _banco_ruim():
        return Problema("banco", f"O robô de longo prazo está parado: o arquivo {BANCO} está estragado. Ele só tem dados "
                                 "públicos e pode ser refeito: siga o passo 9 do guia 15.")
    return None


def _nao_abre() -> Problema | None:
    """Como `problema`, mas o banco só é conferido inteiro se nem abrir."""
    try:
        mercado.conectar().close()
    except sqlite3.DatabaseError:
        return problema()
    return problema() if config_ruim() else None


# ---------- avisar ----------

def completou(con: sqlite3.Connection, hoje: date) -> None:
    """A rotina da noite chegou ao fim. Fonte fora do ar não conta aqui: ela mesma avisa."""
    avisos_mes.criar_tabelas(con)
    _guardar(con, hoje, COMPLETA)


def _guardar(con: sqlite3.Connection, hoje: date, *chaves: str) -> None:
    with con:
        con.executemany("INSERT OR REPLACE INTO lp_avisos VALUES (?, ?)", [(c, hoje.isoformat()) for c in chaves])


def _uteis(de: date, ate: date) -> int:
    """Dias úteis de `de` até a véspera de `ate`."""
    return sum(tem_pregao(de + timedelta(days=n)) for n in range((ate - de).days))


def _noites_perdidas(ditos: dict[str, date], hoje: date) -> int:
    primeira = ditos[DESDE]
    if COMPLETA in ditos:
        primeira = max(primeira, ditos[COMPLETA] + timedelta(days=1))
    return _uteis(primeira, hoje)


def _avisar_uma_vez(con: sqlite3.Connection, hoje: date, tipo: str, ditos: dict, texto: str, enviar: Callable[..., bool]) -> None:
    if f"vigia:{tipo}" not in ditos and enviar(f"⚠️ {texto}"):
        _guardar(con, hoje, f"vigia:{tipo}")


def vigiar(con: sqlite3.Connection, momento: datetime, enviar: Callable[..., bool]) -> bool:
    """Avisa do que parou, em dia útil das 9h às 20h. Devolve se os limites ou o banco estão estragados."""
    ruim, hoje = _nao_abre(), momento.date()
    if ruim:
        log.error(ruim.texto)
    if not tem_pregao(hoje) or not ABRE <= momento.hour <= FECHA:
        return ruim is not None
    avisos_mes.criar_tabelas(con)
    ditos = {c: date.fromisoformat(d) for c, d in con.execute(
        "SELECT chave, criado_em FROM lp_avisos WHERE chave LIKE 'vigia:%' OR chave = ?", (COMPLETA,)).fetchall()}
    resolvidos = [c for c in ("vigia:config", "vigia:banco") if c in ditos and not (ruim and c == f"vigia:{ruim.tipo}")]
    # conta de novo a partir de hoje: 1ª vez, servidor que ficou desligado e problema que acabou de ser resolvido
    if PASSOU not in ditos or _uteis(ditos[PASSOU] + timedelta(days=1), hoje) or resolvidos:
        ditos[DESDE] = hoje
        _guardar(con, hoje, DESDE)
    _guardar(con, hoje, PASSOU)
    atrasada = not ruim and _noites_perdidas(ditos, hoje) >= NOITES
    if not ruim and not atrasada:
        resolvidos.append("vigia:rotina")
    with con:
        con.executemany("DELETE FROM lp_avisos WHERE chave = ?", [(c,) for c in resolvidos])
    if ruim:
        _avisar_uma_vez(con, hoje, ruim.tipo, ditos, ruim.texto, enviar)
    elif atrasada:
        quando = f"desde {data_br(ditos[COMPLETA].isoformat())}" if COMPLETA in ditos else f"há {NOITES} dias úteis"
        _avisar_uma_vez(con, hoje, "rotina", ditos,
                        f"A rotina da noite do robô de longo prazo não termina {quando}. Os selos podem estar velhos. "
                        "O que fazer: passo 9 do guia 15.", enviar)
    return ruim is not None
