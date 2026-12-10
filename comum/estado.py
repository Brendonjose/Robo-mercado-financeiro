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
            c.execute("""CREATE TABLE IF NOT EXISTS contatos (
                origem TEXT PRIMARY KEY,
                data_hora TEXT NOT NULL,
                mt5_conectado INTEGER NOT NULL,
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

    def registrar_evento(self, tipo: str, detalhe: str) -> None:
        with self._conectar() as c:
            c.execute("INSERT INTO eventos (data_hora, tipo, detalhe) VALUES (?, ?, ?)",
                      (agora(), tipo, detalhe))

    def registrar_contato(self, origem: str, mt5_conectado: bool, detalhe: str = "") -> None:
        """Heartbeat: o executor avisa que está vivo (e se o MT5 está conectado)."""
        with self._conectar() as c:
            c.execute("INSERT OR REPLACE INTO contatos VALUES (?, ?, ?, ?)",
                      (origem, agora(), int(mt5_conectado), detalhe))

    def ultimo_contato(self, origem: str = "executor") -> dict | None:
        with self._conectar() as c:
            r = c.execute("SELECT data_hora, mt5_conectado, detalhe FROM contatos WHERE origem = ?",
                          (origem,)).fetchone()
        return {"data_hora": r[0], "mt5_conectado": bool(r[1]), "detalhe": r[2]} if r else None

    def salvar_carteira_real(self, capital: float, caixa: float, posicoes: list[dict]) -> None:
        """Foto da conta demo/real enviada pelo executor (para o painel comparar com a simulação)."""
        import json
        with self._conectar() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS carteira_real (
                id INTEGER PRIMARY KEY CHECK (id = 1), data_hora TEXT NOT NULL,
                capital REAL NOT NULL, caixa REAL NOT NULL, posicoes TEXT NOT NULL)""")
            c.execute("INSERT OR REPLACE INTO carteira_real VALUES (1, ?, ?, ?, ?)",
                      (agora(), capital, caixa, json.dumps(posicoes)))
            # histórico: uma foto por dia (a última do dia vale), para o relatório semanal
            c.execute("""CREATE TABLE IF NOT EXISTS carteira_real_hist (
                data TEXT PRIMARY KEY, capital REAL NOT NULL, caixa REAL NOT NULL)""")
            c.execute("INSERT OR REPLACE INTO carteira_real_hist VALUES (?, ?, ?)",
                      (agora()[:10], capital, caixa))

    def carteira_real(self) -> dict | None:
        import json
        with self._conectar() as c:
            existe = c.execute("SELECT 1 FROM sqlite_master WHERE name='carteira_real'").fetchone()
            r = c.execute("SELECT data_hora, capital, caixa, posicoes FROM carteira_real").fetchone() if existe else None
        return {"data_hora": r[0], "capital": r[1], "caixa": r[2], "posicoes": json.loads(r[3])} if r else None

    # ---------- negócios executados (conta demo/real), para os relatórios ----------
    def salvar_negocios(self, negocios: list[dict]) -> int:
        """Grava (ou atualiza) os negócios enviados pelo executor. Devolve quantos chegaram."""
        with self._conectar() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS negocios (
                conta TEXT NOT NULL, demo INTEGER NOT NULL, ticket INTEGER NOT NULL,
                data_hora TEXT NOT NULL, ativo TEXT NOT NULL,
                simbolo TEXT NOT NULL, lado TEXT NOT NULL CHECK (lado IN ('C','V')),
                qtd INTEGER NOT NULL, preco REAL NOT NULL, custos REAL NOT NULL DEFAULT 0,
                posicao INTEGER, resultado REAL, PRIMARY KEY (conta, ticket))""")
            c.executemany("INSERT OR REPLACE INTO negocios VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          [(n["conta"], int(bool(n["demo"])), n["ticket"], n["data_hora"], n["ativo"],
                            n["simbolo"], n["lado"], n["qtd"], n["preco"], n.get("custos") or 0.0,
                            n.get("posicao"), n.get("resultado"))
                           for n in negocios])
        return len(negocios)

    def negocios(self, demo: bool | None = None):
        """Negócios gravados, em ordem de data (DataFrame; vazio se não houver).
        demo=True só os da conta demo; demo=False só os da conta real (nunca misturar no IR)."""
        import pandas as pd
        colunas = ["conta", "demo", "ticket", "data_hora", "ativo", "simbolo", "lado", "qtd", "preco", "custos",
                   "posicao", "resultado"]
        with self._conectar() as c:
            existe = c.execute("SELECT 1 FROM sqlite_master WHERE name='negocios'").fetchone()
            if not existe:
                return pd.DataFrame(columns=colunas)
            filtro, args = ("", ()) if demo is None else (" WHERE demo = ?", (int(demo),))
            return pd.read_sql(f"SELECT * FROM negocios{filtro} ORDER BY data_hora, ticket", c, params=args)

    def carteira_real_hist(self):
        """Capital da conta demo/real em cada dia em que o executor rodou (DataFrame)."""
        import pandas as pd
        with self._conectar() as c:
            existe = c.execute("SELECT 1 FROM sqlite_master WHERE name='carteira_real_hist'").fetchone()
            if not existe:
                return pd.DataFrame(columns=["data", "capital", "caixa"])
            return pd.read_sql("SELECT * FROM carteira_real_hist ORDER BY data", c)

    # ---------- relatórios prontos (semanal, IR), para o Telegram e o painel ----------
    def salvar_relatorio(self, tipo: str, texto: str) -> None:
        with self._conectar() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS relatorios (
                tipo TEXT PRIMARY KEY, data_hora TEXT NOT NULL, texto TEXT NOT NULL)""")
            c.execute("INSERT OR REPLACE INTO relatorios VALUES (?, ?, ?)", (tipo, agora(), texto))

    def ultimo_relatorio(self, tipo: str) -> dict | None:
        with self._conectar() as c:
            existe = c.execute("SELECT 1 FROM sqlite_master WHERE name='relatorios'").fetchone()
            r = c.execute("SELECT data_hora, texto FROM relatorios WHERE tipo = ?", (tipo,)).fetchone() if existe else None
        return {"data_hora": r[0], "texto": r[1]} if r else None
