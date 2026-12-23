"""Modelo do Caddy: limite de envio e o que o instalar_painel.sh lê de volta dele."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).parents[1] / "deploy"
HASH = "$2a$14$abcdefghijklmnopqrstuuPZbB1Zy3mVd4K2vQeXw9S0rT8uYiOaG"


def _preenchido() -> str:
    t = (DEPLOY / "Caddyfile.modelo").read_text(encoding="utf-8")
    for campo, valor in (("__DOMINIO__", "exemplo.duckdns.org"), ("__USUARIO__", "fulano"), ("__HASH__", HASH)):
        t = t.replace(campo, valor)
    return t


def test_limite_de_envio_acima_do_maior_arquivo_do_site():
    from cerebro.web import envios
    from cerebro.web.rotas import investimentos
    painel = _preenchido().split("handle {", 1)[1]                             # só no painel: a API fica como estava
    limite = int(re.search(r"request_body \{\s*max_size (\d+)MB\s*\}", painel)[1]) * 1_000_000
    assert limite == 16_000_000
    assert limite > max(investimentos.LIMITE_ARQUIVO, envios.LIMITE) + 100_000  # o formulário soma um pouco


def test_instalador_ainda_le_a_senha_guardada(tmp_path):
    if not shutil.which("awk"):
        pytest.skip("awk não instalado")
    arquivo = tmp_path / "Caddyfile"
    arquivo.write_text(_preenchido(), encoding="utf-8")
    programa = re.search(r"sudo awk '([^']+)'", (DEPLOY / "instalar_painel.sh").read_text(encoding="utf-8"))[1]
    r = subprocess.run(["awk", programa, str(arquivo)], capture_output=True, text=True, check=True)
    assert r.stdout.strip() == HASH


def test_caddy_aceita_o_modelo(tmp_path):
    if not shutil.which("caddy"):
        pytest.skip("Caddy não instalado")
    arquivo = tmp_path / "Caddyfile"
    arquivo.write_text(_preenchido(), encoding="utf-8")
    r = subprocess.run(["caddy", "validate", "--config", str(arquivo), "--adapter", "caddyfile"], capture_output=True,
                       text=True, timeout=30, env={**os.environ, "HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path)})
    assert r.returncode == 0, r.stderr


def test_rotina_de_longo_prazo_e_instalada_e_ativada():
    atualizar = (DEPLOY / "atualizar.sh").read_text(encoding="utf-8")
    instala = re.search(r"for arq in (.+); do", atualizar)[1].split()
    ativa = re.search(r"enable --now (.+?) >/dev/null", atualizar)[1].split()
    assert {"robo-longo-prazo.service", "robo-longo-prazo.timer"} <= set(instala) and "robo-longo-prazo.timer" in ativa
    assert all((DEPLOY / arquivo).exists() for arquivo in instala)
    servico = (DEPLOY / "robo-longo-prazo.service").read_text(encoding="utf-8")
    assert "python -m cerebro.longo_prazo.rotina" in servico and "Nice=10" in servico and "TimeoutStartSec=90min" in servico
    agenda = (DEPLOY / "robo-longo-prazo.timer").read_text(encoding="utf-8")
    assert "OnCalendar=Mon..Fri 22:15" in agenda and "Persistent=true" in agenda
