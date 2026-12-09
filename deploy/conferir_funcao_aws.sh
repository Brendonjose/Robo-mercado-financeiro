#!/usr/bin/env bash
# Mostra qual "função" (IAM role) da AWS está entregue a este servidor. Não mostra nenhuma chave.
# Uso:  bash deploy/conferir_funcao_aws.sh
TOKEN=$(curl -s --max-time 5 -X PUT "http://169.254.169.254/latest/api/token" \
        -H "X-aws-ec2-metadata-token-ttl-seconds: 60")
FUNCAO=$(curl -s --max-time 5 -H "X-aws-ec2-metadata-token: $TOKEN" \
         "http://169.254.169.254/latest/meta-data/iam/security-credentials/")
if [ -n "$FUNCAO" ] && ! echo "$FUNCAO" | grep -qi "not found\|<html"; then
    echo "Função entregue ao servidor: $FUNCAO"
else
    echo "Nenhuma função entregue a este servidor. Faça o passo 3.3 do Guia 10."
fi
