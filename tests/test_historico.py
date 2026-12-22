"""Preços diários e dividendos por cota (sem internet: a busca é trocada por uma falsa)."""

import pytest

from cerebro.investimentos import banco, historico
from comum import pessoal_db


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    c = pessoal_db.conectar()
    banco.criar_tabelas(c)
    yield c
    c.close()


def _comprar(con, data="2026-03-02", ticker="ITSA4"):
    banco.registrar_operacao(con, data, ticker, "compra", 10, 1000)


def _resposta(precos=(), dividendos=(), desdobramentos=()):
    return {"precos": list(precos), "dividendos": list(dividendos), "desdobramentos": list(desdobramentos)}


def _falsa(respostas):
    """Busca falsa: anota os pedidos e devolve, em ordem, as respostas dadas."""
    pedidos = []

    def buscar(ticker, desde):
        pedidos.append((ticker, desde))
        r = respostas[min(len(pedidos), len(respostas)) - 1]
        if isinstance(r, Exception):
            raise r
        return r
    return buscar, pedidos


def _precos(con, ticker="ITSA4"):
    return [(r[0], r[1]) for r in con.execute(
        "SELECT data, fechamento FROM inv_precos_dia WHERE ticker = ? ORDER BY data", (ticker,))]


def _eventos(con):
    return [tuple(r) for r in con.execute(
        "SELECT data, tipo, valor FROM inv_eventos_cota ORDER BY data, tipo")]


def test_preco_da_epoca():
    precos = [("2026-03-02", 10.0), ("2026-03-04", 11.0)]
    assert historico.preco_da_epoca(precos, [("2026-03-03", 2.0)]) == [("2026-03-02", 20.0), ("2026-03-04", 11.0)]
    # no próprio dia do desdobramento o preço já é o novo
    assert historico.preco_da_epoca(precos, [("2026-03-04", 2.0)])[1] == ("2026-03-04", 11.0)


def test_grava_precos_da_epoca_e_eventos(con):
    _comprar(con)
    buscar, pedidos = _falsa([_resposta([("2026-03-02", 10.0), ("2026-03-04", 11.0)],
                                        [("2026-03-03", 0.25)], [("2026-03-04", 2.0)])])
    assert historico.atualizar(con, buscar) == {"ok": 1, "falhas": []}
    assert _precos(con) == [("2026-03-02", 20.0), ("2026-03-04", 11.0)]
    assert _eventos(con) == [("2026-03-03", "dividendo", 0.25), ("2026-03-04", "desdobramento", 2.0)]
    # desde a primeira operação (com folga) e pelo menos 13 meses, para a previsão de dividendos
    assert pedidos[0][0] == "ITSA4" and pedidos[0][1] <= "2026-02-20"


def test_segunda_rodada_busca_so_o_fim(con):
    _comprar(con, "2024-03-05")
    buscar, pedidos = _falsa([_resposta([("2024-02-26", 9.0), ("2026-03-02", 10.0)]),
                              _resposta([("2026-03-02", 10.5), ("2026-03-03", 11.0)])])
    historico.atualizar(con, buscar)
    historico.atualizar(con, buscar)
    assert len(pedidos) == 2 and "2026-01-01" < pedidos[1][1] <= "2026-03-02"
    assert _precos(con) == [("2024-02-26", 9.0), ("2026-03-02", 10.5), ("2026-03-03", 11.0)]


def test_operacao_mais_antiga_importada_depois_refaz(con):
    _comprar(con, "2026-03-02")
    buscar, pedidos = _falsa([_resposta([("2025-02-20", 9.0), ("2026-03-02", 10.0)])])
    historico.atualizar(con, buscar)
    _comprar(con, "2024-03-05")
    historico.atualizar(con, buscar)
    assert pedidos[1][1] < "2024-03-05"


def test_ativo_vendido_continua_e_renda_fixa_nao(con):
    _comprar(con)
    banco.registrar_operacao(con, "2026-03-10", "ITSA4", "venda", 10, 1200)
    banco.registrar_operacao(con, "2026-03-02", "TESOURO IPCA+ 2035", "compra", 1, 100000, tipo="Renda fixa")
    buscar, pedidos = _falsa([_resposta([("2026-03-02", 10.0)])])
    assert historico.atualizar(con, buscar)["ok"] == 1
    assert [t for t, _ in pedidos] == ["ITSA4"]


def test_falha_mantem_o_antigo(con):
    _comprar(con)
    buscar, _ = _falsa([_resposta([("2026-03-02", 10.0)], [("2026-03-03", 0.25)]),
                        ConnectionError("Yahoo fora do ar")])
    historico.atualizar(con, buscar)
    assert historico.atualizar(con, buscar) == {"ok": 0, "falhas": ["ITSA4"]}
    assert _precos(con) == [("2026-03-02", 10.0)]
    assert _eventos(con) == [("2026-03-03", "dividendo", 0.25)]


def test_ativo_sem_historico(con):
    _comprar(con)
    buscar, _ = _falsa([_resposta()])
    assert historico.atualizar(con, buscar) == {"ok": 0, "falhas": ["ITSA4"]}
    assert _precos(con) == [] and _eventos(con) == []


def test_desdobramento_novo_refaz(con):
    _comprar(con, "2024-03-05")
    primeira = _resposta([("2024-03-05", 20.0), ("2026-03-02", 22.0)], [("2025-06-02", 1.0)])
    fim = _resposta([("2026-03-02", 11.0), ("2026-03-09", 12.0)], desdobramentos=[("2026-03-09", 2.0)])
    # o Yahoo passa a devolver tudo dividido por 2
    tudo = _resposta([("2024-03-05", 10.0), ("2026-03-02", 11.0), ("2026-03-09", 12.0)],
                     [("2025-06-02", 0.5)], [("2026-03-09", 2.0)])
    buscar, pedidos = _falsa([primeira, fim, tudo, _resposta([("2026-03-09", 12.0)],
                                                             desdobramentos=[("2026-03-09", 2.0)])])
    historico.atualizar(con, buscar)
    assert historico.atualizar(con, buscar) == {"ok": 1, "falhas": []}
    assert len(pedidos) == 3 and pedidos[2][1] < "2024-03-05"
    assert _precos(con) == [("2024-03-05", 20.0), ("2026-03-02", 22.0), ("2026-03-09", 12.0)]
    assert ("2025-06-02", "dividendo", 0.5) in _eventos(con)
    # desdobramento já conhecido não refaz de novo
    historico.atualizar(con, buscar)
    assert len(pedidos) == 4


def test_falha_ao_refazer_tenta_de_novo_depois(con):
    _comprar(con, "2024-03-05")
    fim = _resposta([("2026-03-09", 12.0)], desdobramentos=[("2026-03-09", 2.0)])
    buscar, pedidos = _falsa([_resposta([("2024-03-05", 20.0), ("2026-03-02", 22.0)]),
                              fim, ConnectionError("caiu"), fim])
    historico.atualizar(con, buscar)
    assert historico.atualizar(con, buscar)["falhas"] == ["ITSA4"]
    assert _eventos(con) == []      # o desdobramento não fica marcado como visto
    historico.atualizar(con, buscar)
    assert len(pedidos) == 5        # busca o fim, vê o desdobramento e refaz
