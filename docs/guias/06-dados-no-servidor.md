# Guia 6 — Ligar a coleta de dados no servidor

Tempo estimado: 10 minutos do seu tempo, mais ~20 minutos esperando a primeira coleta.
Pré-requisito: [Guia 5](05-instalar-robo-no-servidor.md) concluído.

Conecte no servidor:
```
ssh -i "%USERPROFILE%\.ssh\robo-aws.pem" ubuntu@SEU_IP
```

## 1. Apontar para o novo nome do repositório
O repositório no GitHub mudou de nome para `Robo-mercado-financeiro`. Este comando atualiza o endereço salvo no servidor (só precisa fazer uma vez):
```
cd ~/robo-trader && git remote set-url origin git@github.com:Brendonjose/Robo-mercado-financeiro.git
```

## 2. Baixar a versão nova do robô
Este comando baixa o código novo, instala as bibliotecas de dados, roda os testes e liga o agendamento da coleta:
```
bash deploy/atualizar.sh
```
Deve aparecer **`49 passed`** e no final `Atualizado.`

## 3. Rodar a primeira coleta (a mais demorada)
A primeira vez baixa 17 anos de histórico da B3 (~700 MB) e os dados do Yahoo. Leva uns 20 minutos.

Este comando dispara a coleta em segundo plano (ela continua mesmo se você fechar o `ssh`):
```
sudo systemctl start --no-block robo-coleta
```
Para acompanhar ao vivo (sair: **Ctrl+C**, isso não interrompe a coleta):
```
tail -f logs/coleta.log
```
Quando terminar, chega no Telegram uma mensagem **"✅ Dados atualizados"** com o último pregão.

## 4. Receber o relatório de qualidade
Este comando gera o relatório e manda para o seu Telegram:
```
.venv/bin/python -m cerebro.dados.relatorio_qualidade --enviar
```
No Telegram, toque no arquivo `qualidade_....html` e abra com o navegador (Chrome/Safari).

## 5. Conferir o agendamento
```
systemctl list-timers robo-coleta
```
Deve mostrar a próxima execução (seg a sáb, 21:30). A partir de agora:
- **todo dia útil à noite** chega o resumo da coleta no Telegram;
- **todo sábado** chega também o relatório de qualidade.

## Se algo der errado
| Sintoma | O que fazer |
| --- | --- |
| Mensagem ⚠️ no Telegram | Me mande o print da mensagem |
| Nenhuma mensagem depois de 40 min | `tail -n 50 logs/coleta.log` e me mande o print |
| Ver se a coleta ainda está rodando | `systemctl status robo-coleta` (sair: `q`) |
