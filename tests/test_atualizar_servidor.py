"""deploy/atualizar.sh num repositório descartável, com pip, testes, sudo e systemctl de mentira."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).parents[1] / "deploy"
DESISTIU = "Nada mudou. Me mande o print desta tela."
# começo do script que está no servidor (972f1a0): baixa, e só então passa a vez para o novo, sem dizer de onde veio
ANTIGO = """#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [ "${ROBO_SCRIPT_ATUALIZADO:-}" != "1" ]; then
    echo "==> Baixando atualizações do GitHub"
    git pull --ff-only
    exec env ROBO_SCRIPT_ATUALIZADO=1 bash "$0" "$@"
fi
echo "script antigo até o fim"
"""
FALSOS = {
    "sudo": 'if [ "$1" = tee ]; then cat >/dev/null; echo "instala $2" >> "$REGISTRO"; else "$@"; fi',
    "systemctl": 'echo "systemctl $*" >> "$REGISTRO"; [ -z "${FALHA_SERVICO:-}" ] || [ "$*" != "restart $FALHA_SERVICO" ]',
    "pip": 'echo "pip $(cat requirements.txt) $(git rev-parse HEAD)" >> "$REGISTRO"\n'
           '[ -z "${FALHA_PIP:-}" ] || [ "$(cat requirements.txt)" != "$FALHA_PIP" ]',
    "python": 'echo "python $*" >> "$REGISTRO"\n'
              'case "$*" in\n'
              '  *pytest*) if [ -n "${CAI:-}" ]; then kill -9 $PPID; exit 1; fi; if [ -n "${MEXE:-}" ]; then echo mexido >> "$MEXE"; fi; [ -z "${FALHA_TESTES:-}" ];;\n'
              '  *backup*) [ -z "${FALHA_BACKUP:-}" ];;\n'
              '  *rotina_pessoal*) [ -z "${FALHA_ROTINA:-}" ];;\n'
              'esac',
}

pytestmark = pytest.mark.skipif(not (shutil.which("git") and shutil.which("bash")), reason="precisa de git e bash")


class Servidor:
    def __init__(self, pasta: Path, antigo: bool = False):
        self.origem, self.aqui, self.registro = pasta / "origem", pasta / "servidor", pasta / "registro.txt"
        falsos = pasta / "falsos"
        falsos.mkdir()
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "ROBO_"))},
                    "PATH": f"{falsos}:{os.environ['PATH']}", "HOME": str(pasta), "REGISTRO": str(self.registro),
                    "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
                    **{f"GIT_{q}_{c}": "teste@exemplo.com" for q in ("AUTHOR", "COMMITTER") for c in ("NAME", "EMAIL")}}
        for nome in ("sudo", "systemctl"):
            self._programa(falsos / nome, FALSOS[nome])
        shutil.copytree(DEPLOY, self.origem / "deploy")
        self.novo = (self.origem / "deploy/atualizar.sh").read_text(encoding="utf-8")
        if antigo:
            (self.origem / "deploy/atualizar.sh").write_text(ANTIGO, encoding="utf-8")
        (self.origem / ".gitignore").write_text(".venv/\n")
        (self.origem / "notas.txt").write_text("a\n")
        self.git(self.origem, "init", "-q", "-b", "main")
        self.publicar("v1")
        self.git(pasta, "clone", "-q", str(self.origem), str(self.aqui))
        (self.aqui / ".venv/bin").mkdir(parents=True)
        for nome in ("pip", "python"):
            self._programa(self.aqui / ".venv/bin" / nome, FALSOS[nome])

    @staticmethod
    def _programa(caminho: Path, corpo: str) -> None:
        caminho.write_text(f"#!/usr/bin/env bash\n{corpo}\n", encoding="utf-8")
        caminho.chmod(0o755)

    def git(self, onde: Path, *args) -> str:
        return subprocess.run(["git", *args], cwd=onde, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def publicar(self, versao: str) -> str:
        """Um commit no GitHub: requirements.txt e codigo.txt com o nome da versão."""
        for nome in ("requirements.txt", "codigo.txt"):
            (self.origem / nome).write_text(versao)
        (self.origem / "deploy/atualizar.sh").write_text(
            self.novo if versao != "v1" else (self.origem / "deploy/atualizar.sh").read_text(encoding="utf-8"), encoding="utf-8")
        self.git(self.origem, "add", "-A")
        self.git(self.origem, "commit", "-q", "-m", versao)
        return self.git(self.origem, "rev-parse", "HEAD")

    def rodar(self, **env):
        self.registro.write_text("")
        r = subprocess.run(["bash", "deploy/atualizar.sh"], cwd=self.aqui, env={**self.env, **env}, capture_output=True,
                           text=True, timeout=60)
        self.passos = self.registro.read_text().splitlines()
        return r

    @property
    def versao(self) -> str:
        return (self.aqui / "codigo.txt").read_text()

    def ordem(self, *trechos) -> list[int]:
        return [next(i for i, p in enumerate(self.passos) if t in p) for t in trechos]


@pytest.fixture(params=[False, True], ids=["script novo", "script antigo"])
def servidor(tmp_path, request):
    return Servidor(tmp_path, antigo=request.param)


REINICIOS = ("restart robo-telegram", "restart robo-painel", "restart robo-api")


def test_atualiza_na_ordem_com_os_precos_por_ultimo(servidor):
    servidor.publicar("v2")
    r = servidor.rodar()
    assert r.returncode == 0 and r.stdout.strip().endswith("Atualizado."), r.stdout + r.stderr
    assert servidor.versao == "v2"
    ordem = servidor.ordem("pip v2", "pytest", "comum.backup", "instala /etc/systemd/system/robo-telegram.service",
                           *REINICIOS, "rotina_pessoal")
    assert ordem == sorted(ordem) and ordem[-1] == len(servidor.passos) - 1


@pytest.mark.parametrize("falha", [{"FALHA_PIP": "v2"}, {"FALHA_TESTES": "1"}], ids=["pip", "testes"])
def test_falha_volta_para_o_que_estava_no_ar(servidor, falha):
    antes = servidor.git(servidor.aqui, "rev-parse", "HEAD")
    servidor.publicar("v2")
    servidor.publicar("v3")
    falha = {k: "v3" if k == "FALHA_PIP" else v for k, v in falha.items()}
    r = servidor.rodar(**falha)
    assert r.returncode != 0 and r.stdout.strip().endswith(DESISTIU), r.stdout + r.stderr
    assert servidor.git(servidor.aqui, "rev-parse", "HEAD") == antes and servidor.versao == "v1"
    ordem = servidor.ordem("pip v3", "pip v1", *REINICIOS)
    assert ordem == sorted(ordem)
    assert not any("backup" in p or "rotina" in p or "instala" in p for p in servidor.passos)
    # corrigido no GitHub, a próxima vez passa
    servidor.publicar("v4")
    assert servidor.rodar().returncode == 0 and servidor.versao == "v4"


def test_conexao_que_cai_no_meio_ainda_sabe_voltar(servidor):
    servidor.publicar("v2")
    assert servidor.rodar(CAI="1").returncode != 0 and servidor.versao == "v2"          # parou nos testes, com o código novo no disco
    r = servidor.rodar(FALHA_TESTES="1")
    assert r.returncode != 0 and DESISTIU in r.stdout and servidor.versao == "v1", r.stdout + r.stderr
    assert servidor.rodar().returncode == 0 and servidor.versao == "v2"
    assert servidor.rodar(FALHA_TESTES="1").returncode != 0 and servidor.versao == "v2"      # a marca antiga não ficou


def test_sem_nada_novo_nao_volta_para_versao_antiga(servidor):
    servidor.publicar("v2")
    servidor.env["GIT_COMMITTER_DATE"] = "2026-12-01T10:00:00-03:00"          # atualizou há dias
    assert servidor.rodar().returncode == 0
    del servidor.env["GIT_COMMITTER_DATE"]
    # "1": começado por um script antigo, que não diz de onde veio
    for env in ({}, {"ROBO_SCRIPT_ATUALIZADO": "1"}):
        if env:
            servidor.git(servidor.aqui, "fetch", "-q")
        r = servidor.rodar(FALHA_TESTES="1", **env)
        assert r.returncode != 0 and DESISTIU in r.stdout and servidor.versao == "v2"
    assert servidor.rodar().returncode == 0


def test_mudanca_local_nao_se_perde(servidor):
    notas = servidor.aqui / "notas.txt"
    notas.write_text("a\nminha anotação\n")
    servidor.publicar("v2")
    r = servidor.rodar(FALHA_TESTES="1")
    assert DESISTIU in r.stdout and servidor.versao == "v1" and "minha anotação" in notas.read_text()
    assert servidor.rodar().returncode == 0 and servidor.versao == "v2" and "minha anotação" in notas.read_text()


def test_mudanca_local_no_mesmo_arquivo_para_com_aviso(servidor):
    """O que a atualização trocou foi mexido no meio do caminho: voltar apagaria isso."""
    servidor.publicar("v2")
    r = servidor.rodar(FALHA_TESTES="1", MEXE="codigo.txt")
    assert r.returncode != 0 and DESISTIU not in r.stdout
    assert "Não voltei para a versão anterior" in r.stdout and "print" in r.stdout
    assert "mexido" in servidor.versao


def test_github_fora_do_ar_nao_mexe_em_nada(tmp_path):
    s = Servidor(tmp_path)
    shutil.move(s.origem, tmp_path / "longe")
    r = s.rodar()
    assert r.returncode != 0 and DESISTIU in r.stdout and s.passos == []


def test_backup_e_precos_que_falham_so_avisam(tmp_path):
    s = Servidor(tmp_path)
    s.publicar("v2")
    r = s.rodar(FALHA_BACKUP="1", FALHA_ROTINA="1")
    assert r.returncode == 0 and r.stdout.count("Aviso:") == 2 and "Atualizado." in r.stdout


def test_um_servico_que_nao_volta_nao_impede_os_outros(tmp_path):
    s = Servidor(tmp_path)
    s.publicar("v2")
    r = s.rodar(FALHA_SERVICO="robo-telegram")
    assert r.returncode != 0 and "robo-telegram" in r.stdout and "Atualizado." not in r.stdout
    assert s.ordem(*REINICIOS)
