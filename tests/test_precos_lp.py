"""Preço dos últimos 12 meses de um papel. Dados inventados."""

from datetime import date

import pandas as pd

from cerebro.coleta import cotahist
from cerebro.longo_prazo import mercado, precos, universo


def test_so_o_papel_pedido_em_12_meses_e_na_cota_de_hoje(tmp_path, monkeypatch):
    monkeypatch.setattr(cotahist, "PASTA_PRECOS", tmp_path / "acoes")
    monkeypatch.setattr(cotahist, "PASTA_FIIS", tmp_path / "fiis")
    con = mercado.conectar(tmp_path / "lp.db")
    universo.criar_tabelas(con)
    assert precos.fechamentos(con, "AAAA3", date(2026, 6, 10)) == []
    for ano, linhas in ((2025, [("2025-06-09", 90, "AAAA3"), ("2025-07-01", 100, "AAAA3")]),
                        (2026, [("2026-06-01", 120, "AAAA3"), ("2026-06-02", 61, "AAAA3"), ("2026-06-02", 7, "BBBB3")])):
        (tmp_path / "acoes").mkdir(exist_ok=True)
        pd.DataFrame([{"data": pd.Timestamp(d), "fechamento": float(v), "ticker": t} for d, v, t in linhas]).to_parquet(
            tmp_path / "acoes" / f"{ano}.parquet")
    con.execute("INSERT INTO lp_desdobramentos (ticker, data, fator) VALUES ('AAAA3', '2026-06-02', 2)")
    assert precos.fechamentos(con, "AAAA3", date(2026, 6, 10)) == [
        ("2025-07-01", 50), ("2026-06-01", 60), ("2026-06-02", 61)]
    con.close()
