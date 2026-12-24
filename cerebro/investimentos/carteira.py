"""Contas da carteira: posição por ativo com preço médio, lucro realizado e proventos.

Preço médio (PM), do jeito da Receita Federal:
- compra: custo += valor + taxas; quantidade += qtd; PM = custo / quantidade;
- venda: NÃO muda o PM. Lucro realizado = (valor da venda - taxas) - qtd x PM;
  o custo baixa na proporção vendida;
- se a quantidade zera, o PM zera (a próxima compra começa do zero).
No mesmo dia, as compras entram antes das vendas.

Desdobramento, bonificação e grupamento já conferidos (inv_desdobramentos) entram no começo do dia, sobre as cotas da
véspera: em cada corretora a quantidade é multiplicada pelo fator e arredondada para baixo; o custo não muda.
"""

from __future__ import annotations

import heapq
import math
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable, Iterator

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
    ajustes: list = field(default_factory=list, repr=False)     # (data, fator) dos desdobramentos automáticos
    por_corretora: dict = field(default_factory=dict, repr=False)
    pago: int | None = None        # centavos: último preço de compra ou venda, na cota de hoje
    descoberta: str = ""           # dia da última venda maior do que a posição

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
    if op["operacao"] == "ajuste":
        _mudar_cotas(p, op["data"], op["fator"])
        return
    qtd, corretora = float(op["quantidade"]), op["corretora"]
    p.pago = op["preco"] or p.pago
    if op["operacao"] == "compra":
        p.custo += int(op["valor"]) + int(op["taxas"] or 0)
        p.quantidade += qtd
        p.por_corretora[corretora] = p.por_corretora.get(corretora, 0.0) + qtd
    else:
        if qtd > p.quantidade + 1e-6:
            p.descoberta = op["data"]
        vendida = min(qtd, p.quantidade) if p.quantidade > 0 else 0.0
        custo_baixa = round(p.preco_medio * vendida)
        p.lucro_realizado += int(op["valor"]) - int(op["taxas"] or 0) - custo_baixa
        p.custo -= custo_baixa
        p.quantidade -= vendida
        p.por_corretora[corretora] = p.por_corretora.get(corretora, 0.0) - vendida
        if p.quantidade <= 1e-9:
            p.quantidade, p.custo, p.por_corretora = 0.0, 0, {}
    p.quantidade = round(p.quantidade, 8)
    p.historico.append((op["data"], p.quantidade))


def _mudar_cotas(p: Posicao, dia: str, fator: float) -> None:
    """Desdobramento, bonificação ou grupamento. A fração de cada corretora vira dinheiro depois: sai da quantidade."""
    if min(p.por_corretora.values(), default=0) < -1e-6:        # venda sem dizer a corretora: não dá para separar
        p.por_corretora = {None: p.quantidade}
    p.por_corretora = {c: float(math.floor(q * fator + 1e-6)) for c, q in p.por_corretora.items()}
    p.quantidade = sum(p.por_corretora.values())
    if p.quantidade == 0:
        p.custo = 0
    if p.pago:
        p.pago = round(p.pago / fator)
    p.historico.append((dia, p.quantidade))
    p.ajustes.append((dia, fator))


def _na_cota_do_dia(preco: float, dia_preco: str, p: Posicao) -> float:
    """Preço de antes de um desdobramento automático não vale para a quantidade nova."""
    for dia, fator in p.ajustes:
        if dia > dia_preco:
            preco /= fator
    return preco


def fator_da_cota(op, p: Posicao) -> float | None:
    """Por quanto cada cota foi multiplicada nesta operação sem dinheiro (automática ou lançada como compra a preço
    zero). None nas outras. `p` é a posição logo depois dela."""
    if op["operacao"] == "ajuste":
        return op["fator"]
    antes = p.historico[-2][1] if len(p.historico) > 1 else 0.0
    return p.quantidade / antes if op["operacao"] == "compra" and op["valor"] == 0 and antes > 0 else None


def _em_ordem(ops: Iterable, ajustes: list[dict]) -> Iterator:
    """Operações e desdobramentos por data; no mesmo dia, o desdobramento vem antes."""
    return heapq.merge(ajustes, ops, key=lambda x: x["data"])


def _ops_do_ativo(con, ticker: str) -> list[sqlite3.Row]:
    """Com o fechamento do dia de cada uma (na cota da época), quando ele é conhecido."""
    return con.execute("SELECT o.*, d.fechamento FROM (SELECT * FROM inv_operacoes WHERE ticker = ?) o "
                       f"LEFT JOIN inv_precos_dia d ON d.ticker = o.ticker AND d.data = o.data {ORDEM}", (ticker,)).fetchall()


def _descobertas(ops: list, eventos: list[dict]) -> list:
    """Vendas maiores do que a posição na hora."""
    p, faltam = Posicao(""), []
    for op in _em_ordem(ops, _automaticos_do_ativo(ops, eventos)):
        if op["operacao"] == "venda" and float(op["quantidade"]) > p.quantidade + 1e-6:
            faltam.append(op)
        _aplicar(p, op)
    return faltam


def _primeira_nova(antes: list, depois: list):
    ja_estavam = {op["id"] for op in antes}
    return next((op for op in depois if op["id"] not in ja_estavam), None)


def venda_que_depende(con, id_: int) -> sqlite3.Row | None:
    """A primeira venda que ficaria sem cotas se a operação `id_` fosse apagada. A que já estava descoberta não conta."""
    banco.criar_tabelas(con)
    r = con.execute("SELECT ticker FROM inv_operacoes WHERE id = ?", (id_,)).fetchone()
    if r is None:
        return None
    ops, eventos = _ops_do_ativo(con, r["ticker"]), _eventos(con, r["ticker"]).get(r["ticker"], [])
    return _primeira_nova(_descobertas(ops, eventos), _descobertas([o for o in ops if o["id"] != id_], eventos))


def _com_a_mudanca(eventos: list[dict], dia: str, campos: dict) -> list[dict]:
    """Os eventos como ficariam se o de `dia` tivesse estes campos."""
    return sorted(({**e, **campos} if dia in e["datas"] else e for e in eventos), key=lambda e: e["data"])


def venda_que_depende_do_evento(con, ticker: str, dia: str, campos: dict) -> sqlite3.Row | None:
    """A primeira venda que ficaria sem cotas se o evento de `dia` mudasse para `campos` (lançado, desfeito...)."""
    ops, eventos = _ops_do_ativo(con, ticker), _eventos(con, ticker).get(ticker, [])
    return _primeira_nova(_descobertas(ops, eventos), _descobertas(ops, _com_a_mudanca(eventos, dia, campos)))


def simular(con, ticker: str, dia: str, campos: dict) -> tuple[dict | None, float]:
    """O evento de `dia` conferido como se tivesse estes campos, e com quantas cotas a carteira ficaria hoje."""
    ops, eventos = _ops_do_ativo(con, ticker), _com_a_mudanca(_eventos(con, ticker).get(ticker, []), dia, campos)
    evento = next((e for e in _conferir_lancados(ops, eventos) if dia in e["datas"]), None)
    return evento, _cotas_no_fim(ops, eventos)


def dispensados(con) -> list[dict]:
    """Eventos que ninguém lançou e cujo aviso a pessoa dispensou."""
    return [e for t, eventos in _eventos(con).items() if any(e["dispensado"] for e in eventos)
            for e in _conferir_lancados(_ops_do_ativo(con, t), eventos)
            if e["dispensado"] and e["id"] is None and e["lancamento"] != "pessoa"]


def maior_venda(con, data: str, ticker: str, ate: float, corretora: str | None) -> float:
    """Quantas cotas dá para vender em `data` (no máximo `ate`) sem faltar para as vendas já lançadas depois."""
    ops, eventos = _ops_do_ativo(con, ticker), _eventos(con, ticker).get(ticker, [])
    antes = _descobertas(ops, eventos)

    def cabe(q: float) -> bool:
        nova = {"id": None, "data": data, "operacao": "venda", "quantidade": q, "preco": 0, "valor": 0, "taxas": 0, "corretora": corretora,
                "origem": "site", "fechamento": None}
        depois = [o for o in ops if o["data"] > data]
        return _primeira_nova(antes, _descobertas([*ops[:len(ops) - len(depois)], nova, *depois], eventos)) is None
    if cabe(ate):
        return ate
    menor, maior = 0, math.ceil(ate)            # `menor` cabe, `maior` não
    while maior - menor > 1:
        meio = (menor + maior) // 2
        menor, maior = (meio, maior) if cabe(meio) else (menor, meio)
    return menor


def percorrer(con, pos: dict[str, Posicao], ate: str | None = None) -> Iterator[tuple[sqlite3.Row | dict, Posicao]]:
    """Aplica as operações e os desdobramentos automáticos (até o dia `ate`), na ordem, sobre `pos` e entrega (operação,
    posição logo depois dela). É a única conta de cotas e custo: a carteira e a evolução passam por aqui.

    O desdobramento vem como uma operação "ajuste", sem dinheiro (campos em `_automaticos_do_ativo`)."""
    banco.criar_tabelas(con)
    ativos = {r["ticker"]: r for r in con.execute("SELECT * FROM inv_ativos")}
    ate = ate or "9999-99"
    ajustes = [a for a in _automaticos(con) if a["data"] <= ate]
    for op in _em_ordem(con.execute(f"SELECT * FROM inv_operacoes WHERE data <= ? {ORDEM}", (ate,)), ajustes):
        t = op["ticker"]
        if t not in pos:
            a = ativos.get(t)
            pos[t] = Posicao(t, a["nome"] if a else None, a["tipo"] if a else "Ações")
        p = pos[t]
        if op["operacao"] == "ajuste":
            op = {**op, "antes": p.quantidade, "pm_antes": p.preco_medio, "a_parte": len(p.por_corretora) > 1 and None in p.por_corretora}
            _aplicar(p, op)
            op |= {"quantidade": p.quantidade - op["antes"], "depois": p.quantidade, "pm_depois": p.preco_medio,
                   "fracao": max(0.0, op["antes"] * op["fator"] - p.quantidade)}
        else:
            _aplicar(p, op)
        yield op, p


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
        if p.cotacao is not None and p.data_cotacao:
            p.cotacao = round(_na_cota_do_dia(p.cotacao, p.data_cotacao, p))
    lista = [p for p in pos.values() if incluir_zeradas or p.quantidade > 0]
    return sorted(lista, key=lambda p: (-p.valor_atual, p.ticker))


def _posicoes_em(con, dia: str) -> list[Posicao]:
    """Posições no fim de um dia que já passou, com o mesmo preço que a evolução usa nesse dia: o último conhecido
    até ele; antes do primeiro, o preço pago (aí `data_cotacao` fica vazia); sem preço nenhum, o custo."""
    pos: dict[str, Posicao] = {}
    for _ in percorrer(con, pos, dia):
        pass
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
            p.cotacao, p.data_cotacao = _na_cota_do_dia(r["preco"], r["data"], p), r["data"]
        elif p.tipo != "Renda fixa" and (c is not None or p.ticker in ultimo):
            p.cotacao = p.pago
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


NOMES_ESPECIE = {"desdobramento": "Desdobramento", "bonificacao": "Bonificação", "grupamento": "Grupamento"}
DIAS_PERTO = 10         # o Yahoo muda a data ou repete o evento: mesmo fator até aqui é o mesmo evento
FOLGA_FATOR = 0.004     # o Yahoo arredonda (1,0333); 2% e 3% continuam diferentes
NAO_CONFERIDO = "O site confere todo dia às 20h e, se der certo, lança sozinho."
FOLGA_DIA = 0.05        # quanto o preço pago pode se afastar do fechamento do mesmo dia
MINIMO_ENTRE_COTAS = 0.03   # diferença mínima até o preço da cota nova: menos que isso cabe na variação de um dia
MUITO_ABAIXO = 0.8      # compra por menos que isto do preço de mercado não é um negócio comum
PARTE_DO_EVENTO = 0.2   # cotas sem custo que passam disto do esperado devem ser parte dele; menos, são outra coisa
PARCIAL = "Já há cotas sem custo lançadas perto dessa data, mas em quantidade diferente da esperada."
COM_CUSTO = ("Perto dessa data há uma compra que pode ser destas mesmas cotas, lançada com preço. Se for, a quantidade já está "
             "certa: dispense este aviso.")
VENDA_NO_LUGAR = ("Perto dessa data há uma venda, por um preço muito baixo, das cotas que sumiriam. Se foi assim que você lançou o "
                  "grupamento, a quantidade já está certa: dispense este aviso.")
CORRIGIDAS = "Pelo preço, há operações antigas que já parecem estar na quantidade nova. Se a quantidade está certa, dispense este aviso."
SEM_PRECO = "Falta o preço da época de alguma operação antiga, e sem ele não dá para saber se ela já está na quantidade nova."
PRECO_DUVIDOSO = "Pelo preço de alguma operação antiga, não dá para ter certeza se ela já está na quantidade nova."


def _mais_dias(dia: str, n: int) -> str:
    return (date.fromisoformat(dia) + timedelta(days=n)).isoformat()


def dias_entre(a: str, b: str) -> int:
    return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)


def mesmo_fator(a: float, b: float) -> bool:
    return abs(math.log(a / b)) < FOLGA_FATOR


def _eventos(con, ticker: str | None = None) -> dict[str, list[dict]]:
    """{ticker: eventos por data}: os que o site já conferiu e os que só o Yahoo mostra, sem os repetidos."""
    filtro, args = (" AND ticker = ?", (ticker,)) if ticker else ("", ())
    saida: dict[str, list[dict]] = {}
    motivos: dict[tuple[str, str], str] = {}
    for r in con.execute(f"SELECT * FROM inv_desdobramentos WHERE 1 = 1{filtro} ORDER BY data", args):
        if r["situacao"] == "pendente":
            motivos[r["ticker"], r["data_yahoo"]] = r["motivo"]
            continue
        saida.setdefault(r["ticker"], []).append({
            **dict(r), "datas": {r["data"], r["data_yahoo"]}, "lancado": r["situacao"] == "lancado", "dispensado": False, "motivo": None})
    for r in con.execute("SELECT ticker, data, valor FROM inv_eventos_cota WHERE tipo = 'desdobramento' AND valor > 0 "
                         f"AND valor <> 1{filtro} ORDER BY data", args):
        lista = saida.setdefault(r["ticker"], [])
        igual = next((e for e in lista if r["data"] in e["datas"]), None) or next(
            (e for e in lista if mesmo_fator(e["fator"], r["valor"])
             and any(dias_entre(d, r["data"]) <= DIAS_PERTO for d in e["datas"])), None)
        if igual:
            igual["datas"].add(r["data"])
        else:
            lista.append({"id": None, "ticker": r["ticker"], "data": r["data"], "datas": {r["data"]}, "fator": r["valor"],
                          "situacao": "pendente", "lancado": False, "dispensado": False, "motivo": None, "confirmado_ate": None})
    dispensados = {tuple(r) for r in con.execute("SELECT ticker, data FROM inv_avisos_dispensados")}
    for t, lista in saida.items():
        lista.sort(key=lambda e: e["data"])
        for e in lista:
            e["dispensado"] = any((t, d) in dispensados for d in e["datas"])
            e["motivo"] = next((motivos[t, d] for d in sorted(e["datas"]) if (t, d) in motivos), None)
    return saida


def _pelo_preco_das_compras(ops: list, e: dict) -> str | None:
    """Por que não dá para ter certeza de que as operações de antes do evento estão na quantidade da época.

    Está certo o que veio do arquivo da B3 ou foi lançado antes do evento. No resto, o preço lançado precisa bater com o
    fechamento da época, e não com o da cota nova. Numa bonificação pequena os dois quase se confundem: fica a dúvida."""
    salto, motivo = math.log(e["fator"]), None
    for op in ops:
        if op["preco"] <= 0 or op["origem"] == "b3" or op["criado_em"][:10] < min(e["datas"]):
            continue
        if not op["fechamento"]:
            motivo = motivo or SEM_PRECO
            continue
        distancia = math.log(100 * op["fechamento"] / op["preco"])
        antiga, nova = abs(distancia), abs(distancia - salto)
        if nova <= FOLGA_DIA and nova <= antiga / 2:
            return CORRIGIDAS
        if antiga > FOLGA_DIA or antiga > nova / 2 or nova < MINIMO_ENTRE_COTAS:
            motivo = PRECO_DUVIDOSO
    return motivo


def _pode_ser_bonus(op, no_lugar: bool) -> bool:
    """Compra com custo que pode ser a própria cota nova. `no_lugar`: a quantidade é a que o evento daria."""
    if op["origem"] == "b3" and op["preco"] > 0:        # negócio de verdade
        return False
    if op["preco"] <= 1 or not op["fechamento"]:
        return no_lugar or op["preco"] <= 1
    distancia = math.log(op["preco"] / (100 * op["fechamento"]))
    return distancia < math.log(MUITO_ABAIXO) or (no_lugar and abs(distancia) > FOLGA_DIA)


def _conferir_lancados(ops: list, eventos: list[dict]) -> list[dict]:
    """Os eventos que mexeram na quantidade, com o que já foi feito de cada um em `lancamento`:

    - "pessoa": há compra sem custo com as cotas novas (cada compra vale para um evento só);
    - "duvida": pode já estar na quantidade (o motivo vem em `duvida`). Não se lança, e o que estava lançado fica
      suspenso (`suspenso`) até a dúvida acabar ou a pessoa confirmar;
    - "automatico": vale o lançamento do site;
    - "falta": ninguém lançou.

    Depois que a pessoa confirma, só as operações que chegarem mais tarde (`confirmado_ate`) trazem dúvida de novo.
    O que já está lançado não fica em dúvida por uma compra comum de depois do evento: se ela tem a quantidade dele, vem em
    `parecidas`, e o site pergunta se é outra coisa até a pessoa responder.
    Venda não substitui grupamento: vender cotas é comum."""
    gratis = [op for op in ops if op["operacao"] == "compra" and op["valor"] == 0]
    janela = {e["data"]: (_mais_dias(e["data"], -DIAS_ANTES), _mais_dias(e["data"], DIAS_JUNTAS)) for e in eventos}

    def mais_perto(g) -> str | None:
        """O evento a que uma compra deve pertencer, pela data."""
        return min((d for d, (de, ate) in janela.items() if de <= g["data"] <= ate),
                   key=lambda d: dias_entre(d, g["data"]), default=None)

    def serve(q: float, esperado: float) -> bool:       # a sobra de cota vira dinheiro, por isso a folga
        return abs(q - abs(esperado)) < max(1, .02 * abs(esperado))
    valem, saida = [], []
    for e in eventos:
        (inicio, fim), fator = janela[e["data"]], e["fator"]

        def vespera(fora: set) -> tuple[Posicao, list]:
            """A posição antes do evento e as operações que a formaram desde a última vez que ela zerou."""
            p, base = Posicao(""), []
            for op in _em_ordem([o for o in ops if o["data"] < e["data"] and o["id"] not in fora], [v for v in valem if v["data"] < e["data"]]):
                _aplicar(p, op)
                if p.quantidade <= 0:
                    base = []
                elif op["operacao"] != "ajuste":
                    base.append(op)
            return p, base
        novas = {o["id"] for o in ops if o["id"] is not None and o["id"] > (e["confirmado_ate"] or 0)}
        livres = [g for g in gratis if g["data"] >= inicio and g["id"] in novas]
        p, base = vespera({g["id"] for g in livres if g["data"] < e["data"]})
        antes, partes = p.quantidade, dict(p.por_corretora)
        _mudar_cotas(p, e["data"], fator)
        ganhas, esperado = p.quantidade - antes, antes * (fator - 1)
        if antes <= 0 or (fator > 1 and ganhas < 1):        # não tinha cotas no dia, ou só daria uma fração
            continue
        juntas, usadas, parecidas, duvida = [], [], [], None
        if fator > 1:
            juntas = [g for g in livres if mais_perto(g) == e["data"]]
            somadas = sum(g["quantidade"] for g in juntas)
            usadas = (next(([g] for g in livres if serve(g["quantidade"], esperado) and (g["data"] <= fim or mais_perto(g) is None)), None)
                      or (juntas if serve(somadas, esperado) else []))
            gratis = [g for g in gratis if g not in usadas]
            com_custo = [o for o in ops if o["operacao"] == "compra" and o["valor"] > 0 and o["id"] in novas and mais_perto(o) == e["data"]]
            # a que foi lançada antes da data já está dentro de `antes`
            no_lugar = {o["id"] for o in com_custo
                        if serve(o["quantidade"], (antes - o["quantidade"] * (o["data"] < e["data"])) * (fator - 1))
                        or (len(partes) > 1 and any(serve(o["quantidade"], q * (fator - 1)) for q in partes.values()))}
            digitadas = [o for o in com_custo if o["origem"] != "b3"]
            for grupo in (digitadas, [o for o in digitadas if _pode_ser_bonus(o, True)]):       # lançada em partes
                de_antes = sum(o["quantidade"] for o in grupo if o["data"] < e["data"])
                if serve(sum(o["quantidade"] for o in grupo), (antes - de_antes) * (fator - 1)):
                    no_lugar |= {o["id"] for o in grupo}
            suspeitas = [o for o in com_custo if _pode_ser_bonus(o, o["id"] in no_lugar)]
            parecidas = [o for o in digitadas if o["id"] in no_lugar or o in suspeitas]
            if any(not e["lancado"] or o["data"] < e["data"] or o["preco"] <= 1 for o in suspeitas):
                duvida = COM_CUSTO
            elif juntas and (somadas > PARTE_DO_EVENTO * esperado or (
                    len(partes) > 1 and any(serve(g["quantidade"], q * (fator - 1)) for g in juntas for q in partes.values()))):
                duvida = PARCIAL
        elif any(o["operacao"] == "venda" and o["id"] in novas and o["origem"] != "b3" and e["data"] <= o["data"] <= fim
                 and serve(o["quantidade"], esperado)
                 and (o["preco"] <= 1 or (o["fechamento"] and o["preco"] < 100 * MUITO_ABAIXO * o["fechamento"])) for o in ops):
            duvida = VENDA_NO_LUGAR
        duvida = None if usadas else duvida or _pelo_preco_das_compras([o for o in base if o["id"] in novas], e)
        lancamento = "pessoa" if usadas else "duvida" if duvida else "automatico" if e["lancado"] else "falta"
        if lancamento != "pessoa" and any(g["data"] < e["data"] for g in juntas):     # cotas à parte, que o evento também muda
            p, _ = vespera(set())
            antes = p.quantidade
            _mudar_cotas(p, e["data"], fator)
        if lancamento == "automatico":
            valem.append({"operacao": "ajuste", **e})
        saida.append({**e, "lancamento": lancamento, "duvida": duvida, "suspenso": e["lancado"] and lancamento == "duvida",
                      "parecidas": [{"quantidade": o["quantidade"], "data": o["data"], "id": o["id"]} for o in parecidas],
                      "novidade_em": max((g["criado_em"] for g in juntas), default=""),
                      "avulsas": 0 if usadas else sum(g["quantidade"] for g in juntas), "antes": antes, "depois": p.quantidade})
    return saida


def _automaticos_do_ativo(ops: list, eventos: list[dict]) -> list[dict]:
    """Os lançamentos automáticos que valem, no formato de uma operação sem dinheiro. `ajuste` é o número em
    inv_desdobramentos; `quantidade`, `antes` e `depois` são preenchidos por `percorrer`."""
    if not any(e["lancado"] for e in eventos):
        return []
    return [{**e, "id": None, "ajuste": e["id"], "operacao": "ajuste", "quantidade": 0.0, "preco": 0, "valor": 0, "taxas": 0,
             "corretora": None, "origem": "automatico"}
            for e in _conferir_lancados(ops, eventos) if e["lancamento"] == "automatico"]


def _automaticos(con) -> list[dict]:
    if not con.execute("SELECT 1 FROM inv_desdobramentos WHERE situacao = 'lancado' LIMIT 1").fetchone():
        return []
    todos = (a for t, eventos in _eventos(con).items() if any(e["lancado"] for e in eventos)
             for a in _automaticos_do_ativo(_ops_do_ativo(con, t), eventos))
    return sorted(todos, key=lambda a: a["data"])


def automaticos(con, ticker: str | None = None, de: str = "", ate: str = "9999-99") -> list[dict]:
    """Desdobramentos, bonificações e grupamentos automáticos que valem hoje, do mais novo para o mais antigo, com
    `antes`, `depois`, `pm_antes`, `pm_depois`, `fracao`, `agora` (a quantidade de depois ainda é a atual), `a_parte` (parte das
    cotas está sem corretora, e o arredondamento delas foi separado) e `antigo` (de antes de o site lançar sozinho)."""
    primeira = con.execute("SELECT COALESCE(MIN(criado_em), '') FROM inv_desdobramentos").fetchone()[0][:10] if _automaticos(con) else ""
    pos: dict[str, Posicao] = {}
    lista = sorted((op for op, _ in percorrer(con, pos) if op["operacao"] == "ajuste"), key=lambda a: a["ticker"])
    return [{**a, "agora": pos[a["ticker"]].quantidade == a["depois"], "antigo": a["data"] < primeira} for a in sorted(lista, key=lambda a: a["data"], reverse=True)
            if ticker in (None, a["ticker"]) and de <= a["data"] <= ate]


def _cotas_no_fim(ops: list, eventos: list[dict]) -> float:
    p = Posicao("")
    for op in _em_ordem(ops, _automaticos_do_ativo(ops, eventos)):
        _aplicar(p, op)
    return p.quantidade


def _cotas_com_o_evento(ops: list, eventos: list[dict], e: dict) -> float:
    lancado = {"lancado": True, "confirmado_ate": max((op["id"] for op in ops), default=0)}
    return _cotas_no_fim(ops, _com_a_mudanca(eventos, e["data"], lancado))


def desdobramentos_pendentes(con, todos: bool = False) -> list[dict]:
    """Desdobramentos, bonificações e grupamentos que o Yahoo mostra e ninguém lançou, em ativos que a pessoa ainda tem.

    [{"ticker", "data", "fator" (2 = uma cota virou duas), "cotas_novas", "motivo", "hoje", "ficaria", "suspenso", ...}].
    `hoje` e `ficaria` são as cotas de agora e as que haveria com o evento lançado. No grupamento (fator menor que 1)
    `cotas_novas` é None: não há como lançar por uma compra. Aviso dispensado e automático desfeito não voltam. `todos` inclui esses e os de ativos que já saíram da carteira (para quem compara com o passado)."""
    pos: dict[str, Posicao] = {}
    for _ in percorrer(con, pos):
        pass
    saida = []
    for t, eventos in _eventos(con).items():
        p = pos.get(t)
        if p is None:
            continue
        ops = _ops_do_ativo(con, t)
        for e in _conferir_lancados(ops, eventos):
            if e["lancamento"] in ("pessoa", "automatico"):
                continue
            # quem vendeu mais do que o site mostrava ainda pode ter cotas: faltou justamente o desdobramento
            tem = p.quantidade > 0 or p.descoberta >= e["data"]
            if todos or (tem and (e["suspenso"] or not e["dispensado"]) and e["situacao"] != "desfeito"):
                saida.append({**e, "cotas_novas": int(e["depois"] - e["antes"]) if e["fator"] > 1 else None,
                              "hoje": p.quantidade, "ficaria": _cotas_com_o_evento(ops, eventos, e),
                              "motivo": e["duvida"] or e["motivo"] or NAO_CONFERIDO})
    return sorted(saida, key=lambda d: (d["data"], d["ticker"]))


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
