#!/usr/bin/env bash
# Instala o painel web com HTTPS e senha (Caddy + Streamlit) e a API do cérebro.
# Uso (no servidor, dentro da pasta do projeto):
#   bash deploy/instalar_painel.sh                 # instala, ou TROCA A SENHA do painel
#   bash deploy/instalar_painel.sh --manter-senha  # reinstala mantendo a senha atual
set -euo pipefail
cd "$(dirname "$0")/.."
PASTA="$(pwd)"; USUARIO="$(whoami)"

ler_env() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"' || true; }
gravar_env() {
    if grep -qE "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi
}

MANTER_SENHA=0
[ "${1:-}" = "--manter-senha" ] && MANTER_SENHA=1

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

echo "==> 4/6 Senha do painel e token da API"
if ! grep -qE '^API_TOKEN=.{32,}' .env; then
    gravar_env API_TOKEN "$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
    echo "   token da API criado e guardado no .env (não aparece aqui)"
fi
HASH=""
if [ "$MANTER_SENHA" = "1" ] && [ -f /etc/caddy/Caddyfile ]; then
    HASH="$(sudo awk '/basicauth/{f=1;next} f&&NF==2{print $2; exit}' /etc/caddy/Caddyfile)"
    [ -n "$HASH" ] && echo "   mantendo a senha atual do painel"
fi
while [ -z "$HASH" ]; do
    read -rsp "Senha (mínimo 12 caracteres): " SENHA; echo
    read -rsp "Repita a senha: " SENHA2; echo
    if [ "$SENHA" != "$SENHA2" ]; then echo "   As senhas não batem. De novo."; continue; fi
    if [ "${#SENHA}" -lt 12 ]; then echo "   Muito curta. De novo."; continue; fi
    HASH="$(caddy hash-password --plaintext "$SENHA")"   # guarda só o "embaralhado" (hash), nunca a senha
    unset SENHA SENHA2
done

echo "==> 5/6 Configurando o Caddy (HTTPS automático)"
sed "s|__DOMINIO__|$DOMINIO|; s|__USUARIO__|$LOGIN|; s|__HASH__|$HASH|" deploy/Caddyfile.modelo \
    | sudo tee /etc/caddy/Caddyfile >/dev/null
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
sudo systemctl enable caddy >/dev/null
sudo systemctl reload caddy || sudo systemctl restart caddy

echo "==> 6/6 Ligando o painel e a API"
for serv in robo-painel robo-api; do
    sed "s|__PASTA__|$PASTA|g; s|__USUARIO__|$USUARIO|g" "deploy/$serv.service" \
        | sudo tee "/etc/systemd/system/$serv.service" >/dev/null
done
sudo systemctl daemon-reload
for serv in robo-painel robo-api; do
    sudo systemctl enable "$serv" >/dev/null
    sudo systemctl restart "$serv"
done
sleep 5
sudo systemctl --no-pager --lines=0 status robo-painel robo-api | grep -E "●|Active"
echo -n "   API: "; curl -s --max-time 10 "https://$DOMINIO/api/saude" || echo "(ainda subindo; teste de novo em 1 minuto)"
echo

echo
echo "PRONTO! Abra no celular: https://$DOMINIO"
echo "(na primeira vez o certificado pode levar até 1 minuto para sair)"
