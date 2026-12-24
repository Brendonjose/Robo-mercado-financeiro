"""Indicadores de um papel (ação ou FII) usados pelo selo.

Só contas sobre o que as coletas gravaram em data/longo_prazo.db. Na dúvida, None: número errado
é pior que número faltando. O preço e os dividendos são por papel; lucro e patrimônio são da
empresa inteira e viram "por papel" com a quantidade de ações do mesmo balanço.
"""

from __future__ import annotations

import calendar
import math
import sqlite3
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import TYPE_CHECKING

from comum import config

if TYPE_CHECKING:
    from cerebro.longo_prazo.universo import Papel

ANOS = 5
LIMITES = ("balanco_meses_max", "cota_meses_max", "busca_dias_max",
           "pvp_fii_min", "pvp_fii_max", "pvp_acao_min", "pvp_acao_max",
           "dividendo_dias_a_frente", "pagamento_unico_min")
# conferência da quantidade de ações depois de um desdobramento
PRAZO_BALANCO = 90      # dias depois do fim do período em que o balanço ainda pode ser entregue
EMISSAO_COMUM = 1.5     # quantidade que caiu mais que isto num grupamento não ficou parada
FATOR_MIN = 1.1         # desdobramento menor que 10% não é conferido: uma recompra comum o esconde, e o erro é pequeno


def carregar_limites(pasta=None) -> dict:
    """Seção `indicadores` de config/longo_prazo.yaml: idade máxima dos dados e faixas plausíveis."""
    limites = config._ler_yaml(pasta or config.PASTA_CONFIG, "longo_prazo.yaml").get("indicadores")
    limites = limites if isinstance(limites, dict) else {}
    ruins = [c for c in LIMITES if type(limites.get(c)) not in (int, float) or not limites[c] > 0]
    if ruins:
        raise config.ErroConfiguracao(
            f"longo_prazo.yaml: em indicadores, precisa ser número maior que zero: {', '.join(ruins)}")
    for tipo in ("fii", "acao"):
        if limites[f"pvp_{tipo}_min"] >= limites[f"pvp_{tipo}_max"]:
            raise config.ErroConfiguracao(
                f"longo_prazo.yaml: em indicadores, pvp_{tipo}_min precisa ser menor que pvp_{tipo}_max")
    if type(limites["dividendo_dias_a_frente"]) is not int:
        raise config.ErroConfiguracao(
            "longo_prazo.yaml: em indicadores, dividendo_dias_a_frente precisa ser número inteiro")
    if limites["pagamento_unico_min"] > 1:
        raise config.ErroConfiguracao(
            "longo_prazo.yaml: em indicadores, pagamento_unico_min precisa ser no máximo 1 (80% se escreve 0.80)")
    return limites


@dataclass(frozen=True)
class Indicadores:
    """None = sem dado. Percentuais em fração (0.06 = 6%); dinheiro em reais."""

    ticker: str
    tipo: str   # comum | financeira | fii
    preco: float | None = None
    dy_12m: float | None = None
    dy_12m_em_30_dias: float | None = None      # só ações: o que ainda conta daqui a 30 dias, se nada novo for pago
    maior_pagamento_12m: float | None = None    # só ações: parte do dividendo de 12 meses que veio do maior pagamento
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
    acoes_atrasadas: bool = False           # a CVM ainda tem a quantidade de antes de um desdobramento: nada por ação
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

    def __init__(self, con: sqlite3.Connection, cnpj: str | None, hoje: date, meses_max: float):
        self.linhas = {(_mes(r["fim"]), r["meses"]): _sem_zeros_de_enfeite(r) for r in con.execute(
            "SELECT * FROM lp_balancos WHERE cnpj = ? AND fim <= ? ORDER BY fim", (cnpj, hoje.isoformat()))}
        self.mes = max((mes for mes, _ in self.linhas), default=None)
        self.novo = self.ano = None         # o balanço mais novo e o último ano fechado antes dele
        self.fim = None
        if self.mes is None:
            return
        novo = self.linhas[max(c for c in self.linhas if c[0] == self.mes)]
        self.fim = novo["fim"]
        if _mes(hoje.isoformat()) - self.mes > meses_max:
            return
        self.novo = novo
        anos = [mes for mes, meses in self.linhas if meses == 12]
        if anos and self.mes - max(anos) < 12:
            self.ano = max(anos)

    def em_12_meses(self, conta) -> float | None:
        """Ano fechado + acumulado atual - mesmo acumulado do ano anterior. Faltando um deles, None.

        O ano fechado só vale sozinho quando é o próprio balanço mais novo."""
        if self.ano is None:
            return None
        periodos, decorridos = [(self.ano, 12)], self.mes - self.ano
        if decorridos:
            periodos += [(self.mes, decorridos), (self.mes - 12, decorridos)]
        valores = [conta(self.linhas[p]) if p in self.linhas else None for p in periodos]
        if None in valores:
            return None
        return valores[0] + valores[1] - valores[2] if decorridos else valores[0]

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


def _sem_zeros_de_enfeite(balanco: sqlite3.Row) -> dict:
    """Há empresa que entrega o período todo zerado (GPAR3, 09/2026): é campo não preenchido, não é zero."""
    b = dict(balanco)
    for campos, sinais in ((("lucro", "ebit", "depreciacao", "receita"), ("lucro", "ebit", "receita")),
                           (("patrimonio", "divida_bruta", "caixa"),) * 2):
        if not any(b[c] for c in sinais):
            b |= dict.fromkeys(campos)
    return b


def _lucro(balanco: dict) -> float | None:
    return balanco["lucro"]


def _ebitda(balanco: dict) -> float | None:
    """A depreciação vem negativa. Zero ou positiva é preenchimento errado: a conta sairia menor do que é."""
    ebit, depreciacao = balanco["ebit"], balanco["depreciacao"]
    return None if ebit is None or depreciacao is None or depreciacao >= 0 else ebit - depreciacao


def _divida_liquida(balanco: dict) -> float | None:
    divida, caixa = balanco["divida_bruta"], balanco["caixa"]
    return None if divida is None or caixa is None else divida - caixa


# ---------- desdobramentos ----------

def _na_quantidade_de_hoje(quantidade: float, anterior: float | None, desdobramentos: list[tuple[str, float]],
                           fim_anterior: str | None, fim: str) -> float | None:
    """Aplica à quantidade informada em `fim` os desdobramentos de depois dela. None = não dá para saber.

    A empresa às vezes já informa a quantidade nova. Quem diz é a comparação com o período anterior:
    ou ela não mudou (falta aplicar), ou mudou pelo fator (já aplicado)."""
    depois = [f for d, f in desdobramentos if d > fim]
    if not depois:
        return quantidade
    if not anterior:
        return None
    total = math.prod(depois)
    # quanto a quantidade pode já ter mudado: nada, só o 1º desdobramento, os dois primeiros...
    possiveis = {round(math.prod(depois[:n]), 9) for n in range(len(depois) + 1)}
    if len(possiveis) == 1:
        return quantidade
    esperada = anterior * math.prod(f for d, f in desdobramentos if fim_anterior < d <= fim)
    distancias = sorted((abs(math.log(quantidade / esperada / p)), p) for p in possiveis)
    (perto, aplicado), (longe, _) = distancias[:2]
    return quantidade * total / aplicado if perto <= longe / 3 else None


def _falta_aplicar(mudou: float, fatores: list[float]) -> float | None:
    """O que a quantidade deixou de mudar entre dois balanços, dados os desdobramentos entre eles. Em logaritmo,
    como `mudou`. None = acompanhou, ou mudou tanto por outro motivo que não dá para dizer que ficou parada."""
    total = math.log(math.prod(fatores))
    if abs(mudou - total) <= abs(total) / 3:
        return None
    for n in range(len(fatores)):               # aplicou nenhum, só o primeiro, os dois primeiros...
        aplicado = math.log(math.prod(fatores[:n]))
        falta, sobra = total - aplicado, mudou - aplicado
        if n == 0 and sobra * falta < 0:
            sobra = 0                           # andou para o lado contrário: também não acompanhou
        if abs(falta) >= math.log(FATOR_MIN) - 1e-9 and abs(sobra) <= min(abs(falta) / 3, math.log(EMISSAO_COMUM)):
            return falta
    return None


def quantidade_atrasada(con: sqlite3.Connection, cnpj: str | None, desdobramentos: list[tuple[str, float]],
                        fim: str) -> bool:
    """A quantidade informada em `fim` ainda é a de antes de um desdobramento já feito?

    Compara a mudança de um balanço para o outro com o fator do desdobramento que caiu entre eles. Emissão e recompra
    comuns cabem na folga de um terço. O atraso acaba no balanço em que a quantidade enfim muda pelo que faltava.
    Desdobramento de depois de `fim` não é atraso: quem aplica é _na_quantidade_de_hoje."""
    if not any(d <= fim for d, _ in desdobramentos):
        return False
    contagens = con.execute("SELECT fim, quantidade FROM lp_acoes WHERE cnpj = ? AND quantidade > 0 ORDER BY fim",
                            (cnpj,)).fetchall()
    trechos = []                # (de, até, mudança da quantidade, desdobramentos entre as duas datas)
    for (de, antes), (ate, depois) in zip(contagens, contagens[1:]):
        trechos.append((de, ate, math.log(depois / antes), [(d, f) for d, f in desdobramentos if de < d <= ate]))
    for i, (de, ate, mudou, eventos) in enumerate(trechos):
        falta = _falta_aplicar(mudou, [f for _, f in eventos]) if eventos and ate <= fim else None
        if falta is None:
            continue

        def mudou_pelo_que_falta(trecho) -> bool:
            sobra = trecho[2] - math.log(math.prod(f for _, f in trecho[3]))
            return abs(sobra - falta) <= abs(falta) / 3
        # o balanço de até 90 dias antes pode ter sido entregue depois do desdobramento, já com a quantidade nova
        entregue_depois = (date.fromisoformat(eventos[0][0]) - date.fromisoformat(de)).days <= PRAZO_BALANCO
        if entregue_depois and i and mudou_pelo_que_falta(trechos[i - 1]):
            continue
        acertou = next((t[1] for t in trechos[i + 1:] if mudou_pelo_que_falta(t)), None)
        if acertou is None and entregue_depois and not i:
            continue            # sem período anterior não dá para saber se a primeira quantidade já era a nova
        if acertou is None or fim < acertou:
            return True
    return False


def _acoes(con: sqlite3.Connection, cnpj: str | None, fim: str, desdobramentos: list) -> float | None:
    """Quantidade de ações do próprio balanço (a de outra data não serve), na quantidade de hoje."""
    if quantidade_atrasada(con, cnpj, desdobramentos, fim):
        return None
    linhas = con.execute("SELECT fim, quantidade FROM lp_acoes WHERE cnpj = ? AND fim <= ? AND "
                         "(quantidade > 0 OR fim = ?) ORDER BY fim DESC LIMIT 2", (cnpj, fim, fim)).fetchall()
    if not linhas or linhas[0]["fim"] != fim or not linhas[0]["quantidade"] or linhas[0]["quantidade"] < 0:
        return None
    fim_anterior, anterior = linhas[1] if len(linhas) > 1 else (None, None)
    return _na_quantidade_de_hoje(linhas[0]["quantidade"], anterior, desdobramentos, fim_anterior, fim)


# ---------- dividendos ----------

class _Dividendos:
    """Pagamentos por papel e desdobramentos, que vêm da mesma busca.

    As contas param no dia da última busca: depois dele não se sabe se pagou.
    Busca velha demais vale como não feita."""

    def __init__(self, con: sqlite3.Connection, ticker: str, hoje: date, dias_max: float):
        busca = con.execute("SELECT ultima_ok FROM lp_dividendos_busca WHERE ticker = ?", (ticker,)).fetchone()
        if busca and (hoje - date.fromisoformat(busca[0][:10])).days > dias_max:
            busca = None
        self.buscou = busca is not None
        self.ate = min(hoje, date.fromisoformat(busca[0][:10])) if busca else hoje
        self.anos = range(self.ate.year - ANOS, self.ate.year)          # os 5 últimos anos fechados
        self.pagos = con.execute("SELECT data, valor FROM lp_dividendos WHERE ticker = ? AND data <= ? ORDER BY data",
                                 (ticker, self.ate.isoformat())).fetchall() if busca else []
        self.desdobramentos = [tuple(r) for r in con.execute(
            "SELECT data, fator FROM lp_desdobramentos WHERE ticker = ? AND data <= ? ORDER BY data",
            (ticker, hoje.isoformat()))]

    def no_ano(self, ano: int) -> float | None:
        return sum(v for d, v in self.pagos if d[:4] == str(ano)) if self.buscou else None

    def dos_12_meses(self, dias_a_frente: int = 0) -> list[float]:
        """Os pagamentos, um por data, que contam nos 12 meses; ou os que ainda vão contar daqui a tantos dias."""
        inicio = _um_ano_antes(self.ate + timedelta(days=dias_a_frente)).isoformat()
        return [v for d, v in self.pagos if d > inicio]

    def em_12_meses(self) -> float | None:
        return sum(self.dos_12_meses()) if self.buscou else None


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

def _ultimo_dia(mes: str) -> str:
    return f"{mes}-{calendar.monthrange(int(mes[:4]), int(mes[5:7]))[1]}"


def _valor_patrimonial(con: sqlite3.Connection, papel: Papel, pagamentos: _Dividendos, hoje: date,
                       limites: dict) -> dict:
    """Preço ÷ valor patrimonial da cota do mês mais novo informado à CVM."""
    linhas = con.execute("SELECT mes, vp_cota FROM lp_fii_mes WHERE cnpj = ? AND vp_cota > 0 AND mes <= ? "
                         "ORDER BY mes DESC LIMIT 2", (papel.cnpj, hoje.isoformat()[:7])).fetchall()
    if not linhas:
        return {}
    (mes, vp), (mes_anterior, vp_anterior) = linhas[0], linhas[1] if len(linhas) > 1 else (None, None)
    fim = _ultimo_dia(mes)
    pvp = None
    if pagamentos.buscou and _mes(hoje.isoformat()) - _mes(mes) <= limites["cota_meses_max"]:
        # o valor da cota anda ao contrário da quantidade: 1 ÷ valor = cotas por real de patrimônio.
        # (as cotas emitidas não servem para comparar: mudam também quando o fundo capta dinheiro)
        cotas_por_real = _na_quantidade_de_hoje(
            1 / vp, 1 / vp_anterior if vp_anterior else None, pagamentos.desdobramentos,
            _ultimo_dia(mes_anterior) if mes_anterior else None, fim)
        pvp = None if papel.preco is None or cotas_por_real is None else papel.preco * cotas_por_real
    if pvp is not None and not limites["pvp_fii_min"] <= pvp <= limites["pvp_fii_max"]:
        pvp = None
    return {"pvp": pvp, "data_balanco": fim}


def _bazin_do_papel(con: sqlite3.Connection, balancos: _Balancos,
                    pagamentos: _Dividendos) -> tuple[float | None, bool]:
    """(Bazin, se ele não se aplica). Ano sem pagamento vale zero só se a empresa já era aberta.

    Já era: pagou ou entregou balanço próprio (versao > 0) até o fim do primeiro ano.
    Não era (o Bazin não se aplica): não fez nada disso, e os balanços daquele ano foram carregados,
    porque há os de outras empresas. Sem esses balanços não se sabe: None, e não é "não se aplica"."""
    if not pagamentos.buscou:
        return None, False
    por_ano, ano = [pagamentos.no_ano(a) for a in pagamentos.anos], pagamentos.anos[0]
    if por_ano[0] or any(mes <= _mes(f"{ano}-12") and r["versao"] > 0 for (mes, _), r in balancos.linhas.items()):
        return bazin(por_ano), False
    ano_carregado = con.execute("SELECT 1 FROM lp_balancos WHERE versao > 0 AND fim BETWEEN ? AND ? LIMIT 1",
                                (f"{ano}-01-01", f"{ano}-12-31")).fetchone()
    return None, ano_carregado is not None


def _dividendo_que_fica(pagamentos: _Dividendos, preco: float | None, dias: int) -> dict:
    """Quanto do dividendo de 12 meses sobra daqui a `dias`, e a parte do maior pagamento.
    Vazio se não há dividendo ou preço."""
    total = pagamentos.em_12_meses()
    if not total or not preco:
        return {}
    return {"dy_12m_em_30_dias": sum(pagamentos.dos_12_meses(dias)) / preco,
            "maior_pagamento_12m": max(pagamentos.dos_12_meses()) / total}


def _contas_da_acao(con: sqlite3.Connection, papel: Papel, balancos: _Balancos, pagamentos: _Dividendos,
                    limites: dict) -> dict:
    lucro, novo = balancos.em_12_meses(_lucro), balancos.novo
    patrimonio = novo["patrimonio"] if novo else None
    # sem resposta do Yahoo não se sabe se desdobrou depois do balanço
    acoes = _acoes(con, papel.cnpj, novo["fim"], pagamentos.desdobramentos) if novo and pagamentos.buscou else None
    por_papel = papel.acoes_por_papel / acoes if papel.acoes_por_papel and acoes else None
    if por_papel and papel.preco and patrimonio:
        pvp = papel.preco / abs(patrimonio * por_papel)
        if not limites["pvp_acao_min"] <= pvp <= limites["pvp_acao_max"]:
            por_papel = None        # quantidade de ações mil vezes errada (CBAV3)
    lpa = None if lucro is None or por_papel is None else lucro * por_papel
    vpa = None if patrimonio is None or por_papel is None else patrimonio * por_papel
    dividendo = pagamentos.em_12_meses()
    (preco_bazin, bazin_nao_se_aplica), preco_graham = _bazin_do_papel(con, balancos, pagamentos), graham(lpa, vpa)
    # um só vale sozinho se o outro não se aplica (prejuízo, empresa nova); se falta DADO, a média sairia torta
    completo = lpa is not None and vpa is not None and (preco_bazin is not None or bazin_nao_se_aplica)
    contas = {
        "dy_12m": _dividir(dividendo, papel.preco), "payout": _dividir(dividendo, lpa),
        "roe": _dividir(lucro, patrimonio), "lucro_12m": lucro, "lucros_anuais": balancos.lucros_anuais(),
        "patrimonio": patrimonio, "pl": _dividir(papel.preco, lpa), "pvp": _dividir(papel.preco, vpa),
        "bazin": preco_bazin, "graham": preco_graham,
        "preco_justo": media_dos_que_existem(preco_bazin, preco_graham) if completo else None,
        "data_balanco": balancos.fim,
        "acoes_atrasadas": bool(novo) and quantidade_atrasada(con, papel.cnpj, pagamentos.desdobramentos, novo["fim"]),
        **_dividendo_que_fica(pagamentos, papel.preco, limites["dividendo_dias_a_frente"])}
    if papel.tipo == "comum":
        ebitda, divida = balancos.em_12_meses(_ebitda), _divida_liquida(novo) if novo else None
        contas |= {"ebitda": ebitda, "divida_liquida": divida, "divida_ebitda": _dividir(divida, ebitda)}
    return contas


def calcular(con: sqlite3.Connection, papel: Papel, hoje: date, limites: dict | None = None) -> Indicadores:
    """Quem calcula muitos papéis passa `limites` (carregar_limites) para não reler o yaml a cada um."""
    limites = limites or carregar_limites()
    pagamentos = _Dividendos(con, papel.ticker, hoje, limites["busca_dias_max"])
    if papel.data_preco and any(d > papel.data_preco for d, _ in pagamentos.desdobramentos):
        papel = replace(papel, preco=None)      # preço de antes do desdobramento: espera o próximo pregão
    if papel.tipo == "fii":
        contas = _contas_do_fii(pagamentos, papel.preco) | _valor_patrimonial(
            con, papel, pagamentos, hoje, limites)
    else:
        balancos = _Balancos(con, papel.cnpj, hoje, limites["balanco_meses_max"])
        contas = _contas_da_acao(con, papel, balancos, pagamentos, limites)
    cadastro = con.execute("SELECT recuperacao_judicial FROM lp_empresas WHERE cnpj = ?", (papel.cnpj,)).fetchone()
    return Indicadores(
        ticker=papel.ticker, tipo=papel.tipo, preco=papel.preco, volume_medio=papel.volume_medio,
        anos_com_dividendo=sum(pagamentos.no_ano(a) > 0 for a in pagamentos.anos) if pagamentos.buscou else None,
        recuperacao_judicial=bool(cadastro and cadastro[0]), **contas)


def historico(con: sqlite3.Connection, papel: Papel, hoje: date, limites: dict | None = None) -> list[dict]:
    """Os 5 últimos anos fechados, do mais antigo ao mais novo. Dividendo por papel; o resto é da empresa."""
    limites = limites or carregar_limites()
    pagamentos = _Dividendos(con, papel.ticker, hoje, limites["busca_dias_max"])
    balancos = _Balancos(con, papel.cnpj, hoje, limites["balanco_meses_max"])
    anuais = {(mes - 1) // 12: r for (mes, meses), r in balancos.linhas.items() if meses == 12}
    linhas = []
    for ano in pagamentos.anos:
        r = anuais.get(ano)
        linhas.append({
            "ano": ano, "lucro": r and r["lucro"], "receita": r and r["receita"],
            "patrimonio": r and r["patrimonio"],
            "roe": _dividir(r["lucro"], r["patrimonio"]) if r else None,
            "divida_ebitda": _dividir(_divida_liquida(r), _ebitda(r)) if r and papel.tipo == "comum" else None,
            "dividendo": pagamentos.no_ano(ano)})
    return linhas


def pagamentos(con: sqlite3.Connection, papel: Papel, hoje: date, limites: dict | None = None) -> dict | None:
    """Dividendo por papel: {"ate", "anos": 5 fechados e o atual, "meses": os 12 últimos}, em [(quando, reais)].

    None = a busca não foi feita ou é velha demais. Zero só quando não pagou."""
    limites = limites or carregar_limites()
    d = _Dividendos(con, papel.ticker, hoje, limites["busca_dias_max"])
    if not d.buscou:
        return None

    def somar(quando: str) -> float:
        return sum(v for dia, v in d.pagos if dia.startswith(quando))
    fim = 12 * d.ate.year + d.ate.month - 1
    meses = [f"{m // 12}-{m % 12 + 1:02d}" for m in range(fim - 11, fim + 1)]
    return {"ate": d.ate.isoformat(), "anos": [(str(a), somar(str(a))) for a in (*d.anos, d.ate.year)],
            "meses": [(m, somar(m)) for m in meses]}
