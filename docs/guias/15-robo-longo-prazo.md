# Guia 15 — Robô de longo prazo: a sugestão do mês

Tempo estimado: 20 minutos, e mais 10 se você quiser ligar a IA. Os comandos são na **janela do `ssh`** (servidor). A conversa do
mês é no **Telegram**.

O robô olha os dados públicos das empresas e dos fundos imobiliários (FIIs), confere regras fixas e, uma vez por mês, sugere
de uma a três compras que cabem no seu valor. Quando nada serve, ele diz **"Este mês, espere"**.

**O que ele não faz:**

- Não compra nem vende. Quem compra é você, na corretora.
- Nunca manda vender. Se um papel piora, ele mostra o motivo e você decide.
- Não é recomendação de investimento e não garante resultado: são contas feitas com dados públicos, que podem ter erro ou atraso.
- Não mexe no robô trader nem na conta demo.

## O que o teste com dados antigos mostrou

Testei como teria sido seguir as sugestões do robô com R$ 500 por mês, primeiro de 2012 a 2022 e depois, uma única vez, de 2023 a 2026:

- **Não dá para provar que o selo ajuda.** Ele foi melhor do que escolher ações ao acaso nos dois períodos, mas a sorte ainda pode explicar.
- **De 2023 a 2026, o CDI rendeu mais:** R$ 24.000 aplicados virariam R$ 28.726 com o selo, R$ 29.457 no Ibovespa e R$ 31.008 no CDI, sem imposto.
- **O ponto forte:** as Aprovadas mantiveram o dividendo mais vezes (69% contra 54% das outras que pagavam parecido, de 2023 a 2026).
- **O ponto fraco:** o selo não protege de queda (45% na pior, entre 2014 e 2016), e a meta de 0,8% ao mês não é garantida.

Use o selo como filtro, não como promessa de ganho. O estudo completo começa com um resumo: [O selo teria ajudado?](../estudos/2026-12-selo-longo-prazo.md)

---

## 1. Atualizar o servidor

1. Conecte com `ssh`, como sempre.
2. Este comando baixa a versão nova, roda os testes, liga os agendamentos e reinicia tudo (leva alguns minutos):
   ```
   cd ~/robo-trader && bash deploy/atualizar.sh
   ```
   ✅ Deve aparecer uma linha com `passed` e, no fim, `Atualizado.`
   Se aparecer `Nada mudou. Me mande o print desta tela.`, pare aqui e me mande.
3. Este comando mostra os dois agendamentos novos:
   ```
   systemctl list-timers robo-longo-prazo.timer robo-ciclo-mes.timer
   ```
   ✅ Aparecem duas linhas, com a próxima vez que cada um roda.

## 2. A primeira carga

Ela acontece sozinha na próxima noite de dia útil, às 22h15: baixa os balanços e informes da CVM (o órgão que fiscaliza as empresas da bolsa) e os
dividendos da B3 e do Yahoo, junta os preços da B3 e calcula o selo de cada papel. Se puder esperar, não faça nada.

Para rodar agora:

1. Este comando busca os preços das ações e dos FIIs, sem mandar mensagem nem refazer a decisão do robô trader. Leva alguns minutos:
   ```
   cd ~/robo-trader && .venv/bin/python -m cerebro.coleta.atualizar --sem-aviso --sem-decisao
   ```
   ✅ Aparece um resumo com o último pregão (dia de bolsa).
2. Este comando faz a carga e calcula os selos. No teste levou uns 3 minutos; no servidor pode levar mais:
   ```
   sudo systemctl start robo-longo-prazo
   ```
   ✅ A janela fica parada e depois volta ao normal, sem mensagem de erro.
3. Este comando mostra como terminou:
   ```
   grep "Rotina:" logs/longo_prazo.log | tail -n 1
   ```
   ✅ A linha diz `Rotina: ... selos; falhou: nada`. Se no lugar de "nada" aparecer o nome de uma fonte, tudo bem: ele tenta de
   novo na noite seguinte.
4. No site, abra **Longo prazo**. ✅ Aparecem as metas e a lista de papéis com selo.

Na primeira noite não chega novidade no Telegram: o robô só aprende o que já existe, para depois avisar só do que é novo.

## 3. O que acontece no mês

| Quando | O que chega no Telegram |
| --- | --- |
| 1º dia útil, 9h | A pergunta do mês: setor, tipo, dividendo, P/L, ROE e valor. Responda pelos botões ou escrevendo |
| Os 2 dias úteis seguintes, 9h | Um lembrete por dia, só se você não respondeu |
| 4º dia útil, 9h | Sem resposta, ele usa o pedido do mês anterior (no primeiro mês, só as metas da carteira) e avisa |
| Noites de dia útil, perto das 22h15 | No máximo **um** aviso, e só se houver novidade importante |
| Dia 20, 19h (ou o próximo dia útil) | O relatório: um PDF e um resumo com a sugestão e botões |

- **P/L** é o preço dividido pelo lucro por ação: quanto menor, mais barata. **ROE** é o lucro do ano sobre o patrimônio da
  empresa (é o que você chama de ROI). Os dois não valem para FII.
- Se ninguém passa no seu pedido, ele mostra os 5 mais próximos e o que faltou em cada um. **Afrouxar** volta só às perguntas
  que travaram; **Manter** guarda o pedido assim mesmo.
- O aviso da noite só fala de: problema grave novo ou selo que caiu por 3 pregões, em papel da sua carteira ou da lista do mês; comunicado
  importante (**fato relevante**) de empresa da sua carteira; e fonte de dados parada há 3 dias ou mais.
- Servidor desligado no dia 20? O relatório sai quando ele voltar, avisando que está atrasado. Se ele só voltar depois do último dia útil do
  mês, o relatório não sai mais: chega o aviso `não foi enviado`, e o próximo é o do mês seguinte.
- Se o selo ou o preço tiver mais de 7 dias, ele não sugere compra: `Este mês, espere: dados parados desde ...`. Feriado prolongado, Carnaval e
  fim de ano não causam isso.
- Se a rotina da noite não terminar por 3 dias úteis, ou se um arquivo do robô estragar, chega um aviso de dia, uma vez só. Veja o passo 9.

**Os botões do relatório** só anotam a sua decisão:

| Botão | O que muda |
| --- | --- |
| **comprar** | O papel continua nos avisos da noite, e o bot mostra como lançar a compra |
| **não quero** | O papel sai dos avisos da noite (se já é da sua carteira, continua) |
| **acompanhar** | O papel continua nos avisos da noite |

Comprou de verdade? Lance no bot, com a quantidade e o preço que pagou, por exemplo `/compra BBAS3 10 25,50 xp`.
✅ O bot responde `Compra nº ...`, e a análise da carteira já conta com ela. Lançou errado? A resposta traz o comando para apagar.

## 4. Os comandos do Telegram

| Mensagem | O que acontece |
| --- | --- |
| `/objetivo` | Começa as perguntas do mês de novo. O pedido antigo vale até você tocar em **Confirmar** |
| `/longoprazo` | Mostra o seu pedido, as metas da carteira e quem passa hoje |
| `/compra` | Lança uma compra que você já fez |
| `/carteira` | Mostra os seus investimentos |
| `/ajuda` | Mostra a lista completa |

Pode mandar `/objetivo` em qualquer dia. Depois que o relatório do mês saiu, ele não é refeito.

## 5. Como ler o selo

O selo resume quantas regras o papel cumpre. São 7 para ações, 6 para bancos e seguradoras (sem a da dívida) e 4 para FIIs.

| Selo | O que quer dizer |
| --- | --- |
| 🟢 **Aprovada** | Cumpre pelo menos 80% das regras, incluindo todas as essenciais. Só ela pode ser sugerida |
| 🟡 **Quase lá** | Cumpre pelo menos 60%, mas não chega a 80% ou falhou numa essencial |
| 🟠 **Atenção** | Cumpre de 40% a 60%, ou tem um alerta grave |
| 🔴 **Fora** | Cumpre menos de 40%, ou tem dois alertas graves |
| ⚪ **Sem dados** | Falta informação para mais de 30% das regras. Não quer dizer que é ruim |

As regras (com ⭐ são as essenciais):

| Regra | O que confere | Limite de hoje |
| --- | --- | --- |
| ⭐ Dividendos em 12 meses | Quanto pagou no ano, em relação ao preço | 6% em ações, 9% em FIIs |
| Constância | Se paga sempre | 4 dos últimos 5 anos; em FIIs, 11 dos últimos 12 meses |
| ⭐ Dividendo se sustenta | Se não paga mais do que pode | Até 90% do lucro (bancos e seguradoras, 80%). Em FIIs, o rendimento de 6 meses não caiu mais de 15% |
| Rentabilidade (ROE) | Lucro sobre o patrimônio | Pelo menos 12% ao ano |
| Lucro | Se dá lucro e cresce | Lucro nos 5 anos, e o último maior que o primeiro |
| ⭐ Dívida | Quantos anos de geração de caixa (**EBITDA**, o que a operação rende antes de juros e impostos) pagam a dívida | Até 3 |
| ⭐ Preço | Se não está caro | Ações: abaixo do preço justo, que é uma estimativa. FIIs: entre 0,70 e 1,05 vez o valor do patrimônio de cada cota |

**Alertas graves:** prejuízo em 12 meses, patrimônio negativo, recuperação judicial, dívida acima de 5 anos de geração de caixa e dividendo acima
de 15% ao ano (quase sempre é preço em queda ou um pagamento que não se repete).

Uma Aprovada pode ficar sem sugestão: ela não cabe no valor do mês, ou passaria de 15% da carteira num papel só ou de 30% num setor só.
Também fica de fora a ação cujo **dividendo está para sair da conta**: a regra soma os últimos 12 meses, e um pagamento antigo deixa de contar
quando faz um ano. Se, sem ele, o dividendo cair abaixo do mínimo nos próximos 30 dias, o robô mostra o aviso `Atenção: o dividendo de 12 meses cai de ...`
e não sugere a compra. Se a empresa pagar de novo, ela volta a poder ser sugerida.

No site, **Longo prazo**, toque no papel: **Por que este selo** mostra cada regra, o número encontrado e o limite.

## 6. Mudar os limites

Os limites ficam num arquivo de texto. Um número errado pode aprovar empresa ruim, então mude um de cada vez.

1. Este comando guarda uma cópia do arquivo e abre o original para editar:
   ```
   cd ~/robo-trader && cp config/longo_prazo.yaml ~/longo_prazo-copia.yaml && nano config/longo_prazo.yaml
   ```
2. Mude só o número, com **ponto** no lugar da vírgula. Porcentagem é escrita como fração: 6% é `0.06`. Não mexa nos espaços do
   começo da linha. Exemplos: `roe_min` (ROE mínimo), `dy_min_comum` (dividendo mínimo de ações), `valor_padrao` (valor do mês, em reais).
3. Para salvar e sair: **Ctrl+O**, **Enter**, **Ctrl+X**.
4. Este comando confere se o arquivo ficou certo:
   ```
   .venv/bin/python -c "from cerebro.longo_prazo.selo import carregar_limites; carregar_limites(); print('Limites certos.')"
   ```
   ✅ Aparece `Limites certos.` Se aparecer erro, a última linha diz qual campo está errado.
5. Este comando refaz os selos com o limite novo (alguns minutos):
   ```
   sudo systemctl start robo-longo-prazo
   ```
   ✅ No site, a página do papel mostra o limite novo.

Para voltar atrás, este comando devolve a cópia; depois repita o item 5:
```
cp ~/longo_prazo-copia.yaml ~/robo-trader/config/longo_prazo.yaml
```

**Na hora de atualizar o servidor, não faça nada de diferente:** os seus números são mantidos, mesmo que a versão nova traga limites
novos. O arquivo de antes fica copiado na sua pasta pessoal, com o nome `longo_prazo-copia-` e a data.

Só há um caso em que a atualização para e pede a sua ajuda: quando você e a versão nova mudaram **o mesmo trecho** do arquivo. Nada muda no
servidor, e a mensagem diz onde está a cópia. Aí:

1. Este comando devolve o arquivo original e atualiza:
   ```
   cd ~/robo-trader && git checkout -- config/longo_prazo.yaml && bash deploy/atualizar.sh
   ```
   ✅ Termina com `Atualizado.`
2. Mude de novo só o seu número, com os itens 1 a 5 deste passo. Este comando mostra o que era seu:
   ```
   diff "$(ls -t ~/longo_prazo-copia-*.yaml | head -n 1)" config/longo_prazo.yaml
   ```
   As linhas com `<` são as suas; as com `>` são as da versão nova.

## 7. Ligar os textos escritos por IA (opcional)

A IA só **explica** em português simples: resume os fatos relevantes e comenta as empresas e a sua carteira no relatório. Ela não muda selo,
nota nem compra. Sem ela, tudo funciona igual, só sem esses textos. Para os textos, a Anthropic recebe dados públicos das empresas e
um resumo da carteira em porcentagens, sem valores em reais.

> 🔐 A chave é como a senha de um cartão: quem tem a chave gasta o seu crédito. **Nunca** cole a chave no Telegram, no site, num
> print ou numa conversa, nem comigo. Ela só vai no arquivo `.env` do servidor, com o comando abaixo.

**Na página da Anthropic** (`console.anthropic.com`, no navegador; os nomes dos menus mudam, então procure pelo assunto):

1. Crie a conta e coloque um crédito pequeno, por exemplo US$ 10.
2. Na parte de cobrança ou limites, defina um **limite de gasto por mês**, por exemplo US$ 10. Deixe a recarga automática desligada.
3. Na parte de chaves de API, crie uma chave com um nome como "robo". Copie na hora: ela só aparece uma vez.
   ✅ Você tem uma chave copiada, que começa com `sk-ant-`.

**No servidor:**

1. Este comando pede a chave e guarda no `.env`. Copie a linha inteira:
   ```
   cd ~/robo-trader && read -rsp "Cole a chave e aperte Enter: " CHAVE && echo && sed -i -e '/^ANTHROPIC_API_KEY=/d' -e '$a\' .env && printf 'ANTHROPIC_API_KEY=%s\n' "$CHAVE" >> .env; unset CHAVE
   ```
   Quando ele pedir, cole a chave e aperte **Enter**. ✅ **Nada aparece na tela ao colar, e é assim mesmo**: a chave também não fica no histórico de comandos.
2. Este comando confere se há uma chave guardada, sem mostrá-la:
   ```
   grep -c '^ANTHROPIC_API_KEY=.' .env
   ```
   ✅ Aparece `1`. Se aparecer `0`, repita o item 1.
3. Este comando reinicia o site, que só lê a chave quando liga. O bot não usa a chave, e as rotinas da noite e do mês leem a chave
   sozinhas cada vez que rodam:
   ```
   sudo systemctl restart robo-painel
   ```
   ✅ A janela volta ao normal, sem mensagem.
4. Na próxima noite, os fatos relevantes recentes da sua carteira ganham um resumo. ✅ Ele aparece no site, na página da empresa, em
   **Fatos relevantes**. No relatório do dia 20, esses textos começam com `🤖 Texto escrito por IA`.

**Para desligar:** este comando apaga a chave do servidor e reinicia o site. Depois, apague a chave também na página da Anthropic.
```
cd ~/robo-trader && sed -i 's/^ANTHROPIC_API_KEY=.*/ANTHROPIC_API_KEY=/' .env && sudo systemctl restart robo-painel
```
✅ O comando do item 2 passa a mostrar `0`.

## 8. Quanto custa

- **O robô:** nada a mais. Os dados são públicos e ele usa o servidor que você já tem.
- **A IA:** a estimativa é de US$ 1 a US$ 2 por mês, conforme a quantidade de fatos relevantes (o primeiro mês tende a ser o mais caro). O gasto de verdade aparece no
  site, em **Longo prazo**, **De onde vêm os dados**. O robô para de pedir textos antes de passar de **US$ 8 no mês**
  (`gasto_mes_max`, no arquivo do passo 6). O limite na página da Anthropic é a segunda trava.

## 9. Se algo parecer errado

| O que você vê | O que fazer |
| --- | --- |
| A pergunta do mês não chegou | Mande `/objetivo`: dá no mesmo. Se o robô foi ligado depois do 1º dia útil, ela só chega no mês seguinte |
| "Este mês, espere" | Não é defeito: nenhuma Aprovada serve ao seu pedido e à carteira. Guarde o dinheiro ou mude o pedido com `/objetivo` antes do dia 20 |
| "Este mês, espere: dados parados desde ..." | Faz mais de 7 dias que não chega selo ou preço novo. Não compre com esses números. Siga **A rotina da noite parou**, logo abaixo |
| "A rotina da noite ... não termina ..." | Siga **A rotina da noite parou**, logo abaixo |
| "... há um erro no arquivo config/longo_prazo.yaml" | Um limite ficou mal escrito; a mensagem diz qual. Corrija ou devolva a cópia, no passo 6 |
| "... o arquivo data/longo_prazo.db está estragado" | Siga **O banco de dados estragou**, logo abaixo |
| "... sem atualizar há 3 dias" | A CVM, a B3 ou o Yahoo está fora do ar. Ele usa os últimos dados e mostra a data. Passou de uma semana? Me avise |
| Muitos papéis **Sem dados** | Normal antes da primeira carga. Se continuar no dia seguinte, me mande o print do passo 2, item 3 |
| "conversa antiga" ou "já foi encerrado" | Você tocou num botão velho. Nada mudou. Mande `/objetivo` |
| `Nada mudou` ao atualizar | Se a mensagem falar do arquivo dos limites, siga o fim do passo 6. Se não, me mande o print |
| O relatório não chegou no dia 20 | Este comando mostra os últimos registros: `sudo journalctl -u robo-ciclo-mes -n 50`. Me mande o print |
| "Os textos escritos por IA pararam" | A mensagem diz o motivo: chave recusada, falta de crédito ou limite do mês. O resto continua igual |
| Colei a chave no lugar errado | Apague a chave na página da Anthropic, crie outra e repita o passo 7 |

### A rotina da noite parou

1. Este comando roda a rotina agora (alguns minutos):
   ```
   sudo systemctl start robo-longo-prazo
   ```
2. Este comando mostra como terminou:
   ```
   cd ~/robo-trader && tail -n 30 logs/longo_prazo.log
   ```
   ✅ Uma das últimas linhas diz `Rotina: ... selos; falhou: nada`. Se não aparecer, me mande o print.

### O banco de dados estragou

O `data/longo_prazo.db` só tem dados públicos, os selos e os textos da IA. Os seus investimentos, pedidos e decisões ficam em outro arquivo e não
são tocados.

1. Este comando guarda o arquivo estragado com outro nome e refaz a carga (alguns minutos):
   ```
   cd ~/robo-trader && for f in data/longo_prazo.db*; do mv "$f" "data/estragado-$(basename "$f")"; done && sudo systemctl start robo-longo-prazo
   ```
2. No site, abra **Longo prazo**. ✅ A lista de papéis volta a aparecer.

O histórico dos selos recomeça do zero, e por um mês a comparação "o que piorou" fica vazia. A conta do gasto da IA no mês também recomeça.
Prefere recuperar os selos antigos? Me chame antes do item 1: há uma cópia no backup de cada noite.
