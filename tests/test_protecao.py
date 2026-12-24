"""Os testes rodam também no servidor, onde data/, models/ e logs/ são os de verdade: nenhum pode ler nem mexer neles."""

import importlib
import inspect
import os
import pkgutil
import shutil
import sqlite3
from pathlib import Path

import pytest

from comum import config

PROJETO = Path(__file__).resolve().parents[1]
DE_VERDADE = [PROJETO / p for p in ("data", "models", "logs")]


def _modulos():
    for pacote in ("cerebro", "comum", "executor"):
        for m in pkgutil.walk_packages([str(PROJETO / pacote)], f"{pacote}."):
            if m.name == "cerebro.painel.app":          # é um roteiro do Streamlit: importar já o executa
                continue
            try:
                yield importlib.import_module(m.name)
            except ModuleNotFoundError as e:            # MetaTrader5 só existe no Windows
                assert e.name == "MetaTrader5"


def _caminhos(modulo):
    """Constantes do módulo e valores padrão das funções dele."""
    for nome, valor in vars(modulo).items():
        yield nome, valor
        if inspect.isfunction(valor):
            for p in inspect.signature(valor).parameters.values():
                yield f"{nome}({p.name})", p.default


def test_nenhum_caminho_do_programa_aponta_para_as_pastas_de_verdade():
    caminhos = [(f"{m.__name__}.{nome}", v) for m in _modulos() for nome, v in _caminhos(m) if isinstance(v, Path)]
    assert [n for n, v in caminhos if any(v.is_relative_to(p) for p in DE_VERDADE)] == []
    assert len([n for n, v in caminhos if v.is_relative_to(config.RAIZ)]) > 20         # achou as constantes


@pytest.mark.parametrize("acesso", [
    lambda p: (p / ".gitkeep").read_text(),
    lambda p: (p / "novo.txt").write_text("x"),
    lambda p: list(p.iterdir()),
    lambda p: (p / "nova").mkdir(),
    lambda p: (p / "nao_existe").unlink(),
    lambda p: sqlite3.connect(p / "novo.db"),
    lambda p: sqlite3.connect(f"file:{p / 'novo.db'}?mode=ro", uri=True),
    lambda p: open(os.path.relpath(p / ".gitkeep")),
])
@pytest.mark.parametrize("pasta", DE_VERDADE, ids=lambda p: p.name)
def test_acesso_direto_as_pastas_de_verdade_e_barrado(acesso, pasta):
    from tests import conftest
    with pytest.raises(PermissionError, match="de verdade"):
        acesso(pasta)
    assert conftest.acessos
    conftest.acessos.clear()                            # senão este teste também seria reprovado


def test_erro_engolido_tambem_reprova():
    from tests import conftest
    assert list((PROJETO / "data").glob("*")) == []     # o glob engole o erro e diz que não há nada
    assert conftest.acessos
    conftest.acessos.clear()


def test_apagar_pasta_de_teste_com_os_mesmos_nomes_pode(tmp_path):
    for p in DE_VERDADE:
        (tmp_path / "copia" / p.name / "data").mkdir(parents=True)
    shutil.rmtree(tmp_path / "copia")


@pytest.mark.parametrize("vez", [1, 2])
def test_o_que_um_teste_grava_nao_passa_para_o_outro(vez):
    assert list((config.RAIZ / "data").iterdir()) == []
    (config.RAIZ / "data" / "robo.db").write_text("x")
