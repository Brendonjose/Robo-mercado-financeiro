# O selo do robô de longo prazo teria ajudado? Teste com dados antigos

## Resumo

**Não dá para provar que o selo ajuda.** Ele foi melhor do que escolher ações ao acaso nos dois períodos, mas não o bastante para descartar a sorte. E, de 2023 a 2026, **deixar
o dinheiro no CDI teria rendido mais**. A conta: R$ 500 por mês, seguindo as sugestões do robô, sem nunca vender.

| | Período aberto: abril/2012 a 2022 | Cofre: 2023 a 2026 |
|---|---|---|
| Total aplicado | R$ 64.500 | R$ 24.000 |
| **Selo**: por ano / no fim | **12,6%** / R$ 150.099 | **12,2%** / R$ 28.726 |
| Um pouco de cada ação | 8,5% / R$ 117.294 | 5,3% / R$ 24.760 |
| Ibovespa | 5,9% / R$ 102.261 | 10,5% / R$ 29.457 |
| CDI (renda fixa), sem imposto | 8,5% / R$ 100.285 | 12,9% / R$ 31.008 |
| Melhor que quantos sorteios (precisava de 95%) | 92,7% | 90,5% |
| Pior queda do selo | 45% | 24% |
| 🟢 que mantiveram o dividendo / outros que pagavam parecido | 58% / 38% | 69% / 54% |

- **O que mostra:** o 🟢 escolhe empresas que mantêm melhor o dividendo. Nada indica que ele atrapalhe a escolha das ações.
- **O que não mostra:** que ele ganha da renda fixa, que protege de quedas ou que garante 0,8% ao mês. Poucas ações deram boa parte do ganho.
- **No cofre, por ano ele ganhou do Ibovespa, mas em reais perdeu:** foi bem quando havia pouco dinheiro aplicado e mal quando havia muito (seção 18).
- **Cuidado:** as regras foram escritas em 2026, já conhecendo esse passado, e quatro anos de cofre são pouco. O selo serve como filtro, não como promessa de ganho.

**Situação:** protocolo escrito em 24/12/2026, **antes de calcular qualquer rendimento**. Período aberto nas seções 10 a 16; cofre, aberto uma única vez, na seção 18.
O que já tinha sido visto quando ele foi escrito: só quantos papéis e documentos existem em cada fonte. Nenhum retorno.

## 1. A pergunta

O robô de longo prazo dá um selo a cada ação e FII por regras fixas (`config/longo_prazo.yaml`) e sugere de 0 a 3 compras por mês.
Se o Brendon tivesse seguido essas sugestões no passado, com R$ 500 por mês, teria ficado melhor do que sem elas?

"Não ajudou" e "não dá para saber" são respostas válidas. Isto é um **teste, não um ajuste**: os limites do selo ficam como estão no
arquivo de configuração em 24/12/2026, e nenhuma variante é procurada para melhorar o número.

### Hipóteses

| | Hipótese | Como se mede |
|---|---|---|
| **H1 (principal)** | A escolha do selo rende mais do que escolher ao acaso entre os papéis com boa negociação | Carteira do selo contra 1.000 sorteios com a mesma regra de compra, e contra todos os papéis em partes iguais |
| H2 | Papel 🟢 rende mais depois do selo do que os outros | Rendimento total em 12, 24 e 36 meses, por nível |
| H3 | Papel 🟢 continua pagando dividendo melhor do que outro que pagava parecido e não era 🟢 | Dividendo dos 12 meses seguintes, e quantos mantiveram pelo menos 80% do pagamento |
| H4 | A carteira chega às metas do Brendon | 0,8% ao mês de dividendo; 8% a 15% ao ano de crescimento |

### O que conta como "ajudou"

Decidido agora, só com a H1, no período aberto e no tratamento principal:

- **Ajudou:** o rendimento ao ano do selo fica acima de 95% dos sorteios **e** a faixa de 90% da diferença para "partes iguais" fica inteira acima de zero.
- **Não ajudou:** fica abaixo da metade dos sorteios, **ou** a diferença média para "partes iguais" é zero ou negativa.
- **Sem prova:** qualquer outro caso.

Ibovespa e CDI entram para dar a dimensão do resultado, não para decidir a H1. Mas, se o selo perder do CDI, isso será dito no resumo.
H2, H3 e H4 são secundárias: ajudam a entender, não mudam a conclusão da H1.

## 2. Período

| Parte | Datas | Uso |
|---|---|---|
| **Aberto, principal** | compras de **abril/2012 a dezembro/2022** (129 meses) | Toda a análise |
| Aberto, só com balanço da CVM | compras de abril/2014 a dezembro/2022 (105 meses) | Mostrado ao lado, com as mesmas regras |
| **Cofre** | 01/01/2023 em diante | Fechado. O programa recusa essas datas sem `--abrir-cofre`. Abre uma vez só, depois da revisão |
| Exploratório, selo parcial | compras de janeiro/2001 a dezembro/2022 | Ver a seção 7. Nunca misturado ao principal |

**Por que abril de 2012.** O pedido do Brendon é ir o mais longe possível. O que limita cada regra:

| Regra | Precisa de | Primeiro mês possível |
|---|---|---|
| Dividendos em 12 meses, constância | lista da B3 (completa desde 1996) | janeiro/2001 (5 anos fechados) |
| Rentabilidade, dívida, sustentação, preço (lucro de 12 meses) | balanço anual de 2010 e trimestral de 2011 | maio/2011 |
| Lucro em 5 anos seguidos | 5 anos fechados | **abril/2012**, com 2007 e 2008 vindos do FRE; abril/2014 só com balanços |

Medido antes de calcular qualquer retorno, em outubro de cada ano: ações com boa negociação e, delas, quantas têm **dado** para as 7 regras (6 nos
bancos e seguradoras).

| Ano | 2010 | 2011 | 2012 | 2013 | 2014 | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Boa negociação | 168 | 172 | 164 | 167 | 162 | 136 | 139 | 167 | 161 | 171 | 209 | 268 | 240 |
| Dividendo e constância | 164 | 168 | 158 | 161 | 158 | 134 | 137 | 163 | 159 | 169 | 207 | 262 | 235 |
| Todas as regras | 0 | 0 | 107 | 128 | 133 | 108 | 113 | 137 | 135 | 146 | 164 | 181 | 164 |

- A CVM só abre balanços em planilha de 2010 em diante. O de 2010 traz 2009 para comparar, e **não** traz 2008 (conferido no arquivo).
- O Formulário de Referência (FRE) entregue em 2010 traz lucro, patrimônio e receita de 2007, 2008 e 2009, em planilha oficial e com data de
  entrega. É ele que leva o começo de 2014 para 2012. A contabilidade mudou em 2010 (IFRS), então esses lucros não são idênticos aos de hoje;
  a regra só pergunta se houve lucro e se o último é maior que o primeiro.
- Antes de 2010 não há balanço oficial em planilha no portal da CVM. Baixar milhares de documentos um a um não foi feito, de propósito.

## 3. O que o robô sabia em cada mês

- **Relatório** no dia 20 ou no pregão seguinte. **Dados** até o fechamento do pregão anterior (a rotina roda à noite). **Compra** no pregão
  depois do relatório, pelo preço médio do dia.
- **Balanço** só existe a partir da **entrega à CVM** (DT_RECEB) mais 7 dias, porque os arquivos abertos são refeitos uma vez por semana.
- **Balanço corrigido:** o arquivo da CVM guarda os números só da **última versão** de cada balanço, mas lista a data de todas. No teste
  principal, o balanço corrigido só existe a partir da entrega da correção; antes dela, vale o balanço anterior. É o lado seguro: nenhum
  número é usado antes de existir. Para medir quanto isso pesa, tudo é refeito com a data da primeira versão.
- **Dividendo** conta a partir do primeiro dia sem direito, no valor e na quantidade de ações do dia da decisão.
- **Quantidade de ações:** a CVM só a publica junto do balanço de 2020 em diante. Antes, vem do capital aprovado que consta no FRE, pela data da
  aprovação. O número já era público no balanço da época; só não está na planilha. Ações em tesouraria não são descontadas.
- **Setor, tipo e recuperação judicial:** cadastro da CVM (FCA) já entregue. Para empresa nova, o setor do primeiro cadastro.
- As contas são as **funções do próprio robô** (`universo`, `indicadores`, `selo`, `busca`), alimentadas com um banco montado para aquele dia. O banco
  tem os mesmos anos de balanço que a rotina guarda (6 anos fechados, trimestres do ano passado e do atual).

## 4. Papéis

- Ações com média de pelo menos R$ 1 milhão por dia em 60 pregões **naquela data** (a regra do robô), inclusive as que saíram da bolsa depois.
- O valor de R$ 1 milhão não é corrigido pela inflação: é o limite do arquivo de configuração. No passado ele aperta mais.
- Papel que sai da bolsa vira dinheiro pelo último preço, e o dinheiro vai para as compras seguintes.
- Ação de outra empresa recebida em cisão entra em dinheiro, pelo preço dela no primeiro dia.
- **Recuperação judicial:** a B3 lista essas ações à parte, e o arquivo de preços do robô não as traz: o papel some no dia do pedido. O robô
  deixa de avaliá-lo, e aqui também. Mas quem já tinha o papel continua com ele: por isso os preços dessa lista à parte foram baixados e valem para
  o patrimônio. Sem isso, a carteira sairia pelo preço de antes da queda.
- Desdobramentos: B3 e Yahoo, só quando o preço mostra o salto. Onde as duas fontes falham, o salto foi conferido um a um no preço e na
  quantidade negociada, sem olhar selo nenhum (`DESDOBRAMENTOS_A_MAO` em `base.py`).

**Quem falta pesa mais que tudo.** Se as empresas que quebraram não tiverem dados, o selo parece melhor do que foi. Por isso são medidos, por ano:
quantos papéis ficaram sem ligação com a CVM, sem balanço e sem dividendos; e o resultado é refeito em tratamento **pessimista**:
1. quem sai da bolsa perde 30% além do último preço, em todas as carteiras;
2. o papel que este estudo não conseguiu ligar aos dados entra como 🟢 no topo da lista.

## 5. Carteiras comparadas

R$ 500 por mês. Custo de 0,13% por compra (0,03% da B3 e 0,10% de diferença de preço, `config/custos.yaml`). Dividendo sem imposto, reinvestido
na compra seguinte. Nada é vendido. Dinheiro parado rende CDI.

| Carteira | Regra |
|---|---|
| **Selo** | `busca.sugerir` com o pedido padrão, só ações: selo Aprovada, até 3 compras, cotas inteiras, 15% por ativo e 30% por setor. Sem candidato, espera. O valor do mês é o aporte mais os dividendos e a sobra |
| **Sorteio** (1.000 vezes) | A mesma regra, nos mesmos meses, com o mesmo número de candidatos. Cada papel 🟢 é trocado por um papel sorteado entre os de boa negociação, que fica no lugar dele enquanto negociar. Só a escolha muda |
| **Partes iguais** | Todo mês, o dinheiro dividido entre todos os papéis de boa negociação |
| **Ibovespa** | O índice, que já conta dividendos, com o mesmo custo por compra |
| **CDI** | Sem custo e sem imposto |

**Medidas:** rendimento ao ano sem o efeito dos aportes (como a cota de um fundo; é a medida que decide), patrimônio final, taxa ao ano do dinheiro
aplicado (TIR), pior queda, dinheiro parado, meses em que deu "espere".

## 6. Incerteza

- Meses vizinhos se parecem, e os prazos de 24 e 36 meses se sobrepõem. A faixa de 90% vem de sorteios de **blocos de meses seguidos**
  (12 meses nas carteiras; o tamanho do prazo na H2), 10.000 vezes.
- São cerca de 10 anos, ou 3 a 4 períodos independentes de 36 meses. Só uma diferença grande apareceria como prova. O texto final dirá, em
  palavras simples, que tamanho de diferença este teste conseguiria enxergar.
- A H2 só usa compras cujo prazo termina até 31/12/2022.

## 7. Partes separadas

- **Exploratório: selo parcial desde 2001.** Só as duas regras que não usam balanço (dividendo de pelo menos 6% ao ano e pagamento em 4 dos últimos
  5 anos), sem o alerta de dividendo acima de 15%. **Não é o selo do robô**: faltam lucro, dívida, rentabilidade e preço. Mesma simulação, com os
  papéis de boa negociação da época e sem limite por setor, porque não há cadastro de setor antes de 2010. Serve de indício, não decide nada.
- **FIIs.** Só de quando há 12 meses de dividendos, tirados do informe mensal da CVM (desde novembro/2016; o Yahoo tem um buraco de dezembro de 2017 a março de 2022 e não tem os fundos encerrados), e preço: compras de janeiro/2018 em diante. *(Texto mudado depois do protocolo; ver a seção 16.)* Rendimento em 12, 24 e 36 meses
  por nível de selo, contra a média de todos os FIIs do mês. Não há carteira só de FIIs: o limite de 30% por setor a faria parar.

Qualquer análise que não está aqui e for feita depois aparecerá com o nome **exploratória**.

## 8. Tratamentos que serão mostrados

Principal; data da primeira versão do balanço; pessimista 1; pessimista 1 e 2 juntos; dinheiro parado sem render nada. Todos aparecem, qualquer que seja o número.

## 9. O cofre

Depois da revisão do período aberto, com o Brendon, uma vez só: as mesmas contas, com o mesmo código e os mesmos limites, de janeiro/2023 em
diante, mais o teste H2 com os prazos que cabem. Nada do que está acima muda entre uma coisa e outra.

## 10. Resultado do período aberto (até 31/12/2022)

Números refeitos depois da emenda (seção 14). Os de antes estão na seção 15.

### Em uma frase

**Sem prova.** Nesses dez anos e nove meses a carteira do selo rendeu mais do que as comparações, mas não o bastante para descartar a sorte, pelo
critério escrito antes de fazer a conta: ficou acima de 93% dos sorteios (precisava de 95%), e a faixa da diferença para "partes iguais" inclui o zero.

### Carteira de R$ 500 por mês, abril/2012 a dezembro/2022 (R$ 64.500 aplicados)

| | Rendimento ao ano | Taxa do dinheiro aplicado (TIR) | Patrimônio final | Pior queda | Selo a mais, por ano (faixa de 90%) |
|---|---|---|---|---|---|
| **Selo** | **12,6%** | 15,1% | R$ 150.099 | -45% | |
| Partes iguais | 8,5% | 10,8% | R$ 117.294 | -49% | +3,7 pontos (-3,4 a +11,4) |
| Sorteio (meio; de 5% a 95%) | 7,7% (2,6% a 13,5%) | | R$ 112.818 | -52% | acima de 93% dos sorteios |
| Ibovespa | 5,9% | 8,4% | R$ 102.261 | -47% | +6,3 (+0,1 a +12,9) |
| CDI, sem imposto | 8,5% | 8,0% | R$ 100.285 | 0% | +3,7 (-6,6 a +15,1) |

- **Por que 12,6 menos 8,5 não dá 3,7:** rendimento se compara dividindo, não subtraindo. R$ 100 viram R$ 112,57 num caso e R$ 108,51 no outro;
  112,57 ÷ 108,51 = 1,037, ou seja, 3,7% a mais por ano.
- **TIR e rendimento ao ano medem coisas diferentes.** A TIR pesa cada real pelo tempo em que ficou aplicado, e aqui a maior parte entrou depois da
  queda de 2014 a 2016. Quem decide é o rendimento ao ano, como estava no protocolo.

### Os tratamentos do protocolo

| Tratamento | Selo ao ano | Partes iguais | Diferença (faixa de 90%) | Acima de quantos sorteios |
|---|---|---|---|---|
| Principal, desde abril/2012 | 12,6% | 8,5% | +3,7 (-3,4 a +11,4) | 93% |
| Só com balanço da CVM, desde abril/2014 | 14,6% | 11,4% | +2,9 (-5,6 a +12,6) | 85% |
| Data da primeira versão do balanço (vaza futuro) | 12,8% | 8,5% | +3,9 (-3,1 a +11,7) | 92% |
| Pessimista 1: quem sai da bolsa perde mais 30% | 12,1% | 7,6% | +4,1 (-3,1 a +12,0) | 93% |
| Pessimista 1 e 2: papel sem dado neste estudo vira 🟢 | 10,7% | 7,6% | +2,8 (-4,7 a +10,9) | 87% |
| Dinheiro parado sem render | 12,4% | 8,5% | +3,5 (-3,5 a +11,1) | não sorteado |
| *Exploratório: valor oficial da B3 nos dividendos (não decide a H1)* | 13,4% | 8,6% | +4,4 (-2,8 a +12,2) | 95% (94,8%) |

Nenhum tratamento chega a "ajudou", e nenhum chega a "não ajudou". Os balanços corrigidos pesam pouco: 0,3 ponto por ano. O exploratório também não
chegaria: fica logo abaixo dos 95%, e a faixa dele inclui o zero.

### Rendimento depois do selo (H2)

Quanto cada nível rendeu a mais, em pontos, do que a média de todos os papéis de boa negociação do mesmo mês (faixa de 90%).

| Nível | 12 meses | 24 meses | 36 meses |
|---|---|---|---|
| 🟢 Aprovada | **+5,4** (+0,5 a +10,1) | +8,8 (-2,3 a +19,9) | +16,9 (-8,6 a +42,2) |
| Quase | -3,2 (-7,7 a +1,3) | -7,7 (-16,4 a +0,7) | -15,8 (-30,7 a -1,2) |
| Atenção | +2,5 (+0,9 a +4,2) | +4,4 (+0,2 a +9,7) | +11,4 (-1,5 a +26,5) |
| Fora | -1,6 (-4,9 a +1,8) | -1,9 (-5,6 a +1,7) | -7,3 (-10,3 a -4,4) |
| Sem dados | +7,9 (-2,6 a +18,3) | +21,7 (-4,0 a +46,6) | +45,8 (-7,6 a +103,2) |

- O 🟢 foi o melhor dos níveis com dado, e em 12 meses a diferença passa do zero por pouco. São 15 faixas nesta tabela: uma ou outra passaria por sorte.
- **A escada não é uma escada.** "Quase" foi pior do que "Atenção". Os níveis abaixo de 🟢 não ordenam o rendimento.
- "Sem dados" é puxado por poucas empresas novas que subiram muito. As faixas de 36 meses vêm de menos de 3 períodos independentes: são só indicação.

### Dividendos (H3) e metas (H4)

- **O 🟢 continuou pagando melhor.** Nos 12 meses seguintes, 58% dos 🟢 mantiveram pelo menos 80% do dividendo. Entre os que também pagavam 6% ou mais
  e não eram 🟢, foram 38%. Diferença de 21 pontos (12 a 30). Pagaram 7,5% ao ano contra 6,5% (diferença de 0,9 ponto; 0,2 a 1,6). É o resultado mais firme do estudo.
  Mesmo assim, 4 em cada 10 🟢 cortaram mais de um quinto do dividendo.
- **Meta de 0,8% ao mês: não.** O normal foi 0,58% ao mês; a meta só foi atingida em 8% dos meses.
- **Meta de 8% a 15% ao ano: na média sim, ano a ano não.** Em 43% dos meses o ganho de 12 meses estava abaixo de 8%, em 13% dentro da faixa e em 44% acima.
- **"Espere" nunca saiu** (0 de 129 meses). Sempre havia algum 🟢 (7 num mês comum). O selo não protegeu das quedas: a pior foi de 45%, de setembro/2014 a janeiro/2016.
- **O ganho é concentrado:** FESA4, CPLE3 e CGAS5 deram 38% dele. Sem esses três, com a mesma regra escolhendo outros no lugar, o selo renderia
  **10,6% ao ano** em vez de 12,6% (conta exploratória). Com três nomes pesando tanto, a sorte tem espaço.

### Exploratório: selo parcial, janeiro/2001 a dezembro/2022

Só as duas regras de dividendo. **Não é o selo do robô e não muda a conclusão.**

| | Ao ano | Pior queda | Selo parcial a mais (faixa de 90%) |
|---|---|---|---|
| Selo parcial | 17,6% | -55% | |
| Partes iguais | 13,4% | -57% | +3,7 (+0,4 a +7,2) |
| Ibovespa | 8,7% | -60% | +8,2 (+3,5 a +13,0) |
| CDI | 11,6% | 0% | +5,4 (-3,3 a +14,8) |

Ficou acima de 99% dos sorteios. É um **indício** a favor de comprar quem paga dividendo com constância, não uma prova: a conta é exploratória, usa só duas
das regras do selo, e as regras foram escritas por quem já conhecia esse passado. Outros cuidados: os dados de antes de
2010 são piores (muitos grupamentos de 1.000 para 1 tiveram de ser deduzidos do preço), e dois erros desses (ELPL4 e TOYB) só foram achados **depois** da primeira
conta, que dava 21,4% ao ano para o selo parcial e 20,9% para partes iguais. A correção foi feita porque os saltos eram falsos, e muda a leitura.

### Exploratório: FIIs

**Não dá para concluir nada.** Até o meio de 2021 havia de 0 a 7 FIIs 🟢 por mês (11 em março/2020), e em 2018 só 10 a 14 tinham boa negociação. Em 12 meses, os 127 casos de 🟢 (em 29 meses)
renderam 1,4 ponto a menos que a média (-4,5 a +2,5). Para 24 e 36 meses não há dois períodos independentes.

## 11. Problemas de dados e o tamanho deles

| Problema | Tamanho | O que foi feito |
|---|---|---|
| O arquivo da CVM só guarda os números da última versão | 21% dos balanços anuais e 11% dos trimestrais têm correção posterior | Vale só depois da correção. Efeito medido: 0,3 ponto por ano |
| Ações em recuperação judicial fora do arquivo de preços | 37 dos 388 papéis avaliados, na primeira conta; a emenda achou outra lista (seção 15) | Baixados à parte, só para o valor da carteira |
| Yahoo não conhece empresa que saiu da bolsa | 128 dos 388 papéis | Lista oficial da B3 |
| Sem nenhuma fonte de dividendos | 16 papéis, 2% dos casos. Vários de fato nunca pagaram | Ficam "sem dado"; o pessimista 2 os põe como 🟢 |
| Sem ligação com a CVM | nenhum, depois de 28 códigos ligados à mão pelo nome | |
| Desdobramentos que nenhuma fonte traz | cerca de 40, conferidos no preço | Lista em `base.py`. Um erro ali muda o papel, não a regra |
| Dividendos de FII no Yahoo | faltam de dezembro/2017 a março/2022 | Informe mensal da CVM |

Não corrigido: imposto de 15% sobre juros sobre capital próprio, imposto do CDI, ações em tesouraria e a composição de algumas units antigas.

## 12. O que dá e o que não dá para concluir

*(Escrito antes de abrir o cofre. A conclusão com os dois períodos está no resumo e na seção 18.)*

- **Dá para dizer:** o selo escolheu pagadores de dividendo mais firmes; não há sinal de que tenha atrapalhado; ele não protege de queda da bolsa nem entrega 0,8% ao mês.
- **Não dá para dizer** que ele rende mais do que comprar um pouco de tudo. Com 129 meses, a incerteza é de uns 7 pontos por ano para cada lado: este teste só enxergaria uma
  vantagem desse tamanho para cima. A que apareceu foi de 3,7.
- **As regras foram escritas em 2026**, por quem já sabia que pagar dividendo e ter lucro firme tinha dado certo no Brasil. Isso favorece o selo em qualquer teste com o passado.
- **O cofre sozinho também não vai provar.** São 4 anos: a faixa será mais larga ainda. Ele pode desmentir (se o selo perder feio) ou manter a dúvida.

## 13. O que abrir o cofre vai rodar

As bases de 2023 em diante já estão montadas, com os saltos de preço conferidos, e tudo está congelado (seção 17). Falta **uma** rodada de `medir` por
parte: as mesmas tabelas das seções 10 e 11, com compras de janeiro/2023 a dezembro/2026, carteira começando do zero, e o mesmo critério da seção 1. O
programa recusa se algo mudou depois de congelado, e recusa a segunda vez.

*(Texto de antes de abrir. O cofre foi aberto depois de tudo isso; o resultado está na seção 18.)*

## 14. Emenda de 24/12/2026, escrita antes de refazer qualquer conta

Um revisor independente refez as quatro carteiras da seção 10 e chegou aos mesmos números, mas achou erros de dados e de programa que
atrapalhariam o cofre. Esta emenda vem **depois** de conhecido o resultado do período aberto e **antes** de qualquer conta nova. O cofre segue fechado.

**O que não muda:** a regra de sucesso da seção 1, os limites do selo, os tratamentos da seção 8, os papéis, as datas e os custos.

**Dividendos quando B3 e Yahoo discordam**
- O tratamento principal continua como o robô faz hoje: vale o **menor** dos dois valores.
- Entra um tratamento **exploratório**, "valor oficial da B3": na discordância, vale o valor da lista da B3, tanto no selo quanto no dinheiro recebido.
  Se um valor é 3 vezes o outro ou mais, fica o menor, porque isso é sinal de quantidade de ações trocada, não de dividendo.
- Ele é exploratório porque foi proposto depois do resultado. Será mostrado nos dois períodos e **nunca decide a H1**.

**O que o cofre pode e não pode dizer, sabido de antemão**
- As faixas de 24 e 36 meses da H2 sairão **em branco**: não cabem dois períodos independentes.
- Cerca de 4 anos podem **desmentir** o selo, mas não **provar** que ele funciona.

**Consertos, iguais para os dois períodos, todos em dados ou programa e nenhum em regra**
1. Datas: as fontes terminam em dias diferentes. Nenhuma conta passa do último dia que **todas** têm.
2. Bonificação paga em outra classe de ação, cisão em papel fora da base e troca de código não ligada. Regras, valendo para qualquer papel:
   ação de outro código recebida entra em dinheiro, pelo primeiro fechamento dela em até 10 pregões, como já era na seção 4; se ela não tem preço
   nos arquivos, entra o tamanho da queda do papel no primeiro dia sem direito; código novo da mesma ação é ligado ao antigo, na proporção oficial da troca.
3. Selos guardados em disco passam a valer só para a mesma base, o mesmo código e a mesma configuração.
4. Lucros do FRE escritos em milhares com o rótulo "Unidade": achados comparando com o balanço da mesma empresa, e multiplicados por 1.000.
5. Saltos de preço depois de 2022: conferidos por um programa que mostra só papel, dia e fator do evento, sem preço nem rendimento.

Depois, o período aberto é refeito e **todo número que mudar aparece ao lado do antigo**, inclusive se o veredito da H1 mudar.

## 15. O que a emenda mudou no período aberto

**O veredito da H1 não mudou: sem prova.** Os números andaram pouco:

| | Antes | Depois |
|---|---|---|
| Selo: ao ano / TIR / final | 12,5% / 14,9% / R$ 148.660 | 12,6% / 15,1% / R$ 150.099 |
| Partes iguais: ao ano / TIR / final | 8,5% / 10,8% / R$ 117.361 | 8,5% / 10,8% / R$ 117.294 |
| Selo contra partes iguais | +3,6 (-3,3 a +11,1) | +3,7 (-3,4 a +11,4) |
| Selo contra Ibovespa | +6,3 (0,0 a +13,0) | +6,3 (+0,1 a +12,9) |
| Selo contra CDI | +3,7 (-6,6 a +15,1) | igual |
| Sorteio: 5%, meio, 95% ao ano | 2,7 / 8,0 / 13,8% | 2,6 / 7,7 / 13,5% |
| **Acima de quantos sorteios** | **90,6%** | **92,7%** |
| Só balanço: diferença / sorteios | +2,8 (-5,5 a +12,4) / 86% | +2,9 (-5,6 a +12,6) / 85% |
| Primeira versão | +3,9 (-3,1 a +11,4) / 92% | +3,9 (-3,1 a +11,7) / 92% |
| Pessimista 1: selo / iguais / diferença / sorteios | 11,9 / 7,5 / +4,0 (-3,1 a +11,6) / 92% | 12,1 / 7,6 / +4,1 (-3,1 a +12,0) / 93% |
| Pessimista 1 e 2 | 9,8 / 7,5 / +2,1 (-5,2 a +10,0) / 84% | 10,7 / 7,6 / +2,8 (-4,7 a +10,9) / 87% |
| Caixa sem render: diferença | +3,5 (-3,4 a +10,8) | +3,5 (-3,5 a +11,1) |
| H2, 🟢 em 12 meses | +5,5 (+0,6 a +10,3), 790 casos | +5,4 (+0,5 a +10,1), 781 casos |
| H2, 🟢 em 24 e 36 meses | +8,9 e +17,1 | +8,8 e +16,9 |
| H3: manteve o dividendo; dividendo seguinte | 58% contra 38%; 7,5% contra 6,5% | igual |
| H4: abaixo de 8%, dentro, acima de 15% | 44 / 14 / 43% | 43 / 13 / 44% |
| Selo parcial desde 2001: diferença / sorteios | +3,6 (+0,4 a +7,2) / 99,2% | +3,7 (+0,4 a +7,2) / 99,5% |
| FIIs | -1,4 (-4,5 a +2,5) | igual |

Todos os números que mudaram, um a um: `2026-12-selo-antes-e-depois.csv`, nesta pasta.

**De onde vieram as mudanças**
- **FRE em milhares:** 53 empresas acertadas. No selo, só a LIGT3 mudou: perdeu 9 meses de 🟢 que não merecia (905 aprovações, eram 914).
- **Lista que faltava:** além das listas de recuperação já lidas, a B3 usou outra (código 58). OGXP3, ENEV3, LUPA3 e MMXM3, entre outras, passaram por ela
  até 2022, e sairiam da carteira pelo preço de antes da queda. GOLL4 e AZUL4, depois de 2022.
- **Trocas de código e fim de units ligados:** 9 entre 2010 e 2022 (NATU3 e NTCO3, SUZB5 e SUZB3, TRNA11 e TAEE11, TIET11 e AESB3, STBP11 e STBP3, entre outras) e
  8 depois de 2022. Código trocado por outra classe que já negociava continua saindo pelo último preço.
- **Bonificação em outra classe:** uma no período aberto (SANB3, 2014) e, depois, AXIA3, AXIA6, CYRE3 e RENT3.
- **Recebido em papel fora da base:** CREM3 (2016), TMAR (2012) e outras no aberto; PCAR3 (2023) e OPCT3 (2026) depois.
- **Desdobramentos:** 3 acertados no aberto (ATOM3 e ADHM3, pelo número de ações na CVM); um falso evitado (RPMG4). A composição das units IGTI11 e BMGB11 foi preenchida.

**Saltos depois de 2022.** O programa `saltos.py` aponta 356 saltos acima de 35% nas ações (e 3 a mais na parte parcial), só com papel, dia e fator:
- 28 têm evento anotado perto do dia. Doze eventos foram postos à mão (AMER3, AZUL3, BRPR3 duas vezes, JFEN3, LIQO3, NGRD3, NUTR3, PDGR3 duas vezes, SEQL3 e SGPS3), pela lista da
  B3, pelo Yahoo, pelo número de ações na CVM ou pelo comunicado da empresa.
- 81 são do mesmo dia, 26/10/2026, em que o próprio Ibovespa também saltou. Quatro desdobramentos falsos desse dia foram tirados.
- 247 não têm evento, e ficam como alta ou queda de verdade.

**Segunda conferência, de todos os saltos sem evento** (última rodada, em 24/12/2026, pedida pela revisão). Comparei o número de ações na CVM antes e depois, tirando os eventos já
anotados, e procurei grupamento, desdobramento e bonificação no índice de comunicados da CVM (IPE) de todas as empresas da base:
- **Faltavam dois eventos, agora anotados.** SGPS3: grupamento de 5 por 1 em 02/07/2024 (comunicado da empresa de 29/05/2024, e 50 milhões de ações viraram 10 milhões). NUTR3:
  desdobramento de 1 por 100 em 02/05/2023 (proposta da empresa, lista da B3 e CVM). A lista da B3 mostrou ainda um grupamento da NUTR3 de 100 por 1 em 21/08/2015, dentro do período aberto.
- **AZEV3 em 03/02/2025 não é evento.** O número de ações triplicou porque a empresa emitiu ações novas nas incorporações (comunicados de 10/10/2024 e 20/02/2025). Nada foi anotado.
- **Dos 247 que sobraram:** em 136 o número de ações é o mesmo. Em 59 mudou, mas sem comunicado nem evento da B3 que falte: o padrão é de emissão de ações, data de atualização da CVM diferente da data
  da bolsa, ou erro de digitação no balanço (GSHP3). Em 52 a CVM só tem a contagem de um lado.
- **Desses 52,** 49 são de empresas com lista da B3 em dia e sem evento que explique. **Ficam em aberto três:** BRPR3 em 02, 03 e 04/10/2023, porque a empresa saiu da bolsa e a lista
  dela na B3 está vazia. O comunicado de grupamento que existe é o de agosto, já anotado.
- **Um defeito do estudo apareceu nessa conferência:** quando o evento caía num dia sem negócio, o papel valia o preço velho com a quantidade nova até o negócio seguinte. Desde
  2010 isso só acontecia na NUTR3. Consertado, com teste.
- **O período aberto foi refeito e nenhum número mudou.**

- Nos FIIs, 35 saltos. Dois eram desdobramentos que faltavam, provados pelo número de cotas no informe da CVM: SADI11 (10 por 1, 2024) e BLMO11 (262 por 1, 2023). Os outros não
  têm mudança redonda no número de cotas; ERCR11 e VVMR11 não têm informe para comparar.

**O que se viu do cofre nessa conferência, e que deve ser dito:** o fator de um salto é, na prática, o tamanho aproximado da alta ou queda daquele papel naquele dia. Então vi
de forma grosseira a queda da AMER3 em janeiro/2023 e saltos de outros papéis, o dia 26/10/2026, e quais 8 papéis pagaram de uma vez mais de 20% do preço. Para acertar a BRPR3,
a FASA3 e a ECOM3, olhei também a razão aproximada entre os preços da véspera e do dia (na BRPR3, em seis dias de 2023). Na segunda conferência vi, em 52 saltos, quanto mudou a quantidade negociada, e
se o salto da NUTR3 em maio/2023 combinava com 100 por 1. Não vi série de preço, selo, carteira nem rendimento acumulado. As regras, os limites e o
critério de sucesso não mudaram depois disso; o que mudou foi só a lista de eventos acima.

A troca da PETZ3 pela AUAU3 (2026) segue ligada 1 para 1, sem a parte paga em ação resgatável.

## 16. O que o protocolo prometia e faltou dizer

**Quantos papéis ficaram sem dado, por ano** (papéis de boa negociação em outubro; os de abril são parecidos)

| Ano | Papéis | Sem ligação com a CVM | Sem balanço | Sem lucro de 12 meses | Sem fonte de dividendos |
|---|---|---|---|---|---|
| 2012 | 164 | 0 | 0 | 14 | 5 |
| 2013 | 167 | 0 | 0 | 7 | 5 |
| 2014 | 162 | 0 | 0 | 3 | 4 |
| 2015 | 136 | 0 | 0 | 1 | 2 |
| 2016 | 139 | 0 | 0 | 6 | 2 |
| 2017 | 167 | 0 | 0 | 3 | 4 |
| 2018 | 161 | 0 | 0 | 5 | 2 |
| 2019 | 171 | 0 | 0 | 1 | 2 |
| 2020 | 209 | 0 | 0 | 6 | 2 |
| 2021 | 268 | 0 | 0 | 7 | 6 |
| 2022 | 240 | 0 | 0 | 9 | 5 |

**Texto dos FIIs mudado depois do protocolo.** A primeira versão (commit `6f0ab98`) dizia só "quando há 12 meses de dividendos, informe mensal e preço", e prometia medir se a fonte
de dividendos deixava de fora os fundos encerrados. No commit `5218459`, antes de qualquer resultado, isso virou: dividendos tirados do informe mensal da CVM e compras de janeiro/2018 em
diante. O motivo foi o buraco do Yahoo. A mudança deveria ter sido anotada na hora e não foi.

## 17. Congelado em 24/12/2026

A impressão digital (sha256) de cada peça, refeita depois da última rodada de consertos; a anterior, do commit `779d7d1`, não vale mais. O arquivo `2026-12-selo-congelado.json`,
nesta pasta, é o que o programa confere antes de medir o cofre: se algo mudou, ele recusa. O código e a configuração são os desta pasta de trabalho (`frente-estudo`); juntar com
outra versão do robô muda a impressão digital e trava a rodada.

| Peça | sha256 |
|---|---|
| ate | 2026-12-23 |
| codigo e configuracao | `9502593f650e468ef42f5095af8f62000d0fc4dabadd22c90929b2b3d0a1cef3` |
| config/ativos.yaml | `82ccd71761855b5c79cc74b3a749f32844741f47f6c4d36bdc05be51c94fd316` |
| config/custos.yaml | `f912710e6e6cd07d3b357b931b0e31d1aa47e5a913c15af936ebf05f3945e461` |
| config/horarios.yaml | `cb9acc62b3dd9358b93b129d73aa012bf5ec295736bdeb559df1470eef319363` |
| config/impostos.yaml | `c7147d9b6ce96cbd04f5a0de4cc66a08c0adc173eb58938fd9a0503f20bfb19e` |
| config/longo_prazo.yaml | `583884216969fd24401a38dbe81aaa7631c334829bcc08dd5f4e9c04023c5a7c` |
| config/risco.yaml | `987a930dae93c02462a2cc7bd1bf9f0af573f45c1d2df031719a22083fb74c0e` |
| b3_bruto | `36a0c7dfd1de2f877d012102a522148cd99693717267ab7a177e6834a7e7b545` |
| trocas_ticker.parquet | `1592750052da44c1e91985195b8627acb32358a0b104a7c1915862fb8ecc52f9` |
| macro | `a010ab72942229c560dd5d617d6e6f26385f8364c8e648f724fd4c02ae075b0e` |
| cdi_antigo.parquet | `48f67d34094cbe57a4e81a71d6c46cc50ac74f383142bf7586247b6ad0b4b142` |
| ibov_antigo.parquet | `7e37f11c69ae703932185c30a8222de01afd965b59b50466b95c8ddd6b5ac549` |
| liquidos.parquet | `880ec34aa96e9f9abec056a03f62bbd4ff6bbfafe1545a6775154b2dfcbfd85c` |
| liquidos_antigos.parquet | `b8b7e1d2c49271a5a8d6aaf4588abf9a7ee286fb94b34c0a0bccce2d23f6b3bf` |
| liquidos_fii.parquet | `6fc54977184c8dbad8a43f8e914b9bda8165792780f67ef4bbc5d7c20fa3a979` |
| nomes.parquet | `eae8b17e690b238de529d19099a368d9344f367b14a4a2b194bec29ca97fbba0` |
| novos.parquet | `71d698ade549c5acfd5bf0ec3998e123d4037531daa20059e7d6ca149b72bbae` |
| trocas_todas.parquet | `a2675fa0849a9c31eacc76f154ee5ef63a4aee43b980b8e1bd0053dab2cc8985` |
| coleta.json | `f8ef4dadd00e2daa85e0a0dd7eef8e943b5658b0f8c34142f946409e6afc48ac` |
| b3_especial | `188ab8f32385ecb25156f47e288d5abc169204e2c93f7930c18366ca62294233` |
| fii_bruto | `ccbb5c4995a0a34ba493810622b1bdcacbc24db26665c771209f80fa670929bc` |
| acoes_antigas | `015c17a85b94068471dbfd8d2c2d30994617934e1b2c382584f93918f2463f5a` |
| cvm | `742ddb017eee80ec2af421c41c25ddbf5eeb934d3cecf725b9a5b9f82f21ad82` |
| b3div | `8cda9c8bacfc1ab8e3291ece2aff691c62c683c15dd93ecf3cf13b3534583e63` |
| b3nome | `8036c4b5994c03e3c5c9c0844ecfa7746a29e72c7e50e34d4071e926d1c68762` |
| yahoo | `6c6c9367a9df8fd4be8587e5f25045f625ef8896641b54062a09706c253ea2f6` |
| cofre/base.db | `17267fac5a78dff911609e71f6ca803fef66171d53c8ce8aa598b121ea4c989a` |
| cofre/base_fii.db | `674c486bdfd9263cd5c70d322e584bc11e63d9154f864e611ed431dbc1e9e597` |
| cofre/base_parcial.db | `4c1958a0f77d9c2aecfa7deaca86d1310488f689ce37d02d13245ee6eb017ef6` |

Os selos guardados foram apagados. A rodada única, com as três partes ao mesmo tempo:

```
cd /home/user/rob-estudo
set -o noclobber
S=/tmp/claude-0/s/532146007551/scratchpad/estudo-selo; D=$(date +%F_%H%M%S)
for P in principal parcial fiis; do
  nohup .venv/bin/python -m cerebro.longo_prazo.estudo.rodar medir --parte $P --baixado $S --publico $S/publico --ate 2026-12-23 --abrir-cofre > $S/cofre_${P}_$D.txt 2> $S/cofre_${P}_$D.err &
done; wait
```

No período aberto, as três juntas levaram 21 minutos, e a memória da máquina ficou abaixo de 5 GB. O nome do arquivo de texto leva o dia e a hora, e o `noclobber` impede
apagar um que já exista. O resultado é gravado ao lado e só então troca de nome: se um comando cair no meio, ele pode ser repetido igual. Depois de gravado, o programa recusa repetir.
O veredito sai só da parte principal, no tratamento principal.

## 18. Resultado do cofre (2023 a 2026), aberto uma vez em 24/12/2026

Medido uma única vez, com o código do commit `4d90dd5` e as peças da seção 17. Nenhuma regra mudou antes nem depois. Tabelas completas em `selo-resultados/`, nesta pasta.

### Em uma frase

**Sem prova, de novo.** Pela regra escrita antes, era preciso ficar acima de 95% dos sorteios, e o selo ficou acima de 90,5%. A outra metade da regra foi cumprida: a
faixa contra "partes iguais" ficou inteira acima de zero: +6,4 (+1,2 a +11,8). A regra pedia as duas coisas.

**E o selo perdeu para o CDI:** 12,2% contra 12,9% ao ano, e R$ 28.726 contra R$ 31.008 no fim. Em reais, perdeu também para o Ibovespa
(R$ 29.457; TIR de 9,3% contra 10,6%).

### Carteira de R$ 500 por mês, janeiro/2023 a dezembro/2026 (R$ 24.000 aplicados)

| | Rendimento ao ano | Taxa do dinheiro aplicado (TIR) | Patrimônio final | Pior queda | Selo a mais, por ano (faixa de 90%) |
|---|---|---|---|---|---|
| **Selo** | 12,2% | 9,3% | R$ 28.726 | -24% |  |
| Partes iguais | 5,3% | 1,6% | R$ 24.760 | -30% | +6,4 (+1,2 a +11,8) |
| Sorteio (meio; de 5% a 95%) | 4,4% (-5,3% a 13,7%) | | R$ 24.443 | -33% | acima de 90,5% dos sorteios |
| Ibovespa | 10,5% | 10,6% | R$ 29.457 | -22% | +1,5 (-2,5 a +5,9) |
| CDI, sem imposto | 12,9% | 13,4% | R$ 31.008 | 0% | -0,7 (-10,9 a +10,3) |

**Por que o selo ganha do Ibovespa por ano e perde em reais?** O rendimento ao ano trata todos os anos igual. O patrimônio depende de quanto dinheiro havia em cada ano.
O selo abriu vantagem em 2023 e 2024, com pouco dinheiro aplicado, e ficou para trás em 2026, com quase todo ele (conta feita depois, só para explicar):

| Ano | Selo | Partes iguais | Ibovespa | CDI | Patrimônio do selo no fim do ano |
|---|---|---|---|---|---|
| 2023 | +30,2% | +24,6% | +19,1% | +12,0% | R$ 7.227 |
| 2024 | -6,1% | -17,0% | -10,4% | +10,7% | R$ 12.615 |
| 2025 | +32,7% | +35,5% | +33,8% | +14,2% | R$ 23.988 |
| 2026, até 23/12 | -3,4% | -12,7% | +3,5% | +13,7% | R$ 28.726 |

O critério da seção 1 usa o rendimento ao ano, e assim foi julgado. Para o bolso de quem aplica todo mês, a TIR e o patrimônio contam mais, e neles o selo ficou atrás dos dois.
O CDI está sem imposto. Mesmo tirando 15% do ganho dele, daria perto de R$ 29.957, ainda acima do selo.

### Os tratamentos do protocolo

| Tratamento | Selo ao ano | Partes iguais | Diferença (faixa de 90%) | Acima de quantos sorteios |
|---|---|---|---|---|
| Principal | 12,2% | 5,3% | +6,4 (+1,2 a +11,8) | 90,5% |
| Data da primeira versão do balanço (vaza futuro) | 12,2% | 5,3% | +6,4 (+1,2 a +11,8) | 90,1% |
| Pessimista 1: quem sai da bolsa perde mais 30% | 11,6% | 4,2% | +6,9 (+1,7 a +12,5) | 92,3% |
| Pessimista 1 e 2: papel sem dado neste estudo vira 🟢 | 11,6% | 4,2% | +6,9 (+1,7 a +12,5) | 89,4% |
| Dinheiro parado sem render | 12,1% | 5,3% | +6,4 (+1,1 a +11,7) | não sorteado |
| *Exploratório: valor oficial da B3 nos dividendos (não decide a H1)* | 12,2% | 5,3% | +6,4 (+1,1 a +11,9) | 89,4% |

Todos dão "sem prova": as faixas ficam acima de zero, e nenhum chega a 95% dos sorteios. "Só com balanço da CVM" não se repete aqui: era só para o começo do período aberto, quando faltavam balanços.

### Rendimento depois do selo (H2)

Pontos a mais do que a média dos papéis de boa negociação do mesmo mês (faixa de 90%).

| Nível | 12 meses | 24 meses | 36 meses |
|---|---|---|---|
| 🟢 Aprovada | +8,0 (+6,2 a +9,9) | +17,5 (sem faixa) | +20,5 (sem faixa) |
| Quase | +4,8 (+3,5 a +6,3) | +3,9 (sem faixa) | +5,0 (sem faixa) |
| Atenção | +0,4 (-2,2 a +3,0) | +3,8 (sem faixa) | +17,2 (sem faixa) |
| Fora | -8,8 (-11,3 a -6,1) | -13,7 (sem faixa) | -26,6 (sem faixa) |
| Sem dados | -8,8 (-33,9 a +15,3) | +7,7 (sem faixa) | -5,5 (sem faixa) |

- **As faixas de 12 meses parecem mais firmes do que são.** São 36 meses de começo, e cada um conta os 12 seguintes: os prazos se sobrepõem, e só há uns 3 anos independentes.
- As de 24 e 36 meses estão em branco, como avisado antes de abrir: não cabem dois períodos independentes.
- Desta vez os níveis com dado ficaram em ordem em 12 meses. No período aberto, "Quase" tinha ficado abaixo da média; aqui ficou acima. A ordem não se repetiu.

### Dividendos (H3) e metas (H4)

- **O 🟢 manteve melhor o dividendo, nos dois períodos.** 69% mantiveram pelo menos 80% dele, contra 54% dos que pagavam parecido e não eram 🟢 (diferença de 15 pontos;
  8 a 21). Já o valor pago foi quase igual: 9,2% contra 8,8% (diferença de 0,4 ponto; -0,3 a 1,2). Quase um terço dos 🟢 cortou mais de um quinto.
- **Meta de 0,8% ao mês: chegou perto.** O normal foi 0,79% ao mês, e a meta foi atingida em 43% dos meses (no período aberto, 8%).
- **Meta de 8% a 15% ao ano:** o ganho de 12 meses ficou abaixo de 8% em 33% dos meses, dentro da faixa em 19% e acima em 47%.
- **"Espere" nunca saiu** (0 de 48 meses; 25 🟢 num mês comum). A pior queda foi de 24%, de 09/10 a 03/11/2026.
- **O ganho é ainda mais concentrado** (conta feita depois, sobre a carteira gravada): JHSF3, CMIG4 e VBBR3 deram 64% dele. No período aberto, os três melhores deram 38%.

### Exploratório: selo parcial, só as duas regras de dividendo

10,8% ao ano, contra 5,3% de partes iguais: diferença de +5,1 (-4,2 a +15,7). Ficou acima de 84,8% dos sorteios. Patrimônio de R$ 30.060, TIR de 11,7%, pior queda de 20%.
**A vantagem que parecia firme desde 2001 não se confirmou:** aqui a faixa inclui o zero. Também perdeu para o CDI.

### Exploratório: FIIs

Em 12 meses, os FIIs 🟢 renderam 3,6 pontos a mais do que a média (2,1 a 5,1), em 1.008 casos de 75 FIIs. No período aberto, com 127 casos, tinha sido 1,4 a menos.
Eles mantiveram melhor o pagamento (84% contra 67%), mas pagaram menos: 10,6% contra 11,6%. É um sinal bom, com os mesmos 3 anos independentes e
períodos que discordam: não é prova.

### O que os 48 meses permitem dizer

- **O cofre podia desmentir o selo e não desmentiu.** Contra a escolha ao acaso, o sinal foi positivo nos dois períodos, e nos dois faltou pouco para os 95%.
- **Isso não vira prova.** Quatro anos são poucos, e juntar os dois períodos agora, para passar da régua, seria mudar a regra depois de ver o resultado.
- **O cofre era novo para o estudo, não para as regras:** elas foram escritas em 2026, por quem já conhecia esses anos. Isso favorece o selo.
- **Ganhar da bolsa ao acaso não é ganhar da renda fixa.** Nestes quatro anos, com juros altos, o CDI rendeu mais do que o selo e sem a queda de 24%.

### Depois do cofre

As mudanças do robô feitas em outra parte do projeto (`claude/eloquent-carson-pkk7ha`, commit `e0d1667`) foram juntados a esta cópia **depois** da medição. Isso muda a impressão
digital do código, e o programa passa a recusar uma nova medição, como deve. Nada foi medido de novo com o código junto. Para conferir a conta original, use o commit `4d90dd5`.
Os programas que baixaram os dados estão em `selo-coleta/`; os dados, por serem grandes, não.
