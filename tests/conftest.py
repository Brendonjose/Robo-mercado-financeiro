"""Vale para todos os testes: nenhuma busca de preço sai para a internet nem passa de um teste para o outro."""

import pytest

from cerebro.investimentos import cotacoes


@pytest.fixture(autouse=True)
def sem_yahoo(monkeypatch):
    monkeypatch.setattr(cotacoes, "buscar_yahoo", lambda tickers: {})
    monkeypatch.setattr(cotacoes, "atualizador", cotacoes.Atualizador())
