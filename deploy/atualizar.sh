#!/usr/bin/env bash
# Baixa a versão mais nova do código, roda os testes e reinicia o robô.
# Uso (no servidor, dentro da pasta do projeto):  bash deploy/atualizar.sh
set -euo pipefail
cd "$(dirname "$0")/.."

# 1ª parte: baixa o código novo e se reinicia com a versão nova deste script
# (sem isso, o bash continuaria executando a versão antiga que já leu).
if [ "${ROBO_SCRIPT_ATUALIZADO:-}" != "1" ]; then
    echo "==> Baixando atualizações do GitHub"
    git pull --ff-only
    exec env ROBO_SCRIPT_ATUALIZADO=1 bash "$0" "$@"
fi

echo "==> Instalando bibliotecas novas (se houver)"
.venv/bin/pip install --quiet -r requirements.txt
echo "==> Rodando os testes"
.venv/bin/python -m pytest -q
echo "==> Reinstalando serviços e agendamentos (se mudaram)"
PASTA="$(pwd)"; USUARIO="$(whoami)"
for arq in robo-telegram.service robo-coleta.service robo-coleta.timer; do
    sed "s|__PASTA__|$PASTA|g; s|__USUARIO__|$USUARIO|g" "deploy/$arq" \
        | sudo tee "/etc/systemd/system/$arq" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now robo-coleta.timer >/dev/null
echo "==> Reiniciando o bot"
sudo systemctl restart robo-telegram
sudo systemctl --no-pager --lines=0 status robo-telegram | head -3
if systemctl is-enabled --quiet robo-painel 2>/dev/null; then
    echo "==> Reiniciando o painel"
    sed "s|__PASTA__|$PASTA|g; s|__USUARIO__|$USUARIO|g" deploy/robo-painel.service \
        | sudo tee /etc/systemd/system/robo-painel.service >/dev/null
    sudo systemctl daemon-reload
    sudo systemctl restart robo-painel
fi
echo "Atualizado."
