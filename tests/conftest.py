"""Vale para todos os testes: nenhuma busca de preço sai para a internet nem passa de um teste para o outro,
a IA de verdade nunca é chamada, o .env desta máquina nunca é lido e os limites do longo prazo são os de tests/dados."""

from pathlib import Path

import pytest

from comum import config

DADOS = Path(__file__).parent / "dados"
# aqui em cima, e não numa fixture: a API e o site leem o .env já ao serem importados
ENV_DE_VERDADE, _ler_env = config.RAIZ / ".env", config.load_dotenv
config.load_dotenv = lambda caminho: caminho != ENV_DE_VERDADE and _ler_env(caminho)        # o de uma pasta de teste pode

from cerebro.investimentos import cotacoes
from cerebro.longo_prazo import ia, selo


@pytest.fixture(autouse=True, scope="session")
def limites_fixos():
    """Mudar um limite em config/longo_prazo.yaml não pode derrubar os testes, que travam a atualização do servidor."""
    with pytest.MonkeyPatch.context() as m:
        for modulo in (config, selo):
            m.setattr(modulo, "PASTA_CONFIG", DADOS)
        yield


@pytest.fixture(autouse=True)
def sem_yahoo(monkeypatch):
    monkeypatch.setattr(cotacoes, "buscar_yahoo", lambda tickers: {})
    monkeypatch.setattr(cotacoes, "atualizador", cotacoes.Atualizador())


@pytest.fixture(autouse=True)
def sem_ia(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ia, "_criar_cliente", lambda: pytest.fail("IA de verdade num teste"))
