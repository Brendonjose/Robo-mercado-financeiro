# Redesenho do site pessoal

Data: 22/12/2026. Usuário único: Brendon (engenheiro orçamentista, não programa).

## 1. Intenção
Abrir o site e entender o próprio dinheiro em segundos, sem voltar ao Excel. Palavras dele: "quero abrir e ver quanto eu devo para o mês em questão e futuros, meu patrimônio investido e a situação de saldo e dividendos, se possível até uma previsão de dividendos mensais e anuais".

O site atual foi reprovado: fonte e estilo ruins, números confusos, pouca informação, sem filtros.

## 2. Objetivos
1. Visual jovem com cara de sistema profissional (referências dele: apps do Itaú, Nubank e Bradesco), sem copiar marca, logo ou telas deles.
2. Números fáceis de ler.
3. Gráficos com filtros de verdade.
4. Evolução do patrimônio por dia, mês e ano.
5. Relatórios para baixar: mensal, anual e por datas.
6. Robô fora do patrimônio (é conta demo e renda extra).

**Não entra agora:** Open Finance, robô de longo prazo, IPCA, meta de alocação, vários usuários, aplicativo instalado, mudança no robô trader ou no executor.

**Seria um fracasso se:** um número da tela inicial não batesse com a soma das partes; a mesma conta aparecesse duas vezes no "a pagar"; uma previsão parecesse dinheiro recebido; os dados já lançados no servidor se perdessem.

## 3. Caminhos avaliados
| Caminho | Prós | Contras |
|---|---|---|
| **Manter a base (FastAPI, Jinja2, SQLite) e refazer as telas, com biblioteca de gráficos no navegador. Escolhido por ele** | Dados e Telegram iguais, custo zero, leve | Menos animação que um app React |
| Refazer em React | Interação mais rica | Demora e pesa no servidor de 2 GB |
| Metabase | Filtros prontos | Visual não é dele, muita memória |

**Estilo:** entre A (banco digital), B (painel escuro) e C (mês em primeiro), ele escolheu o **A**, com o "a pagar do mês" em destaque. Desenho em `docs/superpowers/desenhos/2026-12-22-estilos.html?t=A` (números inventados). O modo noturno usa as cores do B.

## 4. Regras dos números
Tudo em centavos inteiros. Fuso America/Sao_Paulo.

**Saldo nas contas** = contas correntes e carteiras ativas. Cartão não entra: é dívida.

**Patrimônio investido** = valor de mercado da carteira de longo prazo. **Patrimônio total** = investido + saldo nas contas. O robô nunca entra. A dívida aparece ao lado, e existe a opção "total menos dívidas".

**A pagar do mês** = soma de três origens, cada item em uma só:
1. **Parcelas** de dívidas (já existem), uma por mês, do mês de início até a última.
2. **Contas fixas** (novo): luz, internet, aluguel. Descrição, valor, dia, conta, mês inicial e mês final opcional. O valor pode ser mudado só naquele mês.
3. **Fatura de cartão** (novo): a conta do tipo cartão ganha dia de fechamento e de vencimento. A fatura soma as despesas do ciclo menos estornos. Compra no dia do fechamento já vai para a fatura seguinte.

Contra contagem dupla: parcela ligada a um **cartão** aparece dentro da fatura dele, nunca como item separado. Cada parcela é **uma** despesa do cartão no ciclo dela. Se o extrato importado já trouxe essa despesa (mesmo valor, descrição parecida, mesmo ciclo), ela é ligada à parcela em vez de criar outra. A fatura soma só despesas.

A fatura só existe a partir do **mês inicial** escolhido ao configurar o cartão. Compra antiga importada não vira fatura atrasada.

**Extrato x "Paguei":** ao importar, o sistema compara cada linha com itens a pagar ou já pagos (mesma conta, mesmo valor, até 5 dias de diferença) e mostra os pares para ele confirmar. Confirmado, não duplica. Pagamento de fatura vira transferência, nas duas pontas, e nunca "receita" nem estorno.

Cada item tem situação: atrasada, a pagar, paga. O número grande mostra o que **falta pagar** no mês; ao lado, o total e o já pago. Atrasadas de meses anteriores aparecem no mês atual, separadas e somadas.

"Paguei" em parcela ou conta fixa grava uma despesa. Em fatura, grava uma transferência da conta corrente escolhida para o cartão e, para parcela que ainda não tem despesa no ciclo, grava a despesa. Desfazer remove só o que o "Paguei" criou.

**Próximos meses:** 12 meses, com parcelas, contas fixas e as compras já lançadas nas faturas. Não adivinha gasto futuro no cartão.

**Dívida total** = parcelas que faltam + despesas de cartão ainda não pagas, cada uma uma vez só. Conta fixa futura não entra. A foto diária guarda as partes separadas.

**Investimento x saldo da corretora:** operação ou provento novo, com conta escolhida (Rico, XP), tira ou põe o dinheiro naquela conta. Assim comprar ação não conta duas vezes. O histórico importado não mexe no saldo: ele informa o saldo real de hoje uma vez.

**Rendimento no período** = valor final − valor inicial − compras + vendas + proventos recebidos. Percentual sobre (valor inicial + compras do período).

**Evolução dos investimentos:** refeita desde a primeira compra (março/2024): cotas de cada dia x preço de fechamento do Yahoo. O preço do Yahoo vem corrigido por desdobramento; é preciso desfazer essa correção, porque as cotas lançadas são as da época. Sem preço no dia, usa o último anterior. Renda fixa usa o custo até haver valor manual. Dá para filtrar por tipo e ativo.

**Evolução do saldo e das dívidas:** começa no primeiro dia da rotina nova, uma foto por dia. A tela diz desde quando há dado. Não inventar passado.

**Linha "se estivesse no CDI":** mesmo dinheiro, nas mesmas datas, rendendo CDI. Vendas e proventos recebidos saem dessa conta, para a comparação ser justa.

**Previsão de dividendos:** para cada ativo em carteira, o que pagou por cota em cada um dos últimos 12 meses (Yahoo) x cotas de hoje, colocado no mesmo mês do ano seguinte. Sem dado no Yahoo, usa os proventos lançados. Total do ano = recebido + previsto para o resto do ano. O texto diz: estimativa, valor bruto, mês aproximado (o Yahoo traz a data-com/ex, não a de pagamento). Previsto sempre listrado e com rótulo.

Achado: os proventos da planilha param em fevereiro/2026. O aviso "último provento lançado em ..." aparece junto do rendimento, da linha do CDI e dos dividendos, e aponta para importar o arquivo Movimentação da B3. O buraco não é preenchido com estimativa. Proventos sem ativo conhecido (52 de 195) aparecem numa linha própria, para a soma fechar.

## 5. Telas
Menu: Início, A pagar, Gastos, Investimentos, Dividendos, Relatórios, Robô. No celular, barra embaixo com Início, A pagar, Investimentos, Dividendos e Mais. Botão "Lançar" sempre à mão. Um botão esconde os valores (olho); outro liga o modo noturno. Os dois ficam lembrados no navegador.

1. **Início.** Topo azul: falta pagar no mês (maior número), patrimônio investido e rendimento no ano, saldo nas contas, dividendos do mês. Depois: seletor de mês, lista do mês, próximos meses, evolução do patrimônio, dividendos recebidos e previstos, onde está investido.
2. **A pagar.** Mês a mês, passado e futuro. Tocar na barra do mês abre a lista. Filtros: conta, origem, situação. Cadastro de dívida e conta fixa. Quando cada dívida termina e quanto falta.
3. **Gastos.** O que hoje é Finanças: lançamentos, categorias, contas, regras, importação OFX/CSV. Filtros: período, categoria, conta, busca por texto. Gráficos: receita x despesa por mês e gasto por categoria.
4. **Investimentos.** Evolução (valor, quanto colocou, CDI), alocação, variação por ativo (o gráfico que ele tem no Excel), tabela ordenável. Filtros: período, tipo, ativo, corretora na lista de operações. Lançar, importar e atualizar cotações continuam.
5. **Dividendos.** Por mês e ano, recebido e previsto; por ativo; por tipo (dividendo, JCP, rendimento). Filtros: ano, mês, tipo de ativo, ativo.
6. **Relatórios.** Mês, ano ou datas, em Excel e PDF. Conteúdo: resumo, contas a pagar e pagas, receitas e despesas por categoria, lançamentos, carteira na data final, operações e proventos.
7. **Robô.** Mesmo conteúdo de hoje no visual novo, com "conta demo" visível.

Filtros de período: 7 dias, 30 dias, 6 meses, 1 ano, tudo, datas à escolha. Evolução por dia, mês ou ano. Filtro vai no endereço da página (dá para voltar e guardar) e troca os gráficos sem recarregar. Todo gráfico tem valor ao tocar e tabela equivalente. Tela sem dado diz o que fazer.

## 6. Visual
Fonte Figtree, algarismos da mesma largura. Azul `#2440E0` no topo e nas ações. Fundo `#F2F4FA`, blocos brancos, texto `#12183A`. Cores de tipo de ativo fixas, nesta ordem (já conferidas para daltônicos): `#2F5BFF`, `#0A9C8A`, `#D98200`, `#C2378F`. Renda fixa ganha uma quinta cor, a validar. Noturno: fundo `#0D1220`, blocos `#151B2D`, cores `#4C82F7`, `#17A08C`, `#D07A12`, `#CF4F97`. Vermelho só para atraso e perda; verde só para ganho, sempre com sinal ou palavra. Sem texto em caixa alta, sem emoji. Funciona de 360 px a telas grandes.

## 7. Limites técnicos
- Mesma EC2 (2 GB), mesma porta e senha, sem custo novo. Fonte e biblioteca de gráficos servidas pelo próprio site.
- **O Caddy manda `/api/*` para a API do robô.** Os dados dos gráficos usam `/dados/*`.
- `data/pessoal.db` já existe no servidor: tabelas e colunas novas só somam, nada é apagado. O backup diário já cobre o arquivo.
- Rotina nova diária (systemd, 20:00, todos os dias): cotações, preços, proventos por cota e foto do saldo e das dívidas. Falha do Yahoo não apaga dado: mantém o último e mostra a data.
- `deploy/atualizar.sh` instala tudo; o Brendon roda um comando só.
- Comandos do Telegram continuam. `/dividas` passa a mostrar o mesmo "a pagar" do site. `/pagar <id>` continua valendo para parcelas.
- O importador da planilha passa a trazer também as 10 dívidas da aba "Controle Financeiro". Como as parcelas pagas lá parecem desatualizadas e as datas não combinam entre si, abre uma **tela de conferência** antes de gravar: parcelas pagas, conta, e se é cartão. Início = "Primeira Parcela"; sem ela, "Data". Banco desconhecido fica sem conta. Rodar de novo não duplica nem desfaz o que ele editou.
- Endereços antigos (`/financas`) redirecionam.
- Dados reais nunca vão para o Git nem para os testes.

## 8. Pronto quando
- Todos os testes passam, os de agora e os novos das regras da seção 4.
- "A pagar" igual no Início, na página, no Telegram e no relatório.
- Cotas, preço médio e valor atual batem com a carteira já conferida; o último ponto da evolução bate com o valor da carteira.
- Telas vistas em 390 px e 1280 px, claro e noturno.
- Brendon testou no ar e aprovou.

## 9. Decisões minhas, para ele conferir
Contas fixas e fatura de cartão entram porque sem elas o "quanto devo" fica errado. Dívida em cartão mora dentro da fatura. Previsão pelo Yahoo, e não só pelo que foi lançado. CDI entra, IPCA não. Dívidas da planilha passam por conferência antes de gravar. Compra nova de ação tira do saldo da corretora. PDF gerado no servidor.

## 10. Fica com quem constrói
Biblioteca de gráficos e de PDF (leves), organização dos arquivos, nomes de tabelas, ordem das tarefas, ícones e textos curtos.
