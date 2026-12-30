# Simulação de quitação de dívidas (aprovado pelo Brendon em 30/12/2026)

**Por quê:** ele tem um consignado de R$ 18.000 em parcelas que quitaria hoje por R$ 11.000, mas só descobre isso abrindo o banco. Quer ver no sistema.

**Caminhos vistos:** pedir só a taxa (ele talvez não saiba de cabeça); pedir só o valor do banco (envelhece); **escolhido: três jeitos de informar, com a conta sempre feita pela taxa.**

## O que ele vê
1. **Cadastro da dívida**, parte opcional "Juros, para simular a quitação". Um destes três: juros por mês (%); quanto pegou emprestado; valor de quitação que viu no banco (com a data em que viu, hoje por padrão). Sem nada, a dívida fica como hoje.
2. **Tela da dívida:** "Se quitar hoje, cerca de R$ X", "Você economiza R$ Y", "Juros: Z% ao mês" e de onde veio a taxa. Campo de data (hoje até o fim da dívida) e campo "quantas parcelas" para antecipar só uma parte, sempre das últimas para as primeiras. Aviso curto: é estimativa, confirme com o banco.
   Sem juros informados: um convite curto para informar, sem número inventado.
3. **"Já quitei no banco":** data, conta de onde saiu e valor pago de verdade (sugere o estimado). Vale para quitar tudo ou antecipar as últimas N. Grava um gasto só, tira essas parcelas do A pagar e do "Falta pagar", muda o mês final. Pode ser desfeito, e tudo volta ao que era.
4. **Lista de dívidas (A pagar):** em cada uma com juros, o valor para quitar hoje e a economia; em destaque, qual economiza mais. Não muda a ordem nem os totais.
5. **Telegram:** `/quitar consignado` responde o valor de hoje e a economia; `/quitar` sozinho lista todas. Só consulta, não grava nada. Entra na ajuda.

## A conta
- Valor presente: cada parcela em aberto vale `parcela / (1 + i) ** (dias até vencer / 30)`. Parcela vencida e não paga vale o valor cheio (sem multa: dizer isso quando houver).
- Quanto pegou emprestado: `i` que faz as parcelas do contrato todo, uma por mês, valerem o emprestado, com a primeira 1 mês depois.
- Valor do banco: `i` que faz as parcelas em aberto na data informada valerem aquele valor. Informado de novo, recalcula.
- `i` por bisseção, sem biblioteca nova. Recusar com frase clara: taxa negativa ou acima de 30% ao mês, emprestado maior que a soma das parcelas, valor do banco maior que o que falta. Iguais = sem juros, economia zero.
- Referências que têm de bater: 60 × R$ 300, valendo R$ 11.000 = 1,78% ao mês; 36 × R$ 500, R$ 11.000 = 2,95%; 96 × R$ 187,50, R$ 11.000 = 1,12% (primeira parcela em 30 dias, uma a cada 30 dias).

## Limites
- "Falta pagar" e os outros totais continuam somando parcelas cheias. A quitação aparece ao lado.
- Dívida paga por cartão: a parcela está na fatura, então não há "Já quitei". Dizer por quê.
- Compra parcelada sem juros não ganha linha de economia.
- Banco: só mudança que soma. As dívidas dele não podem mudar um centavo ao atualizar. Quem apagar o gasto da quitação em Gastos desfaz a quitação ou é avisado, nunca deixa a dívida quitada sem o gasto em silêncio.
- Resumo, relatórios, evolução do patrimônio, importação de extrato (não duplicar o débito da quitação) e "dívida total" têm de bater depois de quitar, antecipar e desfazer.
- Valor pago diferente do estimado: vale o pago; a economia final é o que faltava menos o pago.
- Português simples, celular primeiro, claro e escuro. Guia 14 atualizado.
