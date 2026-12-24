# Backtest do swing: números corrigidos (24/12/2026)

Este texto substitui os números do relatório de 09/12/2026. Nenhuma regra do robô mudou: nem a régua do 1%, nem o risco, nem os limites. Só a simulação foi corrigida. O relatório completo, com gráficos, está em `backtest-swing-2026-12-24.html`, nesta mesma pasta (abra no navegador).

## Em resumo

- **O backtest antigo parecia melhor do que era.** A regressão logística, que é a estratégia escolhida, caiu de profit factor 1,59 para **1,37**, e a queda máxima subiu de 9,4% para **13,8%**.
- **Ela ainda passa nos três critérios mínimos do briefing**, mas com pouca folga na queda (o limite é 15%).
- **Ela não passa mais no teste de estabilidade.** Comprando os 3% mais confiantes em vez do 1%, o profit factor é 1,09, e o mínimo desse teste é 1,1.
- **As outras três estratégias continuam reprovadas.**
- A decisão de ir ou não para dinheiro real deve usar estes números, não os antigos.

*Profit factor (PF): soma dos ganhos dividida pela soma das perdas. Acima de 1, ganhou dinheiro. Queda máxima: a maior perda a partir do melhor momento da carteira.*

## O que estava errado

Quando uma ação saía da bolsa (por exemplo, porque a controladora comprou todas as ações), o preço parava de chegar e a simulação deixava a posição presa para sempre. Aconteceu com a Cielo (CIEL3, agosto de 2024) e com a Neoenergia (NEOE3, maio de 2026).

O robô só pode ter 4 posições ao mesmo tempo. Com 2 presas, passou meses operando pela metade e, por sorte, ficou fora de operações ruins. A principal foi a Smart Fit (SMFT3), que abriu 40% abaixo do fechamento anterior em 26/10/2026.

**Agora:** se uma ação fica sem preço pelo prazo máximo da operação (10 pregões no robô), a posição é encerrada pelo último preço, conta como operação e libera a vaga. Se ela voltar a negociar antes, segue normalmente.

## Antes e depois, nas quatro estratégias

Começando com R$ 750 em janeiro de 2018, até 04/12/2026. O lucro inclui o rendimento do dinheiro parado no CDI.

| Estratégia | | Operações | PF | Queda máx. | Lucro | PF 2024–2026 | Queda 2024–2026 |
|---|---|---|---|---|---|---|---|
| **Regressão logística** | antes | 359 | 1,59 | 9,4% | R$ 1.509 | 2,13 | 3,7% |
| | **agora** | **384** | **1,37** | **13,8%** | **R$ 1.478** | **1,45** | **13,8%** |
| Cruzamento de médias | antes | 283 | 0,99 | 53,0% | R$ 212 | 0,99 | 23,8% |
| | agora | 312 | 1,03 | 53,0% | R$ 282 | 0,99 | 23,8% |
| IFR2 | antes | 1.684 | 0,86 | 68,0% | −R$ 389 | 0,74 | 42,5% |
| | agora | 1.684 | 0,86 | 68,0% | −R$ 389 | 0,74 | 42,5% |
| LightGBM | antes | 272 | 0,96 | 10,7% | R$ 747 | 0,70 | 7,4% |
| | agora | 272 | 0,96 | 10,7% | R$ 747 | 0,70 | 7,4% |

Para comparar: deixar os R$ 750 só no CDI daria R$ 900 de lucro no mesmo período. Do lucro da regressão logística, boa parte também é CDI: sem ele, o lucro seria de R$ 526. Em 2018, 2020, 2022 e 2026 o robô ficou abaixo do CDI.

**A queda de 13,8% ainda não terminou.** Ela começou em 09/10/2026 e o ponto mais baixo é o último dia dos dados. Não dá para saber se já parou.

## Quanta certeza dá para ter?

São poucas operações, e a sorte pesa. Sorteamos de novo os meses de operações 5.000 vezes, para ver em que faixa o profit factor poderia cair só por acaso:

| Estratégia | Faixa provável do PF, antes | Faixa provável do PF, agora |
|---|---|---|
| **Regressão logística** | 1,24 a 2,04 | **1,05 a 1,83** |
| Regressão logística, só 2024–2026 | 1,41 a 3,13 | 0,97 a 2,38 |
| Cruzamento de médias | 0,67 a 1,41 | 0,72 a 1,45 |
| IFR2 | 0,74 a 0,98 | 0,74 a 0,99 |
| LightGBM | 0,73 a 1,24 | 0,73 a 1,24 |

A faixa cobre 90% dos sorteios. Na regressão logística corrigida, 20% deles ficaram abaixo do mínimo de 1,2 (antes, 3%) e 2% ficaram abaixo de 1, ou seja, no prejuízo. Essa conta só mede a sorte dentro do passado: não cobre o risco de o mercado mudar.

## E se a execução for pior que o previsto?

*Slippage* é a diferença entre o preço esperado e o preço em que a ordem sai. O teste supõe 0,10% por ordem. A tabela mostra PF e queda máxima:

| Estratégia | | 0,1% (usado) | 0,2% | 0,3% |
|---|---|---|---|---|
| **Regressão logística** | antes | 1,59 / 9,4% | 1,45 / 10,8% | 1,23 / 12,9% |
| | **agora** | **1,37 / 13,8%** | **1,27 / 14,1%** | **1,09 / 14,2%** |
| Cruzamento de médias | antes | 0,99 / 53,0% | 0,97 / 54,8% | 0,85 / 59,5% |
| | agora | 1,03 / 53,0% | 0,97 / 54,0% | 0,87 / 60,9% |
| IFR2 | antes e agora | 0,86 / 68,0% | 0,78 / 75,3% | 0,71 / 81,9% |
| LightGBM | antes e agora | 0,96 / 10,7% | 0,88 / 13,3% | 0,85 / 14,1% |

Com 0,3% por ordem, a regressão logística **deixa de passar** no critério de 1,2. Vale medir na conta demo quanto a execução está custando de verdade.

## E se a régua mudar um pouco?

Uma vantagem sólida não deveria sumir com uma mudança pequena na régua. O teste pede PF de pelo menos 1,1 com os 2% e com os 3% mais confiantes.

| Sinais comprados | PF antes | PF agora | Queda antes | Queda agora | Lucro agora |
|---|---|---|---|---|---|
| Logística, 1% (usada) | 1,59 | 1,37 | 9,4% | 13,8% | R$ 1.478 |
| Logística, 2% | 1,13 | 1,12 | 13,3% | 12,7% | R$ 772 |
| Logística, 3% | 1,13 | **1,09 (reprova)** | 21,1% | 21,1% | R$ 602 |
| LightGBM, 1% | 0,96 | 0,96 | 10,7% | 10,7% | R$ 747 |
| LightGBM, 2% | 0,98 | 0,95 | 19,9% | 19,9% | R$ 421 |
| LightGBM, 3% | 0,96 | 0,96 | 37,6% | 37,6% | R$ 341 |

Uma segunda conferência, com código independente, chegou a 1,07 nos 3%: também reprova. O resultado depende bastante de ficar exatamente no 1%.

## Só para informação: limite menor por ação

**Exploratório. Nada foi mudado no robô; a decisão é do Brendon.** Hoje, nenhuma ação pode passar de 25% do capital. A tabela mostra a regressão logística corrigida com limites menores, e quanto a operação da SMFT3 em 26/10/2026 teria custado:

| Limite por ação | Operações | PF | Queda máx. | Lucro | Perda na SMFT3 | Parte do capital |
|---|---|---|---|---|---|---|
| **25% (hoje)** | 384 | 1,37 | 13,8% | R$ 1.478 | R$ 178 | 7,1% |
| 20% | 384 | 1,32 | 13,6% | R$ 1.328 | R$ 169 | 7,2% |
| 15% | 384 | 1,31 | 10,4% | R$ 1.228 | R$ 116 | 5,4% |
| 10% | 382 | 1,25 | 6,6% | R$ 1.038 | R$ 62 | 3,3% |

- Passar de 25% para 20% quase não protege: essa posição já era de 19% do capital.
- Limites de 15% ou 10% reduzem a queda, e o lucro cai junto.
- O stop não evitou essa perda. A ação abriu muito abaixo dele. O risco planejado era de 1,5% do capital, e a perda foi quase 5 vezes maior.
- Escolher o limite olhando esta tabela é ajustar a regra ao passado. Serve para entender o tamanho do risco, não para achar o "melhor" número.

## O que continua sem resposta

- **Quanto quem tinha a ação recebeu de fato** quando ela saiu da bolsa, e quando. A simulação usa o último preço.
- **Empresas que trocam de código ou se fundem:** algumas trocas não são reconhecidas e o histórico recomeça do zero. O efeito não foi medido.
- **Ação que entra em recuperação judicial de um dia para o outro:** o robô ainda pode comprá-la na manhã da mudança, porque a lista da B3 só sai à noite.
