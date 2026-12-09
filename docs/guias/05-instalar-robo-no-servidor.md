# Guia 5 — Instalar o robô no servidor (EC2)

Tempo estimado: 20 minutos. Pré-requisito: [Guia 4](04-criar-ec2-aws.md) concluído (você consegue entrar com `ssh`).

Todos os comandos abaixo são digitados **dentro do servidor**: primeiro conecte com
```
ssh -i "%USERPROFILE%\.ssh\robo-aws.pem" ubuntu@SEU_IP
```

---

## 1. Dar ao servidor permissão para baixar o código (chave de leitura)

O repositório é privado, então o servidor precisa de uma "chave de leitura" própria. Ela permite **só baixar** o código, nunca alterar.

Este comando cria um par de chaves no servidor (aperte Enter se ele perguntar algo):
```
ssh-keygen -t ed25519 -N "" -f ~/.ssh/github_robo -C robo-cerebro
```
Este comando mostra a parte **pública** da chave (pode ser copiada sem medo):
```
cat ~/.ssh/github_robo.pub
```
Selecione a linha inteira que começa com `ssh-ed25519` e copie. Na janela do Prompt de Comando, selecionar com o mouse e clicar com o botão direito copia.

No navegador:
1. Abra o repositório no GitHub → **Settings** → **Deploy keys** → **Add deploy key**.
2. Title: `robo-cerebro`. Key: cole a linha copiada.
3. **Não** marque *Allow write access*.
4. **Add key**.

De volta ao servidor, este comando diz ao servidor para usar essa chave com o GitHub:
```
printf "Host github.com\n  IdentityFile ~/.ssh/github_robo\n" >> ~/.ssh/config
```

## 2. Baixar o projeto
Este comando baixa o projeto para a pasta `robo-trader`. Se ele perguntar `Are you sure...`, digite `yes`:
```
git clone -b claude/eloquent-carson-pkk7ha git@github.com:Brendonjose/Robo-mercado-financeiro.git robo-trader
```
Entre na pasta:
```
cd robo-trader
```

## 3. Instalar tudo
Este comando atualiza o servidor, ajusta o relógio, instala o Python e as bibliotecas, roda os testes e registra o bot para ligar sozinho. Leva uns 5 minutos:
```
bash deploy/instalar_servidor.sh
```
No meio deve aparecer **`19 passed`**. No final, ele avisa que falta preencher o `.env`.

## 4. Preencher o .env no servidor
⚠️ **Antes, desligue o bot no seu notebook** (Ctrl+C na janela dele). O Telegram não deixa o mesmo bot rodar em dois lugares ao mesmo tempo.

Este comando abre o editor de texto `nano` com o arquivo `.env`:
```
nano .env
```
- Preencha `TELEGRAM_TOKEN=` e `TELEGRAM_CHAT_ID=` com **os mesmos valores do .env do seu notebook**. Você pode abrir o do notebook com `notepad .env` e copiar de lá.
- No `nano`, use as setas para andar. **Para colar, clique com o botão direito** do mouse.
- Salve com **Ctrl+O** e depois **Enter**. Saia com **Ctrl+X**.

Este comando liga o bot:
```
sudo systemctl restart robo-telegram
```

## 5. Testar
1. No Telegram, você deve receber **"🤖 Bot iniciado"**.
2. Envie `/status`. A linha **Máquina** deve mostrar algo como `ip-172-31-...` (é o servidor, e não o nome do seu notebook).
3. **O teste de verdade:** feche a janela do `ssh` e **desligue o notebook**. Pelo celular, envie `/status` de novo: o bot deve continuar respondendo. 🎉

## Comandos úteis no servidor

| Para quê | Comando |
| --- | --- |
| Ver se o bot está rodando | `sudo systemctl status robo-telegram` (sair: tecla `q`) |
| Ver as últimas mensagens do bot | `tail -n 30 logs/telegram.log` |
| Reiniciar o bot | `sudo systemctl restart robo-telegram` |
| Baixar atualizações que eu fizer | `cd ~/robo-trader && bash deploy/atualizar.sh` |
| Sair do servidor | `exit` |

> O servidor reinicia sozinho o bot se ele travar, e também quando o próprio servidor for reiniciado.
