# Guia 1 — Instalar o projeto no seu notebook Windows

Tempo estimado: 30 minutos. Você faz isso **uma vez só**.

## 1. Instalar o Python
1. Acesse https://www.python.org/downloads/ e baixe a versão **3.12** (botão amarelo "Download Python 3.12.x").
2. Abra o instalador. **Antes de clicar em Install, marque a caixinha "Add python.exe to PATH"** (lá embaixo). Isso é importante.
3. Clique em **Install Now** e aguarde.

## 2. Instalar o Git
O Git guarda o histórico do código e baixa as atualizações que eu faço.
1. Acesse https://git-scm.com/download/win e baixe o instalador.
2. Instale clicando **Next** em todas as telas (as opções padrão servem).

## 3. Abrir o "Prompt de Comando"
Aperte a tecla **Windows**, digite `cmd` e abra o **Prompt de Comando**. É a tela preta onde vamos digitar os comandos.

Confira se deu certo (digite cada linha e aperte Enter):
```
python --version
git --version
```
Deve aparecer algo como `Python 3.12.x` e `git version 2.x`.

## 4. Baixar o projeto
> ⚠️ **Evite pastas do OneDrive** (como "Área de Trabalho" ou "Documentos" quando sincronizados). O OneDrive fica copiando os arquivos enquanto o robô grava, e isso pode travar ou corromper o banco de dados. Use uma pasta fora dele, como `C:\robo-trader`.

Este comando entra na raiz do disco C:
```
cd C:\
```
Este comando baixa o projeto do GitHub para uma pasta chamada `robo-trader`:
```
git clone -b claude/eloquent-carson-pkk7ha https://github.com/brendonjose/rob--mercado-financeito.git robo-trader
```
> Se abrir uma janela pedindo login no GitHub, faça o login no navegador. É normal: o repositório é seu e é privado.

Entre na pasta do projeto:
```
cd robo-trader
```

## 5. Criar o ambiente virtual e instalar as bibliotecas
O **ambiente virtual** é uma "caixa" separada só para as bibliotecas deste projeto, para não bagunçar o resto do computador.

Cria o ambiente virtual (pasta `.venv`):
```
python -m venv .venv
```
Ativa o ambiente (aparece `(.venv)` no começo da linha):
```
.venv\Scripts\activate
```
Instala as bibliotecas da lista `requirements.txt`:
```
pip install -r requirements.txt
```

## 6. Rodar os testes automáticos
```
python -m pytest
```
Deve terminar com algo como **`19 passed`** em verde. Se aparecer `failed`, me mande um print.

## Toda vez que for usar o projeto
Abra o Prompt de Comando e digite:
```
cd C:\robo-trader
.venv\Scripts\activate
```
Para baixar as atualizações que eu fizer:
```
git pull
pip install -r requirements.txt
```

Próximo passo: [Guia 2 — Criar o bot do Telegram](02-criar-bot-telegram.md).
