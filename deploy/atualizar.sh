#!/usr/bin/env bash
# Baixa a versão mais nova do código, roda os testes e reinicia o robô.
# Uso (no servidor, dentro da pasta do projeto):  bash deploy/atualizar.sh
set -euo pipefail
cd "$(dirname "$0")/.."

echo "==> Baixando atualizações do GitHub"
git pull --ff-only
echo "==> Instalando bibliotecas novas (se houver)"
.venv/bin/pip install --quiet -r requirements.txt
echo "==> Rodando os testes"
.venv/bin/python -m pytest -q
echo "==> Reiniciando o bot"
sudo systemctl restart robo-telegram
sudo systemctl --no-pager --lines=0 status robo-telegram | head -3
echo "Atualizado."
