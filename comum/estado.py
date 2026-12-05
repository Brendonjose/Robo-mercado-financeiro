"""Estado do robô (LIGADO ou PARADO), guardado em SQLite.

O robô começa PARADO por segurança: só opera depois de um /retomar.
Toda mudança fica registrada na tabela 'eventos'.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from comum.config import RAIZ

FUSO = ZoneInfo("America/Sao_Paulo")
CAMINHO_PADRAO = RAIZ / "data" / "robo.db"


def agora() -> str:
    return datetime.now(FUSO).strftime("%Y-%m-%d %H:%M:%S")


class EstadoRobo:
    def __init__(self, caminho: Path = CAMINHO_PADRAO):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self._caminho = caminho
        with self._conectar() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS estado (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                ligado INTEGER NOT NULL,
                motivo TEXT NOT NULL,
                atualizado_em TEXT NOT NULL)""")
            c.execute("""CREATE TABLE IF NOT EXISTS eventos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data_hora TEXT NOT NULL,
                tipo TEXT NOT NULL,
                detalhe TEXT NOT NULL)""")
            c.execute("INSERT OR IGNORE INTO estado VALUES (1, 0, ?, ?)",
                      ("aguardando a primeira liberação (/retomar)", agora()))

    def _conectar(self) -> sqlite3.Connection:
        return sqlite3.connect(self._caminho)

    def status(self) -> dict:
        with self._conectar() as c:
            ligado, motivo, quando = c.execute(
                "SELECT ligado, motivo, atualizado_em FROM estado WHERE id = 1").fetchone()
        return {"ligado": bool(ligado), "motivo": motivo, "atualizado_em": quando}

    def ligado(self) -> bool:
        return self.status()["ligado"]

    def _mudar(self, ligado: bool, motivo: str, tipo: str) -> None:
        quando = agora()
        with self._conectar() as c:
            c.execute("UPDATE estado SET ligado = ?, motivo = ?, atualizado_em = ? WHERE id = 1",
                      (int(ligado), motivo, quando))
            c.execute("INSERT INTO eventos (data_hora, tipo, detalhe) VALUES (?, ?, ?)",
                      (quando, tipo, motivo))

    def parar(self, motivo: str) -> None:
        self._mudar(False, motivo, "PARAR")

    def retomar(self, motivo: str) -> None:
        self._mudar(True, motivo, "RETOMAR")

    def ultimos_eventos(self, n: int = 10) -> list[dict]:
        with self._conectar() as c:
            linhas = c.execute("SELECT data_hora, tipo, detalhe FROM eventos "
                               "ORDER BY id DESC LIMIT ?", (n,)).fetchall()
        return [{"data_hora": d, "tipo": t, "detalhe": x} for d, t, x in linhas]
