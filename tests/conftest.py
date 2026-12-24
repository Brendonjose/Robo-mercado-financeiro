"""Vale para todos os testes: nenhuma busca de preço sai para a internet nem passa de um teste para o outro,
e a IA de verdade nunca é chamada."""

import pytest

from cerebro.investimentos import cotacoes
from cerebro.longo_prazo import ia


@pytest.fixture(autouse=True)
def sem_yahoo(monkeypatch):
    monkeypatch.setattr(cotacoes, "buscar_yahoo", lambda tickers: {})
    monkeypatch.setattr(cotacoes, "atualizador", cotacoes.Atualizador())


@pytest.fixture(autouse=True)
def sem_ia(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ia, "_criar_cliente", lambda: pytest.fail("IA de verdade num teste"))
