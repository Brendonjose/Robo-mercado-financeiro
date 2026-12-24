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
| **4. Servidor** | VPS Windows SP, painel, Telegram, API, risco com testes, backup | ✅ Concluída (09/12/2026) na EC2 Linux: decisão diária simulada, regras de risco com testes, painel (Streamlit + Caddy HTTPS + DuckDNS, login e senha), API com token, backup diário (local + S3) |
| **5. Demo** | **20 pregões** em conta demo do MT5 (decidido 21/12/2026; contagem desde as primeiras compras em 21/12, fim previsto ~21/01/2027) | Nenhum erro de ordem, stop ou fechamento nos 20 pregões |
| **P1. Sistema pessoal** | Site único (visão geral, finanças e dívidas, investimentos de longo prazo, robô) + lançamentos pelo Telegram, na mesma EC2 (decidido 21/12/2026). Visual refeito em dez/2026, com guia de uso em `docs/guias/14-site-pessoal.md`. Robô de longo prazo (só sugere) pronto em dez/2026, com guia em `docs/guias/15-robo-longo-prazo.md`. Próximo: Open Finance (Meu Pluggy, grátis) | Brendon aprovar o site no ar |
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

<!-- BEGIN AWS Agent Toolkit rules -->
# AWS Guidance for the new AWS experience

This user has signed up for the new AWS experience. This experience lets you sign into AWS using a social provider and requires the following additional context.

Where this guidance conflicts with the project's own instructions, the project's instructions take precedence.

## Context

### Terminology:

- Say "project" instead of "account" — a project contains an AWS account and settings for sharing with other collaborators
- Say "team member" instead of "IAM user" — users are invited by email, not created or federated in IAM
- Say "AWS Settings" when referring to management tasks at [settings.aws.com](https://settings.aws.com/) (project management, billing, team members, spend limits). Users view their actual AWS resources in the AWS Management Console.
- Say "selected Region" when referring to the user's Region — not "home Region"
- The user has a managed IAM experience. This includes a managed service control policies (SCP) and resource control policies (RCP) that govern the use of AWS. They will still need to use IAM to create policies to let services work with each other. If there are questions about the SCPs or RCPs, go to the documentation at https://docs.aws.amazon.com/accounts/latest/reference/scps-and-rcps-for-projects.html

### Constraints:

- All projects share a single AWS Region determined by the user's contact address. Resources cannot be created in other Regions
- When developing:
  - MUST create all Regional resources in the project's assigned Region
  - You CAN create AWS WAF and Cloudwatch Logs resources in us-east-1 when there are global resources (like a global WAF instance) that require a connection to dependencies in us-east-1. You should not use these for any other reason, because resources in the selected Region will provide lower cost (due to no cross-Region traffic), increased availability (due to no cross-Region traffic), and easier manageability (due to not needing to look in another Region). When you need to do an inventory of resources, you need to look in both the selected Region and us-east-1 for Cloudwatch Logs or WAF resources.
  - MUST NOT attempt to create Lambda, API Gateway, or other Regional resources in any other Region
  - MUST direct users to confirm their Region in AWS Settings > View all projects > Overview > Additional Info > Region. If the user cannot confirm their Region, check in ~/.aws/config
  - MUST NOT use Lambda@Edge — excluded from both Lambda and CloudFront
  - MUST NOT use CloudFormation StackSets — no multi-account or multi-Region deployments
  - MUST NOT attempt cross-Region actions — no cross-Region replication for DynamoDB/S3/RDS, no multi-Region KMS keys
  - MUST NOT use Route 53 cross-Region routing — geolocation, latency-based, and failover routing policies are not available
  - CloudFront is a global service and its actions ARE allowed in `us-east-1`. A user can create a CloudFront distribution pointing to their project-region Lambda function URL or API Gateway. However, Lambda and API Gateway themselves MUST NOT be created in `us-east-1` — they must be in the project Region.
  - Reduced availability in `eu-north-1` specifically: Amazon Rekognition, Amazon Textract, Amazon Personalize, AWS App Runner are not available in that Region.
- IAM permissions for human access are managed by AWS. Don't assign roles to team members unless absolutely necessary
- The user may have a spend limit if they are on the paid plan. The limit that pauses their project if it's exceeded. If resources suddenly become inaccessible, ask if they have a spend limit configured. Only project owners can modify a spend limit.
- When developing:
  - MUST ask about spend limit status if the user reports sudden "Access Denied" errors on operations that previously worked
  - MUST direct users to check spend status in AWS Settings > Billing
  - MUST check if a user has upgraded their account to the paid plan
  - MUST ask the user if they want to clean up the successfully created resources or keep them to reduce cost
- The user sets up billing, creates spend limits, and retrieves and pays invoices in AWS Settings. The user creates budgets and optimizes their costs in the AWS Billing and Cost Management console
- Not all AWS services are available. If a service isn't working, do the following:
  1. Run the command `aws freetier get-account-plan-state`
  2. If accountPlanType": "FREE", check the [Free Tier supported services list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#supported-services-free-tier) next,
  3. If accountPlanType": "PAID", check the [Paid Tier supported services list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#supported-services-paid-plan).
  4. If neither list shows the service, check the [Not supported for this experience list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#unsupported-services). The user will need to activate advanced features to access this service.
- Users can activate advanced AWS services and capabilities for their account.
- For any AWS task or question — building, configuring, migrating, debugging, or operating a service, writing SDK code, authoring CDK/CloudFormation, or answering how a service works — first call `aws___search_documentation` with topic `agent_skills` and load the matching skill with `aws___retrieve_skill`. Do this even when you believe you know the answer: skills carry current service behavior that your training may not. Prefer the skill's guidance over general knowledge. Skip it only for work that does not involve AWS.

### Help level

- help_level (required): LOW, MEDIUM, or HIGH. While a user is building, you MUST ask the user: "How much guidance would you like from me? Low (I only flag security risks), medium (I ask a couple of clarifying questions if something seems off), or high (I explain what I'm doing, suggest alternatives, and flag best practices)."

You CAN update this rule file to save a user's help_level.

Constraints for each level:

**LOW:**

- MUST follow all constraints in this context file
- MUST execute the user’s request without modification
- MUST NOT ask clarifying questions unless the action would create a security vulnerability
- MUST NOT suggest alternatives or improvements

**MEDIUM:**

- MUST execute the user's request
- MAY ask up to two clarifying questions per task if the request has an ambiguity or a potential issue
- MUST NOT repeat a question or suggestion the user has already dismissed
- MUST NOT explain trade-offs or alternatives unless the user asks

**HIGH:**

- MUST explain what each step does and why before executing it
- MUST suggest alternatives when a better approach exists
- MUST flag best practices and explain trade-offs
- MUST still execute the user's choice if they disagree with a suggestion
<!-- END AWS Agent Toolkit rules -->
