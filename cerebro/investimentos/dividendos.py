"""Dividendos: o que já entrou (proventos lançados) e o que deve entrar (previsão).

Previsão = o que cada ativo da carteira pagou por cota num mês, x as cotas de hoje, colocado no
mesmo mês do ano seguinte. É estimativa: valor bruto e mês aproximado, porque o Yahoo informa a
data-com, não a do pagamento. Fonte: Yahoo (inv_eventos_cota); sem dividendo lá nos últimos 12
meses, usa os proventos lançados. Mês em que o ativo já tem provento lançado não ganha previsão.

Provento sem ativo conhecido entra nos totais e fica fora quando há filtro por ativo ou tipo.
Provento de antes de 1990 (ano digitado errado) aparece em 1990.
Valores em centavos. Filtro vazio ou None = sem filtro.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from cerebro.financas.banco import somar_meses
from cerebro.investimentos import banco, carteira

DIAS_ATE_PAGAR = 60     # entre a data-com e o pagamento a pessoa pode ter vendido as cotas
DIAS_PROVENTO_ANTIGO = 45
NOTA_PREVISTO = "Estimativa, valor bruto. O mês é aproximado."


def _mes_de(hoje: date | str | None) -> str:
    return str(hoje or banco.agora())[:7]


def recebidos(con, de: str | None = None, ate: str | None = None, tipos_ativo=None,
              tickers=None) -> list[dict]:
    """Proventos lançados entre `de` e `ate` (inclusive), do mais antigo para o mais novo."""
    banco.criar_tabelas(con)
    linhas = con.execute(
        "SELECT p.data, p.ticker, p.tipo, p.valor, CASE WHEN p.ticker IS NULL THEN NULL "
        "ELSE COALESCE(a.tipo, 'Ações') END AS tipo_ativo "
        "FROM inv_proventos p LEFT JOIN inv_ativos a USING (ticker) "
        "WHERE p.data >= ? AND p.data <= ? ORDER BY p.data, p.id", (de or "", ate or "9999"))
    codigos = {t.upper() for t in tickers or []}
    return [{"data": r["data"], "ticker": r["ticker"], "tipo": r["tipo"], "tipo_ativo": r["tipo_ativo"],
             "valor": r["valor"]} for r in linhas
            if (not tipos_ativo or r["tipo_ativo"] in tipos_ativo) and (not codigos or r["ticker"] in codigos)]


def ultimo_lancado(con) -> str | None:
    """Data do último provento lançado (a tela avisa quando ela está velha)."""
    banco.criar_tabelas(con)
    return con.execute("SELECT MAX(data) FROM inv_proventos").fetchone()[0]


def provento_antigo(con, hoje: date) -> str | None:
    """Data do último provento lançado, só quando ela está velha."""
    ultimo = ultimo_lancado(con)
    return ultimo if ultimo and (hoje - date.fromisoformat(ultimo[:10])).days > DIAS_PROVENTO_ANTIGO else None


def _por_cota_lancados(con, desde: str, ate: str) -> dict[str, dict[str, float]]:
    """{ticker: {mês: centavos por cota de hoje}} a partir dos proventos lançados.

    Sem a quantidade no provento, divide pela maior posição dos 60 dias até o pagamento: quem
    vendeu depois da data-com recebe por mais cotas do que tem no dia em que o dinheiro cai."""
    pos: dict[str, carteira.Posicao] = {}
    bonus = defaultdict(list)       # desdobramento/bonificação/grupamento: (data, fator)
    for op, p in carteira.percorrer(con, pos):
        if fator := carteira.fator_da_cota(op, p):
            bonus[p.ticker].append((op["data"], fator))

    def na_cota_de_hoje(ticker: str, cotas: float, dia: str) -> float:
        for quando, fator in bonus[ticker]:
            if quando > dia:
                cotas *= fator
        return cotas

    def dia_da_quantidade(ticker: str, cotas: float, dia: str) -> str:
        """Quem anota o provento pode usar as cotas da data-com, e no meio houve um desdobramento: vale o último dia em que
        a pessoa tinha essa quantidade. Sem nenhum, o do pagamento."""
        inicio = (date.fromisoformat(dia) - timedelta(days=DIAS_ATE_PAGAR)).isoformat()
        if ticker not in pos or abs(pos[ticker].quantidade_em(dia) - cotas) < .5:
            return dia
        pontos = [(inicio, pos[ticker].quantidade_em(inicio))] + [(d, q) for d, q in pos[ticker].historico if inicio < d <= dia]
        return max((d for d, q in pontos if abs(q - cotas) < .5), default=dia)

    def maior_posicao(ticker: str, dia: str) -> float:
        if ticker not in pos:
            return 0.0
        inicio = (date.fromisoformat(dia) - timedelta(days=DIAS_ATE_PAGAR)).isoformat()
        p = pos[ticker]
        pontos = [(inicio, p.quantidade_em(inicio))] + [(d, q) for d, q in p.historico if inicio < d <= dia]
        return max(na_cota_de_hoje(ticker, q, d) for d, q in pontos)

    saida: dict = defaultdict(lambda: defaultdict(float))
    for r in con.execute("SELECT * FROM inv_proventos WHERE ticker IS NOT NULL "
                         "AND substr(data, 1, 7) BETWEEN ? AND ?", (desde, ate)):
        t = r["ticker"]
        cotas = (na_cota_de_hoje(t, r["quantidade"], dia_da_quantidade(t, r["quantidade"], r["data"])) if r["quantidade"]
                 else maior_posicao(t, r["data"]))
        if cotas > 0:               # sem saber quantas cotas pagaram, não dá para prever
            saida[t][r["data"][:7]] += r["valor"] / cotas
    return saida


def previstos(con, hoje: date | str | None = None, meses: int = 12, tipos_ativo=None,
              tickers=None) -> list[dict]:
    """Previsão do mês atual e dos seguintes (`meses` ao todo), por mês e ativo.

    Cada mês usa o mesmo mês mais recente que já terminou; além de 12 meses, repete o último ano."""
    mes_atual = _mes_de(hoje)
    desde, ate = somar_meses(mes_atual, -12), somar_meses(mes_atual, -1)
    codigos = {t.upper() for t in tickers or []}
    posicoes = [p for p in carteira.calcular(con) if (not tipos_ativo or p.tipo in tipos_ativo)
                and (not codigos or p.ticker in codigos)]
    yahoo: dict = defaultdict(lambda: defaultdict(float))
    for r in con.execute("SELECT ticker, substr(data, 1, 7) AS mes, SUM(valor) AS valor FROM inv_eventos_cota "
                         "WHERE tipo = 'dividendo' AND substr(data, 1, 7) BETWEEN ? AND ? GROUP BY 1, 2",
                         (desde, ate)):
        yahoo[r["ticker"]][r["mes"]] = 100 * r["valor"]
    lancados = _por_cota_lancados(con, desde, ate)
    ja_lancado = {tuple(r) for r in con.execute(
        "SELECT DISTINCT substr(data, 1, 7), ticker FROM inv_proventos WHERE substr(data, 1, 7) >= ?",
        (mes_atual,))}
    saida = []
    for n in range(meses):
        mes, base = somar_meses(mes_atual, n), somar_meses(desde, n % 12)
        for p in sorted(posicoes, key=lambda p: p.ticker):
            fonte, por_cota = ("yahoo", yahoo) if p.ticker in yahoo else ("lancados", lancados)
            valor = round(por_cota[p.ticker][base] * p.quantidade)
            if valor > 0 and (mes, p.ticker) not in ja_lancado:
                saida.append({"mes": mes, "ticker": p.ticker, "tipo_ativo": p.tipo, "valor": valor,
                              "fonte": fonte})
    return saida


def por_mes(con, ano: int | None = None, hoje: date | str | None = None, tipos_ativo=None,
            tickers=None) -> list[dict]:
    """Recebido e previsto mês a mês, com zero nos meses vazios. Com `ano`, de janeiro a dezembro;
    sem ele, do primeiro provento recebido até o fim da previsão de 12 meses."""
    mes_atual = _mes_de(hoje)
    recebido: dict = defaultdict(int)
    for r in recebidos(con, tipos_ativo=tipos_ativo, tickers=tickers):
        recebido[max(r["data"], banco.DATA_MINIMA)[:7]] += r["valor"]
    if ano is None:
        inicio, fim = min([mes_atual, *recebido]), max([somar_meses(mes_atual, 11), *recebido])
    else:
        inicio, fim = f"{int(ano):04d}-01", f"{int(ano):04d}-12"
    ate_o_fim = 12 * (int(fim[:4]) - int(mes_atual[:4])) + int(fim[5:7]) - int(mes_atual[5:7]) + 1
    previsto: dict = defaultdict(int)
    for p in previstos(con, hoje, 12 if ano is None else max(ate_o_fim, 0), tipos_ativo, tickers):
        previsto[p["mes"]] += p["valor"]
    saida, mes = [], inicio
    while mes <= fim:
        saida.append({"mes": mes, "recebido": recebido[mes], "previsto": previsto[mes]})
        mes = somar_meses(mes, 1)
    return saida


def ano(con, ano: int, hoje: date | str | None = None, tipos_ativo=None, tickers=None) -> dict:
    """Total do ano: o que entrou + o previsto do mês atual até dezembro."""
    meses = por_mes(con, ano, hoje, tipos_ativo, tickers)
    recebido, previsto = sum(m["recebido"] for m in meses), sum(m["previsto"] for m in meses)
    return {"recebido": recebido, "previsto": previsto, "total": recebido + previsto}


# ---------------------------------------------------------------- resumos
def do_ano(con, ano: int | None, hoje: date | str | None = None, tipos_ativo=None, tickers=None) -> dict:
    """{"recebidos", "previstos"}: os itens que somam `ano` (ou, com None, tudo o que `por_mes` cobre)."""
    if ano is None:
        return {"recebidos": recebidos(con, tipos_ativo=tipos_ativo, tickers=tickers),
                "previstos": previstos(con, hoje, 12, tipos_ativo, tickers)}
    mes_atual = _mes_de(hoje)
    ate_dezembro = 12 * (ano - int(mes_atual[:4])) + 13 - int(mes_atual[5:7])
    primeiro_dia = f"{ano:04d}-01-01"
    return {"recebidos": recebidos(con, primeiro_dia if primeiro_dia > banco.DATA_MINIMA else None, f"{ano:04d}-12-31", tipos_ativo, tickers),
            "previstos": [p for p in previstos(con, hoje, max(ate_dezembro, 0), tipos_ativo, tickers)
                          if p["mes"][:4] == f"{ano:04d}"]}


def por_ativo(recebidos: list[dict], previstos: list[dict] = ()) -> list[dict]:
    """Soma por ativo, do maior total ao menor; os sem ativo conhecido (ticker None) ficam por último."""
    somas: dict = {}
    for chave, itens in (("recebido", recebidos), ("previsto", previstos)):
        for i in itens:
            s = somas.setdefault(i["ticker"], {"ticker": i["ticker"], "tipo_ativo": i["tipo_ativo"], "recebido": 0,
                                               "previsto": 0, "total": 0})
            s[chave] += i["valor"]
            s["total"] += i["valor"]
    return sorted(somas.values(), key=lambda s: (s["ticker"] is None, -s["total"], s["ticker"] or ""))


def por_tipo(recebidos: list[dict]) -> list[dict]:
    """Soma por tipo de provento (a previsão não sabe o tipo), do maior ao menor."""
    somas: dict = {}
    for i in recebidos:
        s = somas.setdefault(i["tipo"], {"tipo": i["tipo"], "valor": 0, "qtd": 0})
        s["valor"] += i["valor"]
        s["qtd"] += 1
    return sorted(somas.values(), key=lambda s: (-s["valor"], s["tipo"]))


def somar(linhas: list[dict]) -> dict:
    return {k: sum(x[k] for x in linhas) for k in ("recebido", "previsto", "total")}


def por_ano(con, hoje: date | str | None = None, tipos_ativo=None, tickers=None) -> list[dict]:
    """Recebido e previsto por ano, do primeiro provento até o ano que vem. Vazio se não há nada."""
    este = int(_mes_de(hoje)[:4])
    lancados = [int(max(r["data"], banco.DATA_MINIMA)[:4]) for r in recebidos(con, tipos_ativo=tipos_ativo, tickers=tickers)]
    saida = [{"ano": str(a), **ano(con, a, hoje, tipos_ativo, tickers)}
             for a in range(min([este, *lancados]), max([este + 1, *lancados]) + 1)]
    return saida if any(x["total"] for x in saida) else []
