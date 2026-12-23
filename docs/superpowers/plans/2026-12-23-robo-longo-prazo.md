# Robô de longo prazo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Robô que só sugere: pergunta o objetivo do mês, avalia ações e FIIs com selo de regras fixas, entrega relatório no dia 20 e analisa a carteira.

**Architecture:** Pacote novo `cerebro/longo_prazo/`. Dados públicos de mercado em `data/longo_prazo.db`; escolhas do Brendon em `data/pessoal.db`. Rotina noturna coleta, calcula e grava o selo do dia; site e bot só leem. A IA é uma camada à parte, desligável.

**Tech Stack:** Python 3.11+, SQLite, FastAPI + Jinja2, ECharts (já no projeto), python-telegram-bot, fpdf2; novas: `anthropic`, `pypdf`.

**Spec:** `docs/superpowers/specs/2026-12-23-robo-longo-prazo-design.md`

## Global Constraints

- Textos de tela, bot, comentários e commits em português simples. Commits terminam com as duas linhas de atribuição que vão no despacho.
- O robô **só sugere**: nenhuma ordem, nenhuma recomendação de venda ("reveja esta posição").
- **A IA nunca muda selo, nota, indicador ou compra sugerida.** Tudo funciona sem chave.
- `None` = sem dado. Nunca vira "passou". Zero só quando o dado é zero.
- `data/pessoal.db` está em uso: só `CREATE TABLE IF NOT EXISTS` e `ADD COLUMN`.
- Nada de dado pessoal real no Git, testes, relatórios ou no pedido à IA (vão só percentuais). Testes sem internet: toda coleta recebe a função de busca por parâmetro.
- Chave só no `.env` (`ANTHROPIC_API_KEY`); nunca em log, tela ou Telegram.
- Servidor de 2 GB: ler CSV da CVM em fluxo, linha a linha. Nada de `pandas.read_csv` do arquivo inteiro.
- Rotas de dados em `/dados/*`, nunca `/api/*`. Rotas de escrita seguem o padrão `Campos` + `mesma_origem` já existente.
- Falha no robô de longo prazo não derruba site, bot, rotina do patrimônio nem robô trader.
- Limites numéricos ficam só em `config/longo_prazo.yaml`.
- Visual: componentes, cores e fontes atuais do site; claro, escuro, celular (390 px) e computador.
- Valores em pessoal.db em centavos inteiros; em longo_prazo.db em reais (REAL).

## Review Focus

1. Código de unit (TAEE11, SAPR11): lucro e patrimônio por papel multiplicados pelas ações da unit; composição ilegível = sem dado, nunca preço justo errado. (Tarefa 3)
2. Balanço reapresentado (VERSAO maior) ou empresa que ainda não publicou o trimestre: vale a versão maior; 12 meses usam o que existe e mostram a data. (Tarefas 1 e 3)
3. Fonte fora do ar no dia 20: o relatório sai com os últimos dados e diz a data deles. (Tarefas 5 e 9)
4. Botão antigo do Telegram tocado dias depois, ou tocado duas vezes: resposta clara, sem gravar em dobro nem mudar o mês errado. (Tarefa 9)
5. Carteira vazia, só com renda fixa ou com ativo sem cotação: telas e análise abrem e dizem o que falta. (Tarefa 6)

## Fatos medidos em 23/12/2026 (não redescobrir)

- `https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/{DFP,ITR,FCA,IPE}/DADOS/{dfp,itr,fca,ipe}_cia_aberta_AAAA.zip`; `.../FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_AAAA.zip`. CSV latin-1, separador `;`. Amostras em `/tmp/claude-0/s/532146007551/scratchpad/cvm/` (`dfp.zip` 2025, `itr.zip` 2026, `fca.zip`, `fii.zip`, `ipe.zip`).
- FCA `valor_mobiliario`: `Codigo_Negociacao` ↔ `CNPJ_Companhia`, `Composicao_BDR_Unit`. FCA `geral`: `Setor_Atividade`, `Situacao_Emissor` (inclui recuperação judicial).
- `ORDEM_EXERC` = `ÚLTIMO`/`PENÚLTIMO`; `VL_CONTA` × `ESCALA_MOEDA` (`MIL`/`UNIDADE`). `_con_` = consolidado; sem ele, usar `_ind_`.
- **Patrimônio** muda de código: 2.03 (comum, seguradora), 2.07 (BBAS3), 2.08 (ITUB3). Achar pela descrição "Patrimônio Líquido" em conta de 4 caracteres. **Lucro** idem: 3.09, 3.11 ou 3.13; achar por "Período" + "Lucro" em conta de 4 caracteres. Preferir a parte do controlador (subconta com "Controlador") quando existir e for diferente de zero.
- Empresa comum: EBIT 3.05; depreciação DVA 7.04.01 (negativa); caixa 1.01.01 + 1.01.02; dívida 2.01.04 + 2.02.01.
- ITR traz o acumulado do ano (`DT_INI_EXERC` = 01/01) e o do trimestre, e também o acumulado do ano anterior. 12 meses = ano fechado + acumulado atual − acumulado anterior.
- LPA: 3.99 costuma vir 0; usar lucro ÷ ações (`composicao_capital`: total − tesouraria). Esse arquivo às vezes vem em milhares: comparar com 3.99.01.xx quando houver.
- COTAHIST: ações BDI 02; FIIs BDI 12, especificação `CI` (`DIR` é direito, descartar). 192 ações e 78 FIIs com ≥ R$ 1 mi/dia numa amostra de 3 pregões. `cotahist.py` hoje só lê BDI 02.
- FII: ISIN do COTAHIST bate com `Codigo_ISIN` da CVM em 70 de 78; para o resto, comparar a raiz do código (posições 3–6 do ISIN).
- Fatos: IPE com `Categoria` = "Fato Relevante"; PDF em `Link_Download` (www.rad.cvm.gov.br) responde 200 com `content-type: text/html`, mas o conteúdo é PDF: conferir `%PDF-`.
- Yahoo: o campo pronto de rendimento erra; usar os pagamentos por cota. Já vêm na cota de hoje.

## Arquivos

| Arquivo | Papel |
|---|---|
| `cerebro/longo_prazo/mercado.py` | conexão e tabelas de `data/longo_prazo.db`, estado das fontes |
| `cerebro/coleta/cvm.py` | baixar e ler CVM |
| `cerebro/longo_prazo/universo.py` | papéis, preço, volume e dividendos |
| `cerebro/longo_prazo/indicadores.py`, `selo.py` | contas puras |
| `cerebro/longo_prazo/rotina.py`, `avisos_mes.py` | rotina da noite e avisos |
| `cerebro/longo_prazo/metas.py`, `analise.py` | metas e carteira |
| `cerebro/longo_prazo/objetivo.py`, `busca.py`, `ciclo.py` | pedido do mês, lista, calendário e relatório |
| `cerebro/longo_prazo/ia.py` | textos da IA e trava de custo |
| `cerebro/web/rotas/longo_prazo.py`, `templates/longo_prazo/*.html` | telas |
| `cerebro/telegram/cmd_longo_prazo.py` | conversa e botões |
| `cerebro/relatorios/longo_prazo_pdf.py` | PDF do mês |

Duas frentes ao mesmo tempo, em cópias separadas: **A** = 1, 2, 3, 5; **B** = 4, 6, 8. A frente A recebe a B (Tarefa 4) antes da 3. Juntar tudo antes da 5 terminar. Depois 7, 9, 10, 11, 12 em ordem.

---

### Task 1: Dados da CVM

**Files:** Create `cerebro/longo_prazo/__init__.py`, `cerebro/longo_prazo/mercado.py`, `cerebro/coleta/cvm.py`; Modify `comum/backup.py`; Test `tests/test_cvm.py`

**Interfaces — Produces:**
```python
# mercado.py
CAMINHO_PADRAO = RAIZ / "data" / "longo_prazo.db"
def conectar(caminho=None) -> sqlite3.Connection        # cria as tabelas; row_factory Row; WAL
def fonte_ok(con, fonte: str, dados_ate: str) -> None
def fonte_falhou(con, fonte: str, erro: str) -> int      # devolve falhas seguidas (uma por dia)
def fontes(con) -> dict[str, Row]                        # ultima_ok, dados_ate, falhas_seguidas, erro
# cvm.py — cada uma grava em con e devolve quantas linhas gravou; baixar(url) -> bytes é injetável
def atualizar_cadastro(con, ano, baixar) -> int
def atualizar_balancos(con, anos: list[int], baixar) -> int     # DFP e ITR
def atualizar_fiis(con, anos, baixar) -> int
def atualizar_fatos(con, ano, baixar) -> int
```
Tabelas: `lp_empresas(cnpj PK, nome, setor, tipo, recuperacao_judicial)`, tipo `comum|financeira|fii` (financeira = setor com "Banco", "Segurador" ou "Intermediação Financeira"); `lp_codigos(ticker PK, cnpj, acoes_por_papel)`; `lp_balancos(cnpj, fim, meses, versao, lucro, patrimonio, ebit, depreciacao, divida_bruta, caixa, receita, PK(cnpj, fim, meses))`; `lp_acoes(cnpj, fim, quantidade, PK)`; `lp_fii_mes(cnpj, mes, isin, vp_cota, cotas, segmento, PK(cnpj, mes))`; `lp_fatos(protocolo PK, cnpj, data, assunto, link, resumo, peso)`; `lp_fontes`.

- [ ] Testes com ZIPs pequenos montados no teste (contas inventadas no formato acima): `test_patrimonio_achado_em_203_207_e_208`; `test_lucro_do_controlador_quando_existe`; `test_individual_quando_nao_ha_consolidado`; `test_versao_maior_substitui_e_menor_nao`; `test_acumulado_do_ano_anterior_nao_apaga_o_ja_gravado`; `test_escala_mil`; `test_unit_1on_2pn_vira_3` e `test_composicao_ilegivel_vira_none`; `test_acoes_em_milhares_corrigidas_pelo_lucro_por_acao`; `test_recuperacao_judicial`; `test_so_fato_relevante_entra`; `test_resumo_da_ia_sobrevive_a_nova_coleta`; `test_zip_quebrado_nao_apaga_dados`; `test_falhas_seguidas_contam_uma_por_dia`.
- [ ] Rodar: falham. Implementar. Rodar: passam.
- [ ] Conferir à mão com as amostras reais: BBAS3, ITUB3, BBSE3, CPFE3 e WEGE3 (2025) dão patrimônio do controlador 189,2 bi (BBAS3), lucro consolidado 45,8 bi (ITUB3, antes de separar o controlador), 9,0 bi (BBSE3), EBIT 11,05 bi (CPFE3) e dívida bruta 4,59 bi (WEGE3). Escrever no relatório tempo e memória máxima da leitura.
- [ ] Pôr `longo_prazo.db` no backup diário, com teste. Commit.

### Task 2: Universo, preços e dividendos

**Files:** Create `cerebro/longo_prazo/universo.py`; Modify `cerebro/coleta/cotahist.py`, `cerebro/coleta/atualizar.py`; Test `tests/test_universo.py`, `tests/test_cotahist.py`

**Interfaces — Consumes:** `mercado.conectar`, `lp_codigos`, `lp_fii_mes`.
**Produces:** `cotahist.ler_linhas(linhas, fiis: bool = False)` (padrão idêntico ao de hoje); FIIs em pasta própria `data/precos/fii_bruto`, sem mudar o que o robô trader lê. `universo.atualizar_precos(con) -> int`; `universo.atualizar_dividendos(con, tickers, buscar, pausa=0.3) -> dict` (`ok`, `falhou`); `universo.papeis(con, da_carteira=()) -> list[Papel]`; `Papel(ticker, cnpj, nome, tipo, setor, acoes_por_papel, preco, data_preco, volume_medio, liquido)`.
Tabelas: `lp_mercado(ticker PK, data, preco, volume_medio)`, `lp_dividendos(ticker, data, valor, PK(ticker, data))`.

- [ ] Testes: `test_leitura_de_acoes_nao_mudou`; `test_fii_ci_entra_e_dir_nao`; `test_volume_medio_de_60_pregoes_conta_dia_sem_negocio_como_zero`; `test_papel_abaixo_de_1_milhao_fica_fora`; `test_papel_da_carteira_entra_mesmo_sem_liquidez`; `test_bdr_da_carteira_aparece_sem_cnpj`; `test_fii_ligado_por_isin_e_pela_raiz_do_codigo`; `test_raiz_ambigua_fica_sem_ligacao`; `test_falha_num_ticker_nao_para_os_outros`; `test_dividendo_corrigido_substitui_o_antigo`.
- [ ] Falham; implementar; passam. Rodar com 3 dias reais de COTAHIST e anotar quantos papéis entraram. Commit.

### Task 3: Indicadores e preço justo

**Files:** Modify `cerebro/longo_prazo/indicadores.py` (a dataclass já existe, da Tarefa 4); Test `tests/test_indicadores_lp.py`

**Interfaces — Consumes:** tabelas das tarefas 1 e 2; `Papel`.
**Produces:**
```python
@dataclass(frozen=True)
class Indicadores:                 # todo número é float | None; None = sem dado
    ticker: str; tipo: str         # comum | financeira | fii
    preco; dy_12m; anos_com_dividendo: int | None       # dos 5 últimos anos fechados
    meses_pagos_12: int | None; rendimento_6m; rendimento_6m_anterior
    payout; roe; lucro_12m; lucros_anuais: tuple[float, ...]   # do mais velho ao mais novo, até 5
    patrimonio; ebitda; divida_liquida; divida_ebitda
    pl; pvp; bazin; graham; preco_justo; volume_medio
    recuperacao_judicial: bool = False
    data_balanco: str | None = None
def calcular(con, papel: Papel, hoje: date) -> Indicadores
def historico(con, papel, hoje) -> list[dict]     # 5 anos: ano, lucro, receita, roe, divida_ebitda, dividendo
def bazin(dividendos_por_ano: list[float], taxa=0.06) -> float | None    # exige 5 anos
def graham(lpa, vpa) -> float | None
```
Percentuais como fração (0,06). `preco_justo` = média dos que existem.

- [ ] Testes: `bazin([1.2]*5) == 20.0`; `bazin([1.2]*4) is None`; `graham(2, 10) == pytest.approx(21.2132, abs=1e-3)`; `graham(-1, 10) is None`; `test_preco_justo_media_e_so_um`; `test_12_meses_soma_ano_mais_acumulado_menos_anterior` (100 + 90 − 70 = 120); `test_sem_trimestre_usa_ano_fechado`; `test_falta_um_dos_acumulados_usa_ano_fechado`; `test_unit_multiplica_por_acao`; `test_composicao_none_deixa_pl_pvp_payout_e_preco_justo_sem_dado`; `test_empresa_sem_nenhum_dividendo_tem_dy_zero_se_yahoo_respondeu_e_none_se_falhou`; `test_dois_pagamentos_no_mes_contam_um_mes`; `test_caixa_maior_que_divida_da_divida_negativa`; `test_financeira_nao_tem_ebitda`.
- [ ] Falham; implementar; passam. Commit.

### Task 4: Selo

**Files:** Create `cerebro/longo_prazo/selo.py`, `config/longo_prazo.yaml`; Test `tests/test_selo.py`

**Interfaces — Consumes:** `Indicadores` (contrato da Tarefa 3, copiado no despacho: criar `indicadores.py` só com a dataclass).
**Produces:**
```python
NIVEIS = ("aprovada", "quase", "atencao", "fora", "sem_dados")
@dataclass(frozen=True)
class Item: chave: str; nome: str; valor: str; limite: str; situacao: str   # passou|reprovou|sem_dado
            ; essencial: bool; porque: str
@dataclass(frozen=True)
class Selo: nivel: str; nota: float | None; itens: tuple[Item, ...]; alertas: tuple[str, ...]
def carregar_limites(caminho=None) -> dict      # valida; erro claro em português
def avaliar(ind: Indicadores, limites: dict) -> Selo
```
Limites, itens, essenciais, alertas e níveis: seções 4.1 e 4.2 da especificação, ao pé da letra. 7 itens (comum), 6 (financeira), 4 (FII).

- [ ] Testes: uma empresa perfeita de cada tipo é `aprovada`, nota 1.0; `test_reprovar_qualquer_essencial_tira_o_verde` (um caso por essencial); `test_nao_essencial_reprovado_com_6_de_7_e_verde`; `test_essencial_sem_dado_no_maximo_quase`; `test_mais_de_30_por_cento_sem_dado_vira_sem_dados`; `test_alerta_vence_sem_dados`; `test_um_alerta_atencao_dois_alertas_fora`; `test_um_alerta_com_nota_abaixo_de_40_fora`; `test_lucro_negativo_reprova_payout_e_roe`; `test_patrimonio_negativo_com_prejuizo_nao_passa_roe`; `test_ebitda_negativo_reprova_divida`; `test_caixa_liquido_passa_divida_mesmo_com_ebitda_negativo`; bordas exatas: DY 0,06 passa, 0,0599 não; P/VP 0,70 e 1,05 passam; DY 0,15 sem alerta, 0,1501 com alerta; `test_lucro_ultimo_igual_ao_primeiro_reprova`; `test_queda_de_rendimento_15_por_cento_passa_e_16_nao`.
- [ ] Falham; implementar; passam. Commit.

### Task 5: Rotina da noite e avisos

**Files:** Create `cerebro/longo_prazo/rotina.py`, `cerebro/longo_prazo/avisos_mes.py`, `deploy/robo-longo-prazo.service`, `deploy/robo-longo-prazo.timer`; Modify `deploy/atualizar.sh`, `cerebro/longo_prazo/mercado.py`; Test `tests/test_rotina_lp.py`, `tests/test_deploy.py`

**Interfaces — Consumes:** tarefas 1 a 4. Se a 4 ainda não foi juntada, codar contra o contrato.
**Produces:** `python -m cerebro.longo_prazo.rotina`; `rotina.rodar(con, hoje, etapas=None) -> dict`; `rotina.selo_atual(con, ticker) -> dict | None` e `rotina.selos_do_dia(con) -> list[dict]` (chaves: `ticker, nome, tipo, setor, data, nivel, nota, itens, alertas, indicadores`); `avisos_mes.montar(con, hoje, da_carteira: set[str], da_lista: set[str]) -> str | None`.
Tabelas: `lp_selos(data, ticker, nivel, nota, itens, alertas, indicadores, PK(data, ticker))` (JSON), `lp_avisos(chave PK, criado_em)`.
Timer: seg–sex 22:15, `Persistent=true`, `Nice=10`, `TimeoutStartSec=90min`. Primeira carga baixa 6 anos de DFP; depois só ano atual e anterior.

- [ ] Testes: `test_uma_etapa_falha_e_as_outras_rodam`; `test_sem_internet_mantem_selo_anterior_com_a_data`; `test_fonte_3_dias_fora_avisa_uma_vez`; `test_selo_caiu_so_avisa_no_terceiro_pregao`; `test_selo_que_voltou_nao_avisa`; `test_alerta_novo_avisa_uma_vez`; `test_fato_so_da_carteira`; `test_no_maximo_um_aviso_por_dia_juntando_tudo`; `test_primeira_rodada_nao_dispara_avisos_antigos`; `test_rodar_duas_vezes_no_dia_nao_duplica`; o timer entra na lista de instalação e de ativação de `atualizar.sh`.
- [ ] Falham; implementar; passam. Rodar de verdade com 20 papéis; anotar tempo e memória. Commit.

### Task 6: Metas e análise da carteira

**Files:** Create `cerebro/longo_prazo/metas.py`, `cerebro/longo_prazo/analise.py`; Test `tests/test_metas.py`, `tests/test_analise_carteira.py`

**Interfaces — Consumes:** `carteira.calcular(con)`, `evolucao.rendimento(con, de, ate)`, `inv_eventos_cota`, `dividendos.recebidos`; formato de `selos_do_dia` (Tarefa 5) recebido por parâmetro.
**Produces:**
```python
metas.medir(con, hoje) -> dict   # dividendo_mes (fração), recebido_mes, crescimento_12m, parte_dividendo, parte_preco, valor (centavos), faltam: list[str]
metas.projetar(valor: float, aporte: float, taxa_ano: float, anos: int, inflacao=0.04) -> dict  # patrimonio, renda_mes, renda_mes_hoje
analise.analisar(con, selos: list[dict], limites: dict, hoje) -> dict
#   falta: list[dict], passou: list[dict], piorou: list[dict], estrategia: list[str], por_ativo, por_setor (frações)
```
Cada item: `titulo`, `texto`, `numeros`.

- [ ] Testes: `projetar(14500, 500, .08, 19)` → renda_mes ≈ 2562, renda_mes_hoje ≈ 1216; `.12` → 4208 / 1997; `.15` → 6169 / 2928 (tolerância 1); `test_dividendo_usa_cota_de_hoje_so_acoes_e_fii`; `test_aporte_nao_conta_como_crescimento`; `test_menos_de_12_meses_diz_que_falta_historico`; `test_carteira_vazia`, `test_so_renda_fixa`, `test_ativo_sem_cotacao`; `test_ativo_16_por_cento_passou_e_15_nao`; `test_setor_31_por_cento`; `test_renda_fixa_sem_limite_mas_no_total`; `test_piorou_traz_motivo`; `test_nenhum_texto_manda_vender` (nem "venda" nem "vender" em nenhum texto gerado).
- [ ] Falham; implementar; passam. Commit.

### Task 7: Objetivo do mês, busca e sugestão

**Files:** Create `cerebro/longo_prazo/objetivo.py`, `cerebro/longo_prazo/busca.py`; Test `tests/test_objetivo.py`, `tests/test_busca.py`

**Interfaces — Consumes:** tarefas 4 a 6.
**Produces:**
```python
@dataclass(frozen=True)
class Objetivo: mes: str; setor: str | None; tipo: str        # acoes|fiis|ambos
                ; dy_min: float | None; pl_max: float | None; roe_min: float | None; valor: int  # centavos
                ; o_que_falta: bool = False; origem: str = "brendon"        # brendon|repetido|padrao
objetivo.gravar(con, o) ; objetivo.atual(con, mes) -> Objetivo | None ; objetivo.historico(con) -> list
objetivo.efetivo(con, mes) -> Objetivo                         # atual, senão o do mês anterior, senão padrão
objetivo.dentro_da_meta(o, selos) -> tuple[bool, str]
busca.filtrar(o, selos, analise) -> list[dict]                 # os que passam, ordenados por selo e nota
busca.mais_proximos(o, selos, n=5) -> list[dict]               # + "faltou": list[str]
busca.sugerir(o, passaram, analise, limites) -> list[Compra]   # 0 a 3
Compra(ticker, cotas: int, preco: float, total: int, motivo: str)
```
Tabela em pessoal.db: `lp_objetivos(id, mes, setor, tipo, dy_min, pl_max, roe_min, valor, o_que_falta, origem, criado_em)`; vale o último do mês.

- [ ] Testes: `test_pl_2_da_zero_e_mostra_5_proximos_com_o_que_faltou`; `test_dy_5_fora_e_16_fora_e_8_dentro`; `test_pl_nao_filtra_fii`; `test_sem_dado_nao_passa_em_filtro_pedido`; `test_so_sugere_aprovada`; `test_compra_que_estoura_15_ou_30_fica_de_fora`; `test_limite_ja_estourado_so_bloqueia_aquele`; `test_total_nunca_passa_do_valor_do_mes`; `test_cota_mais_cara_que_o_valor_nao_e_sugerida`; `test_prefere_o_que_falta`; `test_nada_bom_da_lista_vazia`; `test_no_maximo_3`; `test_efetivo_repete_mes_anterior_e_depois_padrao`.
- [ ] Falham; implementar; passam. Commit.

### Task 8: Preço automático da carteira

**Files:** Modify `cerebro/web/rotas/investimentos.py`, `cerebro/web/rotas/dados.py`, `cerebro/investimentos/cotacoes.py`, `cerebro/web/static/site.js`, `cerebro/web/static/investimentos.js`, telas Início e Investimentos; Test `tests/test_precos_automaticos.py`, teste de navegador

**Interfaces — Produces:** `cotacoes.bolsa_aberta(momento) -> bool` (dia de pregão, 10:00–18:30 de Brasília, já com os 15 min de atraso); `GET /dados/precos` → `{"aberta": bool, "atualizado_em": str, "patrimonio": ..., "posicoes": [...]}`.
Regras: após importar, busca cotação **em segundo plano** (a resposta não espera). Com a aba visível e a bolsa aberta, a página pede a cada 60 s. O servidor busca no Yahoo no máximo uma vez por 60 s para todos os pedidos; trava contra buscas simultâneas. Valor de renda fixa digitado à mão nunca é trocado. A tela diz "atraso de 15 minutos".

- [ ] Testes: `test_importar_busca_preco_e_nao_espera`; `test_dois_pedidos_no_mesmo_minuto_uma_busca`; `test_bolsa_fechada_nao_busca`; `test_feriado_nao_busca`; `test_yahoo_fora_devolve_ultimo_preco_e_data`; `test_renda_fixa_manual_intacta`; navegador: o total muda sem recarregar e o que a pessoa digita num formulário não some.
- [ ] Falham; implementar; passam. Commit.

### Task 9: Conversa no Telegram, ciclo do mês e PDF

**Files:** Create `cerebro/telegram/cmd_longo_prazo.py`, `cerebro/longo_prazo/ciclo.py`, `cerebro/relatorios/longo_prazo_pdf.py`, `deploy/robo-ciclo-mes.service`, `deploy/robo-ciclo-mes.timer`; Modify `cerebro/telegram/bot.py`, `cerebro/telegram/comandos.py` (ajuda), `deploy/atualizar.sh`; Test `tests/test_ciclo.py`, `tests/test_cmd_longo_prazo.py`, `tests/test_longo_prazo_pdf.py`

**Interfaces — Consumes:** tarefas 5 a 7; calendário de pregões já usado por `cerebro/web/demo.py`.
**Produces:** `ciclo.o_que_fazer(hoje, agora, con) -> str | None` (`perguntar|lembrar|assumir|relatorio`); `ciclo.montar_relatorio(con_p, con_m, hoje) -> dict` (gravado em `lp_relatorios(mes PK, dados, criado_em)`); `ciclo.texto_telegram(rel) -> str`; `lp_decisoes(mes, ticker, decisao, criado_em, PK(mes, ticker))`; `longo_prazo_pdf.gerar(rel) -> bytes`; comandos `/objetivo` e `/longoprazo` (resumo). Timer a cada hora cheia das 9h às 20h em dia útil; a decisão fica em `o_que_fazer`.
Conversa: 6 perguntas da seção 3.1, botões + número digitado. Estado guardado em `lp_conversa` (pessoal.db): sobrevive a reinício do bot. O timer envia a primeira pergunta e o bot continua. Só o chat autorizado, também nos botões (`callback_query`). Texto solto fora de conversa continua sem resposta, como hoje.

- [ ] Testes: `test_primeiro_dia_util_janeiro_2027_e_dia_4`; `test_dia_20_domingo_vai_para_segunda` (20/06/2027); `test_lembra_dois_dias_uteis_e_depois_assume`; `test_servidor_desligado_no_dia_pergunta_no_seguinte`; `test_nao_pergunta_nem_envia_duas_vezes`; `test_dividendo_pergunta_mes_ou_ano_e_converte` (0,8 ao mês → 9,6% ao ano); `test_numero_com_virgula_e_porcento`; `test_numero_sem_sentido_pergunta_de_novo`; `test_tanto_faz_em_tudo`; `test_botao_de_estranho_ignorado`; `test_botao_velho_responde_sem_gravar`; `test_toque_duplo_grava_uma_vez`; `test_conversa_continua_apos_reinicio`; `test_relatorio_com_fonte_fora_mostra_data`; `test_relatorio_espere`; `test_vou_comprar_nao_lanca_operacao`; `test_pdf_abre_com_acento_e_com_lista_vazia`; mensagem ≤ 4000 letras.
- [ ] Falham; implementar; passam. Commit.

### Task 10: Telas

**Files:** Create `cerebro/web/rotas/longo_prazo.py`, `cerebro/web/templates/longo_prazo/{inicio,empresa,relatorio}.html`, `cerebro/web/static/longo_prazo.js`; Modify `cerebro/web/app.py`, `base.html`, `cerebro/web/base.py`, `site.css`; Test `tests/test_web_longo_prazo.py`, teste de navegador

**Interfaces — Consumes:** todas as anteriores (nenhuma conta na rota). **Produces:** `/longo-prazo`, `/longo-prazo/empresa/{ticker}`, `/longo-prazo/relatorio/{mes}`, `.../pdf`, `POST /longo-prazo/objetivo`, `POST /longo-prazo/decisao`, `/dados/longo-prazo/*`.
Ordem da página da empresa: seção 5 da especificação. Todo bloco mostra a data do dado. Selo tem cor, ícone e nome. Usar as habilidades `frontend-design:frontend-design` e `dataviz`.

- [ ] Testes: cada tela abre com banco vazio, com dados e com fonte velha; `test_tabela_mostra_valor_limite_e_situacao`; `test_sem_dado_nunca_aparece_como_passou`; `test_ticker_desconhecido_404_amigavel`; `test_post_de_outro_site_recusado`; `test_assunto_de_fato_com_html_aparece_escapado`; `test_link_de_fato_so_https_da_cvm`; `test_robo_trader_fora_dos_numeros`. Navegador em 390 px e 1280 px, claro e escuro: sem erro no console nem rolagem lateral.
- [ ] Falham; implementar; passam. Guardar prints com dados inventados. Commit.

### Task 11: IA

**Files:** Create `cerebro/longo_prazo/ia.py`; Modify `rotina.py`, `ciclo.py`, `requirements.txt`, `.env.example`, telas da Tarefa 10; Test `tests/test_ia.py`

**Interfaces — Produces:**
```python
MODELO = "claude-opus-5-6"; PRECO_LIDO = 4.0; PRECO_ESCRITO = 20.0      # US$ por milhão
def ligada() -> bool
def gasto_do_mes(con, mes) -> float
def resumir_fato(con, fato, cliente=None, baixar=None) -> dict | None      # resumo, peso: favor|contra|neutro
def explicar_empresa(con, dados: dict, cliente=None) -> dict | None        # empresa, pontos_fortes, riscos, selo
def explicar_carteira(con, analise: dict, cliente=None) -> str | None
def numeros_inventados(texto: str, dados: str) -> list[str]
```
Tabelas (longo_prazo.db): `lp_ia_uso(id, quando, mes, assunto, lidos, escritos, custo)`, `lp_ia_textos(chave PK, texto, dados_hash, criado_em)`. Texto só é refeito se os dados mudaram.
SDK oficial `anthropic`, saída estruturada (`output_config.format`), `effort` "medium"; ler antes `python/claude-api/README.md` e `tool-use.md` da habilidade `claude-api`. Trava de US$ 8: antes de cada pedido, soma o gasto do mês com o **pior caso** do pedido (lidos estimados + `max_tokens`); se passar, não envia e avisa uma vez no mês. Texto do PDF por `pypdf`, até 60 mil letras, com aviso no próprio texto enviado se foi cortado; PDF sem texto fica sem resumo. Fatos: só de empresas da carteira ou da lista do mês, no máximo 40 por mês. Conteúdo de fora vai marcado como dado, com instrução de não obedecer.

- [ ] Testes com cliente falso: `test_sem_chave_devolve_none_e_nada_quebra`; `test_trava_impede_pedido_e_avisa_uma_vez`; `test_custo_gravado_com_os_tokens_da_resposta`; `test_numero_inventado_descarta_o_texto` (aceita 1.234,5 = 1234.5 e 6% = 0,06); `test_recusa_corte_e_schema_enforcement_failed_devolvem_none`; `test_erro_de_rede_devolve_none`; `test_pedido_da_carteira_nao_tem_reais_nome_nem_banco`; `test_pdf_falso_html_sem_resumo`; `test_ordem_dentro_do_pdf_nao_muda_selo`; `test_chave_nao_aparece_no_log`; `test_mesmos_dados_nao_paga_de_novo`.
- [ ] Falham; implementar; passam. **Não chamar a API de verdade.** Commit.

### Task 12: Prova final e guia

**Files:** Create `docs/guias/15-robo-longo-prazo.md`, `tests/test_mes_simulado.py`; Modify `README.md`, `CLAUDE.md` (linha do P1), guia 14

- [ ] `test_mes_simulado`: janeiro/2027 inteiro com relógio falso: pergunta dia 4 → sem resposta → lembretes dias 5 e 6 → assume dia 7 → `/objetivo` com P/L 2 dá zero e mostra 5 → afrouxa → dia 20 traz relatório → decisão gravada; outra rodada em que tudo é ruim dá "este mês, espere". Repetir com IA desligada e com cada fonte fora.
- [ ] Conferência independente: refazer à mão, a partir dos CSV oficiais e sem usar `indicadores.py`, os itens do selo de BBAS3, CPFE3, WEGE3, BBSE3 e um FII. Tabela no relatório; diferença > 1% é defeito.
- [ ] Guia simples: atualizar o servidor, primeira carga, criar a chave da Anthropic com limite de gasto e pôr no `.env` do servidor, usar `/objetivo`, ler o selo, mudar limites. Commit.
