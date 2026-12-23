"""Contas da carteira: posição por ativo com preço médio, lucro realizado e proventos.

Preço médio (PM), do jeito da Receita Federal:
- compra: custo += valor + taxas; quantidade += qtd; PM = custo / quantidade;
- venda: NÃO muda o PM. Lucro realizado = (valor da venda - taxas) - qtd x PM;
  o custo baixa na proporção vendida;
- se a quantidade zera, o PM zera (a próxima compra começa do zero).
No mesmo dia, as compras entram antes das vendas.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterator

from cerebro.investimentos import banco


ORDEM = "ORDER BY data, CASE operacao WHEN 'compra' THEN 0 ELSE 1 END, id"


@dataclass
class Posicao:
    ticker: str
    nome: str | None = None
    tipo: str = "Ações"
    quantidade: float = 0.0
    custo: int = 0                 # centavos: quanto custou o que ainda está na carteira
    lucro_realizado: int = 0       # centavos
    cotacao: int | None = None     # centavos por unidade
    data_cotacao: str | None = None
    erro_cotacao: str | None = None
    historico: list = field(default_factory=list, repr=False)   # (data, quantidade depois)

    @property
    def preco_medio(self) -> float:
        """Em centavos (pode ter fração)."""
        return self.custo / self.quantidade if self.quantidade > 0 else 0.0

    @property
    def valor_atual(self) -> int:
        """A preço de mercado; sem cotação, vale o custo (não inventa lucro)."""
        if self.cotacao is None:
            return self.custo
        return round(self.quantidade * self.cotacao)

    @property
    def resultado(self) -> int:
        return self.valor_atual - self.custo

    @property
    def resultado_pct(self) -> float | None:
        return 100 * self.resultado / self.custo if self.custo else None

    def quantidade_em(self, dia: str) -> float:
        """Quantidade que havia no fim do dia `dia` (ISO)."""
        q = 0.0
        for d, qtd in self.historico:
            if d > dia:
                break
            q = qtd
        return q


def _aplicar(p: Posicao, op) -> None:
    qtd = float(op["quantidade"])
    if op["operacao"] == "compra":
        p.custo += int(op["valor"]) + int(op["taxas"] or 0)
        p.quantidade += qtd
    else:
        vendida = min(qtd, p.quantidade) if p.quantidade > 0 else 0.0
        custo_baixa = round(p.preco_medio * vendida)
        p.lucro_realizado += int(op["valor"]) - int(op["taxas"] or 0) - custo_baixa
        p.custo -= custo_baixa
        p.quantidade -= vendida
        if p.quantidade <= 1e-9:
            p.quantidade, p.custo = 0.0, 0
    p.quantidade = round(p.quantidade, 8)
    p.historico.append((op["data"], p.quantidade))


def venda_que_depende(con, id_: int) -> sqlite3.Row | None:
    """A primeira venda que ficaria sem cotas se a operação `id_` fosse apagada. A que já estava descoberta não conta."""
    banco.criar_tabelas(con)
    ops = con.execute(f"SELECT * FROM inv_operacoes WHERE ticker = (SELECT ticker FROM inv_operacoes WHERE id = ?) {ORDEM}",
                      (id_,)).fetchall()

    def descobertas(lista) -> list[sqlite3.Row]:
        p, faltam = Posicao(""), []
        for op in lista:
            if op["operacao"] == "venda" and float(op["quantidade"]) > p.quantidade + 1e-6:
                faltam.append(op)
            _aplicar(p, op)
        return faltam
    antes = {op["id"] for op in descobertas(ops)}
    return next((op for op in descobertas([o for o in ops if o["id"] != id_]) if op["id"] not in antes), None)


def percorrer(con, pos: dict[str, Posicao], ate: str | None = None) -> Iterator[tuple[sqlite3.Row, Posicao]]:
    """Aplica as operações (até o dia `ate`), na ordem, sobre `pos` e entrega (operação, posição logo depois dela).
    É a única conta de cotas e custo: a carteira e a evolução passam por aqui."""
    banco.criar_tabelas(con)
    ativos = {r["ticker"]: r for r in con.execute("SELECT * FROM inv_ativos")}
    for op in con.execute(f"SELECT * FROM inv_operacoes WHERE data <= ? {ORDEM}", (ate or "9999-99",)):
        t = op["ticker"]
        if t not in pos:
            a = ativos.get(t)
            pos[t] = Posicao(t, a["nome"] if a else None, a["tipo"] if a else "Ações")
        _aplicar(pos[t], op)
        yield op, pos[t]


def calcular(con, incluir_zeradas: bool = False, ate: str | None = None) -> list[Posicao]:
    """Todas as posições (ordenadas da maior para a menor em valor atual).

    `ate`: um dia que já passou (AAAA-MM-DD) devolve a carteira como estava no fim dele. De hoje em diante, a de hoje."""
    if ate and ate < _hoje().isoformat():
        lista = _posicoes_em(con, ate)
        return sorted((p for p in lista if incluir_zeradas or p.quantidade > 0), key=lambda p: (-p.valor_atual, p.ticker))
    pos: dict[str, Posicao] = {}
    for _ in percorrer(con, pos):
        pass
    cot = {r["ticker"]: r for r in con.execute("SELECT * FROM inv_cotacoes")}
    # com MAX(), o SQLite traz o fechamento da própria linha da data mais nova
    fechamentos = {r["ticker"]: r for r in con.execute(
        "SELECT ticker, MAX(data) AS data, fechamento FROM inv_precos_dia GROUP BY ticker")}
    for p in pos.values():
        c, f = cot.get(p.ticker), fechamentos.get(p.ticker)
        if c is not None and c["preco"]:
            p.cotacao, p.data_cotacao, p.erro_cotacao = c["preco"], c["data"], c["erro"]
        # o histórico pode estar mais em dia que a cotação guardada (renda fixa só tem valor manual)
        if f is not None and p.tipo != "Renda fixa" and f["data"] > (p.data_cotacao or ""):
            p.cotacao, p.data_cotacao, p.erro_cotacao = round(f["fechamento"] * 100), f["data"], None
    lista = [p for p in pos.values() if incluir_zeradas or p.quantidade > 0]
    return sorted(lista, key=lambda p: (-p.valor_atual, p.ticker))


def _posicoes_em(con, dia: str) -> list[Posicao]:
    """Posições no fim de um dia que já passou, com o mesmo preço que a evolução usa nesse dia: o último conhecido
    até ele; antes do primeiro, o preço pago (aí `data_cotacao` fica vazia); sem preço nenhum, o custo."""
    pos: dict[str, Posicao] = {}
    pago: dict[str, int] = {}
    for op, p in percorrer(con, pos, dia):
        if op["preco"]:
            pago[p.ticker] = op["preco"]
    ultimo = {r[0]: r[1] for r in con.execute("SELECT ticker, MAX(data) FROM inv_precos_dia GROUP BY ticker")}
    no_dia = {r["ticker"]: r for r in con.execute(
        "SELECT ticker, MAX(data) AS data, fechamento * 100 AS preco FROM inv_precos_dia WHERE data <= ? GROUP BY ticker", (dia,))}
    # a cotação guardada só conta quando é mais nova que todo o histórico
    guardada = {r["ticker"]: r for r in con.execute(
        "SELECT ticker, data, preco FROM inv_cotacoes WHERE preco > 0 AND data IS NOT NULL") if r["data"] > ultimo.get(r["ticker"], "")}
    for p in pos.values():
        c = guardada.get(p.ticker)
        r = c if c is not None and c["data"] <= dia else no_dia.get(p.ticker)
        if r is not None:
            p.cotacao, p.data_cotacao = r["preco"], r["data"]
        elif p.tipo != "Renda fixa" and (c is not None or p.ticker in ultimo):
            p.cotacao = pago.get(p.ticker)
    return list(pos.values())


def totais(posicoes: list[Posicao]) -> dict:
    abertas = [p for p in posicoes if p.quantidade > 0]
    investido = sum(p.custo for p in abertas)
    valor = sum(p.valor_atual for p in abertas)
    return {"investido": investido, "valor_atual": valor, "resultado": valor - investido,
            "resultado_pct": 100 * (valor - investido) / investido if investido else None,
            "lucro_realizado": sum(p.lucro_realizado for p in posicoes)}


def alocacao(posicoes: list[Posicao]) -> list[dict]:
    """Valor atual por tipo de ativo, na ordem fixa dos tipos."""
    total = sum(p.valor_atual for p in posicoes if p.quantidade > 0) or 1
    saida = []
    for tipo in banco.TIPOS_ATIVO:
        v = sum(p.valor_atual for p in posicoes if p.quantidade > 0 and p.tipo == tipo)
        if v:
            saida.append({"tipo": tipo, "valor": v, "pct": 100 * v / total})
    return saida


def participacao(posicoes: list[Posicao]) -> dict[str, float]:
    """{ticker: quanto ele pesa, em %, no valor atual das posições dadas}."""
    total = sum(p.valor_atual for p in posicoes) or 1
    return {p.ticker: 100 * p.valor_atual / total for p in posicoes}


def total_da_operacao(op) -> int:
    """Dinheiro que saiu na compra (com taxas) ou que entrou na venda (já sem elas)."""
    taxas = int(op["taxas"] or 0)
    return op["valor"] + taxas if op["operacao"] == "compra" else op["valor"] - taxas


# ---------------------------------------------------------------- desdobramentos
DIAS_ANTES = 10         # a cota nova pode ter sido lançada um pouco antes da data que o Yahoo informa
DIAS_JUNTAS = 45        # cotas que entraram em partes (uma por corretora) contam somadas até aqui


def desdobramentos_pendentes(con, todos: bool = False) -> list[dict]:
    """Desdobramentos e bonificações que o Yahoo mostra e a pessoa não lançou, em ativos que ela ainda tem.

    Lançar = compra a preço zero com as cotas novas; cada uma vale para um evento só.
    [{"ticker", "data", "fator" (2 = uma cota virou duas), "cotas_novas"}]. No grupamento (fator menor
    que 1) `cotas_novas` é None: ainda não há como lançar. Aviso que a pessoa dispensou não volta.
    `todos` inclui os dispensados e os de ativos que já saíram da carteira (para quem compara com o passado)."""
    pos: dict[str, Posicao] = {}
    gratis: dict[str, list] = {}
    for op, p in percorrer(con, pos):
        if op["operacao"] == "compra" and op["valor"] == 0:
            gratis.setdefault(p.ticker, []).append((op["data"], float(op["quantidade"])))
    dispensados = set() if todos else {tuple(r) for r in con.execute("SELECT ticker, data FROM inv_avisos_dispensados")}
    saida = []
    for r in con.execute("SELECT ticker, data, valor FROM inv_eventos_cota WHERE tipo = 'desdobramento' "
                         "ORDER BY data, ticker"):
        p, fator = pos.get(r["ticker"]), r["valor"]
        if p is None or (p.quantidade <= 0 and not todos) or fator == 1:
            continue
        dia = date.fromisoformat(r["data"])
        vespera, inicio, fim = ((dia + timedelta(days=n)).isoformat() for n in (-1, -DIAS_ANTES, DIAS_JUNTAS))
        livres = [g for g in gratis.get(p.ticker, []) if g[0] >= inicio]
        antes = p.quantidade_em(vespera) - sum(q for d, q in livres if d <= vespera)
        esperado = antes * (fator - 1)
        evento = {"ticker": p.ticker, "data": r["data"], "fator": fator, "cotas_novas": None}
        if fator < 1:
            if antes > 0 and (p.ticker, r["data"]) not in dispensados:
                saida.append(evento)
            continue
        if int(esperado + 1e-6) < 1:        # não tinha cotas no dia, ou só daria uma fração
            continue

        def serve(q: float) -> bool:        # a sobra de cota vira dinheiro, por isso a folga
            return abs(q - esperado) < max(1, .02 * esperado)

        juntas = [g for g in livres if g[0] <= fim]
        usadas = next(([g] for g in livres if serve(g[1])), None) or (juntas if serve(sum(q for _, q in juntas)) else [])
        for g in usadas:
            gratis[p.ticker].remove(g)
        if not usadas and (p.ticker, r["data"]) not in dispensados:
            saida.append({**evento, "cotas_novas": int(esperado + 1e-6)})
    return saida


# ---------------------------------------------------------------- proventos
def _hoje() -> date:
    from datetime import datetime
    return datetime.now(banco.FUSO).date()


def inicio_12m(hoje: date | None = None) -> str:
    """Primeiro dia da janela de 12 meses: dia 1 do mês de 11 meses atrás."""
    hoje = hoje or _hoje()
    return _meses_atras(hoje, 12)[0] + "-01"


def proventos_12m(con, hoje: date | None = None) -> int:
    """Soma dos 12 meses do calendário até hoje (o mês atual e os 11 anteriores),
    a mesma janela do gráfico de proventos por mês."""
    banco.criar_tabelas(con)
    hoje = hoje or _hoje()
    r = con.execute("SELECT COALESCE(SUM(valor), 0) FROM inv_proventos WHERE data >= ? AND data <= ?",
                    (inicio_12m(hoje), hoje.isoformat())).fetchone()
    return int(r[0])


def _meses_atras(hoje: date, n: int) -> list[str]:
    a, m = hoje.year, hoje.month
    saida = []
    for _ in range(n):
        saida.append(f"{a:04d}-{m:02d}")
        m -= 1
        if m == 0:
            a, m = a - 1, 12
    return list(reversed(saida))


def proventos_por_mes(con, meses: int = 12, hoje: date | None = None) -> list[dict]:
    """Últimos `meses` meses (inclui o atual), com zero nos meses sem provento."""
    banco.criar_tabelas(con)
    hoje = hoje or _hoje()
    lista = _meses_atras(hoje, meses)
    somas = {r[0]: int(r[1]) for r in con.execute(
        "SELECT substr(data, 1, 7), SUM(valor) FROM inv_proventos WHERE substr(data, 1, 7) >= ? "
        "GROUP BY 1", (lista[0],))}
    return [{"mes": m, "valor": somas.get(m, 0)} for m in lista]


def proventos_por_ano(con) -> list[dict]:
    banco.criar_tabelas(con)
    return [{"ano": r[0], "valor": int(r[1]), "qtd": r[2]} for r in con.execute(
        "SELECT substr(data, 1, 4), SUM(valor), COUNT(*) FROM inv_proventos GROUP BY 1 ORDER BY 1 DESC")]


def proventos_por_ativo(con) -> list[dict]:
    banco.criar_tabelas(con)
    return [{"ticker": r[0], "valor": int(r[1]), "qtd": r[2]} for r in con.execute(
        "SELECT ticker, SUM(valor), COUNT(*) FROM inv_proventos GROUP BY ticker ORDER BY 2 DESC")]


def proventos_do_mes(con, hoje: date | None = None) -> int:
    banco.criar_tabelas(con)
    hoje = hoje or _hoje()
    r = con.execute("SELECT COALESCE(SUM(valor), 0) FROM inv_proventos WHERE substr(data, 1, 7) = ?",
                    (hoje.strftime("%Y-%m"),)).fetchone()
    return int(r[0])
