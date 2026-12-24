"""Evolução dos investimentos dia a dia, rendimento no período e comparação com o CDI.

- valor: cotas do fim do dia x preço de fechamento. Dia sem preço usa o anterior; antes do primeiro
  preço, o da operação. Renda fixa e ativo sem preço nenhum valem o custo. O ponto de hoje vem da
  própria carteira, então é sempre igual a `carteira.totais`.
- colocado: custo do que ainda está na carteira (o "investido" de `carteira.totais`).
- cdi: o mesmo dinheiro, nas mesmas datas, rendendo CDI. Compra entra (com taxas); venda (sem as
  taxas) e provento saem. O saldo de ontem rende a taxa do dia e só depois entra o movimento.
  Conta sempre desde a primeira compra, mesmo que a tela comece depois. Feriado e fim de semana não
  rendem; dia útil depois da última taxa publicada repete essa taxa. Pode ficar negativo quando a
  carteira devolveu mais dinheiro do que o CDI teria rendido: é o que mantém `valor - cdi` como a
  vantagem (ou desvantagem) da carteira.

As cotas são as da carteira: um desdobramento entra no dia dele (automático) ou no dia em que a pessoa lançou as cotas
novas. Operação com data futura conta como de hoje, porque a carteira já a inclui; a de
antes de 1990 (ano digitado errado) conta como de 1º de janeiro de 1990, para não montar séculos de dias.

Valores em centavos inteiros. Filtro vazio ou None = sem filtro.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from cerebro.coleta import bcb
from cerebro.investimentos import banco, carteira, dividendos

log = logging.getLogger("investimentos.evolucao")

TAMANHO_PASSO = {"dia": 10, "mes": 7, "ano": 4}      # quantas letras de AAAA-MM-DD formam o grupo


def ler_cdi() -> pd.Series | None:
    """CDI por dia, em fração (0,0005 = 0,05% ao dia). None se o arquivo não existir ou não abrir."""
    try:
        return bcb.carregar("cdi_diario", bcb.PASTA_MACRO).set_index("data")["valor"] / 100
    except FileNotFoundError:
        return None
    except Exception as e:      # arquivo pela metade: a tela abre sem a linha do CDI
        log.warning("Não consegui ler o CDI: %s", e)
        return None


def _hoje() -> str:
    return banco.agora()[:10]


def _ultimos(itens: list, passo: str, dia_de) -> list:
    """O último item de cada dia, mês ou ano (a lista já vem em ordem de data)."""
    if passo not in TAMANHO_PASSO:
        raise ValueError("passo deve ser dia, mes ou ano")
    return list({dia_de(x)[:TAMANHO_PASSO[passo]]: x for x in itens}.values())


# ---------------------------------------------------------------- posições dia a dia
def _movimentos(con, hoje: str, tipos, tickers) -> tuple[pd.DataFrame, dict[str, carteira.Posicao]]:
    """Uma linha por operação: cotas e custo logo depois dela, preço pago e dinheiro que entrou/saiu."""
    codigos = {t.upper() for t in tickers or []}
    pos: dict[str, carteira.Posicao] = {}
    linhas = []
    for op, p in carteira.percorrer(con, pos):
        if (tipos and p.tipo not in tipos) or (codigos and p.ticker not in codigos):
            continue
        taxas, compra = int(op["taxas"] or 0), op["operacao"] == "compra"
        linhas.append((max(banco.DATA_MINIMA, min(op["data"], hoje)), p.ticker, p.quantidade, p.custo, p.pago,
                       op["valor"] + taxas if compra else 0, 0 if compra else op["valor"] - taxas))
    return pd.DataFrame(linhas, columns=["data", "ticker", "cotas", "custo", "preco", "compra", "venda"]), pos


def _tabela(df: pd.DataFrame, campo: str, dias: pd.Index, ativos: pd.Index) -> pd.DataFrame:
    """Dias x ativos com o último valor conhecido até cada dia (vazio antes do primeiro)."""
    if df.empty:
        return pd.DataFrame(np.nan, index=dias, columns=ativos)
    t = df.groupby(["data", "ticker"])[campo].last().astype(float).unstack().ffill()
    return t.reindex(dias, method="ffill").reindex(columns=ativos)


def _precos(con, hoje: str, ativos: pd.Index, pos: dict[str, carteira.Posicao]) -> pd.DataFrame:
    """Preço de mercado em centavos: histórico + a cotação guardada, quando ela é mais nova.

    Sem negócio no dia de um desdobramento automático, esse dia ganha o preço anterior já na cota nova."""
    df = pd.DataFrame(con.execute("SELECT data, ticker, fechamento * 100 FROM inv_precos_dia "
                                  "WHERE data <= ? ORDER BY data", (hoje,)).fetchall(),
                      columns=["data", "ticker", "preco"])
    ultimo = df.groupby("ticker")["data"].max().to_dict()
    cotacoes = [(min(r["data"], hoje), r["ticker"], r["preco"]) for r in con.execute(
        "SELECT data, ticker, preco FROM inv_cotacoes WHERE preco > 0 AND data IS NOT NULL")
        if r["data"] > ultimo.get(r["ticker"], "")]
    if cotacoes:
        novas = pd.DataFrame(cotacoes, columns=df.columns)
        df = pd.concat([df, novas]) if len(df) else novas
    df = df[df["ticker"].isin(ativos)]
    for t in ativos:
        for dia, fator in pos[t].ajustes:
            dele = df[df["ticker"] == t]
            antes = dele.loc[dele["data"] < dia]
            if len(antes) and not (dele["data"] == dia).any():
                df = pd.concat([df, pd.DataFrame([(dia, t, antes.sort_values("data")["preco"].iloc[-1] / fator)], columns=df.columns)])
    return df


def _diario(con, hoje: str, tipos, tickers) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(por dia: valor e colocado, desde a primeira operação até hoje; movimentos)."""
    mov, pos = _movimentos(con, hoje, tipos, tickers)
    if mov.empty:
        return pd.DataFrame(columns=["valor", "colocado"], dtype=float), mov
    dias = pd.Index(pd.date_range(mov["data"].min(), hoje).strftime("%Y-%m-%d"))
    ativos = pd.Index(sorted(mov["ticker"].unique()))
    cotas = _tabela(mov, "cotas", dias, ativos).fillna(0)
    custo = _tabela(mov, "custo", dias, ativos).fillna(0)
    df_precos = _precos(con, hoje, ativos, pos)
    precos = _tabela(df_precos, "preco", dias, ativos)
    # antes do primeiro preço de mercado vale o preço pago; quem não tem preço de mercado (e a
    # renda fixa antes do valor manual) fica no custo
    com_preco = [t for t in df_precos["ticker"].unique() if pos[t].tipo != "Renda fixa"]
    precos[com_preco] = precos[com_preco].fillna(_tabela(mov, "preco", dias, ativos)[com_preco])
    valor = (cotas * precos).round().where(precos.notna(), custo)
    diario = pd.DataFrame({"valor": valor.sum(axis=1), "colocado": custo.sum(axis=1)})
    atuais = [p for p in carteira.calcular(con) if p.ticker in ativos]
    diario.loc[hoje, "valor"] = sum(p.valor_atual for p in atuais)
    return diario, mov


def _cdi(cdi: pd.Series, dias: pd.Index, mov: pd.DataFrame, proventos: list[dict]) -> pd.Series:
    """Saldo do mesmo dinheiro no CDI: saldo(d) = saldo(d-1) x (1 + taxa(d)) + movimento(d)."""
    entra = mov.groupby("data")[["compra", "venda"]].sum().reindex(dias, fill_value=0)
    sai = pd.Series([p["valor"] for p in proventos], index=[p["data"] for p in proventos], dtype=float)
    fluxo = entra["compra"] - entra["venda"] - sai.groupby(level=0).sum().reindex(dias, fill_value=0)
    taxa = pd.Series(cdi.to_numpy(dtype=float), index=pd.to_datetime(cdi.index).strftime("%Y-%m-%d"))
    taxas = taxa.reindex(dias).fillna(0)
    if len(taxa):       # o arquivo pode estar atrasado: dia útil depois do fim dele repete a última
        ultimo = taxa.index.max()
        taxas[(dias > ultimo) & (pd.to_datetime(dias).dayofweek < 5)] = taxa[ultimo]
    fator = (1 + taxas).cumprod()
    return fator * (fluxo / fator).cumsum()


# ---------------------------------------------------------------- consultas
def serie(con, de: str | None = None, ate: str | None = None, passo: str = "dia", tipos=None,
          tickers=None, cdi: pd.Series | None = None) -> list[dict]:
    """[{"data", "valor", "colocado", "cdi"}] do dia `de` ao dia `ate` (padrão: tudo, até hoje).

    `passo` mes/ano pega o último dia de cada um. `cdi` (fração por dia) só muda nos testes; sem o
    arquivo do CDI, o campo vem None."""
    _ultimos([], passo, None)       # passo inválido falha mesmo com a carteira vazia
    hoje = _hoje()
    diario, mov = _diario(con, hoje, tipos, tickers)
    if diario.empty:
        return []
    cdi = ler_cdi() if cdi is None else cdi
    if cdi is not None:
        provs = dividendos.recebidos(con, diario.index[0], hoje, tipos, tickers)
        diario["cdi"] = _cdi(cdi, diario.index, mov, provs)
    pontos = [{"data": r.Index, "valor": round(r.valor), "colocado": round(r.colocado),
               "cdi": round(r.cdi) if cdi is not None else None}
              for r in diario.loc[de or "":ate or hoje].itertuples()]
    return _ultimos(pontos, passo, lambda x: x["data"])


def rendimento(con, de: str | None, ate: str | None, tipos=None, tickers=None) -> dict:
    """Valor no fim de `ate` - valor na véspera de `de` - compras + vendas + proventos do período.
    O percentual é sobre valor inicial + compras (None se não havia dinheiro)."""
    hoje = _hoje()
    de, ate = de or "", min(ate or hoje, hoje)
    diario, mov = _diario(con, hoje, tipos, tickers)
    if diario.empty or de > ate:
        return {"valor": 0, "pct": None}
    antes, no_fim = diario.loc[diario.index < de, "valor"], diario.loc[diario.index <= ate, "valor"]
    inicial = int(antes.iloc[-1]) if len(antes) else 0
    final = int(no_fim.iloc[-1]) if len(no_fim) else 0
    periodo = mov[(mov["data"] >= de) & (mov["data"] <= ate)]
    compras, vendas = int(periodo["compra"].sum()), int(periodo["venda"].sum())
    proventos = sum(p["valor"] for p in dividendos.recebidos(con, de, ate, tipos, tickers))
    ganho, base = final - inicial - compras + vendas + proventos, inicial + compras
    return {"valor": ganho, "pct": 100 * ganho / base if base else None}


def total(con, de: str | None, ate: str | None, passo: str = "dia", serie: str = "total") -> list[dict]:
    """Evolução do patrimônio pelas fotos diárias (não há dado antes da primeira foto).

    A parte que faltou na foto vem como None, e o dia em que `serie` não pôde ser somada fica de fora."""
    banco.criar_tabelas(con)
    faltou = {(r["data"], r["parte"]) for r in con.execute("SELECT data, parte FROM pat_diario_faltou")}
    pontos = []
    for r in con.execute("SELECT * FROM pat_diario WHERE data >= ? AND data <= ? ORDER BY data", (de or "", ate or "9999")):
        contas, parcelas, cartoes, investido = (None if (r["data"], parte) in faltou else r[parte]
                                                for parte in ("contas", "parcelas", "cartoes", "investido"))
        dividas = None if None in (parcelas, cartoes) else parcelas + cartoes
        soma = None if None in (contas, investido) else contas + investido
        pontos.append({"data": r["data"], "contas": contas, "dividas": dividas, "investido": investido, "total": soma,
                       "liquido": None if None in (soma, dividas) else soma - dividas})
    return _ultimos([p for p in pontos if p[serie] is not None], passo, lambda p: p["data"])
