import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from cerebro.longo_prazo import ia, indicadores, mercado, selo, universo
from comum import config
from comum.config import PASTA_CONFIG, ErroConfiguracao, carregar_config, validar_risco
from tests.conftest import DADOS

RISCO_OK = {
    "capital_inicial": 1500, "risco_por_operacao_pct": 1.0, "stop_diario_pct": 2.0,
    "max_posicoes_abertas": 3, "max_ordens_por_dia": 6,
    "max_valor_por_ordem_pct": 40, "stop_obrigatorio": True,
}


def test_config_do_projeto_carrega():
    cfg = carregar_config()
    assert cfg.risco.risco_por_operacao_pct == 1.5
    assert cfg.opera_acoes()
    # decisão da Fase 0: futuros só monitorados no teste real
    assert cfg.futuros_operaveis() == []
    assert set(cfg.futuros_monitorados()) == {"WIN", "WDO", "CCM", "SJC", "BGI"}


@pytest.mark.parametrize("campo,valor", [
    ("capital_inicial", 0),
    ("risco_por_operacao_pct", 0),
    ("risco_por_operacao_pct", 50),
    ("stop_diario_pct", 0.5),          # menor que o risco por operação
    ("max_posicoes_abertas", 0),
    ("max_valor_por_ordem_pct", 150),
    ("stop_obrigatorio", False),       # não pode desligar o stop
])
def test_risco_invalido_e_recusado(campo, valor):
    dados = {**RISCO_OK, campo: valor}
    with pytest.raises(ErroConfiguracao):
        validar_risco(dados)


def test_campo_faltando_e_recusado():
    dados = dict(RISCO_OK)
    del dados["stop_diario_pct"]
    with pytest.raises(ErroConfiguracao, match="stop_diario_pct"):
        validar_risco(dados)


def test_arquivo_ausente(tmp_path):
    with pytest.raises(ErroConfiguracao, match="não encontrado"):
        carregar_config(tmp_path)


def test_pasta_alternativa(tmp_path):
    for arq in PASTA_CONFIG.glob("*.yaml"):
        shutil.copy(arq, tmp_path)
    (tmp_path / "risco.yaml").write_text(yaml.safe_dump({**RISCO_OK, "capital_inicial": 2000}))
    assert carregar_config(tmp_path).risco.capital_inicial == 2000


# ---------- limites do longo prazo ----------

def test_limites_de_verdade_do_longo_prazo_sao_validos(monkeypatch):
    """O arquivo do servidor, com os números que o Brendon escolheu. Aqui só importa que sejam aceitos."""
    monkeypatch.setattr(config, "PASTA_CONFIG", PASTA_CONFIG)
    selo.carregar_limites(PASTA_CONFIG / "longo_prazo.yaml")
    indicadores.carregar_limites()
    mercado.carregar_periodos()
    ia._limites()
    universo._negociacao()


def test_copia_dos_testes_tem_os_mesmos_campos():
    """Campo novo num arquivo e não no outro. Os valores podem ser diferentes."""
    def campos(pasta):
        dados = yaml.safe_load((pasta / "longo_prazo.yaml").read_text(encoding="utf-8"))
        return {c: set(v) if isinstance(v, dict) and c != "sinonimos_setor" else None for c, v in dados.items()}
    assert campos(PASTA_CONFIG) == campos(DADOS)


# ---------- .env ----------

def _ligar(programa: str, tmp_path) -> str:
    """Liga o programa em outro processo, com um .env inventado, e diz se a chave da IA foi lida."""
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=inventada\n", encoding="utf-8")
    codigo = (f"import sys; from pathlib import Path; from comum import config; config.RAIZ = Path(sys.argv[1]); import {programa}; "
              "from cerebro.longo_prazo import ia; print(ia.ligada())")
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    r = subprocess.run([sys.executable, "-c", codigo, str(tmp_path)], cwd=Path(__file__).parents[1], env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_o_site_le_o_env_quando_liga(tmp_path):
    assert _ligar("cerebro.web.app", tmp_path) == "True"


def test_nenhum_teste_le_o_env_desta_maquina(monkeypatch):
    from tests import conftest
    monkeypatch.setattr(conftest, "_ler_env", lambda caminho: pytest.fail("leu o .env de verdade"))
    config.carregar_env()
