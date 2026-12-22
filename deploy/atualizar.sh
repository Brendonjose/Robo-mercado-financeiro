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
for arq in robo-telegram.service robo-coleta.service robo-coleta.timer robo-backup.service robo-backup.timer robo-vigia.service robo-vigia.timer robo-semanal.service robo-semanal.timer robo-ir.service robo-ir.timer robo-patrimonio.service robo-patrimonio.timer; do
    sed "s|__PASTA__|$PASTA|g; s|__USUARIO__|$USUARIO|g" "deploy/$arq" \
        | sudo tee "/etc/systemd/system/$arq" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now robo-coleta.timer robo-backup.timer robo-vigia.timer robo-semanal.timer robo-ir.timer robo-patrimonio.timer >/dev/null
echo "==> Atualizando preços e a foto do patrimônio"
timeout 600 .venv/bin/python -m cerebro.rotina_pessoal \
    || echo "Aviso: a rotina do patrimônio falhou; ela roda de novo às 20:00."
echo "==> Reiniciando o bot"
sudo systemctl restart robo-telegram
sudo systemctl --no-pager --lines=0 status robo-telegram | head -3
for serv in robo-painel robo-api; do
    if systemctl is-enabled --quiet "$serv" 2>/dev/null; then
        echo "==> Reiniciando $serv"
        sed "s|__PASTA__|$PASTA|g; s|__USUARIO__|$USUARIO|g" "deploy/$serv.service" \
            | sudo tee "/etc/systemd/system/$serv.service" >/dev/null
        sudo systemctl daemon-reload
        sudo systemctl restart "$serv"
    fi
done
echo "Atualizado."
