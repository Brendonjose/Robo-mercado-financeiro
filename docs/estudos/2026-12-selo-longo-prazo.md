# O selo do robô de longo prazo teria ajudado? Teste com dados antigos

**Situação:** protocolo escrito em 24/12/2026, **antes de calcular qualquer rendimento**. Os resultados entram depois, no fim deste arquivo.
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
- **FIIs.** Só de quando há 12 meses de dividendos, tirados do informe mensal da CVM (desde novembro/2016; o Yahoo tem um buraco de dezembro de 2017 a março de 2022 e não tem os fundos encerrados), e preço: compras de janeiro/2018 em diante. Rendimento em 12, 24 e 36 meses
  por nível de selo, contra a média de todos os FIIs do mês. Não há carteira só de FIIs: o limite de 30% por setor a faria parar.

Qualquer análise que não está aqui e for feita depois aparecerá com o nome **exploratória**.

## 8. Tratamentos que serão mostrados

Principal; data da primeira versão do balanço; pessimista 1; pessimista 1 e 2 juntos; dinheiro parado sem render nada. Todos aparecem, qualquer que seja o número.

## 9. O cofre

Depois da revisão do período aberto, com o Brendon, uma vez só: as mesmas contas, com o mesmo código e os mesmos limites, de janeiro/2023 em
diante, mais o teste H2 com os prazos que cabem. Nada do que está acima muda entre uma coisa e outra.
