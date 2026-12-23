# Guia 12 — Relatório semanal e relatório mensal de IR

Tempo estimado: 10 minutos. Tudo no **servidor** (EC2), menos o passo 1.

## O que são

| Relatório | Quando chega no Telegram | O que mostra |
| --- | --- | --- |
| 📅 **Semanal** | Segunda às 11h (fala da semana anterior) | Carteira simulada × conta do MT5: patrimônio, operações encerradas e se as compras do MT5 bateram com as do simulado (preço e se aconteceram) |
| 🧾 **IR do mês** | Dia 5 de cada mês às 11h (fala do mês anterior) | Vendas, lucro, isenção de R$ 20 mil, prejuízo a abater, day trade e DARF a pagar |

Também aparecem no site (página **Robô**, bloco **Teste e modelo**) e a qualquer hora pelos comandos `/semana` e `/ir` no Telegram.

**Por que segunda-feira?** As vendas feitas pelo stop ou pelo alvo durante o pregão só chegam ao servidor na manhã seguinte, quando o executor roda às 10h05. Assim, as vendas de sexta entram no relatório.

**Atenção ao day trade "sem querer":** se o robô compra de manhã e o stop (ou o alvo) vende no mesmo dia, para a Receita isso é **day trade**: imposto de 20% e sem a isenção de R$ 20 mil. O relatório já separa esses casos.

> O relatório de IR é um **apoio ao contador**, não substitui a apuração oficial. Na Fase 5 ele usa a conta demo e aparece "sem valor fiscal".

## 1. No computador (Windows)

O executor passou a mandar ao servidor as compras e vendas feitas no MT5. Atualize o projeto. Na pasta do projeto, com o ambiente virtual ativado:

1. Este comando baixa as atualizações:
   ```
   git pull
   ```
2. Este comando roda os testes (deve mostrar `183 passed`):
   ```
   python -m pytest -p no:warnings
   ```

## 2. No servidor

1. Conecte com `ssh` como sempre. Este comando atualiza o robô e instala os dois agendamentos novos:
   ```
   cd ~/robo-trader && bash deploy/atualizar.sh
   ```
   ✅ Esperado: `183 passed` e `Atualizado.`
2. Este comando mostra os horários dos relatórios:
   ```
   systemctl list-timers robo-semanal.timer robo-ir.timer
   ```
   ✅ Esperado: o semanal na próxima segunda às 11:00 e o de IR no próximo dia 5 às 11:00.
3. Teste agora pelo Telegram: envie `/semana` e depois `/ir`.
   - Enquanto não houver operações, aparecem "Nenhuma compra na semana" e "Nenhuma venda no mês". É normal.

## 3. Arquivos para o contador

O relatório de IR também grava duas planilhas (abrem no Excel) no servidor, em `data/relatorios/`:
- `ir_meses.csv`: um mês por linha (vendas, lucro, isenção, prejuízo acumulado, DARF);
- `ir_vendas.csv`: cada venda com o preço médio e o resultado.

No site, o texto do último mês fica em **Robô**, no bloco **Teste e modelo**. As planilhas ficam só no servidor.

## Regras usadas (`config/impostos.yaml`)

| Regra | Valor |
| --- | --- |
| Swing (operações comuns) | 15% do lucro do mês; isento se as vendas do mês somarem até R$ 20 mil |
| Day trade (compra e venda no mesmo dia) | 20% do lucro do mês, sem isenção |
| Prejuízo | Abate lucro futuro só da mesma modalidade, sem prazo |
| IR retido pela corretora | 0,005% das vendas comuns (só acima de R$ 1) e 1% do lucro do day trade no dia; desconta do DARF |
| DARF | Código 6015, vence no último dia útil do mês seguinte; abaixo de R$ 10 passa para o mês seguinte |
| Custos da B3 | Se o MT5 não informar, estimados em 0,03% de cada ordem |

Conferidas em 10/12/2026: a MP 1303/2025 (que criava alíquota única de 17,5%) perdeu a validade e nada mudou para 2026 nem 2027. Há um projeto de lei para subir a isenção para R$ 60 mil, ainda não aprovado. Se alguma regra mudar, basta ajustar o arquivo.
