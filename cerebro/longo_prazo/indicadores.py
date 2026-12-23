"""Indicadores de um papel (ação ou FII) usados pelo selo.

Só contas sobre o que as coletas gravaram em data/longo_prazo.db. Na dúvida, None: número errado
é pior que número faltando. O preço e os dividendos são por papel; lucro e patrimônio são da
empresa inteira e viram "por papel" com a quantidade de ações do mesmo balanço.
"""

from __future__ import annotations

import calendar
import math
import sqlite3
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cerebro.longo_prazo.universo import Papel

ANOS = 5
BALANCO_MESES_MAX = 12          # balanço mais velho que isso não fala dos últimos 12 meses
COTA_MESES_MAX = 5              # idem para o informe mensal do FII
PVP_PLAUSIVEL_FII = (0.3, 3)    # fora disso a cota deve ter sido desdobrada e a CVM ainda não mostra
PVP_PLAUSIVEL_ACAO = (0.02, 50)     # fora disso a quantidade de ações deve estar mil vezes errada (CBAV3)


@dataclass(frozen=True)
class Indicadores:
    """None = sem dado. Percentuais em fração (0.06 = 6%); dinheiro em reais."""

    ticker: str
    tipo: str   # comum | financeira | fii
    preco: float | None = None
    dy_12m: float | None = None
    anos_com_dividendo: int | None = None   # dos 5 últimos anos fechados
    meses_pagos_12: int | None = None
    rendimento_6m: float | None = None
    rendimento_6m_anterior: float | None = None
    payout: float | None = None
    roe: float | None = None
    lucro_12m: float | None = None
    lucros_anuais: tuple[float, ...] = ()   # do mais antigo ao mais novo, até 5
    patrimonio: float | None = None
    ebitda: float | None = None
    divida_liquida: float | None = None
    divida_ebitda: float | None = None
    pl: float | None = None
    pvp: float | None = None
    bazin: float | None = None
    graham: float | None = None
    preco_justo: float | None = None
    volume_medio: float | None = None
    recuperacao_judicial: bool = False
    data_balanco: str | None = None         # no FII, o último dia do mês do valor patrimonial


# ---------- contas ----------

def bazin(dividendos_por_ano: list[float], taxa: float = 0.06) -> float | None:
    """Preço em que o dividendo médio de 5 anos rende a taxa."""
    if len(dividendos_por_ano) != ANOS:
        return None
    return sum(dividendos_por_ano) / ANOS / taxa


def graham(lpa: float | None, vpa: float | None) -> float | None:
    """Raiz de 22,5 x lucro por ação x valor patrimonial por ação."""
    if lpa is None or vpa is None or lpa <= 0 or vpa <= 0:
        return None
    return math.sqrt(22.5 * lpa * vpa)


def media_dos_que_existem(*valores: float | None) -> float | None:
    existem = [v for v in valores if v is not None]
    return sum(existem) / len(existem) if existem else None


def _dividir(a: float | None, b: float | None) -> float | None:
    """a ÷ b. None se falta um dos dois ou se b não é positivo (a conta não teria sentido)."""
    return None if a is None or b is None or b <= 0 else a / b


# ---------- datas ----------

def _mes(dia: str) -> int:
    """Meses corridos, para fazer conta: '2026-09-30' ou '2026-09' -> 2026 x 12 + 9."""
    return int(dia[:4]) * 12 + int(dia[5:7])


def _um_ano_antes(dia: date) -> date:
    return dia.replace(year=dia.year - 1, day=28 if (dia.month, dia.day) == (2, 29) else dia.day)


# ---------- balanços ----------

class _Balancos:
    """Balanços de uma empresa até hoje. `fim` é a data do mais novo, mesmo que velho demais para usar."""

    def __init__(self, con: sqlite3.Connection, cnpj: str | None, hoje: date):
        self.linhas = {(_mes(r["fim"]), r["meses"]): r for r in con.execute(
            "SELECT * FROM lp_balancos WHERE cnpj = ? AND fim <= ? ORDER BY fim", (cnpj, hoje.isoformat()))}
        self.mes = max((mes for mes, _ in self.linhas), default=None)
        self.novo = self.ano = None         # o balanço mais novo e o último ano fechado antes dele
        self.fim = None
        if self.mes is None:
            return
        novo = self.linhas[max(c for c in self.linhas if c[0] == self.mes)]
        self.fim = novo["fim"]
        if _mes(hoje.isoformat()) - self.mes > BALANCO_MESES_MAX:
            return
        self.novo = novo
        anos = [mes for mes, meses in self.linhas if meses == 12]
        if anos and self.mes - max(anos) < 12:
            self.ano = max(anos)

    def em_12_meses(self, conta) -> float | None:
        """Ano fechado + acumulado atual - mesmo acumulado do ano anterior.

        Sem os dois acumulados, vale o ano fechado."""
        if self.ano is None:
            return None
        fechado, decorridos = conta(self.linhas[self.ano, 12]), self.mes - self.ano
        atual, anterior = (self.linhas.get((mes, decorridos)) for mes in (self.mes, self.mes - 12))
        if fechado is None or atual is None or anterior is None:
            return fechado
        atual, anterior = conta(atual), conta(anterior)
        return fechado if atual is None or anterior is None else fechado + atual - anterior

    def lucros_anuais(self) -> tuple[float, ...]:
        """Anos fechados seguidos, do mais antigo ao mais novo; para no primeiro ano sem dado."""
        lucros, mes = [], self.ano
        while mes is not None and len(lucros) < ANOS and (mes, 12) in self.linhas:
            lucro = _lucro(self.linhas[mes, 12])
            if lucro is None:
                break
            lucros.append(lucro)
            mes -= 12
        return tuple(reversed(lucros))


def _lucro(balanco: sqlite3.Row) -> float | None:
    return balanco["lucro"]


def _ebitda(balanco: sqlite3.Row) -> float | None:
    """A depreciação vem negativa. Zero ou positiva é preenchimento errado: a conta sairia menor do que é."""
    ebit, depreciacao = balanco["ebit"], balanco["depreciacao"]
    return None if ebit is None or depreciacao is None or depreciacao >= 0 else ebit - depreciacao


def _divida_liquida(balanco: sqlite3.Row) -> float | None:
    divida, caixa = balanco["divida_bruta"], balanco["caixa"]
    return None if divida is None or caixa is None else divida - caixa


def _acoes(con: sqlite3.Connection, cnpj: str | None, fim: str | None) -> float | None:
    """Quantidade de ações do próprio balanço: a de outra data pode ser de antes de um desdobramento."""
    linha = con.execute("SELECT quantidade FROM lp_acoes WHERE cnpj = ? AND fim = ?", (cnpj, fim)).fetchone()
    return linha[0] if linha and linha[0] and linha[0] > 0 else None


# ---------- dividendos ----------

class _Dividendos:
    """Pagamentos por papel. As contas param no dia da última busca: depois dele não se sabe se pagou."""

    def __init__(self, con: sqlite3.Connection, ticker: str, hoje: date):
        busca = con.execute("SELECT ultima_ok FROM lp_dividendos_busca WHERE ticker = ?", (ticker,)).fetchone()
        self.buscou = busca is not None
        self.ate = min(hoje, date.fromisoformat(busca[0][:10])) if busca else hoje
        self.anos = range(self.ate.year - ANOS, self.ate.year)          # os 5 últimos anos fechados
        self.pagos = con.execute("SELECT data, valor FROM lp_dividendos WHERE ticker = ? AND data <= ? ORDER BY data",
                                 (ticker, self.ate.isoformat())).fetchall() if busca else []

    def no_ano(self, ano: int) -> float | None:
        return sum(v for d, v in self.pagos if d[:4] == str(ano)) if self.buscou else None

    def em_12_meses(self) -> float | None:
        inicio = _um_ano_antes(self.ate).isoformat()
        return sum(v for d, v in self.pagos if d > inicio) if self.buscou else None


def _contas_do_fii(pagamentos: _Dividendos, preco: float | None) -> dict:
    """Conta por mês do calendário: o fundo paga todo mês em dias que variam, e 12 meses contados
    por dia pegariam ora 11, ora 13 pagamentos. O mês atual só entra depois do pagamento dele."""
    if not pagamentos.buscou:
        return {}
    por_mes: dict[int, float] = {}
    for dia, valor in pagamentos.pagos:
        por_mes[_mes(dia)] = por_mes.get(_mes(dia), 0) + valor
    ultimo = _mes(pagamentos.ate.isoformat())
    if ultimo not in por_mes:
        ultimo -= 1
    meses = [por_mes.get(m, 0) for m in range(ultimo - 11, ultimo + 1)]
    fundo_novo = bool(por_mes) and min(por_mes) > ultimo - 11
    return {"dy_12m": _dividir(sum(meses), preco), "meses_pagos_12": sum(v > 0 for v in meses),
            "rendimento_6m": sum(meses[6:]), "rendimento_6m_anterior": None if fundo_novo else sum(meses[:6])}


# ---------- papel ----------

def _valor_patrimonial(con: sqlite3.Connection, cnpj: str | None, preco: float | None, hoje: date) -> dict:
    """Preço ÷ valor patrimonial da cota do mês mais novo informado à CVM."""
    linha = con.execute("SELECT mes, vp_cota FROM lp_fii_mes WHERE cnpj = ? AND vp_cota > 0 AND mes <= ? "
                        "ORDER BY mes DESC LIMIT 1", (cnpj, hoje.isoformat()[:7])).fetchone()
    if linha is None:
        return {}
    ano, mes = int(linha["mes"][:4]), int(linha["mes"][5:7])
    pvp = _dividir(preco, linha["vp_cota"])
    if pvp is not None and (_mes(hoje.isoformat()) - _mes(linha["mes"]) > COTA_MESES_MAX
                            or not PVP_PLAUSIVEL_FII[0] <= pvp <= PVP_PLAUSIVEL_FII[1]):
        pvp = None
    return {"pvp": pvp, "data_balanco": f"{linha['mes']}-{calendar.monthrange(ano, mes)[1]}"}


def _bazin_do_papel(balancos: _Balancos, pagamentos: _Dividendos) -> float | None:
    """Ano sem pagamento vale zero, mas só se a empresa já tinha capital aberto: a prova é ter pago
    ou entregado balanço próprio (versao > 0) até o fim do primeiro ano."""
    if not pagamentos.buscou:
        return None
    por_ano = [pagamentos.no_ano(ano) for ano in pagamentos.anos]
    primeiro = _mes(f"{pagamentos.anos[0]}-12")
    if not por_ano[0] and not any(mes <= primeiro and r["versao"] > 0 for (mes, _), r in balancos.linhas.items()):
        return None
    return bazin(por_ano)


def _contas_da_acao(con: sqlite3.Connection, papel: Papel, balancos: _Balancos, pagamentos: _Dividendos) -> dict:
    lucro, novo = balancos.em_12_meses(_lucro), balancos.novo
    patrimonio = novo["patrimonio"] if novo else None
    acoes = _acoes(con, papel.cnpj, novo["fim"]) if novo else None
    por_papel = papel.acoes_por_papel / acoes if papel.acoes_por_papel and acoes else None
    if por_papel and papel.preco and patrimonio:
        minimo, maximo = PVP_PLAUSIVEL_ACAO
        if not minimo <= papel.preco / abs(patrimonio * por_papel) <= maximo:
            por_papel = None
    lpa = None if lucro is None or por_papel is None else lucro * por_papel
    vpa = None if patrimonio is None or por_papel is None else patrimonio * por_papel
    dividendo = pagamentos.em_12_meses()
    preco_bazin, preco_graham = _bazin_do_papel(balancos, pagamentos), graham(lpa, vpa)
    # um dos dois pode não existir (prejuízo, empresa nova); se falta DADO, a média sairia torta
    completo = lpa is not None and vpa is not None and pagamentos.buscou
    contas = {
        "dy_12m": _dividir(dividendo, papel.preco), "payout": _dividir(dividendo, lpa),
        "roe": _dividir(lucro, patrimonio), "lucro_12m": lucro, "lucros_anuais": balancos.lucros_anuais(),
        "patrimonio": patrimonio, "pl": _dividir(papel.preco, lpa), "pvp": _dividir(papel.preco, vpa),
        "bazin": preco_bazin, "graham": preco_graham,
        "preco_justo": media_dos_que_existem(preco_bazin, preco_graham) if completo else None,
        "data_balanco": balancos.fim}
    if papel.tipo == "comum":
        ebitda, divida = balancos.em_12_meses(_ebitda), _divida_liquida(novo) if novo else None
        contas |= {"ebitda": ebitda, "divida_liquida": divida, "divida_ebitda": _dividir(divida, ebitda)}
    return contas


def calcular(con: sqlite3.Connection, papel: Papel, hoje: date) -> Indicadores:
    pagamentos = _Dividendos(con, papel.ticker, hoje)
    if papel.tipo == "fii":
        contas = _contas_do_fii(pagamentos, papel.preco) | _valor_patrimonial(con, papel.cnpj, papel.preco, hoje)
    else:
        contas = _contas_da_acao(con, papel, _Balancos(con, papel.cnpj, hoje), pagamentos)
    cadastro = con.execute("SELECT recuperacao_judicial FROM lp_empresas WHERE cnpj = ?", (papel.cnpj,)).fetchone()
    return Indicadores(
        ticker=papel.ticker, tipo=papel.tipo, preco=papel.preco, volume_medio=papel.volume_medio,
        anos_com_dividendo=sum(pagamentos.no_ano(a) > 0 for a in pagamentos.anos) if pagamentos.buscou else None,
        recuperacao_judicial=bool(cadastro and cadastro[0]), **contas)


def historico(con: sqlite3.Connection, papel: Papel, hoje: date) -> list[dict]:
    """Os 5 últimos anos fechados, do mais antigo ao mais novo. Dividendo por papel; o resto é da empresa."""
    pagamentos = _Dividendos(con, papel.ticker, hoje)
    anuais = {(mes - 1) // 12: r for (mes, meses), r in _Balancos(con, papel.cnpj, hoje).linhas.items() if meses == 12}
    linhas = []
    for ano in pagamentos.anos:
        r = anuais.get(ano)
        linhas.append({
            "ano": ano, "lucro": r and r["lucro"], "receita": r and r["receita"],
            "roe": _dividir(r["lucro"], r["patrimonio"]) if r else None,
            "divida_ebitda": _dividir(_divida_liquida(r), _ebitda(r)) if r and papel.tipo == "comum" else None,
            "dividendo": pagamentos.no_ano(ano)})
    return linhas
