# Guia 8 — Projeto no SSD novo e histórico intradiário do MT5

Tempo estimado: 20 minutos (mais uns 10–30 minutos do primeiro download, que roda sozinho).
Tudo no **seu computador Windows**, no **Prompt de Comando** (não na janela do `ssh`).

> O baixador **só lê dados**: não envia nenhuma ordem.
> 🔐 Nunca mande para ninguém (nem para mim) o login, a senha ou o número da conta do MT5.

Nos exemplos abaixo, o projeto está em `D:\robo-trader`. **Troque `D:` pela letra do seu SSD.**

---

## 1. Refazer o ambiente virtual (obrigatório depois de mudar a pasta)

O ambiente virtual (a pasta `.venv`, onde ficam as bibliotecas do Python) guarda o caminho antigo
por dentro e **para de funcionar quando a pasta muda de lugar**. Basta recriar:

1. Este comando entra na pasta nova do projeto:
   ```
   cd /d D:\robo-trader
   ```
2. Este comando apaga o ambiente antigo (pode demorar um pouco):
   ```
   rmdir /s /q .venv
   ```
3. Este comando cria um ambiente novo:
   ```
   python -m venv .venv
   ```
4. Este comando ativa o ambiente (deve aparecer `(.venv)` no começo da linha):
   ```
   .venv\Scripts\activate
   ```
5. Este comando baixa as minhas atualizações:
   ```
   git pull
   ```
6. Este comando instala as bibliotecas (leva alguns minutos):
   ```
   pip install -r requirements.txt
   ```
7. Este comando roda os testes automáticos:
   ```
   python -m pytest
   ```
   ✅ Esperado: `110 passed` (alguns testes podem aparecer como `skipped` no Windows; tudo bem).

> Confira também que o arquivo `.env` foi junto para a pasta nova (`dir .env` deve mostrá-lo).
> E se a pasta antiga do OneDrive ainda existir, pode apagá-la depois que tudo funcionar aqui.

## 2. Primeiro download do histórico

1. Abra o **MetaTrader 5** e confira que está logado na conta demo.
2. Confirme que em **Ferramentas → Opções → Gráficos → Máx. barras no gráfico** está **Ilimitado** (Guia 7).
3. Este comando baixa as barras de 1, 5 e 15 minutos de todas as ações do Ibovespa, do mini-índice e do mini-dólar:
   ```
   python -m executor.corretoras.historico_mt5
   ```
   Vai aparecendo `1/89 ALOS3`, `2/89 ABEV3`... Na primeira vez leva de 10 a 30 minutos.

✅ No fim aparece um resumo assim (os números variam):
```
Ativos gravados: 89
   M1:  9.000.000 barras novas | ... de 10/12/2025 a 09/12/2026
   M5:  ...                     de 01/04/2022 a 09/12/2026
  M15:  ...                     de 01/12/2021 a 09/12/2026
Espaço usado: 450 MB em D:\robo-trader\data\intradiario
```
O resumo fica salvo em `logs\historico_mt5.txt`: **me mande um print ou o texto** (não tem segredos).

Se aparecer `⚠️ Não encontrados`, me mande a lista: pode ser ação nova no índice com outro nome no MT5.

## 3. Deixar automático (1 vez por semana)

A Rico só guarda ~1 ano de barras de 1 minuto. Rodando toda semana, o nosso arquivo
continua crescendo e nada se perde. O comando abaixo cria uma tarefa no **Agendador de Tarefas**
do Windows para todo **sábado às 10h** (troque `D:` pela letra do seu SSD):

```
schtasks /create /tn "Robo - historico MT5" /tr "D:\robo-trader\deploy\windows\historico_mt5.bat" /sc weekly /d SAT /st 10:00
```

- O computador precisa estar **ligado** nesse horário. Se o MT5 estiver fechado, o script tenta abri-lo
  sozinho com a última conta usada. Se perder um sábado, não tem problema: rode o comando do passo 2
  na mão quando lembrar (pelo menos 1 vez por mês).
- Para testar a tarefa agora: `schtasks /run /tn "Robo - historico MT5"`. O registro fica em
  `logs\historico_mt5_agendado.log`.
- Para apagar a tarefa: `schtasks /delete /tn "Robo - historico MT5" /f`.

## Problemas comuns

| Mensagem | O que fazer |
| --- | --- |
| `'python' não é reconhecido` | O ambiente não está ativado: rode `.venv\Scripts\activate` |
| `Não conectou ao MT5` | Abra o MT5 e faça login na conta demo; rode de novo |
| `No module named 'executor'` | Você não está na pasta do projeto: `cd /d D:\robo-trader` |
| Baixou poucas barras de 1 minuto | Confira o "Máx. barras no gráfico" (Ilimitado) e reinicie o MT5 |
