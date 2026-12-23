# Robô de longo prazo: desenho

Data: 23/12/2026. Situação: aguardando aprovação do Brendon.
Marcação: **[B]** = decidido pelo Brendon. **[C]** = escolha do Claude, para o Brendon conferir.

## 1. Para quê

O Brendon quer **viver de dividendos entre 2040 e 2045** [B]. Investe cerca de **R$ 500 por mês** [B]. Quer comprar todo mês com critério próprio, sabendo o porquê de cada empresa.

O robô **só sugere**. Quem compra é o Brendon, na corretora. O robô não envia ordem e não toca no robô trader.

## 2. Metas da carteira

| Meta | Valor | Como se mede |
|---|---|---|
| Dividendos | **0,8% ao mês** [B] | O que cada ativo pagou **por cota** em 12 meses × cotas de hoje ÷ 12 ÷ valor de mercado. Só ações e FIIs [C] |
| Crescimento | **8% a 15% ao ano, já com dividendos** [B] | Rendimento total em 12 meses, **sem contar os aportes** [C] |

- 0,8% ao mês são cerca de 9,6% ao ano só em dividendos. Logo, com 8% no total o preço teria caído. A tela mostra as duas partes: dividendo e preço.
- O que caiu na conta de verdade aparece ao lado. Ele é menor, porque cota nova ainda não pagou 12 meses.
- Hoje a carteira paga cerca de 0,6% ao mês (pelas cotas da planilha).
- A tela projeta 2040 e 2045 com 8%, 10%, 12% e 15% ao ano, em reais do futuro e em reais de hoje (inflação de 4% ao ano). É simulação, e a tela diz isso.

Referência da simulação (R$ 14.500 hoje, R$ 500 por mês, tudo reinvestido, renda = 0,8% do patrimônio):

| Total ao ano | Renda/mês em 2045 | Em dinheiro de hoje |
|---|---|---|
| 8% | R$ 2.562 | R$ 1.216 |
| 12% | R$ 4.208 | R$ 1.997 |
| 15% | R$ 6.169 | R$ 2.928 |

## 3. O mês do robô

| Quando | O que acontece |
|---|---|
| **1º dia útil, 9h** [B: dia; C: hora] | O bot pergunta no Telegram o objetivo do mês |
| **Todo dia útil, à noite** | Atualiza preços, indicadores e fatos relevantes; refaz a lista |
| **Durante o mês** | Avisa só do que importa (regra 3.4) |
| **Dia 20, ou o próximo dia útil, 19h** [B: "por volta do dia 20"; C: hora] | Entrega o relatório e a análise da carteira |

### 3.1 A pergunta do mês

Conversa com botões, uma pergunta por vez:
1. **Setor:** lista de setores, "qualquer um" ou "o que falta na minha carteira".
2. **Tipo:** ações, FIIs ou os dois.
3. **Dividendo mínimo.** O bot pergunta se o número é **por mês ou por ano**, e mostra os dois.
4. **P/L máximo** (preço ÷ lucro por ação). Não se aplica a FII.
5. **ROE mínimo** (lucro ÷ patrimônio). O Brendon fala "ROI"; o bot usa ROE e explica uma vez. [C]
6. **Quanto vai investir:** R$ 500 já preenchido.

Cada pergunta aceita "tanto faz". No fim, o bot diz:
- se o pedido está **dentro ou fora** da meta de longo prazo, e por quê [B]. Fora = dividendo pedido abaixo de 6% ao ano (não ajuda na renda) ou acima de 15% (armadilha comum), ou nenhuma empresa 🟢 atende [C];
- **quantas empresas passam hoje**. Se for zero, mostra as 5 mais próximas, o que faltou em cada uma e botões "afrouxar" ou "manter".

Sem resposta: lembra nos 2 dias úteis seguintes. Depois usa o objetivo do mês anterior (ou, no primeiro mês, só as metas da carteira) e avisa. [C]
`/objetivo` muda o pedido a qualquer dia. Vale o último. O histórico fica guardado.

### 3.2 Relatório do dia 20

- **Telegram:** resumo curto e link para o site.
- **Site:** uma página por empresa. **PDF:** botão na página do mês.
- Traz até **10 empresas**: as que passam no pedido, na ordem do selo e depois da nota. [C]
- Sugere de **1 a 3 compras** que cabem no valor do mês e ajudam no que falta, em cotas inteiras (mercado fracionário). [B: aceitou a proposta]
- **Só sugere 🟢**, e só se a compra não passar dos limites de 15% por ativo e 30% por setor. 🟡 aparece na lista, sem sugestão. Sem nenhuma assim: **"este mês, espere"**. [C]
- Limite que a carteira já passava antes não trava o resto: só bloqueia aquele ativo ou setor.
- Cada empresa tem botões **Vou comprar / Não quero / Acompanhar**. "Vou comprar" só guarda a decisão. A compra é lançada como hoje, depois de feita.

### 3.3 Análise da carteira (mensal) [B]

- **O que falta:** setor ou tipo ausente; distância até 0,8% ao mês.
- **O que passou do ponto:** ativo acima de **15%** da carteira ou setor acima de **30%** [C]. Conta sobre a carteira inteira; renda fixa não tem limite.
- **O que piorou:** ativo que perdeu selo, com o motivo.
- **Estratégia:** para onde mandar os próximos aportes. Prefere corrigir com dinheiro novo. **Nunca manda vender**; diz "reveja esta posição" e mostra os números. [C]

### 3.4 Avisos no meio do mês [C]

No máximo **um aviso por dia**, e só para:
- alerta grave novo em empresa da carteira ou da lista;
- fato relevante novo de empresa da carteira;
- selo que caiu e ficou assim por 3 pregões seguidos.

## 4. O selo

Regras fixas, em `config/longo_prazo.yaml`, sempre visíveis na página: cada item mostra o número, o limite e se passou. **A IA não muda o selo.** [B]

### 4.1 Itens (limites iniciais) [C]

| Item | Empresa comum | Banco e seguradora | FII |
|---|---|---|---|
| Dividendos em 12 meses | ≥ 6% ao ano | ≥ 6% ao ano | ≥ 9% ao ano |
| Constância | pagou em 4 dos últimos 5 anos | igual | pagou em 11 dos últimos 12 meses |
| Dividendo se sustenta | paga ≤ 90% do lucro | ≤ 80% do lucro | rendimento dos últimos 6 meses não caiu mais de 15% frente aos 6 anteriores |
| Rentabilidade | ROE ≥ 12% | ROE ≥ 12% | não se aplica |
| Lucro | positivo nos 5 últimos anos fechados, e o último maior que o primeiro | igual | não se aplica |
| Dívida | dívida líquida ≤ 3× EBITDA | não se aplica | não se aplica |
| Preço | abaixo do preço justo (4.3) | igual | preço ÷ valor patrimonial entre 0,70 e 1,05 |

**Essenciais:** dividendos, sustentação e preço; na empresa comum, também a dívida.

**Negociação** (≥ R$ 1 milhão por dia, média de 60 pregões) é só porta de entrada. Não soma ponto, porque todas as pesquisadas já passam. Ativo da carteira abaixo disso ganha a nota "difícil de vender".

6% por ação e 9% por FII são pisos por ativo. Os 0,8% ao mês valem para a **carteira inteira**. Exigir 9,6% de cada ação deixaria quase só empresa em apuros.

### 4.2 Níveis

| Selo | Regra |
|---|---|
| 🟢 **Aprovada** | passou em ≥ 80% dos itens **e em todos os essenciais**, sem alerta grave |
| 🟡 **Quase lá** | ≥ 60%, sem alerta grave, mas não chega a 🟢 |
| 🟠 **Atenção** | 40% a 59%, ou um alerta grave |
| 🔴 **Fora** | < 40%, ou dois alertas graves |
| ⚪ **Sem dados** | faltam mais de 30% dos itens |

**Alertas graves:** prejuízo nos últimos 12 meses; patrimônio líquido negativo; recuperação judicial; dividendo acima de 15% ao ano (quase sempre preço em queda ou pagamento único); dívida líquida acima de 5× EBITDA.

Se duas linhas servem, vale a **pior**. "Sem dados" vem antes de todas, menos quando há alerta grave.

**Falta de dado e conta sem sentido:**
- Item sem dado sai da conta e aparece como "sem dado". Nunca vira "passou".
- Essencial sem dado: o selo não passa de 🟡.
- Lucro, patrimônio ou EBITDA negativo **reprova** os itens que dependem dele. Caixa maior que a dívida passa no item dívida.

 Selo e nota (percentual de itens) ficam gravados por dia, para mostrar mudança.

O índice de Basileia dos bancos (folga de capital) aparece se houver fonte oficial grátis. Não entra no selo da primeira versão. [C]

### 4.3 Preço justo

- **Bazin:** dividendo médio por ação de 5 anos ÷ 6%.
- **Graham:** raiz de (22,5 × lucro por ação × valor patrimonial por ação). Só com lucro e patrimônio positivos.
- O item passa se o preço está abaixo da **média dos dois**. Bazin só não existe com menos de 5 anos de histórico: quem paga pouco fica com Bazin baixo, e isso é de propósito. Se só um existe, vale ele. A tela mostra ambos e avisa que é estimativa. [C]

## 5. A página da empresa

No espírito da AUVP Analítica, com regras e visual nossos. Ordem:
1. Nome, preço, selo e frase de uma linha.
2. **Por que este selo:** a tabela de itens.
3. **A empresa em linguagem simples** (IA).
4. Indicadores com histórico de 5 anos: preço, rentabilidade, dívida, crescimento.
5. Dividendos por ano e por mês.
6. Preço justo.
7. Fatos relevantes: data, resumo em 2 frases (IA), se pesa a favor ou contra, link do original.
8. **Na sua carteira:** quanto já tem e como ficaria com a compra.

Telas novas: **Longo prazo** (metas, objetivo do mês, lista, análise da carteira), página da empresa e relatórios anteriores. Mesmo visual do site atual, no celular e no computador.

## 6. A IA

**Faz:** resume balanço e fatos relevantes; explica o selo; aponta riscos e pontos fortes; escreve a análise da carteira a partir de números já calculados.
**Não faz:** não dá selo, não calcula indicador, não escolhe compra, não inventa número. Todo número do texto tem de existir nos dados enviados; o que não bater é descartado e a página mostra só a parte das regras.

- **Modelo:** Claude Opus 5.6, pela API da Anthropic. [C]
- **Privacidade:** vão só dados públicos de empresas e, para a carteira, percentuais por ativo e setor. **Nunca** nome, e-mail, saldo, valor em reais ou banco. O provedor guarda os pedidos por 30 dias.
- **Texto de fora é dado, não ordem:** nada escrito em PDF ou fato relevante muda o que o robô faz.
- **Chave:** só no `.env` do servidor, digitada pelo Brendon.
- **Sem chave, sem crédito ou IA fora do ar:** tudo funciona, sem os textos.

**Custo estimado:** US$ 4 por milhão de tokens lidos e US$ 20 por milhão escritos (tabela de 10/12/2026).

| Uso no mês | Conta | US$ |
|---|---|---|
| 10 empresas (50 mil lidos + 5 mil escritos cada) | 500 mil + 50 mil | 3,00 |
| 40 fatos relevantes (8 mil + 1 mil cada) | 320 mil + 40 mil | 2,08 |
| Análise da carteira | 20 mil + 5 mil | 0,18 |
| **Total** | | **5,26 (cerca de R$ 30)** |

Tamanhos dos textos são estimativa, a medir no primeiro mês. O envio em lote custa metade e serve para o que não tem pressa. **Trava: US$ 8 por mês** no robô [C]; ao chegar nela, para de usar a IA e avisa. O gasto do mês aparece no site.

## 7. Dados

| Dado | Fonte | Observação |
|---|---|---|
| Balanços (anual e trimestral) | CVM, dados abertos | Conferido: 3 trimestres de 2026 disponíveis |
| Código da ação ↔ empresa | CVM, cadastro (FCA) | Conferido: cobre as 17 ações testadas; não cobre AURA33 (BDR) |
| FIIs | CVM, informe mensal | Conferido até novembro/2026. Ligação pelo código ISIN, a confirmar |
| Preço e volume | COTAHIST da B3 e Yahoo | Hoje a coleta guarda só ações. **Falta incluir FIIs**, com histórico |
| Dividendos | Yahoo (já usado no site) | O campo pronto de rendimento do Yahoo erra; calcular pelos pagamentos |
| Fatos relevantes: lista | CVM, dados abertos | Parece **semanal** |
| Fatos relevantes: PDF | site RAD da CVM | **Não testado:** bloqueado no ambiente de desenvolvimento |

- **Universo:** ações e FIIs da B3 que passam no piso de negociação, mais tudo o que está na carteira. BDR da carteira aparece com "sem dados".
- **Atraso de fatos:** a tela mostra "fatos até DD/MM". Aviso no mesmo dia só entra se uma fonte oficial grátis for confirmada; não é promessa da primeira versão.
- **PDF indisponível:** mostra assunto, data e link, sem resumo.
- Dado velho nunca some em silêncio: cada bloco mostra a data. Fonte que falha 3 dias seguidos gera aviso.
- Indicador usa os últimos 12 meses e o balanço consolidado; se não houver, o individual. Banco tem plano de contas próprio.

### 7.1 Preço automático da carteira [C]

Necessário para a análise e pedido pelo Brendon em 23/12:
- busca cotações logo após importar a planilha;
- com o site aberto e a bolsa aberta, atualiza a cada minuto;
- a tela diz "atraso de 15 minutos". Tempo real de verdade é pago.

## 8. Limites

- Python, SQLite e as telas atuais. Servidor de 2 GB: baixar e ler os arquivos da CVM em partes, à noite, longe dos outros horários agendados.
- `data/pessoal.db` está em uso: só criar tabela ou coluna, nunca apagar. Entra no backup diário.
- Nenhum dado real da carteira no Git, nos testes ou em relatórios.
- Custo novo: só a IA.
- O bot só obedece ao chat autorizado.
- Uma falha no robô de longo prazo não pode parar o site, o bot nem o robô trader.

## 9. Fora desta versão

Ordem automática; recomendação de venda; exterior e cripto; notícia de jornal; Open Finance; widget do iPhone; teste histórico do selo.

**Seria um fracasso se:** desse selo bom sem dado; escondesse o motivo; a IA inventasse número; enchesse o Telegram; empurrasse compra todo mês mesmo sem nada bom.

## 10. Caminhos considerados

| Caminho | Bom | Ruim |
|---|---|---|
| A. Só regras | grátis, previsível | não lê fato relevante nem explica |
| **B. Regras + IA que explica** | selo confiável e texto simples | cerca de R$ 30 por mês |
| C. IA dá a nota | flexível | nota muda sem motivo claro; contra a regra do projeto |

**Escolhido: B** [B].

## 11. Ordem de entrega

1. Dados, indicadores, selo e preço automático.
2. Telas e metas.
3. Conversa do mês, relatório e análise da carteira.
4. IA (funciona desligada até o Brendon pôr a chave).

O construtor decide nomes de arquivos e tabelas, divisão das tarefas, desenho fino das telas e forma dos cálculos não descritos aqui.

## 12. Pronto quando

- O selo de 5 empresas (banco, elétrica, indústria, seguradora e FII) bate com a conta feita à mão a partir dos dados oficiais.
- O mês inteiro roda em simulação: pergunta, falta de resposta, pedido impossível (P/L 2), relatório e "espere".
- Tudo funciona com a IA desligada e com cada fonte fora do ar.
- O Brendon viu no celular e aprovou.
