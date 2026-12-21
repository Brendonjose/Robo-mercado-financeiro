# Guia 11 — Executor na conta demo do MT5 (Fase 5)

Tempo estimado: 30 minutos (de preferência **num dia útil entre 10h e 16h55**, para o teste de ordem).
Tudo no **seu computador Windows**, no **Prompt de Comando** com o ambiente ativado (`(.venv)` no começo da linha),
exceto o passo 2.1, que é no servidor.

> Nesta fase o robô **só opera a conta DEMO**: se o MT5 estiver numa conta real, o executor se recusa.
> 🔐 Nunca mande para mim (nem em print) o token da API, o login ou a senha do MT5.

---

## 1. Atualizar o projeto no computador

1. Este comando entra na pasta do projeto (troque `D:` pela letra do seu SSD):
   ```
   cd /d D:\robo-trader
   ```
2. Este comando ativa o ambiente:
   ```
   .venv\Scripts\activate
   ```
3. Este comando baixa as atualizações:
   ```
   git pull
   ```
4. Este comando instala as bibliotecas novas:
   ```
   pip install -r requirements.txt
   ```
5. Este comando roda os testes:
   ```
   python -m pytest -p no:warnings
   ```
   ✅ Esperado: `156 passed`.

## 2. Ligar o computador ao servidor (token da API)

O executor precisa do **endereço** e do **token** da API, que estão no `.env` do servidor.

**2.1 No servidor** (janela do `ssh`), atualize e mostre o token:
```
cd ~/robo-trader && bash deploy/atualizar.sh
```
```
grep API_TOKEN .env
```
Aparece uma linha `API_TOKEN=...` com um texto longo. **Copie só o texto depois do `=`** (selecionar com o mouse
já copia na maioria dos terminais). Não mande esse texto para ninguém.

**2.2 No computador**, abra o `.env` do projeto:
```
notepad .env
```
Acrescente no fim (troque pelo seu endereço e cole o token):
```
API_URL=https://SEU-ENDERECO.duckdns.org
API_TOKEN=cole-aqui-o-token
AMBIENTE=demo
EXECUTOR_INICIO=AAAA-MM-DD
```
Em `EXECUTOR_INICIO`, coloque a data do **dia seguinte** ao teste do passo 4 (ex.: `2026-12-15`):
o robô conta o "capital virtual" de R$ 750 a partir dessa data, sem misturar o teste.
Salve (`Ctrl+S`) e feche.

## 3. Liberar o MT5 para enviar ordens

1. Abra o MT5 logado na **conta demo**.
2. Na barra de cima, clique no botão **Algo Trading** até ele ficar **verde** (▶).
3. Menu **Ferramentas → Opções → Expert Advisors**: marque **"Permitir negociação algorítmica"** → **OK**.

## 4. Teste de ordem (1 ação, na demo)

Em horário de pregão (10h às 16h55), este comando compra **1 ação de ITSA4 no fracionário** com stop
5% abaixo e alvo 5% acima, confere se o stop ficou na corretora e vende em seguida:
```
python -m executor.corretoras.teste_ordem_mt5 --ativo ITSA4
```
Ele mostra as configurações da Rico e pergunta antes de comprar: digite `SIM`.

✅ Esperado no fim:
```
Compra: ✅ ok ...
Stop registrado na corretora: ✅ sim (R$ ..., alvo R$ ...)
Venda: ✅ ok ...
Posição zerada: ✅ sim
```
O resumo fica em `logs\teste_ordem_mt5.txt`: **me mande o texto ou um print** (não tem segredos).
Ele responde as dúvidas que a pesquisa não confirmou (tipo de preenchimento, lote do fracionário e se o stop é aceito).

## 5. Simulação do executor (sem ordens)

Este comando faz tudo o que o executor faria hoje, **mas sem enviar ordens**, e manda o resumo no Telegram:
```
python -m executor.diario --simular
```
✅ Esperado: uma mensagem "🤖 Executor (conta DEMO) — SIMULAÇÃO..." no Telegram. No painel, em **Status**,
aparece "Executor: último contato em ...".

## 6. Deixar automático (todo dia útil às 10h05)

Este comando cria a tarefa no Agendador do Windows. ⚠️ **Troque `D:` pela letra do seu SSD** (no seu caso, `E:`), senão a tarefa não acha o arquivo:
```
schtasks /create /tn "Robo - executor" /tr "D:\robo-trader\deploy\windows\executor.bat" /sc weekly /d MON,TUE,WED,THU,FRI /st 10:05
```
- O computador precisa estar **ligado e com o MT5 logado na demo** nesse horário.
- Se ele não der sinal até 10h30, o servidor avisa no Telegram. Os stops continuam valendo na corretora.
- Registro de cada execução: `logs\executor_agendado.log`. Para apagar a tarefa:
  `schtasks /delete /tn "Robo - executor" /f`

## 7. Acompanhar (critério da Fase 5)

Por **20 pregões** (cerca de 1 mês útil), confira todo dia:
- a mensagem do executor no Telegram (compras, vendas por prazo, recusas, erros);
- no painel, **"Conta demo (executor no MT5)"** × **"Posições abertas"** (simulação): devem andar juntas;
- no MT5, cada posição do robô com **stop (S/L)** preenchido.

A Fase 5 termina quando passar esse período **sem nenhum erro de ordem, stop ou fechamento**.

## Problemas comuns

| Mensagem | O que fazer |
| --- | --- |
| `API_URL ou API_TOKEN vazio` | Refaça o passo 2.2 |
| `token da API recusado` | O token foi copiado errado (passo 2.1): copie de novo, sem espaços |
| `ligue o botão 'Algo Trading'` | Passo 3 |
| `conta REAL bloqueada` | O MT5 está logado na conta real: troque para a demo |
| `mercado fechado` | O teste de ordem só funciona das 10h às 16h55 em dia útil |
| `a corretora não aceitou o stop; posição vendida na hora` | Me mande o print: preciso trocar o jeito de registrar o stop |
| `🚨 ... ESTÁ SEM STOP` | **Urgente:** no MT5, coloque o stop à mão (clique duplo na posição) ou feche a posição; depois me mande o print |
| `plano velho` | A decisão da noite no servidor falhou: veja o Telegram da noite anterior |
| `já foram feitas numa execução anterior` | Normal se o executor rodou 2 vezes no dia: ele não repete compras |
