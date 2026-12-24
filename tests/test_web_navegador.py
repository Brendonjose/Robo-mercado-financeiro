"""O JavaScript do site: sintaxe de todo arquivo e as telas num navegador, com dados inventados.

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
from cerebro.investimentos import banco as inv, cotacoes
from cerebro.web import envios
from cerebro.web.app import app
from tests.test_web import HOJE, con, site  # noqa: F401  (fixtures)

NODE = shutil.which("node")
ESTATICOS = Path(__file__).parents[1] / "cerebro" / "web" / "static"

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


def _roteiro(arquivo: str, *args) -> None:
    if subprocess.run([NODE, "-e", "require('playwright')"], env=_ambiente(), capture_output=True).returncode:
        pytest.skip("Playwright não instalado")
    r = subprocess.run([NODE, str(Path(__file__).with_name(arquivo)), *map(str, args)], env=_ambiente(), capture_output=True,
                       text=True, timeout=90)
    if r.returncode == 77:
        pytest.skip("navegador não abriu: " + r.stdout[:200])
    assert r.returncode == 0, "\n" + r.stdout + r.stderr


def test_inicio_no_navegador(con, endereco):  # noqa: F811
    _semear(con)
    _roteiro("navegador_inicio.js", endereco)


def test_robo_e_cabecalho_estreito_no_navegador(con, endereco, monkeypatch, tmp_path):  # noqa: F811
    from comum import estado
    from tests.robo_inventado import parar_relogio, semear
    _semear(con)
    parar_relogio(monkeypatch)
    monkeypatch.setattr(envios, "PASTA", tmp_path / "envios")
    semear(estado.CAMINHO_PADRAO)
    _roteiro("navegador_robo.js", endereco, "", "apagar", "gastos", "investimentos", "dividendos", "gastos/contas")


def test_contas_e_gastos_no_navegador(con, endereco, tmp_path, monkeypatch):  # noqa: F811
    _semear(con)
    monkeypatch.setattr(envios, "PASTA", tmp_path / "envios")
    fin.lancar(con, "2026-12-09", "Mercado Bom", 50_00, "despesa", fin.contas(con)[0]["id"])
    for i in range(40):
        fin.lancar(con, "2026-11-03", f"Café {i}", 1_00, "despesa", fin.contas(con)[0]["id"])
    extrato = tmp_path / "extrato.csv"
    extrato.write_text("Data,Valor,Identificador,Descrição\n10/12/2026,-50.00,a1,MERCADO BOM LTDA\n"
                       "11/12/2026,-30.00,a2,Cinema\n", encoding="utf-8")
    _roteiro("navegador_contas.js", endereco, extrato)


def test_relatorios_no_navegador(con, endereco):  # noqa: F811
    _semear(con)
    conta = fin.contas(con)[0]["id"]
    fin.lancar(con, "2026-11-03", "Feira", 11_11, "despesa", conta)
    fin.lancar(con, "2026-12-03", "Feira", 12_12, "despesa", conta)
    _roteiro("navegador_relatorios.js", endereco)


def test_investimentos_e_dividendos_no_navegador(con, endereco):  # noqa: F811
    for n in range(10):                             # AAAA3 rende mais, JJJJ3 perde; os dois últimos são FII
        ticker, tipo = f"{chr(65 + n) * 4}{'11' if n > 7 else '3'}", "FII" if n > 7 else "Ações"
        inv.registrar_operacao(con, "2025-02-03", ticker, "compra", 10 + n, 2_000, tipo=tipo, corretora="Rico")
        con.execute("INSERT INTO inv_cotacoes (ticker, data, preco, fonte) VALUES (?, ?, ?, 'yahoo')",
                    (ticker, HOJE.isoformat(), 2_900 - 150 * n))
        for mes in range(1, 12):
            con.execute("INSERT INTO inv_eventos_cota VALUES (?, ?, 'dividendo', 0.2)", (ticker, f"2026-{mes:02d}-05"))
            inv.registrar_provento(con, f"2026-{mes:02d}-10", ticker, "Dividendo", 100 * (n + 1) + mes)
    con.execute("INSERT INTO inv_eventos_cota VALUES ('CCCC3', '2026-04-06', 'desdobramento', 2)")
    con.commit()
    _roteiro("navegador_investimentos.js", endereco)


def test_preco_automatico_no_navegador(con, endereco, monkeypatch):  # noqa: F811
    inv.registrar_operacao(con, "2026-01-05", "ALFA3", "compra", 100, 2000)
    monkeypatch.setattr(cotacoes, "buscar_yahoo", lambda ts: {"ALFA3": (HOJE.isoformat(), 25.0)})
    inv.registrar_operacao(con, "2026-01-05", "BETA11", "compra", 1, 9000, tipo="FII")      # o Yahoo não responde por este
    con.execute("INSERT INTO inv_cotacoes (ticker, data, preco, fonte, preco_em) VALUES ('BETA11', ?, 9100, 'yahoo', ?)",
                (HOJE.isoformat(), f"{HOJE}T10:30:00-03:00"))
    con.commit()
    _roteiro("navegador_precos.js", endereco)


def test_longo_prazo_no_navegador(con, endereco, monkeypatch):  # noqa: F811
    from cerebro.coleta import cotahist
    from cerebro.longo_prazo import ciclo, mercado
    from tests import longo_prazo_inventado as lp
    lp.parar_relogio(monkeypatch)
    ciclo.criar_tabelas(con)
    con_m = mercado.conectar()
    lp.semear_mercado(con_m, cotahist.PASTA_PRECOS)
    lp.semear_ia(con_m)
    lp.semear_carteira(con)
    rel = ciclo.montar_relatorio(con, con_m, HOJE)
    con_m.close()
    ciclo.guardar_relatorio(con, rel)
    _roteiro("navegador_longo_prazo.js", endereco, rel["compras"][0]["ticker"])
