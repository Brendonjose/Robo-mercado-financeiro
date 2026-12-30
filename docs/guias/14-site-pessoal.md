# Guia 14 — Seu site pessoal: contas, dívidas, investimentos e robô

Tempo estimado: 1 hora e meia, e dá para parar entre um passo e outro. O passo 1 é na **janela do `ssh`** (servidor).
Os outros são no **navegador**, de preferência no computador, porque há arquivos para enviar.

**A melhor ordem é a deste guia.** Dívidas e contas fixas vêm antes dos extratos, porque assim o site reconhece no
extrato o que já é parcela ou conta fixa e marca como pago, sem contar duas vezes.

> 🔐 No site, use só apelidos ("Nubank", "Cartão roxo"). **Nunca** escreva senha, número de conta ou de cartão, nem aqui,
> nem no Telegram, nem para mim. Senhas e chaves do robô ficam só no arquivo `.env` do servidor.

---

## 1. Atualizar o servidor

1. Conecte com `ssh`, como sempre.
2. Este comando baixa o site novo, roda os testes e reinicia tudo (leva alguns minutos):
   ```
   cd ~/robo-trader && bash deploy/atualizar.sh
   ```
   ✅ Deve aparecer uma linha terminando em `passed` e, no fim, `Atualizado.`
   Se aparecer `Nada mudou. Me mande o print desta tela.`, pare aqui: o servidor voltou sozinho para a versão anterior.
   Se a conexão cair no meio, conecte de novo e rode o mesmo comando.
3. **Só desta vez**, porque a configuração do endereço mudou, este comando a reinstala sem trocar a sua senha:
   ```
   bash deploy/instalar_painel.sh --manter-senha
   ```
   ✅ Deve terminar com `PRONTO! Abra no celular: https://...`
4. Abra o endereço e entre com o mesmo usuário e senha.
   ✅ Aparece **Início**, com o topo azul e "Falta pagar em" com o mês. O que você ainda não lançou aparece zerado.

No computador o menu fica no alto. No celular ele fica embaixo, e **Gastos**, **Relatórios** e **Robô** estão em **Mais**.

## 2. Informar o saldo de cada conta

1. Abra **Gastos**, desça até o bloco **Contas** e toque em **Contas e cartões**. Aparece a lista das suas contas.
2. Toque no nome de uma conta. Abre a página dela.
3. Em **Saldo de hoje**, escreva quanto o aplicativo do banco mostra agora e toque em **Salvar conta**.
   ✅ Aparece "Conta ... salva." e o valor novo na lista.
4. Repita nas outras. Se faltar alguma, use **Nova conta ou cartão**, no fim da página.
5. Conta que você não usa: abra, desmarque **Em uso** e salve. Ela sai do saldo e das escolhas, sem perder nada.
   Se já teve lançamentos, continua só nos filtros, para você achar o histórico.

> Os extratos (passo 8) somam e tiram dinheiro desse saldo. Na hora de importar, o site mostra como ele vai ficar e deixa
> você acertar ali mesmo.

## 3. Cadastrar os cartões

1. Em **Contas e cartões**, toque em **Nova conta ou cartão**.
2. Em **Apelido**, escreva o nome do cartão. Em **Tipo**, escolha **Cartão de crédito**. Aparecem os campos da fatura.
3. Preencha **A fatura fecha no dia** e **A fatura vence no dia**. Os dois estão na fatura, no aplicativo do banco.
4. Em **Acompanhar faturas a partir de**, escolha o mês em que **vence** a primeira fatura que você quer ver no site.
   Sugestão: a próxima que você vai pagar. **Anote esse mês**: é dele que os extratos começam, no passo 8.
5. Deixe **Já devia antes do primeiro lançamento** vazio se você vai importar todas as compras dessa fatura.
   Preencha só com o que está em aberto e não vai aparecer nas compras importadas.
6. Toque em **Salvar conta** (num cartão que já existe, o botão se chama **Salvar cartão**).
   ✅ O cartão aparece no bloco **Cartões**, com os dias em que fecha e vence.

## 4. Trazer os investimentos da planilha

1. Abra **Investimentos** e desça até **Importar compras, vendas e dividendos**. É o único lugar de envio: o site descobre
   sozinho qual é o arquivo.
2. Escolha o Excel do Controle de Patrimônio (até 15 MB) e toque em **Importar**.
   ✅ Aparece **Resultado da importação**, com o que foi gravado. A importação não mexe no saldo das contas.
3. Leia o resultado até o fim. O que está em **Dúvidas** precisa de você: cada uma diz o que fazer.
4. Volte para **Investimentos** e compare as quantidades com o aplicativo da corretora.
   ✅ A lista mostra os seus ativos, quanto você colocou e quanto valem hoje.

## 5. Trazer e conferir as dívidas

1. Abra **A pagar**, desça até **Dívidas** e toque em **Trazer da planilha**.
2. Escolha o Excel que tem a aba **Controle Financeiro** (até 5 MB) e toque em **Enviar e conferir**.
   ✅ Aparece **Confira as dívidas**, com um quadro para cada uma. Nada foi gravado ainda.
3. Em cada quadro, confira **Quantas já foram pagas**. O campo começa com o número que daria pelas datas, e ao lado está
   o que a planilha diz. Vale o que você sabe: corrija se precisar.
4. Confira **Valor da parcela**, **Vence todo dia** e **Conta ou cartão**. Se escolher um cartão, a parcela entra na
   fatura dele e não aparece separada.
5. Desmarque a dívida que não quer trazer e toque em **Salvar dívidas marcadas**.
   ✅ Aparece "... dívidas gravadas." e cada dívida mostra quanto falta e quando termina.
6. O que não está na planilha você cadastra em **Nova dívida**.

### Quanto custa quitar hoje

1. Em **A pagar**, no bloco **Dívidas**, toque no nome da dívida e desça até **Juros, para simular a quitação**.
2. Escolha o que for mais fácil: **Sei os juros por mês** (está no contrato), **Sei quanto peguei emprestado** ou **Vi no banco
   o valor para quitar** (com o dia em que você viu). Preencha e toque em **Salvar dívida**.
   ✅ Na página da dívida aparece "Se quitar hoje, cerca de" e "Você economiza". Em **A pagar**, a etiqueta **Economiza mais**
   mostra qual dívida vale mais a pena quitar.
3. Para ver outro dia, ou só uma parte, mude **Quitar em que dia** e **Quantas parcelas** e toque em **Simular**. As parcelas
   contam da última para a primeira. Nada é gravado.

O número é uma **estimativa**: o valor certo é o do banco. Se o banco mostrar outro, escolha **Vi no banco o valor para quitar**,
escreva o valor novo e a conta é refeita.

**Quitou de verdade?** Na mesma página, abra **Já quitei no banco**, escreva quanto **saiu da conta** (não a estimativa), confira
a conta e o dia e toque em **Salvar quitação**. As parcelas saem de **A pagar** e o gasto entra uma vez só. Dívida ligada a um
cartão não tem essa opção.

- **O pagamento também está no extrato?** Se o valor for igual ou quase (até 3% de diferença, até 5 dias), o site pergunta se é o
  mesmo. Responda **É o mesmo pagamento** e fica valendo o valor do extrato, sem contar duas vezes.
- **Quitou só uma parte?** Não diminua **Quantas parcelas ao todo**: as que você quitou já estão descontadas. Se diminuir, o site
  mostra quanto faltaria e só salva se você marcar a confirmação.
- **Errou?** Toque em **Desfazer**, em **Quitado antes da hora**: as parcelas voltam e o gasto sai. Se o gasto já veio do extrato,
  ele continua em **Gastos**, porque o dinheiro saiu mesmo. Apagar o gasto em **Gastos** também desfaz a quitação.

> Parcela marcada como **Atrasada** que você já pagou? Se ela está no extrato que você vai importar, espere o passo 8. Se não,
> toque no nome da dívida, aumente **Quantas já estavam pagas** e salve.

## 6. Cadastrar as contas fixas

1. Em **A pagar**, no bloco **Contas fixas**, toque em **Nova conta fixa**.
2. Preencha **Valor por mês**, **Nome**, **Vence todo dia** e **Paga por qual conta**. Toque em **Salvar conta fixa**.
   ✅ Aparece "Conta fixa ... criada." e ela entra na lista do mês.
3. Repita para luz, internet, aluguel, mensalidades. Conta que varia: coloque uma média.
4. Quando a conta vier com outro valor, toque no nome dela, preencha **Valor nesse mês** e toque em **Salvar valor do mês**.

**No dia a dia:** pagou uma conta? Em **A pagar**, toque em **Paguei**, confira a conta e o dia e toque em **Salvar pagamento**.
O dinheiro sai do saldo na hora. Errou? Abra as contas já pagas e toque em **Desfazer**. Se a conta estiver no extrato
que você ainda vai importar, não precisa tocar em nada.

## 7. Trazer compras, vendas e dividendos da B3

1. Entre na **Área do Investidor da B3** (o endereço está em **Investimentos**, no bloco **Importar compras, vendas e
   dividendos**).
2. Lá, abra **Extratos** e depois **Movimentação**, escolha o período e baixe em Excel. Um período que comece antes da sua
   última importação é melhor: o site compara e não repete.
3. No site, nesse mesmo bloco, escolha o arquivo e toque em **Importar**.
   ✅ Aparece o que foi gravado, o que já existia, as dúvidas e o que ficou de fora.
4. Abra **Dividendos**. ✅ As barras cheias são o que você recebeu; as listradas são uma estimativa do que vem.

Repita uma vez por mês. Pode enviar períodos repetidos: o que já está lá não entra de novo.

**O que entra da Movimentação:** compras, vendas, dividendos, JCP e rendimentos. A B3 mostra a data em que a compra foi paga;
o site grava a data do negócio, dois pregões antes.

**O que fica de fora:** ações que só mudaram de corretora (custódia), ações emprestadas que saem e voltam, bonificação (o site
lança sozinho quando confirma), direitos de subscrição e o dinheiro de frações.

**Dúvidas:** quando o arquivo e o site mostram quantidades diferentes no mesmo dia, ou quando uma entrada pode ser a volta de
ações emprestadas, o site **não grava** e mostra os dois números. Confira na corretora e, se for o caso, lance à mão. No envio
seguinte a dúvida some.

**Ações emprestadas que voltaram:** a B3 mostra a volta igual a uma compra. O resultado lista cada uma, e o site não grava. Se
alguma foi compra de verdade, lance à mão com a data que aparece ali.

**Ação emprestada que ainda não voltou:** toda entrada nova dela vira dúvida, porque pode ser a volta. Se foi compra, lance à mão
com a data indicada, e aquela dúvida acaba. Se foi a volta, não precisa fazer nada.

O arquivo **Negociação**, da mesma área da B3, também serve, mas só traz compras e vendas.

## 8. Importar os extratos

**De onde começar:** do mês que você anotou no passo 3. Do cartão, baixe a fatura que vence nesse mês e as seguintes.
Da conta corrente, baixe a partir do dia em que essa primeira fatura começou, **até hoje**. Mais antigo que isso não ajuda: as faturas
velhas já contam como pagas.

1. Baixe os arquivos no banco. A página de importar explica onde fica em cada um (bloco **Onde baixar**).
2. Abra **Gastos**, desça até **Trazer do banco** e toque em **Importar extrato**.
3. Em **De qual conta ou cartão é o extrato**, escolha a conta certa. Escolha o arquivo e toque em **Enviar e conferir**.
   ✅ Aparece **Confira o extrato**. Nada foi gravado ainda.
4. Se houver **Responda**, escolha **É o mesmo pagamento** ou **É outro gasto** em cada um. Só você sabe.
5. Confira o que ele diz que paga uma conta em aberto. Desmarque se não for.
6. No bloco **Saldo da conta**, compare "Com este extrato, o saldo de ... fica" com o aplicativo do banco. Está
   diferente? Escreva o valor do banco em **Se no banco está outro valor, escreva aqui**. Está igual? Deixe vazio.
   Se a conta tem mais de um arquivo, faça isso só no último. Cartão não tem esse bloco.
7. Toque em **Salvar extrato**. ✅ Aparece **Extrato importado**, com quantos lançamentos entraram e o saldo final da
   conta, igual ao do banco.
8. Faça primeiro as **contas correntes** e depois os **cartões**, um arquivo de cada vez.

**Dinheiro que você passou de uma conta sua para outra** (do Itaú para o Nubank, por exemplo) está nos dois extratos: num
sai, no outro entra. Se você importar os dois sem avisar, ele aparece como gasto e como receita. Escolha um jeito:

- **Antes de importar:** toque em **Lançar**, **Transferência entre contas**, e grave o valor, a data e as duas contas. ✅ Os dois
  extratos mostram a linha em **Já está no site**.
- **Se já importou:** em **Gastos**, toque no gasto, troque o tipo para **Transferência**, escolha **Para a conta** e salve.
  Depois toque na receita de mesmo valor e use **Apagar este lançamento**. ✅ Os saldos continuam iguais, e o mês deixa de
  contar esse dinheiro.

> Use sempre o mesmo formato (OFX ou CSV) para a mesma conta. É assim que o site sabe o que já entrou.

## 9. A foto do dia, às 20h

Não precisa fazer nada. Logo depois de importar a planilha, o site busca os preços. Com o **Início** ou **Investimentos** aberto durante o pregão, os números mudam sozinhos a cada minuto, com atraso de 15 minutos (os gráficos mudam quando você abre a página de novo). Todo dia às 20h o servidor atualiza os preços e guarda uma foto: saldo, dívidas e investimentos.

- No **Início**, em **Evolução do patrimônio**, troque **Investimentos** por **Investimentos + saldo** ou por **Total menos dívidas**.
  ✅ Essas duas linhas aparecem depois de **dois dias** de fotos. A dos investimentos já vem desde a primeira compra.
- Se uma parte da foto der erro, chega um aviso no Telegram dizendo o que faltou.

**Desdobramento, bonificação e grupamento.** São as vezes em que a empresa muda a quantidade de cotas: uma vira duas
(desdobramento), você ganha algumas de graça (bonificação) ou dez viram uma (grupamento). O site confere e lança sozinho:
às 20h e também na primeira vez que você o abre com a bolsa funcionando. A quantidade e o preço médio mudam; o total investido e o saldo da corretora, não.

- Chega uma mensagem no Telegram dizendo o que mudou, e a mesma frase aparece em **Investimentos**. Toque em **Entendi**
  para guardar ou em **Desfazer** se estiver errado. O que você desfaz não volta sozinho. Se mudar de ideia, abra
  **Ver compras e vendas** e toque em **Refazer**.
- Na primeira vez podem entrar vários eventos antigos juntos. Vem uma mensagem só, com a lista.
  ✅ Compare as quantidades com o aplicativo da corretora.
- O site só lança quando uma segunda fonte confirma o que o Yahoo informa: a lista oficial da B3 ou o salto do preço
  oficial. Também olha se suas compras antigas já não estão na quantidade nova. Na dúvida, nada muda e o aviso amarelo diz o motivo. Bonificação antiga e pequena, como a de 5%, costuma cair
  aqui, porque a B3 só mostra a mais recente. O aviso mostra
  quantas cotas você tem e com quantas ficaria. Confira na corretora e toque em **Lançar**, ou em **Dispensar**.
- Se depois você importar ou lançar algo que traga dúvida, o site tira da conta o que tinha lançado, mostra o aviso
  amarelo e manda uma mensagem. Enquanto houver um aviso desses, o Início, os Dividendos, os Relatórios, o Longo prazo e o
  Telegram também lembram que a quantidade pode estar errada. A quantidade só muda de novo quando a dúvida acaba ou quando você toca em **Lançar**.
- Se o preço de um ativo mudar demais de um dia para o outro e ninguém confirmar o motivo, aparece uma linha dizendo que
  pode ser um desdobramento.
- Uma compra comum feita depois do evento não tira nada da conta. Se ela tiver a mesma quantidade das cotas novas, o site
  pergunta: toque em **São outras cotas** ou, se for a própria bonificação, em **Desfazer o automático**. O aviso fica até você responder.
- Tocou em **Dispensar** sem querer? Em **Ver compras e vendas**, toque em **Mostrar o aviso** ou em **Refazer**.
- As fotos do patrimônio tiradas antes de um lançamento continuam como estavam.
- Se você lançar as cotas à mão, ou se a sua planilha trouxer a mesma bonificação, vale o seu lançamento, sem contar duas vezes.
- A fração de cota que sobra costuma ser paga em dinheiro semanas depois. O site avisa, mas não lança esse valor.
- Bonificação entra com custo zero. Para o **imposto de renda** o custo pode ser outro: a empresa informa um valor por
  cota. Guarde esse informe para o contador.

## 10. Baixar relatórios

1. Abra **Relatórios** e escolha o mês, o ano ou as datas.
2. Os números aparecem na hora, no quadro azul. Confira antes de baixar.
3. Toque em **Baixar em PDF** (para ler e imprimir) ou **Baixar em Excel** (para filtrar e fazer contas).
   ✅ O arquivo aparece nos downloads. Ele mostra os valores mesmo que você os tenha escondido na tela.

## 11. Lançar pelo Telegram

Mande para o seu bot, do jeito que está aqui, trocando os valores:

| Mensagem | O que acontece |
| --- | --- |
| `/gasto 50 mercado nubank` | Lança um gasto de R$ 50 na conta Nubank |
| `/receita 3000 salario itau` | Lança uma receita na conta Itaú |
| `/saldo` | Mostra o saldo das contas e o mês |
| `/dividas` | Mostra o que falta pagar no mês. As parcelas têm um número, como `#3` |
| `/pagar 3` | Paga a próxima parcela da dívida nº 3 |
| `/quitar consignado` | Mostra quanto custa quitar essa dívida hoje e quanto você economiza. `/quitar` sozinho mostra todas. Não grava nada |
| `/desfazer 12` | Apaga o lançamento nº 12 (o número vem na resposta de cada lançamento) |
| `/compra BBAS3 10 25,50 xp` | Registra a compra de 10 cotas a R$ 25,50 e **tira o dinheiro do saldo** da XP |
| `/provento BBAS3 12,34 dividendo` | Registra um dividendo |
| `/carteira` | Mostra os seus investimentos |
| `/ajuda` | Mostra a lista completa |

✅ O bot responde com o que gravou e como desfazer. O que você lança lá aparece no site na mesma hora.

## 12. A página do robô

- **Robô** mostra a **conta demo**. É dinheiro de mentira e não entra em nenhum número do seu patrimônio.
- **Parar compras novas**: marque **Quero parar as compras novas** e toque no botão. O robô deixa de comprar. O que ele já
  comprou continua com stop e alvo na corretora e ainda é vendido no prazo.
- Para voltar, marque a confirmação e toque em **Retomar compras**.
- Se aparecer que o computador não deu sinal, ligue o computador do robô e abra o MetaTrader 5 na conta demo.
- A página **Longo prazo** é de outro robô, que só sugere compras uma vez por mês: veja o [guia 15](15-robo-longo-prazo.md).

## 13. Se algo parecer errado

| O que você vê | O que fazer |
| --- | --- |
| Saldo diferente do banco | **Contas e cartões**, toque na conta, corrija **Saldo de hoje** e salve |
| Gasto que entrou duas vezes | Em **Gastos**, toque no lançamento, abra **Apagar este lançamento** e confirme |
| Categoria errada | Toque no lançamento e troque a categoria. Para valer sempre, use **Regras de categoria** |
| Compra do cartão não aparece em **A pagar** | Abra o cartão e confira os dois dias e o mês em **Acompanhar faturas a partir de** |
| Conta paga que continua como atrasada | Toque em **Paguei** e escolha o dia em que pagou |
| Pagamento do cartão aparece como receita (extrato importado antes de o site saber separar) | Em **Gastos**, toque em "Pagamento recebido", abra **Apagar este lançamento** e confirme. Depois importe de novo o extrato daquele cartão: o resto não repete |
| "Para desfazer, apague antes a transferência" | A fatura seguinte foi paga por uma transferência: apague-a em **Gastos** e depois desfaça |
| Dividendo faltando | Repita o passo 7. A B3 pode demorar alguns dias para mostrar |
| Quantidade diferente da corretora depois de um desdobramento | Em **Investimentos**, veja se há um aviso sobre o ativo. Se o lançamento automático estiver errado, toque em **Desfazer** |
| "Preços parados em..." | Em **Investimentos**, toque em **Atualizar preços agora**. Se continuar no dia seguinte, me avise |
| Valores aparecem como bolinhas | Toque no **olho**, no alto da página |
| O site não abre | No servidor, rode `sudo journalctl -u robo-painel -n 50`: mostra os últimos erros. Me mande o print |

Antes de apagar muita coisa, **pare e me mande um print** (pode cobrir os valores). O servidor guarda uma cópia de tudo por
dia ([guia 10](10-api-e-backup.md)), então quase tudo tem volta. O passo 6 do guia 10 mostra como.
