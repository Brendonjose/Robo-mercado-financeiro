# Guia 13 — Dados do MT5 para o estudo de tendência (ETFs e futuros)

Tempo estimado: 15 minutos.
Tudo no **seu computador Windows**, no **Prompt de Comando** (não na janela do `ssh`).

> O script **só lê dados**: não envia nenhuma ordem. A "margem para 1 contrato" que aparece no
> relatório é só uma **conta** feita pelo MT5, nada é comprado nem vendido.
> 🔐 O relatório não mostra login, senha nem número da conta. Mesmo assim, nunca mande esses dados para ninguém.

O que ele faz:
- confere se a Rico tem os **ETFs** (fundos de índice negociados na bolsa, como o BOVA11) e os
  **futuros** que vamos estudar, se dá para negociar, o lote mínimo e o preço;
- nos futuros, mostra o **contrato vigente** (o vencimento negociado agora, por exemplo `WINZ26`) e a
  **margem** (o dinheiro que a corretora bloqueia como garantia) para 1 contrato;
- baixa o **histórico diário** (uma barra por dia) desde 2008, ou o máximo que a corretora tiver.

Nos exemplos abaixo, o projeto está em `E:\robo-trader`. **Se o seu SSD tiver outra letra, troque o `E:`.**

---

## 1. Abrir o MetaTrader 5

Abra o **MetaTrader 5** e confira que está **logado na conta demo** da Rico.

## 2. Atualizar o projeto

1. Abra o **Prompt de Comando**. Este comando entra na pasta do projeto:
   ```
   cd /d E:\robo-trader
   ```
2. Este comando ativa o ambiente (deve aparecer `(.venv)` no começo da linha):
   ```
   .venv\Scripts\activate
   ```
   ⚠️ Sem este passo aparece o erro `No module named 'yaml'`.
3. Este comando baixa as minhas atualizações:
   ```
   git pull
   ```

## 3. Rodar o script

Este comando confere os ativos e baixa o histórico diário (leva de 1 a 3 minutos):
```
python -m executor.corretoras.tendencia_mt5
```

Vai aparecendo `1/20 BOVA11`, `2/20 IVVB11`... No fim aparece um relatório parecido com este (os números variam):
```
Servidor: Rico-DEMO | Conta demo: sim | Moeda: BRL

ETFs (o 'F' no fim é o fracionário):
  ✅ BOVA11   negociação: completo | lote mín. 1 | passo 1 | último preço: R$ 130,50
  ...
Futuros (contínuo e contrato vigente):
  ✅ WIN  contínuo: WIN$N | negociação: desabilitado | ...
       contrato vigente: WINZ26 | negociação: completo | margem para 1 contrato: R$ 1.234,50
  ...
Histórico diário (D1) gravado:
  BOVA11   (BOVA11):  4500 dias, de 02/01/2009 a 11/12/2026
```

Os arquivos ficam em `data\diario_mt5` e o relatório em `logs\tendencia_mt5.txt`.

> Se quiser só o relatório, sem baixar o histórico: `python -m executor.corretoras.tendencia_mt5 --sem-historico`

## 4. Me mandar os arquivos

1. Abra o **PowerShell** na pasta do projeto (no Prompt de Comando, digite `powershell` e aperte Enter).
2. Este comando junta o histórico num arquivo zip (compactado):
   ```
   Compress-Archive -Path data\diario_mt5\* -DestinationPath diario_mt5.zip -Force
   ```
3. Mande aqui no chat **dois arquivos**:
   - `diario_mt5.zip` (fica na pasta do projeto, `E:\robo-trader`);
   - `logs\tendencia_mt5.txt` (não tem segredos).

## Problemas comuns

| Mensagem | O que fazer |
| --- | --- |
| `No module named 'yaml'` | O ambiente não está ativado: rode `.venv\Scripts\activate` |
| `'python' não é reconhecido` | Mesma coisa: ative o ambiente |
| `No module named 'executor'` | Você não está na pasta do projeto: `cd /d E:\robo-trader` |
| `Não conectou ao MT5` | Abra o MT5 e faça login na conta demo; rode de novo |
| Muitos `❌ não encontrado` | Tudo bem, nem todo ativo existe na Rico. Me mande o relatório assim mesmo |
