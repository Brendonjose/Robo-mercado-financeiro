# Redesenho do site pessoal: plano de construção

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** trocar o site pessoal por um painel no estilo "banco digital", com contas a pagar, evolução do patrimônio, previsão de dividendos, filtros e relatórios.

**Architecture:** as regras ficam em módulos Python puros (`cerebro/financas`, `cerebro/investimentos`), testados sem servidor. As páginas são FastAPI + Jinja2; os gráficos (ECharts) leem JSON de `/dados/*` e trocam com os filtros sem recarregar. Uma rotina diária guarda preços e uma foto do saldo.

**Tech Stack:** Python 3.11+, FastAPI, Jinja2, SQLite, pandas, yfinance, openpyxl, fpdf2 (novo), ECharts 5 e fonte Figtree servidos pelo site.

**Spec:** docs/superpowers/specs/2026-12-22-redesenho-site-pessoal-design.md

## Global Constraints

- Dinheiro em centavos inteiros (`comum/dinheiro.py`: `brl`, `centavos`). Fuso America/Sao_Paulo. Datas `AAAA-MM-DD`, meses `AAAA-MM`.
- Código, comentários, interface e commits em português do Brasil. Texto da interface simples, sem CAIXA ALTA, sem emoji.
- O robô nunca entra no patrimônio. Página dele mostra "conta demo".
- JSON dos gráficos só em `/dados/*`. `/api/*` pertence à API do robô (Caddy).
- `data/pessoal.db` já está em uso no servidor: só `CREATE TABLE IF NOT EXISTS` e `ALTER TABLE ... ADD COLUMN` quando a coluna faltar. Nunca `DROP`, nunca apagar dado.
- Testes leem `comum.pessoal_db.CAMINHO_PADRAO` trocado por `tmp_path`; nunca a internet; nunca dado real. Dado real não vai para o Git nem para relatório de agente.
- Nada de CDN: fonte e biblioteca vêm de `/static`. Site único usuário, senha no Caddy.
- Cores, claro: topo e ação `#2440E0`, fundo `#F2F4FA`, bloco `#fff`, texto `#12183A`, tipos `#2F5BFF` Ações, `#0A9C8A` FII, `#D98200` ETF, `#C2378F` BDR. Noturno: fundo `#0D1220`, bloco `#151B2D`, tipos `#4C82F7`, `#17A08C`, `#D07A12`, `#CF4F97`. Fonte Figtree com algarismos tabulares. Verde só ganho, vermelho só perda ou atraso, sempre com sinal ou palavra.
- Previsto é sempre listrado e rotulado "Previsto". Texto fixo: "Estimativa, valor bruto. O mês é aproximado."
- Não mexer no robô trader, no executor nem em `cerebro/api`.
- Antes de cada commit: `.venv/bin/python -m pytest -q -p no:warnings > SAIDA 2>&1`, ler o resultado, e só então commitar.

## Review Focus

1. Banco antigo do servidor (sem as colunas novas, já com lançamentos): abre, ganha as colunas, nada some. Teste na Tarefa 1.
2. Fatura com fechamento depois do vencimento, dia 31 em fevereiro, virada de ano. Teste na Tarefa 1.
3. Mesmo extrato importado duas vezes, e extrato importado depois do "Paguei": nada duplica. Teste na Tarefa 3.
4. Yahoo fora do ar ou ativo sem histórico: a tela abre com o último dado e avisa. Testes nas Tarefas 4 e 6.
5. Site vazio (sem conta, sem ativo): todas as páginas, `/dados/*` e relatórios respondem 200 com orientação. Testes nas Tarefas 6 a 9.

---

### Tarefa 1: Contas a pagar (cálculo)

**Files:** Create `cerebro/financas/apagar.py`, `cerebro/financas/fixas.py`; Modify `cerebro/financas/banco.py`; Test `tests/test_apagar.py`

**Interfaces:**
- Consumes: `banco.criar_tabelas`, `banco.somar_meses`, `banco.lancar`, `dividas.listar`.
- Produces:
  - Colunas: `fin_contas.dia_fechamento`, `.dia_vencimento`, `.fatura_desde`; `fin_lancamentos.fixa_id`, `.ref_mes`. `banco.lancar(..., fixa_id=None, ref_mes=None)`; `banco.salvar_conta(..., dia_fechamento=None, dia_vencimento=None, fatura_desde=None)`.
  - Tabelas: `fin_fixas(id, descricao, valor, dia, conta_id, categoria, mes_inicio, mes_fim)`, `fin_fixas_mes(fixa_id, mes, valor)`, `fin_pagamentos(id, origem, ref_id, mes, lancamento_id ON DELETE CASCADE)`, `fin_pagamento_criados(pagamento_id ON DELETE CASCADE, lancamento_id)`.
  - `fixas.salvar(con, descricao, valor, dia, conta_id, categoria, mes_inicio, mes_fim=None, fixa_id=None) -> int`, `fixas.valor_do_mes(con, fixa_id, mes, valor)`, `fixas.listar(con)`, `fixas.encerrar(con, fixa_id, mes_fim)`.
  - `apagar.ciclo(conta: dict, mes: str) -> tuple[str, str]` (início incluso, fim excluso) e `apagar.vencimento(conta: dict, mes: str) -> str`.
  - `apagar.do_mes(con, mes, hoje: date|None=None, conta_id=None, origem=None, situacao=None) -> {"itens": [Item], "atrasadas": [Item], "total": int, "pago": int, "falta": int}`.
  - `Item` (dict): `id` ("parcela:3:2027-01"), `origem` (`parcela|fixa|fatura`), `ref_id`, `mes`, `vencimento`, `descricao`, `detalhe`, `conta_id`, `conta`, `valor`, `pago`, `falta`, `situacao` (`atrasada|a pagar|paga`), `partes` (só fatura: compras e parcelas).
  - `apagar.proximos(con, mes, n=12, **filtros) -> [{"mes", "total", "pago", "falta"}]`.
  - `apagar.divida_total(con) -> {"parcelas": int, "cartoes": int, "total": int}`.

Regras que os testes fixam: fatura do mês M vence no `dia_vencimento` de M; fecha no `dia_fechamento` de M se ele for menor que o vencimento, senão no de M−1; dia maior que o mês vira o último dia. Lançamento do cartão entra pelo `ref_mes`, se tiver, senão pela data. Parcela em cartão com lançamento ligado conta pelo lançamento; sem ele, conta pelo valor da parcela; `pagas_inicio` não conta. `atrasadas` só aparece quando `mes` é o mês de hoje, e entra em `total` e `falta`. Conta fixa futura fica fora de `divida_total`.

- [ ] **Step 1: escrever os testes**

```python
CARTAO = dict(dia_fechamento=28, dia_vencimento=5)

def test_ciclo_fecha_no_mes_anterior():
    assert apagar.ciclo(CARTAO, "2027-01") == ("2026-11-28", "2026-12-28")
def test_ciclo_fecha_no_mesmo_mes():
    assert apagar.ciclo(dict(dia_fechamento=3, dia_vencimento=10), "2027-01") == ("2026-12-03", "2027-01-03")
def test_dia_31_em_fevereiro():
    assert apagar.vencimento(dict(dia_fechamento=20, dia_vencimento=31), "2027-02") == "2027-02-28"
```
  Mais, com banco em `tmp_path` e `hoje=date(2026, 12, 22)`: `test_soma_tres_origens_sem_repetir` (parcela 890,00 na corrente + fixa 188,00 + compra de 100,00 no cartão + parcela 528,00 no cartão → `falta == 170600`, 3 itens); `test_parcela_do_cartao_com_despesa_ligada_conta_uma_vez`; `test_compra_no_dia_do_fechamento_vai_para_a_proxima`; `test_estorno_diminui_a_fatura`; `test_fatura_antes_de_fatura_desde_nao_existe`; `test_valor_da_fixa_so_naquele_mes`; `test_atrasada_so_no_mes_atual_e_somada`; `test_filtros`; `test_proximos_12_meses_iguais_a_do_mes` (para cada mês, `proximos` == `do_mes`); `test_divida_total_conta_uma_vez`; `test_banco_antigo_ganha_colunas_sem_perder_dado` (cria as tabelas com o SQL atual, insere, chama `criar_tabelas`, confere linhas).
- [ ] **Step 2: rodar** `.venv/bin/python -m pytest -q tests/test_apagar.py` → falha por módulo inexistente
- [ ] **Step 3: implementar** as assinaturas acima
- [ ] **Step 4: rodar** a suíte inteira → tudo passa
- [ ] **Step 5: commit** "Contas a pagar: parcelas, contas fixas e fatura do cartão"

### Tarefa 2: Pagar, desfazer e Telegram

**Files:** Modify `cerebro/financas/apagar.py`, `cerebro/financas/banco.py` (`excluir`), `cerebro/financas/dividas.py` (`pagar`), `cerebro/financas/resumo.py`, `cerebro/telegram/cmd_financas.py`; Test `tests/test_apagar_pagar.py`

**Interfaces:**
- Consumes: Tarefa 1.
- Produces: `apagar.pagar(con, item_id: str, conta_id=None, data=None) -> int` (id do pagamento); `apagar.desfazer(con, pagamento_id: int) -> None`; `resumo.patrimonio(con)` com `contas` só de corrente e carteira ativas, `dividas` = `divida_total()["total"]`, e chave nova `falta_mes`.

Regras: parcela e fixa gravam despesa com `ref_mes`; fatura grava transferência da conta escolhida (padrão: `conta_padrao`) para o cartão no valor de `falta`, e cria a despesa de cada parcela do mês que ainda não tem. Pagar parcela fora de ordem ou item já pago levanta `ValueError` com frase clara. `banco.excluir(lid)` de um lançamento de pagamento desfaz o pagamento inteiro. `dividas.pagar` de dívida em cartão levanta `ValueError` dizendo que a parcela entra na fatura. Tudo numa transação só.

- [ ] **Step 1: testes:** `test_pagar_fatura_nao_vira_gasto_de_novo` (total de despesas do mês = compras + parcelas; saldo do cartão volta a 0), `test_desfazer_remove_so_o_que_criou`, `test_excluir_lancamento_desfaz_pagamento`, `test_compra_nova_em_fatura_paga_reabre_a_diferenca`, `test_pagar_duas_vezes_da_erro`, `test_parcela_fora_de_ordem_da_erro`, `test_cartao_fora_do_saldo`, `test_telegram_dividas_igual_ao_site` (o texto traz `brl(do_mes(...)["falta"])`, parcelas, fixas e faturas).
- [ ] **Step 2: rodar** → falham
- [ ] **Step 3: implementar**
- [ ] **Step 4: rodar** a suíte inteira → passa (ajustar teste antigo só se a regra do desenho mudou o resultado, e dizer qual no relatório)
- [ ] **Step 5: commit** "Paguei e desfazer para parcela, conta fixa e fatura; Telegram igual ao site"

### Tarefa 3: Extrato sem duplicar e dívidas da planilha

**Files:** Create `cerebro/financas/conciliar.py`, `cerebro/financas/dividas_planilha.py`; Modify `cerebro/financas/importar.py`, `cerebro/financas/banco.py`; Test `tests/test_conciliar.py`, `tests/test_dividas_planilha.py`

**Interfaces:**
- Consumes: `apagar.do_mes`, `apagar.pagar`.
- Produces:
  - `conciliar.propor(con, conta_id, transacoes) -> [{"i": int, "transacao": dict, "acao": "item"|"lancamento"|"parcela"|"fatura", "alvo": str, "texto": str}]`: mesma conta, mesmo valor, até 5 dias; para parcela de cartão, também descrição parecida e mesmo ciclo.
  - `importar.importar(con, conta_id, transacoes, confirmados: dict[int, tuple[str, str]] | None = None) -> dict`: linha confirmada liga ao alvo e não cria outra despesa; crédito de pagamento no cartão (descrição com "pagamento" e valor positivo) vira a ponta da transferência existente ou é guardado como já visto, nunca receita.
  - Coluna `fin_dividas.chave_importacao TEXT` com índice único.
  - `dividas_planilha.ler(caminho) -> [{"chave", "descricao", "valor_parcela", "qtd_parcelas", "inicio", "dia_vencimento", "banco", "pagas_planilha", "pagas_sugeridas", "avisos": [str]}]` e `dividas_planilha.gravar(con, linhas_conferidas) -> {"novas": int, "ja_existiam": int}`.

A aba é "Controle Financeiro", cabeçalho: Data, Valor Parcelas, Qnt. Parcelas, Descrição, Vencimento, Banco, Parcelas pagas, Parcelas Restantes, Total Restante, Mês Final, Status, Primeira Parcela, Parcela Atual. Início = "Primeira Parcela", senão "Data". `pagas_sugeridas` = parcelas que venceriam antes do mês atual, limitado ao total. `chave` = hash de descrição normalizada + início + valor + quantidade.

- [ ] **Step 1: testes:** `test_mesmo_extrato_duas_vezes`, `test_extrato_depois_do_paguei_nao_duplica`, `test_extrato_antes_marca_item_como_pago`, `test_pagamento_de_fatura_vira_transferencia_nas_duas_pontas`, `test_credito_de_pagamento_no_cartao_nao_e_estorno`, `test_sem_confirmacao_importa_normal`, `test_ler_dez_colunas_com_primeira_parcela_vazia`, `test_gravar_de_novo_nao_duplica_nem_desfaz_edicao`, `test_banco_desconhecido_fica_sem_conta`. Planilhas sintéticas feitas no teste com openpyxl.
- [ ] **Step 2: rodar** → falham
- [ ] **Step 3: implementar**
- [ ] **Step 4: rodar** a suíte inteira → passa
- [ ] **Step 5: commit** "Extrato reconhece o que já foi pago; dívidas da planilha com conferência"

### Tarefa 4: Preços diários, dividendos por cota e foto diária

**Files:** Create `cerebro/investimentos/historico.py`, `cerebro/rotina_pessoal.py`, `deploy/robo-patrimonio.service`, `deploy/robo-patrimonio.timer`; Modify `cerebro/investimentos/banco.py`, `deploy/atualizar.sh`; Test `tests/test_historico.py`, `tests/test_rotina_pessoal.py`

**Interfaces:**
- Produces:
  - Tabelas `inv_precos_dia(ticker, data, fechamento REAL, PRIMARY KEY(ticker, data))` (preço da época, em reais), `inv_eventos_cota(ticker, data, tipo 'dividendo'|'desdobramento', valor REAL, PRIMARY KEY(ticker, data, tipo))`, `pat_diario(data PRIMARY KEY, contas, parcelas, cartoes, investido, criado_em)`.
  - `historico.buscar_yahoo(ticker, desde) -> {"precos": [(data, close)], "dividendos": [(data, v)], "desdobramentos": [(data, fator)]}`.
  - `historico.preco_da_epoca(precos, desdobramentos)`: multiplica o fechamento pelos fatores de desdobramento com data posterior.
  - `historico.atualizar(con, buscar=buscar_yahoo) -> {"ok": int, "falhas": [str]}`: desde a primeira operação de cada ativo; se surgir desdobramento novo, busca tudo de novo; falha mantém o que há.
  - `rotina_pessoal.main() -> int`: cotações, histórico, foto do dia (`INSERT OR REPLACE`). Falha de rede não impede a foto; saída 0 se a foto foi gravada.

O timer é diário às 20:00, `Persistent=true`, no mesmo molde de `deploy/robo-coleta.*`. `atualizar.sh` instala, liga o timer e roda a rotina uma vez, sem abortar a atualização se ela falhar.

- [ ] **Step 1: testes:** `test_preco_da_epoca` (fechamentos 10 e 11, desdobramento fator 2 entre eles → 20 e 11), `test_falha_mantem_o_antigo`, `test_ativo_sem_historico`, `test_desdobramento_novo_refaz`, `test_foto_grava_partes_e_nao_duplica`, `test_rotina_sem_internet_grava_foto`.
- [ ] **Step 2: rodar** → falham
- [ ] **Step 3: implementar**
- [ ] **Step 4: rodar** a suíte e `bash -n deploy/atualizar.sh` → passam
- [ ] **Step 5: commit** "Rotina diária: preços, dividendos por cota e foto do patrimônio"

### Tarefa 5: Evolução, rendimento, CDI, previsão e saldo da corretora

**Files:** Create `cerebro/investimentos/evolucao.py`, `cerebro/investimentos/dividendos.py`; Modify `cerebro/investimentos/banco.py`, `cerebro/telegram/cmd_investimentos.py`; Test `tests/test_evolucao.py`, `tests/test_dividendos.py`, `tests/test_saldo_corretora.py`

**Interfaces:**
- Consumes: tabelas da Tarefa 4, `carteira.calcular`, `data/macro/cdi_diario.parquet`.
- Produces:
  - `evolucao.serie(con, de=None, ate=None, passo="dia"|"mes"|"ano", tipos=None, tickers=None, cdi=None) -> [{"data", "valor", "colocado", "cdi"}]`.
  - `evolucao.rendimento(con, de, ate, tipos=None, tickers=None) -> {"valor": int, "pct": float|None}`.
  - `evolucao.total(con, de, ate, passo) -> [{"data", "contas", "dividas", "investido", "total", "liquido"}]` (de `pat_diario`).
  - `evolucao.ler_cdi() -> pandas.Series|None` (None quando o arquivo falta: linha não aparece).
  - `dividendos.recebidos(con, de=None, ate=None, tipos_ativo=None, tickers=None) -> [{"data", "ticker", "tipo", "tipo_ativo", "valor"}]`, `dividendos.previstos(con, hoje=None, meses=12, tipos_ativo=None, tickers=None) -> [{"mes", "ticker", "tipo_ativo", "valor", "fonte": "yahoo"|"lancados"}]`, `dividendos.por_mes(con, ano=None|int, ...) -> [{"mes", "recebido", "previsto"}]`, `dividendos.ano(con, ano, ...) -> {"recebido", "previsto", "total"}`, `dividendos.ultimo_lancado(con) -> str|None`.
  - `banco.registrar_operacao(..., conta_id=None)` e `registrar_provento(..., conta_id=None)`; apagar devolve o dinheiro. No Telegram, corretora informada e reconhecida como conta carteira movimenta o saldo.

Regras: o ponto de hoje usa os preços da carteira, então é igual a `carteira.totais`. Dia sem preço usa o anterior; antes do primeiro preço, o da operação. `cdi`: cada compra entra, cada venda e provento sai, o saldo rende o CDI do dia. Rendimento = final − inicial − compras + vendas + proventos; percentual sobre inicial + compras. Previsão: valor por cota dos 12 meses anteriores no mesmo mês do ano seguinte x cotas de hoje; no mês corrente só para ativo que ainda não pagou nele. Provento sem ativo entra nos totais e fica fora quando há filtro por ativo ou tipo. Dinheiro da corretora é movimento de conta, não receita nem despesa: usar lançamento com `origem='investimento'` excluído de `totais_mes` e `por_categoria`.

- [ ] **Step 1: testes** com exemplos feitos à mão: `test_ultimo_ponto_igual_carteira`, `test_venda_parcial_na_serie`, `test_dia_sem_preco_usa_anterior`, `test_cdi_com_aporte_e_retirada`, `test_rendimento_formula` (inicial 1.000,00, compra 500,00, venda 200,00, provento 30,00, final 1.450,00 → 180,00 e 12,0%), `test_passo_mes_pega_o_ultimo_dia`, `test_filtro_por_tipo`, `test_previsao_mesmo_mes_ano_seguinte`, `test_previsao_nao_repete_mes_ja_recebido`, `test_previsao_sem_yahoo_usa_lancados`, `test_sem_ativo_fecha_a_soma`, `test_compra_tira_da_corretora_sem_virar_gasto`, `test_apagar_operacao_devolve`, `test_importacao_nao_mexe_no_saldo`.
- [ ] **Step 2: rodar** → falham
- [ ] **Step 3: implementar**
- [ ] **Step 4: rodar** a suíte inteira → passa
- [ ] **Step 5: commit** "Evolução do patrimônio, comparação com CDI e previsão de dividendos"

### Tarefa 6: Visual novo, gráficos e Início

**Files:** Create `cerebro/web/static/vendor/` (ECharts e Figtree com as licenças), `cerebro/web/static/graficos.js`, `cerebro/web/rotas/dados.py`, `cerebro/web/filtros.py`, `cerebro/web/templates/_pecas.html`, `cerebro/web/templates/inicio.html`; Modify `cerebro/web/static/site.css` (reescrever), `cerebro/web/templates/base.html`, `cerebro/web/rotas/geral.py`, `cerebro/web/app.py`; Delete `cerebro/web/templates/geral.html`; Test `tests/test_web.py`, `tests/test_web_dados.py`

**Interfaces:**
- Consumes: Tarefas 1 a 5.
- Produces:
  - `filtros.periodo(p: str|None, de: str|None, ate: str|None, hoje=None) -> tuple[str|None, str]` com `p` em `7d|30d|6m|1a|tudo|datas`; valor inválido cai em `1a`.
  - `GET /dados/apagar?mes&conta&origem&situacao`, `/dados/proximos`, `/dados/evolucao?p&de&ate&passo&tipo&ativo&serie=investido|total|liquido`, `/dados/dividendos?ano&mes&tipo&ativo`, `/dados/alocacao`, `/dados/variacao`, `/dados/gastos?p&de&ate&categoria&conta`. Valores em centavos.
  - Em `graficos.js`: `data-grafico="linha|barras|alocacao|variacao"` + `data-url`; formulário `data-filtros` atualiza a URL (`history.replaceState`), os gráficos, os números `data-valor` e a tabela equivalente dentro de `<details>`. Tema lido das variáveis CSS; redesenha ao trocar o modo noturno.
  - `_pecas.html`: macros `numero(rotulo, centavos, classe)`, `bloco(titulo, sub)`, `chips(nome, opcoes, atual)`, `item_pagar(item)`, `vazio(texto, link, rotulo)`, `grafico(tipo, url, id)`.
  - Menu e rotas finais: `/`, `/apagar`, `/gastos`, `/investimentos`, `/dividendos`, `/relatorios`, `/robo`. Até as Tarefas 7 a 9, rota ainda não feita não aparece no menu.

Referência visual: `docs/superpowers/desenhos/2026-12-22-estilos.html?t=A`; mudança pedida: "Falta pagar em <mês>" é o maior número. Menu no topo em tela grande; barra embaixo no celular com Início, A pagar, Investimentos, Dividendos e Mais. Olho (esconder valores) e modo noturno guardados em `localStorage` e aplicados antes de pintar a tela. O implementador usa a skill `frontend-design:frontend-design` e a `dataviz`. Início na ordem do desenho, seção 5, item 1; grade sem buraco vazio.

- [ ] **Step 1: testes:** `test_paginas_abrem_vazias` (200 e texto de orientação), `test_dados_abrem_vazios`, `test_robo_fora_do_patrimonio`, `test_inicio_igual_ao_calculo` (`falta` do HTML = `do_mes`), `test_periodo_invalido_nao_quebra`, `test_filtro_muda_o_json`, `test_nada_de_cdn` (nenhum `https://` em `src`/`href` de script, fonte ou estilo), `test_aviso_de_provento_antigo`.
- [ ] **Step 2: rodar** → falham
- [ ] **Step 3: implementar**
- [ ] **Step 4: suíte + prints** em 390 e 1280 px, claro e noturno, com banco sintético em pasta temporária; olhar e corrigir. `document.documentElement.scrollWidth` igual à largura da tela; console sem erro.
- [ ] **Step 5: commit** "Site novo: visual de banco digital, gráficos com filtro e tela inicial"

### Tarefa 7: A pagar e Gastos

**Files:** Create `cerebro/web/rotas/apagar.py`, `cerebro/web/templates/apagar/*.html`, `cerebro/web/templates/gastos/*.html`; Rename `cerebro/web/rotas/financas.py` → `gastos.py`; Delete `cerebro/web/templates/financas/`, `cerebro/web/static/financas.css`; Test `tests/test_web_apagar.py`, `tests/test_web_gastos.py`, `tests/test_financas.py`

**Interfaces:**
- Consumes: `apagar.*`, `fixas.*`, `conciliar.*`, `dividas_planilha.*`, peças da Tarefa 6.
- Produces: `/apagar?mes&conta&origem&situacao`; POST `/apagar/pagar` (`item_id`, `conta_id`, `data`), `/apagar/desfazer`, `/apagar/fixas[/{id}[/valor|/encerrar]]`, `/apagar/dividas[/{id}[/excluir]]`, `/apagar/dividas/planilha` (envio e conferência); `/gastos?p&categoria&conta&q`, `/gastos/lancamentos[/{id}[/excluir]]`, `/gastos/contas[/{id}]` com os campos do cartão, `/gastos/importar` com a tela de pares, `/gastos/regras[/{id}/excluir]`. GET `/financas*` redireciona (301) para o equivalente.

Tocar na barra de um mês abre aquele mês. Cada dívida mostra quanto falta e em que mês termina. Arquivo enviado para conferência fica no formulário de confirmação ou em pasta temporária apagada depois; nunca em `/static`.

- [ ] **Step 1: testes:** `test_pagar_e_desfazer_pela_tela`, `test_fixa_criar_mudar_valor_encerrar`, `test_configurar_cartao`, `test_importar_mostra_pares_e_confirma`, `test_conferir_dividas_da_planilha`, `test_filtros_da_pagina`, `test_busca_de_lancamento`, `test_financas_redireciona`, `test_descricao_com_html_nao_executa`.
- [ ] **Step 2: rodar** → falham
- [ ] **Step 3: implementar**
- [ ] **Step 4: suíte + prints** como na Tarefa 6
- [ ] **Step 5: commit** "Telas A pagar e Gastos"

### Tarefa 8: Investimentos e Dividendos

**Files:** Create `cerebro/web/rotas/dividendos.py`, `cerebro/web/templates/dividendos.html`; Modify `cerebro/web/rotas/investimentos.py`, `cerebro/web/templates/investimentos/*.html`; Delete `cerebro/investimentos/graficos.py`, `cerebro/web/static/investimentos.css`; Test `tests/test_web_investimentos.py`, `tests/test_investimentos.py`

**Interfaces:**
- Consumes: `evolucao.*`, `dividendos.*`, peças da Tarefa 6.
- Produces: `/investimentos?p&tipo&ativo`, `/investimentos/lancamentos?corretora&p`, `/dividendos?ano&mes&tipo&ativo`. POSTs de investimentos continuam nos endereços atuais e ganham `conta_id` opcional.

Investimentos: evolução com três linhas (valor hoje, quanto você colocou, se estivesse no CDI), alocação, variação por ativo em barras para os dois lados do zero, tabela ordenável por coluna. Dividendos: recebido e previsto por mês, ano, por ativo, por tipo; linha "sem ativo identificado"; aviso do último lançado com link para importar a Movimentação da B3.

- [ ] **Step 1: testes:** `test_aviso_e_linha_sem_ativo`, `test_previsto_tem_rotulo_e_texto_fixo`, `test_filtros_combinados`, `test_total_do_ano_igual_ao_calculo`, `test_operacao_com_conta_mexe_no_saldo`, `test_paginas_vazias`.
- [ ] **Step 2: rodar** → falham
- [ ] **Step 3: implementar**
- [ ] **Step 4: suíte + prints** como na Tarefa 6
- [ ] **Step 5: commit** "Telas Investimentos e Dividendos"

### Tarefa 9: Relatórios

**Files:** Create `cerebro/relatorios/pessoal.py`, `cerebro/web/rotas/relatorios.py`, `cerebro/web/templates/relatorios.html`; Modify `requirements.txt` (`fpdf2>=2.7`), `cerebro/investimentos/carteira.py` (`calcular(con, ate=None)`); Test `tests/test_relatorio_pessoal.py`

**Interfaces:**
- Consumes: `apagar.do_mes`, `banco.*`, `evolucao.*`, `dividendos.*`.
- Produces: `pessoal.montar(con, de, ate) -> dict` (uma entrada por seção do desenho, seção 5, item 6), `pessoal.excel(dados) -> bytes`, `pessoal.pdf(dados) -> bytes`; `GET /relatorios` e `/relatorios/baixar?tipo=mes|ano|datas&mes&ano&de&ate&formato=xlsx|pdf`.

Excel: valores como número com formato `R$`, uma aba por seção; texto que começa com `=`, `+`, `-` ou `@` vai como texto. PDF: A4, fonte Figtree embutida (acentos). Nome: `relatorio_2026-12.xlsx`. Mês futuro: seção de carteira usa hoje e diz isso.

- [ ] **Step 1: testes:** `test_totais_iguais_as_telas`, `test_excel_abre_e_valor_e_numero`, `test_excel_nao_executa_formula`, `test_pdf_comeca_certo_e_tem_acentos`, `test_ano_soma_os_meses`, `test_periodo_vazio_gera_arquivo`, `test_datas_invertidas_da_aviso`.
- [ ] **Step 2: rodar** → falham
- [ ] **Step 3: implementar**
- [ ] **Step 4: suíte + olhar o PDF convertido em imagem**
- [ ] **Step 5: commit** "Relatórios mensal, anual e por datas em Excel e PDF"

### Tarefa 10: Robô, guia e acabamento

**Files:** Modify `cerebro/web/templates/robo.html`, `cerebro/web/rotas/robo.py`, `cerebro/telegram/comandos.py` (ajuda), `README.md`, `CLAUDE.md` (linha P1); Create `docs/guias/14-site-pessoal.md`; Test `tests/test_web.py`

- [ ] **Step 1: testes:** `test_robo_mostra_conta_demo`, `test_menu_tem_as_sete_telas`, `test_nenhum_link_quebrado` (percorre os links internos de cada página → 200).
- [ ] **Step 2: rodar** → falham
- [ ] **Step 3: implementar:** página do robô no visual novo, mesmo conteúdo; guia em passos curtos: atualizar o servidor, importar a planilha, conferir dívidas, configurar cartões, saldo das contas, contas fixas, Movimentação da B3.
- [ ] **Step 4: suíte + prints** de todas as telas, claro e noturno, 390 e 1280 px
- [ ] **Step 5: commit** "Robô no visual novo e guia do site"
