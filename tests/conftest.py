"""Vale para todos os testes: nenhuma busca de preço sai para a internet nem passa de um teste para o outro,
a IA de verdade nunca é chamada, o .env desta máquina nunca é lido e os limites do longo prazo são os de tests/dados.

data/, models/ e logs/ também não são os desta máquina (a atualização do servidor roda os testes ao lado dos dados de
verdade). São duas barreiras:
1. a raiz do projeto vira uma pasta temporária antes de qualquer outro módulo ser importado, e assim todas as
   constantes e os valores padrão das funções já nascem apontando para ela. É esvaziada depois de cada teste;
2. quem abrir as pastas de verdade por outro caminho recebe um erro, e o teste é reprovado mesmo que o engula."""

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

from comum import config

DADOS = Path(__file__).parent / "dados"
PROJETO = config.RAIZ
PASTAS_DE_DADOS = ("data", "models", "logs")

# aqui em cima, e não numa fixture: os módulos calculam os caminhos, e a API e o site leem o .env, ao serem importados
_temporaria = tempfile.TemporaryDirectory(prefix="testes-", ignore_cleanup_errors=True)
config.RAIZ = RAIZ_DE_TESTE = Path(_temporaria.name).resolve()
shutil.copytree(PROJETO / "config", config.RAIZ / "config")
ENVS_DE_VERDADE, _ler_env = (PROJETO / ".env", config.RAIZ / ".env"), config.load_dotenv
config.load_dotenv = lambda caminho: caminho not in ENVS_DE_VERDADE and _ler_env(caminho)   # o de uma pasta de teste pode

DE_VERDADE = tuple(str(PROJETO / p) for p in PASTAS_DE_DADOS)
EVENTOS = {"open", "sqlite3.connect", "os.listdir", "os.scandir", "os.mkdir", "os.remove", "os.rename", "os.rmdir",
           "os.link", "os.symlink", "os.chmod", "os.utime", "os.truncate", "shutil.rmtree"}
acessos: list[str] = []         # às pastas de verdade


def _barrar(evento: str, dados: tuple) -> None:
    """Python avisa aqui antes de mexer em qualquer arquivo (sys.addaudithook)."""
    if evento not in EVENTOS:
        return
    for x in dados[:2]:
        if not isinstance(x, (str, bytes, os.PathLike)):
            continue
        x = os.fsdecode(x).removeprefix("file:").split("?")[0]
        # o rmtree entra na pasta e apaga pelo nome solto, que não é relativo à pasta do projeto
        if os.sep not in x and (any(isinstance(d, int) and d > 2 for d in dados[1:]) or evento == "open" and dados[1] is None):
            continue
        caminho = os.path.abspath(x)
        if caminho in DE_VERDADE or caminho.startswith(tuple(p + os.sep for p in DE_VERDADE)):
            acessos.append(f"{evento} {caminho}")
            raise PermissionError(f"um teste mexeu na pasta de verdade: {caminho}")


sys.addaudithook(_barrar)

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
def sem_dados_de_verdade():
    """Cada teste começa com data/, models/ e logs/ vazias. Quem precisa de um arquivo lá grava o seu."""
    for p in PASTAS_DE_DADOS:
        shutil.rmtree(RAIZ_DE_TESTE / p, ignore_errors=True)
        (RAIZ_DE_TESTE / p).mkdir(exist_ok=True)
    acessos.clear()
    yield
    assert not acessos, f"o teste mexeu nas pastas de verdade: {acessos}"


@pytest.fixture(autouse=True)
def sem_yahoo(monkeypatch):
    monkeypatch.setattr(cotacoes, "buscar_yahoo", lambda tickers: {})
    monkeypatch.setattr(cotacoes, "atualizador", cotacoes.Atualizador())


@pytest.fixture(autouse=True)
def sem_ia(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ia, "_criar_cliente", lambda: pytest.fail("IA de verdade num teste"))
