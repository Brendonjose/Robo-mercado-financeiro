"""Metas da carteira de longo prazo: dividendo por mês, crescimento em 12 meses e projeção (desenho, seção 2).

Só mede. None = sem dado, e `faltam` diz em português o que faltou para medir.
Os números das metas ficam em config/longo_prazo.yaml.
"""

from __future__ import annotations

from datetime import date, timedelta

from cerebro.investimentos import banco, carteira, dividendos, evolucao
from cerebro.longo_prazo.selo import carregar_limites

TIPOS_QUE_PAGAM = ("Ações", "FII")


def um_ano_antes(hoje: date | str) -> str:
    """O mesmo dia do ano passado (29/02 vira 28/02)."""
    d = date.fromisoformat(str(hoje)[:10])
    try:
        return d.replace(year=d.year - 1).isoformat()
    except ValueError:
        return d.replace(year=d.year - 1, day=28).isoformat()


def _dia_seguinte(dia: str) -> str:
    return (date.fromisoformat(dia) + timedelta(days=1)).isoformat()


def _br(dia: str) -> str:
    return f"{dia[8:10]}/{dia[5:7]}/{dia[:4]}"


def _com_cotacao(p: carteira.Posicao, inicio: str) -> bool:
    """Tem preço de mercado, e ele não é de mais de um ano atrás."""
    return p.cotacao is not None and (p.data_cotacao or "") > inicio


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
    """O que caiu na conta de ações e FIIs em 12 meses, por mês, sobre o valor de mercado deles."""
    valor = sum(p.valor_atual for p in posicoes if p.tipo in TIPOS_QUE_PAGAM)
    if not valor or not dividendos.recebidos(con, ate=hoje, tipos_ativo=TIPOS_QUE_PAGAM):
        return None
    itens = dividendos.recebidos(con, _dia_seguinte(inicio), hoje, TIPOS_QUE_PAGAM)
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
    pode ser diferente da que a tela de investimentos mostra."""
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
    inicial = sum(p.valor_atual for p in antes if p.ticker not in fora)
    if not inicial:
        return None, None, None
    de = _dia_seguinte(inicio)
    ops = con.execute("SELECT * FROM inv_operacoes WHERE data <= ?", (hoje,)).fetchall()
    tickers = sorted({o["ticker"] for o in ops} - fora) if fora else None
    ganho = evolucao.rendimento(con, de, hoje, tickers=tickers)["valor"]
    base = inicial + _aportes_pesados([o for o in ops if o["data"] >= de and o["ticker"] not in fora], inicio, hoje)
    if base <= 0:
        faltam.append("Crescimento: saiu mais dinheiro do que havia no começo dos 12 meses; não dá para medir.")
        return None, None, None
    proventos = sum(i["valor"] for i in dividendos.recebidos(con, de, hoje, tickers=tickers))
    return ganho / base, proventos / base, (ganho - proventos) / base


def medir(con, hoje: date | str) -> dict:
    """Como a carteira está frente às metas. Frações, menos `valor` (carteira inteira, em centavos).

    dividendo_mes: pelo que cada cota pagou. recebido_mes: pelo que caiu na conta de verdade."""
    banco.criar_tabelas(con)
    hoje = str(hoje)[:10]
    inicio = um_ano_antes(hoje)
    posicoes = carteira.calcular(con, ate=hoje)
    faltam: list[str] = []
    dividendo = _dividendos(con, posicoes, inicio, hoje, faltam)
    recebido = _recebido(con, posicoes, inicio, hoje)
    if recebido is None and any(p.tipo in TIPOS_QUE_PAGAM for p in posicoes):
        faltam.append("Recebido: nenhum provento lançado; o crescimento não inclui os dividendos.")
    total, parte_dividendo, parte_preco = _crescimento(con, posicoes, inicio, hoje, faltam)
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
