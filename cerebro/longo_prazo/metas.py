"""Metas da carteira de longo prazo: dividendo por mês, crescimento em 12 meses e projeção (desenho, seção 2).

Só mede. None = sem dado, e `faltam` diz em português o que faltou para medir.
Os números das metas ficam em config/longo_prazo.yaml.
"""

from __future__ import annotations

from datetime import date, timedelta

from cerebro.investimentos import banco, carteira, dividendos, evolucao
from cerebro.longo_prazo.selo import carregar_limites

TIPOS_QUE_PAGAM = ("Ações", "FII")
DIAS_COTACAO_VELHA = 10
# parte do anunciado que precisa estar lançada. O JCP cai com 15% a 17,5% de imposto (sobram 82,5%);
# no BDR o imposto lá fora chega a 30%, mais a taxa do banco
MINIMO_LANCADO = 0.80
MINIMO_LANCADO_BDR = 0.60
MAXIMO_CITADOS = 5
# da simulação que a tela mostra
TAXAS_PROJECAO = (0.08, 0.10, 0.12, 0.15)
ANOS_PROJECAO = (2040, 2045)


def um_ano_antes(hoje: date | str) -> str:
    """O mesmo dia do ano passado (29/02 vira 28/02)."""
    d = date.fromisoformat(str(hoje)[:10])
    try:
        return d.replace(year=d.year - 1).isoformat()
    except ValueError:
        return d.replace(year=d.year - 1, day=28).isoformat()


def _mais_dias(dia: str, n: int) -> str:
    return (date.fromisoformat(dia) + timedelta(days=n)).isoformat()


def _br(dia: str) -> str:
    return f"{dia[8:10]}/{dia[5:7]}/{dia[:4]}"


def _com_cotacao(p: carteira.Posicao, inicio: str) -> bool:
    """Tem preço de mercado, e ele não é de mais de um ano atrás."""
    return p.cotacao is not None and (p.data_cotacao or "") > inicio


def _avisos_de_cotacao(posicoes: list[carteira.Posicao], hoje: str) -> list[str]:
    sem = sorted(p.ticker for p in posicoes if not p.data_cotacao)
    velhas = sorted(f"{p.ticker} ({_br(p.data_cotacao)})" for p in posicoes
                    if p.data_cotacao and p.data_cotacao < _mais_dias(hoje, -DIAS_COTACAO_VELHA))
    avisos = []
    if sem:
        avisos.append(f"Ativo sem cotação, que no peso da carteira vale o que custou: {', '.join(sem)}.")
    if velhas:
        avisos.append(f"Cotação antiga: {', '.join(velhas)}.")
    return avisos


def _na_cota_de_hoje(con) -> dict[str, list[tuple[str, float]]]:
    """{ticker: [(data, fator)]} das cotas grátis lançadas (desdobramento): o Yahoo fala na cota de hoje."""
    pos: dict[str, carteira.Posicao] = {}
    fatores: dict[str, list[tuple[str, float]]] = {}
    for op, p in carteira.percorrer(con, pos):
        antes = p.historico[-2][1] if len(p.historico) > 1 else 0.0
        if op["operacao"] == "compra" and op["valor"] == 0 and antes > 0:
            fatores.setdefault(p.ticker, []).append((op["data"], p.quantidade / antes))
    return fatores


def _com_provento_faltando(con, fora: set[str], inicio: str, hoje: str) -> list[str]:
    """Quem tem lançado bem menos do que pagou no período; sem histórico de pagamentos, quem não tem nada lançado.

    O que foi anunciado há pouco ainda pode não ter caído na conta: não conta como falta."""
    lancado: dict[str, int] = {}
    for i in dividendos.recebidos(con, _mais_dias(inicio, 1), hoje):
        lancado[i["ticker"]] = lancado.get(i["ticker"], 0) + i["valor"]
    limite = _mais_dias(hoje, -dividendos.DIAS_ATE_PAGAR)
    pagamentos: dict[str, list[tuple[str, float]]] = {}
    for r in con.execute("SELECT ticker, data, valor FROM inv_eventos_cota WHERE tipo = 'dividendo' "
                         "AND data > ? AND data <= ?", (inicio, limite)):
        pagamentos.setdefault(r["ticker"], []).append((r["data"], r["valor"]))
    buscados = {r[0] for r in con.execute("SELECT DISTINCT ticker FROM inv_precos_dia")} | set(pagamentos)
    fatores = _na_cota_de_hoje(con)

    def falta(p: carteira.Posicao) -> bool:
        if p.ticker not in buscados:
            teve = p.quantidade_em(inicio) > 0 or any(inicio < d <= limite and q > 0 for d, q in p.historico)
            return teve and p.ticker not in lancado
        parte = MINIMO_LANCADO_BDR if p.tipo == "BDR" else MINIMO_LANCADO
        minimo = 0.0
        for dia, por_cota in pagamentos.get(p.ticker, []):
            vespera = _mais_dias(dia, -1)               # recebe quem tinha a cota na véspera
            cotas = p.quantidade_em(vespera)
            for quando, fator in fatores.get(p.ticker, []):
                cotas *= fator if quando > vespera else 1
            # menos 1 centavo por pagamento: o depósito é arredondado
            minimo += max(0, 100 * por_cota * cotas * parte - 1)
        return lancado.get(p.ticker, 0) < minimo

    return sorted(p.ticker for p in carteira.calcular(con, incluir_zeradas=True, ate=hoje)
                  if p.tipo != "Renda fixa" and p.ticker not in fora and falta(p))


def _aviso_importar(tickers: list[str]) -> str:
    resto = len(tickers) - MAXIMO_CITADOS
    return (f"Crescimento: faltam proventos lançados de {', '.join(tickers[:MAXIMO_CITADOS])}"
            f"{f' e mais {resto}' if resto > 0 else ''}. Importe o arquivo Movimentação da B3; "
            "até lá, só dá para medir a parte do preço.")


def _dividendos(con, posicoes: list[carteira.Posicao], inicio: str, hoje: str, faltam: list[str]) -> float | None:
    """O que cada cota pagou em 12 meses x cotas de hoje ÷ 12 ÷ valor de mercado."""
    pagam = [p for p in posicoes if p.tipo in TIPOS_QUE_PAGAM]
    if not pagam:
        faltam.append("Dividendos: a carteira não tem ações nem fundos imobiliários.")
        return None
    por_cota = {r[0]: r[1] for r in con.execute(
        "SELECT ticker, SUM(valor) FROM inv_eventos_cota WHERE tipo = 'dividendo' AND data > ? AND data <= ? "
        "GROUP BY ticker", (inicio, hoje))}
    # a busca grava preços e dividendos juntos: quem tem preço e nenhum dividendo não pagou (zero de verdade)
    buscados = {r[0] for r in con.execute("SELECT DISTINCT ticker FROM inv_precos_dia")} | set(por_cota)
    com_dado = [p for p in pagam if p.ticker in buscados and _com_cotacao(p, inicio)]
    fora = sorted({p.ticker for p in pagam} - {p.ticker for p in com_dado})
    if fora:
        faltam.append(f"Dividendos: sem cotação ou histórico de {', '.join(fora)}; ficaram fora da conta.")
    valor = sum(p.valor_atual for p in com_dado)
    if not valor:
        return None
    return sum(100 * por_cota.get(p.ticker, 0) * p.quantidade for p in com_dado) / 12 / valor


def _recebido(con, posicoes: list[carteira.Posicao], inicio: str, hoje: str) -> float | None:
    """O que caiu na conta em 12 meses, por mês, sobre o valor de mercado: só ações e FIIs que ainda estão na carteira."""
    pagam = [p for p in posicoes if p.tipo in TIPOS_QUE_PAGAM]
    valor, tickers = sum(p.valor_atual for p in pagam), [p.ticker for p in pagam]
    if not valor or not dividendos.recebidos(con, ate=hoje, tickers=tickers):
        return None
    itens = dividendos.recebidos(con, _mais_dias(inicio, 1), hoje, tickers=tickers)
    return sum(i["valor"] for i in itens) / 12 / valor


def _aportes_pesados(ops, inicio: str, hoje: str) -> float:
    """Compras menos o que saiu, cada uma pesada pela parte dos 12 meses que ainda faltava (Dietz modificado)."""
    fim = date.fromisoformat(hoje)
    periodo = (fim - date.fromisoformat(inicio)).days
    return sum((1 if o["operacao"] == "compra" else -1) * carteira.total_da_operacao(o)
               * (fim - date.fromisoformat(o["data"][:10])).days / periodo for o in ops)


def _crescimento(con, posicoes: list[carteira.Posicao], inicio: str, hoje: str,
                 faltam: list[str]) -> tuple[float | None, float | None, float | None]:
    """(total, parte do dividendo, parte do preço) em 12 meses.

    O ganho é o de `evolucao.rendimento`; a base pesa cada aporte pelo tempo na carteira, então a porcentagem
    pode ser diferente da que a tela de investimentos mostra. Se faltam proventos lançados, só a parte do preço é
    conhecida."""
    antes = carteira.calcular(con, ate=inicio)
    if not antes:
        primeira = con.execute("SELECT MIN(data) FROM inv_operacoes").fetchone()[0]
        faltam.append("Crescimento: falta histórico de 12 meses"
                      + (f" (primeira compra em {_br(primeira)})." if primeira else "."))
        return None, None, None
    # sem preço nas duas pontas, o ativo pareceria parado ou daria um salto que não existiu
    fora = {p.ticker for p in antes if not p.data_cotacao}
    fora |= {p.ticker for p in posicoes if not _com_cotacao(p, inicio)}
    if fora:
        faltam.append(f"Crescimento: sem cotação de hoje ou de um ano atrás de {', '.join(sorted(fora))}; "
                      "ficaram fora da conta.")
    # sem as cotas novas lançadas (ou com a quantidade antiga já corrigida à mão), o valor de um ano atrás sai errado
    mudaram = {d["ticker"] for d in carteira.desdobramentos_pendentes(con, todos=True)
               if inicio < d["data"] <= hoje} - fora
    if mudaram:
        faltam.append("Crescimento: desdobramento ou grupamento sem lançamento de cotas em "
                      f"{', '.join(sorted(mudaram))}; ficaram fora da conta.")
        fora |= mudaram
    inicial = sum(p.valor_atual for p in antes if p.ticker not in fora)
    if not inicial:
        return None, None, None
    de = _mais_dias(inicio, 1)
    ops = con.execute("SELECT * FROM inv_operacoes WHERE data <= ?", (hoje,)).fetchall()
    tickers = sorted({o["ticker"] for o in ops} - fora) if fora else None
    ganho = evolucao.rendimento(con, de, hoje, tickers=tickers)["valor"]
    base = inicial + _aportes_pesados([o for o in ops if o["data"] >= de and o["ticker"] not in fora], inicio, hoje)
    if base <= 0:
        faltam.append("Crescimento: saiu mais dinheiro do que havia no começo dos 12 meses; não dá para medir.")
        return None, None, None
    proventos = sum(i["valor"] for i in dividendos.recebidos(con, de, hoje, tickers=tickers))
    preco = (ganho - proventos) / base
    faltando = _com_provento_faltando(con, fora, inicio, hoje)
    if faltando:
        faltam.append(_aviso_importar(faltando))
        return None, None, preco
    return ganho / base, proventos / base, preco


def medir(con, hoje: date | str) -> dict:
    """Como a carteira está frente às metas. Frações, menos `valor` (carteira inteira, em centavos).

    dividendo_mes: pelo que cada cota pagou. recebido_mes: pelo que caiu na conta de verdade."""
    banco.criar_tabelas(con)
    hoje = str(hoje)[:10]
    inicio = um_ano_antes(hoje)
    posicoes = carteira.calcular(con, ate=hoje)
    faltam = _avisos_de_cotacao(posicoes, hoje)
    dividendo = _dividendos(con, posicoes, inicio, hoje, faltam)
    recebido = _recebido(con, posicoes, inicio, hoje)
    total, parte_dividendo, parte_preco = _crescimento(con, posicoes, inicio, hoje, faltam)
    ja_avisou = parte_preco is not None and total is None       # o aviso de importar já diz o que falta
    if recebido is None and not ja_avisou and any(p.tipo in TIPOS_QUE_PAGAM for p in posicoes):
        faltam.append("Recebido: nenhum provento lançado das ações e FIIs que estão na carteira.")
    return {"dividendo_mes": dividendo, "recebido_mes": recebido, "crescimento_12m": total,
            "parte_dividendo": parte_dividendo, "parte_preco": parte_preco,
            "valor": sum(p.valor_atual for p in posicoes), "faltam": faltam}


def projetar(valor: float, aporte: float, taxa_ano: float, anos: int, inflacao: float | None = None,
             limites: dict | None = None) -> dict:
    """Simulação em reais: aporte no fim de cada mês, tudo reinvestido, renda = meta de dividendo x patrimônio.

    Sem `inflacao`, vale a do yaml."""
    metas = (limites or carregar_limites())["metas"]
    inflacao = metas["inflacao"] if inflacao is None else inflacao
    meses, taxa_mes = 12 * anos, (1 + taxa_ano) ** (1 / 12) - 1
    cresce = (1 + taxa_ano) ** anos
    aportes = aporte * ((cresce - 1) / taxa_mes if taxa_mes else meses)
    patrimonio = valor * cresce + aportes
    renda = patrimonio * metas["dividendo_mes"]
    return {"patrimonio": patrimonio, "renda_mes": renda, "renda_mes_hoje": renda / (1 + inflacao) ** anos}


def projecoes(valor: int, aporte: int, hoje: date) -> list[dict]:
    """A simulação para cada ano e rendimento da tela: [{"ano", "linhas": [{"taxa", ...projetar, em centavos}]}]."""
    limites = carregar_limites()

    def linha(taxa: float, anos: int) -> dict:
        p = projetar(valor / 100, aporte / 100, taxa, anos, limites=limites)
        return {"taxa": taxa} | {k: round(100 * v) for k, v in p.items()}
    return [{"ano": ano, "linhas": [linha(t, ano - hoje.year) for t in TAXAS_PROJECAO]}
            for ano in ANOS_PROJECAO if ano > hoje.year]


def com_a_compra(con, ticker: str, preco: float | None, valor: int, hoje: date, cotas: int | None = None) -> dict:
    """Quanto o papel pesa na carteira hoje e com uma compra pelo `preco` (reais): de `cotas`, ou do que couber em
    `valor` (centavos)."""
    posicoes = carteira.calcular(con, ate=str(hoje)[:10])
    tem = next((p for p in posicoes if p.ticker == ticker), None)
    total, atual = sum(p.valor_atual for p in posicoes), tem.valor_atual if tem else 0
    centavos = round(100 * preco) if preco else 0
    cotas = (cotas or valor // centavos) if centavos else 0
    compra = cotas * centavos
    return {"quantidade": tem.quantidade if tem else 0, "valor": atual, "cotas": cotas, "compra": compra,
            "parte": atual / total if total else 0, "valor_depois": atual + compra,
            "parte_depois": (atual + compra) / (total + compra) if total + compra else 0}
