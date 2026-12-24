"""A carteira que seguiria a sugestão do robô todo mês, e as que servem de comparação.

R$ 500 por mês, custo de cada compra, dividendo reinvestido na compra seguinte, dinheiro parado rendendo CDI, nada é
vendido. Papel que sai da bolsa vira dinheiro pelo último preço. A escolha das compras é a função do robô
(busca.sugerir), com os limites por ativo e por setor.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Callable

import numpy as np

from cerebro.longo_prazo import analise as regras
from cerebro.longo_prazo import busca
from cerebro.longo_prazo.estudo.mercado_total import Tabelas
from cerebro.longo_prazo.objetivo import Objetivo

APORTE = 500.0
CUSTO = 0.0013                  # 0,03% da B3 + 0,10% de diferença de preço (config/custos.yaml)
TRECHO = 12                     # meses das medidas da carteira


@dataclass(frozen=True)
class Mes:
    """As datas de uma decisão, como linhas da tabela de preços."""
    mes: str
    dados: int                  # último pregão antes do relatório: até aqui o robô sabia
    compra: int                 # primeiro pregão depois do relatório


def meses(tab: Tabelas, inicio: date, fim: date) -> list[Mes]:
    """Relatório no dia 20 ou no pregão seguinte; dados do pregão anterior; compra no pregão depois dele."""
    saida, ano, mes = [], inicio.year, inicio.month
    while (ano, mes) <= (fim.year, fim.month):
        relatorio = tab.linha(date(ano, mes, 20))
        if relatorio and relatorio + 1 < len(tab.dias) and tab.dias[relatorio + 1] <= fim:
            saida.append(Mes(f"{ano}-{mes:02d}", relatorio - 1, relatorio + 1))
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return saida


@dataclass
class Resultado:
    dias: list[date]
    valor: np.ndarray           # patrimônio no fim do dia, com o dinheiro parado
    retorno: np.ndarray         # do dia, sem o efeito do aporte
    parado: np.ndarray          # dinheiro fora das ações no fim do dia
    recebido: np.ndarray        # dividendos do dia
    aportes: np.ndarray
    compras: list[dict] = field(default_factory=list)


def _vazio(tab: Tabelas, inicio: int) -> Resultado:
    n = len(tab.dias) - inicio
    return Resultado(tab.dias[inicio:], *(np.zeros(n) for _ in range(5)))


@dataclass
class Situacao:
    """O que a escolha do mês enxerga."""
    k: int                      # número do mês no calendário
    mes: Mes
    unidades: np.ndarray        # por coluna da tabela
    caixa: float
    crescimento_12m: float | None


Escolha = Callable[[Situacao], list[tuple[int, float]]]     # [(coluna, unidades)]


def crescimento_12m(r: Resultado, d: int, compras: list[int]) -> float | None:
    """Ganho de 12 meses até a véspera de `d`, sobre a base com cada aporte pesado pelo tempo (como metas.medir)."""
    if len(compras) < TRECHO:
        return None
    de, fim = compras[-TRECHO], d - 1
    dias = np.arange(de + 1, fim + 1)
    aportes = r.aportes[de + 1:fim + 1]
    base = r.valor[de] + (aportes * (fim - dias) / (fim - de)).sum()
    return float((r.valor[fim] - r.valor[de] - aportes.sum()) / base) if base > 0 else None


def simular(tab: Tabelas, cdi: np.ndarray, calendario: list[Mes], escolher: Escolha, *, perda_na_saida: float = 0.0,
            caixa_rende: bool = True) -> Resultado:
    """Dia a dia, da primeira compra ao fim da tabela."""
    inicio = calendario[0].compra
    r = _vazio(tab, inicio)
    decisoes, q = {m.compra: (k, m) for k, m in enumerate(calendario)}, np.zeros(len(tab.ativos))
    preco = np.nan_to_num(tab.preco)
    caixa, antes, feitos = 0.0, 0.0, []
    for d in range(len(r.dias)):
        linha = inicio + d
        if caixa_rende and d:
            caixa *= 1 + cdi[linha]
        r.recebido[d] = tab.pago[linha] @ q
        caixa += r.recebido[d]
        for j in np.flatnonzero((tab.saida >= 0) & (tab.saida < linha) & (q > 0)):
            caixa += q[j] * preco[linha, j] * (1 - perda_na_saida)
            q[j] = 0
        if linha in decisoes:
            k, m = decisoes[linha]
            caixa, r.aportes[d] = caixa + APORTE, APORTE
            for j, quantas in escolher(Situacao(k, m, q.copy(), caixa, crescimento_12m(r, d, feitos))):
                custa = tab.medio[linha, j] * (1 + CUSTO)
                if not np.isfinite(custa) or custa <= 0:
                    continue                        # não negociou no dia: o dinheiro fica para o mês seguinte
                quantas = min(quantas, caixa / custa)
                q[j] += quantas
                caixa -= quantas * custa
                r.compras.append({"mes": m.mes, "coluna": int(j), "valor": quantas * custa})
            feitos.append(d)
        r.parado[d] = caixa
        r.valor[d] = caixa + preco[linha] @ q
        r.retorno[d] = r.valor[d] / (antes + r.aportes[d]) - 1
        antes = r.valor[d]
    return r


# ---------- escolhas ----------

def _analise(selos: dict[str, dict], valores: dict[str, float], dividendo_mes: float | None,
             crescimento: float | None, limites: dict) -> dict:
    """O que analise.analisar devolve e a busca usa, sem precisar do banco pessoal."""
    total, lim = sum(valores.values()), limites["carteira"]
    nome = {t: regras.setor_do_selo(selos[t]) if t in selos else regras.SEM_SETOR for t in valores}
    setores: dict[str, float] = {}
    for t, v in valores.items():
        setores[nome[t]] = setores.get(nome[t], 0) + v
    por_ativo, por_setor = regras._partes(valores, total), regras._partes(setores, total)
    tipos = ["FII" if nome[t] == regras.SETOR_FII else "Ações" for t in valores]
    falta = regras._falta({"dividendo_mes": dividendo_mes, "crescimento_12m": crescimento}, tipos,
                          [nome[t] for t, tipo in zip(valores, tipos) if tipo == "Ações"], limites)
    passou = regras._passou(regras._acima(por_ativo, lim["ativo_max"], set()),
                            regras._acima(por_setor, lim["setor_max"], {regras.SEM_SETOR}), lim)
    return {"falta": falta, "passou": passou, "por_ativo": por_ativo, "por_setor": por_setor}


def servem(selos: list[dict], limites: dict) -> list[dict]:
    """Os aprovados que o robô poderia sugerir naquele mês, antes dos limites da carteira."""
    return [s for s in selos if s["nivel"] == "aprovada" and s["liquido"] and busca._centavos(s)
            and not busca.cai_do_minimo(s, limites) and regras.setor_do_selo(s) != regras.SEM_SETOR]


class Robo:
    """A sugestão de verdade: busca.filtrar e busca.sugerir sobre os selos do mês."""

    def __init__(self, tab: Tabelas, selos: list[list[dict]], limites: dict, tipo: str = "acoes"):
        self.tab, self.limites, self.tipo = tab, limites, tipo
        self.selos = [[x for x in lista if x["ativo"] in tab.ativos] for lista in selos]
        self.meses: list[dict] = []

    def candidatos(self, s: Situacao, tem: set[str]) -> list[dict]:
        return [x for x in self.selos[s.k] if x["liquido"] or x["ticker"] in tem]

    def __call__(self, s: Situacao) -> list[tuple[int, float]]:
        selos = {self.tab.ativos[x["ativo"]]: x for x in self.selos[s.k]}
        linha, valores, dividendos, com_dado = s.mes.dados, {}, 0.0, 0.0
        for j in np.flatnonzero(s.unidades):
            x, valor = selos.get(j), float(s.unidades[j] * self.tab.preco[linha, j])
            valores[x["ticker"] if x else f"sem selo {j}"] = valor
            dy = x["indicadores"].get("dy_12m") if x else None
            if dy is not None:
                dividendos, com_dado = dividendos + dy * valor, com_dado + valor
        dividendo_mes = dividendos / 12 / com_dado if com_dado else None
        analise = _analise({x["ticker"]: x for x in selos.values()}, valores, dividendo_mes, s.crescimento_12m,
                           self.limites)
        o = Objetivo(s.mes.mes, None, self.tipo, None, None, None, int(100 * s.caixa), origem="padrao")
        candidatos = self.candidatos(s, set(valores))
        compras = busca.sugerir(o, busca.filtrar(o, candidatos, analise, self.limites), analise, self.limites,
                                round(100 * sum(valores.values())))
        self.meses.append({"mes": s.mes.mes, "compras": [c.ticker for c in compras], "dividendo_mes": dividendo_mes,
                           "crescimento_12m": s.crescimento_12m, "caixa": s.caixa,
                           "aprovadas": sum(x["nivel"] == "aprovada" for x in candidatos)})
        coluna = {x["ticker"]: self.tab.ativos[x["ativo"]] for x in candidatos}
        return [(coluna[c.ticker], c.cotas / self.tab.fator[linha, coluna[c.ticker]]) for c in compras]


class Sorteio(Robo):
    """A mesma regra com os nomes trocados: cada papel aprovado vira um papel líquido sorteado, que fica no lugar dele
    enquanto tiver negociação. O sorteio tem o mesmo número de candidatos por mês, os mesmos meses sem candidato e a
    mesma repetição de nomes; só não sabe escolher."""

    def __init__(self, tab: Tabelas, selos: list[list[dict]], limites: dict, semente: int, tipo: str = "acoes"):
        super().__init__(tab, selos, limites, tipo)
        self.sorte, self.troca = np.random.default_rng(semente), {}

    def candidatos(self, s: Situacao, tem: set[str]) -> list[dict]:
        liquidos = {x["ativo"]: x for x in self.selos[s.k] if x["liquido"] and busca._centavos(x)
                    and regras.setor_do_selo(x) != regras.SEM_SETOR}
        verdadeiros = sorted(servem(self.selos[s.k], self.limites), key=busca._ordem)
        for x in verdadeiros:                       # quem perdeu a negociação dá lugar a outro
            if self.troca.get(x["ativo"]) not in liquidos:
                livres = sorted(set(liquidos) - set(self.troca.values())) or sorted(liquidos)
                self.troca[x["ativo"]] = livres[self.sorte.integers(len(livres))]
        # sem nenhum número além do preço: a preferência por dividendo ou lucro seria uma pista
        return [{"ticker": liquidos[a]["ticker"], "ativo": a, "tipo": liquidos[a]["tipo"],
                 "setor": liquidos[a]["setor"], "liquido": True, "nivel": "aprovada", "nota": 1 - n / 1000,
                 "itens": [], "alertas": [], "indicadores": {"preco": liquidos[a]["indicadores"]["preco"]}}
                for n, a in enumerate(dict.fromkeys(self.troca[x["ativo"]] for x in verdadeiros))]


class PartesIguais:
    """Todo mês, o dinheiro dividido por igual entre todos os papéis com negociação suficiente (frações de papel)."""

    def __init__(self, tab: Tabelas, selos: list[list[dict]]):
        self.tab = tab
        self.colunas = [[tab.ativos[x["ativo"]] for x in lista if x["liquido"] and x["ativo"] in tab.ativos]
                        for lista in selos]

    def __call__(self, s: Situacao) -> list[tuple[int, float]]:
        medio = self.tab.medio[s.mes.compra]
        negociou = [j for j in self.colunas[s.k] if medio[j] > 0]
        return [(j, s.caixa / len(negociou) / (medio[j] * (1 + CUSTO))) for j in negociou]


def aplicar(tab: Tabelas, calendario: list[Mes], retorno_diario: np.ndarray, custo: float = 0.0) -> Resultado:
    """R$ 500 por mês num investimento só, que rende `retorno_diario` (Ibovespa ou CDI)."""
    inicio = calendario[0].compra
    r, compras, valor = _vazio(tab, inicio), {m.compra for m in calendario}, 0.0
    for d in range(len(r.dias)):
        antes = valor
        if d:
            valor *= 1 + retorno_diario[inicio + d]
        if inicio + d in compras:
            valor, r.aportes[d] = valor + APORTE * (1 - custo), APORTE
        r.valor[d], r.retorno[d] = valor, valor / (antes + r.aportes[d]) - 1
    return r
