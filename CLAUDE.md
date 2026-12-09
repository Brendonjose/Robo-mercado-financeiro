# Robô Trader B3 — Briefing do projeto para o Claude Code

> Briefing original revisado na Fase 0 (dezembro/2026). As decisões tomadas estão na seção 0 e prevalecem sobre o resto do texto quando houver conflito.

---

## 0. Decisões da Fase 0 (aprovadas pelo Brendon)

| Tema | Decisão |
| --- | --- |
| Corretora | **Rico** para custos: corretagem R$ 0 e custódia R$ 0 (confirmado 07/12/2026). **MT5 disponível na Rico** (confirmado 08/12/2026): começar pela conta demo |
| Prioridade | **Swing trade em ações primeiro.** Day trade fica para depois (fase 7+) |
| Ativos operáveis no teste real | **Somente ações** (inclusive fracionário). WIN e WDO só monitorados (o risco por operação não cabe no capital) |
| Risco por operação | **1,5% do capital** (decidido 08/12/2026; R$ 11,25 com R$ 750). Máx. 25% do capital por ação |
| Stop diário | 2% do capital |
| Hospedagem | **Atualizado em 06/12/2026:** cérebro (coleta, dados, Telegram, depois painel) numa **EC2 Linux t4g.small em us-east-1**, paga com os ~US$ 150 de créditos da conta AWS nova. **Executor Windows (MT5): computador do Brendon** (projeto num SSD próprio; decidido 09/12/2026, reavaliar na Fase 6 — alternativa: Windows na AWS ligado só no pregão). Cérebro e executor conversam por API |
| Custo alvo | Até ~R$ 100–150/mês na operação (confirmar preços antes de contratar) |
| Stops | Toda ordem com stop **registrado na corretora** (não só vigiado pelo script) |
| Corretoras futuras | Executor com "adaptador de corretora" para depois incluir exterior e cripto sem reescrever o robô |
| IA de linguagem (LLM) | Entra depois, só como assistente: notícias/sentimento como variável, resumos, pesquisa, longo prazo. **Nunca decide ordens sozinha** e não entra em backtest (vazamento de futuro) |
| Longo prazo | Módulo futuro de carteira de investimentos de longo prazo |
| Repositório | Raiz de `brendonjose/rob--mercado-financeito` |
| Disponibilidade | ~2 horas por dia para testar as entregas |

---

## 1. Quem sou eu e como trabalhar comigo

- Meu nome é Brendon. Sou engenheiro civil orçamentista, **não sou programador**. Tenho noção básica de Python.
- Fale sempre em **português do Brasil**, em linguagem simples. Explique cada termo técnico na primeira vez que ele aparecer.
- **Plano antes de código:** antes de cada fase, mostre o plano em tópicos e espere eu aprovar.
- **Uma fase por vez.** Não avance de fase sem eu confirmar que testei e aprovei a entrega.
- Antes de rodar qualquer comando, diga em uma linha o que ele faz.
- Faça um **commit no Git** ao fim de cada etapa concluída, com mensagem em português.
- Ao terminar cada fase, me entregue: o que foi feito, como eu testo e o que vem a seguir.
- Se algo neste briefing for tecnicamente inviável, inseguro ou caro demais, **me avise e proponha uma alternativa**. Não execute em silêncio.

---

## 2. Objetivo

Criar do zero um robô em Python que:

1. **coleta** dados do mercado financeiro brasileiro (B3);
2. **aprende** com o histórico usando machine learning;
3. **decide** operações de compra e venda com lucro esperado positivo depois dos custos;
4. **executa ordens reais** na minha corretora pelo MetaTrader 5;
5. **controla o risco** sozinho e me avisa de tudo pelo Telegram e por um painel web acessível de qualquer lugar (resultados, o que está operando, o que está pesquisando).

---

## 3. Escopo da versão 1

| Item | Definição |
| --- | --- |
| Universo analisado | Ações do **Ibovespa** + futuros WIN, WDO, CCM, SJC, BGI (monitorados) |
| Universo operável (teste real) | **Ações** (inclusive fracionário) |
| Estilo | **Swing trade primeiro**; day trade numa fase posterior |
| Frequência | Swing: uma decisão por dia após o fechamento |
| Tipo de decisão | Comprar, vender, ficar de fora; ranking de oportunidades; alertas fora do padrão |
| Estratégia | Claude Code propõe e compara (seção 7) |
| Capital | **Somente dinheiro meu.** Teste real de 1 mês com R$ 1.000 a R$ 2.000 |
| Avisos | Telegram + painel web |

Lista de ativos operáveis × monitorados fica em `config/ativos.yaml`.

---

## 4. Arquitetura e hospedagem

### 4.1 Componentes (alvo final — opção B)

| Componente | Onde roda | Responsabilidade |
| --- | --- | --- |
| **Cérebro** | VPS Windows em São Paulo | Coleta, armazenamento, treino, backtest, re-treino, painel, Telegram, logs, botão de parar |
| **Executor** | Mesmo VPS, com MetaTrader 5 aberto e logado | Dados ao vivo do MT5, aplica o modelo, valida risco, envia ordens |
| **HTTPS + login** | Caddy no VPS (certificado automático) + endereço gratuito (DuckDNS) | Painel e API protegidos |
| **Backup** | Armazenamento externo barato/gratuito | Cópia diária do SQLite |

Até a Fase 4, tudo roda no ambiente de desenvolvimento e no notebook (sem custo).

### 4.2 Regras de arquitetura

- O MetaTrader 5 só roda no Windows; a biblioteca `MetaTrader5` precisa do terminal aberto.
- Cérebro e executor são módulos separados, conversando por API com token, para poder separá-los em máquinas diferentes no futuro.
- Executor usa um **adaptador de corretora** (interface padrão): MT5 agora; exterior e cripto depois.
- **Heartbeat:** sem contato com o cérebro ou com o MT5 → não abre posição nova e avisa no Telegram.
- Armazenamento sem banco pago: **SQLite** (operações, decisões, logs, configurações) e **Parquet** (preços).
- Mostrar estimativa de custo antes de contratar qualquer serviço.

---

## 5. Fontes de dados

| Fonte | Uso | Observação |
| --- | --- | --- |
| **MetaTrader 5** (Rico) | Tempo real e intradiário | Histórico intradiário costuma ser curto: começar a gravar cedo |
| **B3 – COTAHIST** | Histórico diário oficial | Não vem ajustado por proventos: ajustar |
| **yfinance** | Histórico diário complementar (`.SA`) | Não oficial; reserva |
| **brapi.dev** (gratuito) | Cotações/fundamentos | Provavelmente dispensável na v1 |
| **Banco Central – SGS** | Selic, CDI, IPCA, câmbio | Contexto macro |

- Não raspar páginas de cotação da B3.
- Tratar falhas: tentar de novo, logar, avisar se persistir.
- Cuidado com rolagem de futuros, ajustes de proventos e **viés de sobrevivência** (composição histórica do Ibovespa).

---

## 6. Linguagem e bibliotecas

- **Python 3.11+**, ambiente virtual e `requirements.txt`.
- `pandas`, `numpy`, `pyarrow`, `scikit-learn`, `lightgbm`, `MetaTrader5` (só Windows), `fastapi`, `uvicorn`, `streamlit`, `python-telegram-bot`, `python-dotenv`, `APScheduler`, `requests`, `pyyaml`, `pytest`.
- Testes automáticos (`pytest`) nas partes críticas: risco, tamanho de posição, validação de ordens, stop diário.
- Logs estruturados com data e hora em toda decisão/execução.

---

## 7. Estratégia e machine learning

1. Pelo menos 3 abordagens, incluindo uma regra simples de referência.
2. Backtest **walk-forward**.
3. Todos os custos: corretagem, emolumentos, taxa de plataforma, slippage, IR (swing: 15%, isenção de vendas de ações até R$ 20 mil/mês; day trade: 20%).
4. Sem vazamento de dados (look-ahead).
5. Modelos separados de day trade e swing.
6. Relatório para leigo: lucro líquido, taxa de acerto, profit factor, drawdown máximo, nº de operações, curva de capital.
7. Critérios mínimos para ir ao real: profit factor ≥ 1,2 após custos, drawdown máximo ≤ 15%, ≥ 100 operações fora da amostra.
8. Re-treino periódico (**a cada 3 meses**, decidido 09/12/2026) com versão e data; só promover modelo melhor fora da amostra.
9. Se nada passar, dizer claramente.

---

## 8. Gestão de risco (obrigatória, fora do modelo)

| Regra | Valor inicial (configurável em `config/risco.yaml`) |
| --- | --- |
| Stop diário | 2% do capital → zera day trade, para até o dia seguinte, avisa |
| Risco por operação | **1,5% do capital** |
| Toda ordem nasce com stop | Stop registrado na corretora |
| Day trade zerado no fim do dia | Horário configurável (confirmar horários B3 vigentes) |
| Limites | Máx. posições abertas, ordens/dia, tamanho por ordem |
| Sanidade | Bloquear preço/quantidade absurdos, ativo não operável, saldo insuficiente |
| Botão de parar | `/parar` no Telegram e botão no painel; `/retomar` libera |
| Perda de conexão | Não abre posição nova e avisa |

---

## 9. Painel web e Telegram

**Painel** (protegido por login e senha): capital, resultado dia/semana/mês, curva de capital, posições, histórico com motivo, status (ligado/parado, executor, heartbeat, modelo), backtests, o que está pesquisando, botão parar/retomar.

**Telegram:** aviso de cada ordem; resumo diário; alertas de erro/desconexão/stop diário; comandos `/status`, `/parar`, `/retomar`, `/resumo`. O bot obedece **somente** ao chat autorizado do Brendon.

---

## 10. Fases do projeto (revisadas)

| Fase | Entrega | Pronto quando |
| --- | --- | --- |
| **0. Planejamento** | Briefing revisado, arquitetura, custos | ✅ Aprovado |
| **1. Ambiente** | Estrutura do projeto, config, guias, bot do Telegram básico | ✅ Concluída (06/12/2026) |
| **2A. Servidor do cérebro** | EC2 Linux, bot do Telegram 24 h | ✅ Concluída (07/12/2026) |
| **2B. Dados** | Histórico diário (COTAHIST, yfinance, BCB) rodando na EC2 | ✅ Concluída (07/12/2026). Gravador intradiário do MT5: retomado em 08/12/2026 (MT5 demo da Rico) |
| **3. Backtest swing** | 4 abordagens (médias, IFR2, regressão logística, LightGBM), walk-forward 2018–2026, rodando no ambiente do Claude Code | ✅ Concluída (08/12/2026). Escolhida: **regressão logística** (régua dos 1% mais confiantes, risco 1,5%, máx. 25% por ação, **retreino a cada 3 meses**). PF 1,59, queda 9%, 359 op.; cofre 2024–2026 PF 2,13 |
| **4. Servidor** | VPS Windows SP, painel, Telegram, API, risco com testes, backup | Painel no celular e resumo diário chegando |
| **5. Demo** | Pregões em conta demo do MT5 | Nenhum erro de ordem, stop ou fechamento |
| **6. Real – 1 mês** | R$ 1–2 mil, swing em ações | 1 mês com relatório semanal |
| **7+. Evolução** | Day trade; IA de notícias/pesquisa; longo prazo; exterior e cripto | Uma de cada vez, com aprovação |

---

## 11. Estrutura de pastas

```
├── CLAUDE.md               # este briefing
├── README.md               # como instalar e rodar
├── .env.example            # modelo das variáveis secretas (sem valores)
├── requirements.txt
├── config/                 # ativos, limites de risco, horários
├── cerebro/
│   ├── coleta/             # fontes de dados
│   ├── dados/              # limpeza e variáveis (features)
│   ├── modelos/            # treino, backtest, re-treino
│   ├── pesquisa/           # (futuro) IA de notícias e pesquisa
│   ├── api/                # API para o executor
│   ├── painel/             # painel web
│   └── telegram/           # bot de avisos e comandos
├── executor/
│   ├── corretoras/         # adaptadores (MT5 agora; outros depois)
│   └── risco/              # regras de risco da seção 8
├── comum/                  # configuração, logs, utilidades
├── docs/guias/             # passo a passo para o Brendon
├── data/                   # SQLite e Parquet (fora do Git)
├── models/                 # modelos treinados (fora do Git)
├── logs/                   # registros (fora do Git)
├── deploy/                 # scripts de instalação do servidor
└── tests/
```

---

## 12. Segurança

- Senhas, tokens, login do MT5 e chaves **somente no `.env`**, que nunca vai para o Git.
- Servidor: só as portas necessárias; acesso remoto restrito.
- Painel com login e senha; API com token; bot só responde ao chat autorizado.
- Nunca imprimir senhas em logs nem no Telegram.

---

## 13. Pontos legais e fiscais

- V1 opera **somente o meu dinheiro**. Operar recursos de terceiros exige autorização da CVM.
- IR: day trade e swing têm regras e alíquotas diferentes, com DARF mensal. Gerar **relatório mensal** por modalidade para o contador.
- Confirmar custos do MetaTrader 5 na Rico.
