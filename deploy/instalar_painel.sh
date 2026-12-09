#!/usr/bin/env bash
# Instala o painel web com HTTPS e senha (Caddy + Streamlit).
# Uso (no servidor, dentro da pasta do projeto):  bash deploy/instalar_painel.sh
# Pode rodar de novo: serve também para TROCAR A SENHA do painel.
set -euo pipefail
cd "$(dirname "$0")/.."
PASTA="$(pwd)"; USUARIO="$(whoami)"

ler_env() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"' || true; }
gravar_env() {
    if grep -qE "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi
}

echo "==> 1/6 Endereço e usuário do painel"
DOMINIO="$(ler_env PAINEL_DOMINIO)"
if [ -z "$DOMINIO" ]; then
    read -rp "Endereço do DuckDNS (ex.: meurobo.duckdns.org): " DOMINIO
    gravar_env PAINEL_DOMINIO "$DOMINIO"
fi
LOGIN="$(ler_env PAINEL_USUARIO)"
if [ -z "$LOGIN" ]; then
    read -rp "Nome de usuário para entrar no painel (ex.: brendon): " LOGIN
    gravar_env PAINEL_USUARIO "$LOGIN"
fi
echo "   endereço: https://$DOMINIO   usuário: $LOGIN"

echo "==> 2/6 Conferindo se o endereço aponta para este servidor"
IP_SERVIDOR="$(curl -s --max-time 10 https://checkip.amazonaws.com || true)"
IP_DOMINIO="$(getent hosts "$DOMINIO" | awk '{print $1}' | head -1 || true)"
if [ -n "$IP_SERVIDOR" ] && [ "$IP_SERVIDOR" != "$IP_DOMINIO" ]; then
    echo "   ⚠️  $DOMINIO aponta para '${IP_DOMINIO:-nada}', mas este servidor é $IP_SERVIDOR."
    echo "   Ajuste o IP no site do DuckDNS (Guia 9, passo 1), espere 1 minuto e rode de novo."
    exit 1
fi
echo "   ok ($IP_SERVIDOR)"

echo "==> 3/6 Instalando as bibliotecas e o Caddy"
.venv/bin/pip install --quiet -r requirements.txt
command -v caddy >/dev/null || sudo DEBIAN_FRONTEND=noninteractive apt-get install -y caddy

echo "==> 4/6 Senha do painel (não aparece enquanto você digita)"
while true; do
    read -rsp "Senha (mínimo 12 caracteres): " SENHA; echo
    read -rsp "Repita a senha: " SENHA2; echo
    if [ "$SENHA" != "$SENHA2" ]; then echo "   As senhas não batem. De novo."; continue; fi
    if [ "${#SENHA}" -lt 12 ]; then echo "   Muito curta. De novo."; continue; fi
    break
done
HASH="$(caddy hash-password --plaintext "$SENHA")"   # guarda só o "embaralhado" (hash), nunca a senha
unset SENHA SENHA2

echo "==> 5/6 Configurando o Caddy (HTTPS automático)"
sed "s|__DOMINIO__|$DOMINIO|; s|__USUARIO__|$LOGIN|; s|__HASH__|$HASH|" deploy/Caddyfile.modelo \
    | sudo tee /etc/caddy/Caddyfile >/dev/null
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
sudo systemctl enable caddy >/dev/null
sudo systemctl reload caddy || sudo systemctl restart caddy

echo "==> 6/6 Ligando o painel"
sed "s|__PASTA__|$PASTA|g; s|__USUARIO__|$USUARIO|g" deploy/robo-painel.service \
    | sudo tee /etc/systemd/system/robo-painel.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable robo-painel >/dev/null
sudo systemctl restart robo-painel
sleep 5
sudo systemctl --no-pager --lines=0 status robo-painel | head -3

echo
echo "PRONTO! Abra no celular: https://$DOMINIO"
echo "(na primeira vez o certificado pode levar até 1 minuto para sair)"
