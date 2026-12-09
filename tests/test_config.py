import shutil

import pytest
import yaml

from comum.config import PASTA_CONFIG, ErroConfiguracao, carregar_config, validar_risco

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
