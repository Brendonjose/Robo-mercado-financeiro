# Guia 2 — Criar o bot do Telegram

Tempo estimado: 10 minutos.

## 1. Criar o bot no @BotFather
O **BotFather** é o robô oficial do Telegram que cria outros robôs.
1. No Telegram (celular ou computador), procure por **@BotFather** (tem um selo azul de verificado).
2. Envie `/newbot`.
3. Ele pede um **nome** (aparece nas conversas). Ex.: `Robô Trader Brendon`.
4. Ele pede um **usuário**, que precisa terminar em `bot`. Ex.: `brendon_trader_bot` (se já existir, tente outro).
5. Ele responde com um **token**, parecido com `7123456789:AAH...xyz`.

> ⚠️ O token é a **senha do seu bot**. Quem tiver o token controla o bot. Não mande em grupo, não poste, não mande para mim no chat.

## 2. Colocar o token no arquivo .env
No Prompt de Comando, dentro da pasta do projeto (com `(.venv)` ativado):

Este comando cria o seu `.env` a partir do modelo:
```
copy .env.example .env
```
Este comando abre o `.env` no Bloco de Notas:
```
notepad .env
```
Na linha `TELEGRAM_TOKEN=`, cole o token logo depois do `=` (sem espaços e sem aspas). Salve (Ctrl+S) e feche.

## 3. Descobrir o seu número de chat
Liga o bot:
```
python -m cerebro.telegram.bot
```
Deve aparecer `Bot rodando`. Agora, no Telegram, abra a conversa com o seu bot (procure pelo usuário que você criou) e envie `/start`.

O bot vai responder: **"O seu número de chat é: 123456789"**.

Volte ao Prompt de Comando e aperte **Ctrl+C** para desligar o bot.

## 4. Autorizar só você
Abra o `.env` de novo (`notepad .env`), coloque o número na linha `TELEGRAM_CHAT_ID=`, salve e feche.

A partir daí o bot **só obedece a você**: comandos de qualquer outra pessoa são ignorados e registrados no log.

## 5. Testar
Ligue o bot de novo:
```
python -m cerebro.telegram.bot
```
Você deve receber "🤖 Bot iniciado". Teste os comandos:

| Comando | O que deve acontecer |
| --- | --- |
| `/status` | Mostra 🔴 PARADO (o robô sempre começa parado, por segurança) e os valores de risco: R$ 15 por operação, R$ 30 no dia |
| `/retomar` | ✅ Robô LIGADO |
| `/status` | Agora mostra 🟢 LIGADO |
| `/parar` | 🛑 Robô PARADO |
| `/resumo` | Lista os últimos eventos (o que você acabou de fazer) |

O bot só responde enquanto a janela do Prompt de Comando estiver aberta. Na Fase 4 ele vai para o servidor e fica ligado 24 horas.

O registro de tudo fica em `logs\telegram.log`.
