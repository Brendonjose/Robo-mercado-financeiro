#!/usr/bin/env bash
# Instala o robô no servidor Linux (EC2, Ubuntu 24.04).
# Uso (dentro da pasta do projeto, no servidor):  bash deploy/instalar_servidor.sh
# Pode rodar de novo sem problema: ele pula o que já estiver feito.
set -euo pipefail

PASTA="$(cd "$(dirname "$0")/.." && pwd)"
USUARIO="$(whoami)"
cd "$PASTA"

echo "==> 1/7 Atualizando o sistema e instalando o básico"
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get upgrade -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y python3-venv python3-pip git unattended-upgrades

echo "==> 2/7 Ajustando o relógio para o horário de Brasília"
sudo timedatectl set-timezone America/Sao_Paulo || echo "   (não foi possível ajustar o fuso; seguindo)"

echo "==> 3/7 Criando memória extra (swap de 2 GB)"
if ! swapon --show 2>/dev/null | grep -q /swapfile; then
    sudo fallocate -l 2G /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
    sudo swapon /swapfile
    grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
else
    echo "   swap já existe"
fi

echo "==> 4/7 Criando o ambiente virtual e instalando as bibliotecas"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt

echo "==> 5/7 Rodando os testes automáticos"
.venv/bin/python -m pytest -q

echo "==> 6/7 Registrando o bot do Telegram como serviço (liga sozinho)"
if [ ! -f .env ]; then
    cp .env.example .env
fi
chmod 600 .env
sed "s|__PASTA__|$PASTA|g; s|__USUARIO__|$USUARIO|g" deploy/robo-telegram.service \
    | sudo tee /etc/systemd/system/robo-telegram.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable robo-telegram >/dev/null

echo "==> 7/7 Agendando a coleta diária de dados (seg a sáb, 21:30)"
for arq in robo-coleta.service robo-coleta.timer; do
    sed "s|__PASTA__|$PASTA|g; s|__USUARIO__|$USUARIO|g" "deploy/$arq" \
        | sudo tee "/etc/systemd/system/$arq" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now robo-coleta.timer >/dev/null

if grep -qE '^TELEGRAM_TOKEN=.+' .env && grep -qE '^TELEGRAM_CHAT_ID=.+' .env; then
    sudo systemctl restart robo-telegram
    echo
    echo "PRONTO! O bot está ligado. Envie /status no Telegram."
else
    echo
    echo "QUASE PRONTO: falta preencher o arquivo .env."
    echo "  1) nano .env   (coloque TELEGRAM_TOKEN e TELEGRAM_CHAT_ID; salvar: Ctrl+O, Enter; sair: Ctrl+X)"
    echo "  2) sudo systemctl restart robo-telegram"
fi
