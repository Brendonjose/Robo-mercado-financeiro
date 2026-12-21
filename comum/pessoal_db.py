"""Banco do sistema pessoal (finanças, dívidas, investimentos): data/pessoal.db.

Separado do robo.db para que um problema num lado não afete o outro.
Cada módulo cria as próprias tabelas com `criar_tabelas(con)`.
Valores em centavos (inteiro); datas em texto ISO (AAAA-MM-DD).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from comum.config import RAIZ

CAMINHO_PADRAO = RAIZ / "data" / "pessoal.db"


def conectar(caminho: Path | str | None = None) -> sqlite3.Connection:
    caminho = Path(caminho or CAMINHO_PADRAO)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(caminho, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con
