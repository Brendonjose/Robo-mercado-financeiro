"""O JavaScript do site: sintaxe de todo arquivo e a tela Início num navegador, com dados inventados.

Sem Node ou sem Playwright na máquina, os testes são pulados.
"""

import os
import shutil
import subprocess
import threading
import time
from datetime import date
from pathlib import Path

import pytest
import uvicorn

from cerebro.financas import banco as fin, dividas, fixas
from cerebro.investimentos import banco as inv
from cerebro.web.app import app
from tests.test_web import HOJE, con, site  # noqa: F401  (fixtures)

NODE = shutil.which("node")
ESTATICOS = Path(__file__).parents[1] / "cerebro" / "web" / "static"
ROTEIRO = Path(__file__).with_name("navegador_inicio.js")

pytestmark = pytest.mark.skipif(not NODE, reason="Node não instalado")


@pytest.mark.parametrize("arquivo", sorted(ESTATICOS.rglob("*.js")), ids=lambda a: a.name)
def test_sintaxe(arquivo):
    r = subprocess.run([NODE, "--check", str(arquivo)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


def _ambiente() -> dict:
    """Ambiente em que o Node acha o Playwright instalado junto com ele."""
    globais = Path(NODE).resolve().parents[1] / "lib" / "node_modules"
    return {**os.environ, "NODE_PATH": os.pathsep.join(filter(None, [os.environ.get("NODE_PATH"), str(globais)]))}


@pytest.fixture
def endereco(site):  # noqa: F811
    servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    linha = threading.Thread(target=servidor.run, daemon=True)
    linha.start()
    limite = time.monotonic() + 10
    while not servidor.started and linha.is_alive() and time.monotonic() < limite:
        time.sleep(0.05)
    assert servidor.started
    yield f"http://127.0.0.1:{servidor.servers[0].sockets[0].getsockname()[1]}/"
    servidor.should_exit = True
    linha.join(10)


def _semear(con):  # noqa: F811
    conta = fin.contas(con)[0]["id"]
    dividas.salvar(con, "Carro", "2026-12-01", 90_037, 24, 28, conta)
    fixas.salvar(con, "Internet", 11_990, 28, conta, "Contas da casa", "2026-12")
    inv.registrar_operacao(con, "2024-06-03", "ALFA3", "compra", 100, 2000)
    con.execute("INSERT INTO inv_cotacoes (ticker, data, preco, fonte) VALUES ('ALFA3', ?, 2550, 'yahoo')",
                (HOJE.isoformat(),))
    # começa em junho: janeiro cai em posição ímpar, que o ECharts pula ao medir a altura dos rótulos
    for ano in (2024, 2025, 2026):
        for mes in range(6 if ano == 2024 else 1, 13):
            inv.registrar_provento(con, date(ano, mes, 10).isoformat(), "ALFA3", "dividendo", 4_500 + mes * 100)
    con.commit()


def test_inicio_no_navegador(con, endereco):  # noqa: F811
    if subprocess.run([NODE, "-e", "require('playwright')"], env=_ambiente(), capture_output=True).returncode:
        pytest.skip("Playwright não instalado")
    _semear(con)
    r = subprocess.run([NODE, str(ROTEIRO), endereco], env=_ambiente(), capture_output=True, text=True, timeout=90)
    if r.returncode == 77:
        pytest.skip("navegador não abriu: " + r.stdout[:200])
    assert r.returncode == 0, "\n" + r.stdout + r.stderr
