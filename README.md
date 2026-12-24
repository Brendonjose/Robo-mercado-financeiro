# Robô Trader B3

Robô em Python que coleta dados da B3, aprende com o histórico (machine learning), decide operações e executa ordens pelo MetaTrader 5, com regras de risco obrigatórias e avisos por Telegram e painel web.

O briefing completo e as decisões do projeto estão em [`CLAUDE.md`](CLAUDE.md).

## Situação atual
**Fase 1 — Ambiente: concluída.** Estrutura do projeto, configuração, bot do Telegram básico (`/status`, `/parar`, `/retomar`, `/resumo`). Fase 2A (servidor na AWS) concluída. Fase 2B (dados) concluída: histórico diário da B3 desde 2010, preços ajustados, Banco Central, Ibovespa e relatório de qualidade. Fase 3 (backtest do swing trade) concluída: estratégia escolhida, regressão logística. Fase 4 (servidor) concluída: decisão diária simulada, regras de risco, painel no celular com HTTPS e senha, API com token e backup diário. Fase 5 em andamento: executor no computador com o MT5, operando só na **conta demo**; relatório semanal (simulado × MT5) e relatório mensal de IR para o contador. Em paralelo, o site pessoal (contas, dívidas, investimentos, relatórios e robô) está pronto para uso: [guia 14](docs/guias/14-site-pessoal.md). O robô de longo prazo sugere compras uma vez por mês, sem comprar nada: [guia 15](docs/guias/15-robo-longo-prazo.md).

## Como instalar e usar
1. [Instalar no Windows](docs/guias/01-instalar-no-windows.md)
2. [Criar o bot do Telegram](docs/guias/02-criar-bot-telegram.md)
3. [Verificar o MetaTrader 5 na Rico](docs/guias/03-metatrader5-rico.md)
4. [Preparar a AWS e criar o servidor (EC2)](docs/guias/04-criar-ec2-aws.md)
5. [Instalar o robô no servidor](docs/guias/05-instalar-robo-no-servidor.md)
6. [Ligar a coleta de dados no servidor](docs/guias/06-dados-no-servidor.md)
7. [Testar o MetaTrader 5 (conta demo da Rico)](docs/guias/07-teste-mt5-demo.md)
8. [Projeto no SSD novo e histórico intradiário do MT5](docs/guias/08-historico-mt5.md)
9. [Painel web no celular (HTTPS + senha)](docs/guias/09-painel-web.md)
10. [API do cérebro e backup diário na AWS (S3)](docs/guias/10-api-e-backup.md)
11. [Executor na conta demo do MT5 (Fase 5)](docs/guias/11-executor-demo.md)
12. [Relatório semanal e relatório mensal de IR](docs/guias/12-relatorios-semanal-e-ir.md)
13. [Dados do MT5 para o estudo de tendência (ETFs e futuros)](docs/guias/13-tendencia-dados-mt5.md)
14. [Site pessoal: contas, dívidas, investimentos e robô](docs/guias/14-site-pessoal.md)
15. [Robô de longo prazo: a sugestão do mês](docs/guias/15-robo-longo-prazo.md)

Comandos principais (na pasta do projeto, com o ambiente virtual ativado):

| O quê | Comando |
| --- | --- |
| Rodar os testes | `python -m pytest` |
| Ligar o bot do Telegram | `python -m cerebro.telegram.bot` |
| Atualizar todos os dados | `python -m cerebro.coleta.atualizar` |
| Relatório de qualidade dos dados | `python -m cerebro.dados.relatorio_qualidade --enviar` |
| Relatório de backtest (Fase 3, ~2 min) | `python -m cerebro.modelos.relatorio_backtest --enviar` |
| Testar o MetaTrader 5 (só no Windows) | `python -m executor.corretoras.teste_mt5` |
| Baixar histórico intradiário do MT5 (só no Windows) | `python -m executor.corretoras.historico_mt5` |
| Fazer um backup agora (servidor) | `python -m comum.backup` |
| Executor do dia sem enviar ordens (Windows) | `python -m executor.diario --simular` |
| Teste de 1 ordem na demo (Windows, em pregão) | `python -m executor.corretoras.teste_ordem_mt5 --ativo ITSA4` |
| Relatório da semana passada (servidor) | `python -m cerebro.relatorios.semanal --enviar` |
| Refazer os selos do longo prazo (servidor) | `python -m cerebro.longo_prazo.rotina` |
| Relatório de IR de um mês (servidor) | `python -m cerebro.relatorios.ir --mes 2026-12 --enviar` |

## Onde fica cada coisa
| Pasta | Conteúdo |
| --- | --- |
| `config/` | Ativos, regras de risco e horários (pode editar) |
| `comum/` | Configuração, logs e estado do robô (ligado/parado) |
| `cerebro/` | Coleta, dados, modelos, API, painel e Telegram |
| `executor/` | Conexão com a corretora e regras de risco |
| `docs/guias/` | Passo a passo |
| `tests/` | Testes automáticos |
| `data/`, `models/`, `logs/` | Gerados pelo robô. Não vão para o Git |

## Segurança
Senhas e tokens ficam **só** no arquivo `.env`, que nunca vai para o Git. O modelo vazio é o `.env.example`.
