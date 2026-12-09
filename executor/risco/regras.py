"""Regras de risco: o "porteiro" que confere TODA ordem antes de ela ir para a corretora.

Ficam fora do modelo de machine learning (o modelo não consegue desligá-las).
Valores em config/risco.yaml. Cada regra tem teste em tests/test_risco.py.

Regras (seção 8 do briefing):
- robô PARADO (/parar) ou sem conexão (heartbeat) -> não abre posição nova
- stop diário atingido -> não abre posição nova até o dia seguinte
- toda compra nasce com stop abaixo do preço
- perda no stop <= risco por operação (% do capital)
- valor da ordem <= % máximo do capital e <= caixa disponível
- máximo de posições abertas e de ordens por dia
- só ativos operáveis (config/ativos.yaml)
- sanidade: quantidade inteira positiva, preço positivo e perto do último preço conhecido
Vendas que só reduzem posição são sempre permitidas (reduzir risco nunca é bloqueado),
exceto quando a quantidade é absurda.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from comum.config import Configuracao, Risco

TOLERANCIA_RISCO = 1.01          # 1% de folga por arredondamento
DESVIO_MAXIMO_PRECO = 0.10       # preço da ordem a mais de 10% do último preço = absurdo
ACAO = re.compile(r"^[A-Z]{4}(3|4|5|6|11)F?$")   # ex.: PETR4, VALE3, TAEE11, PETR4F (fracionário)


@dataclass
class Ordem:
    ativo: str
    lado: str                    # "compra" ou "venda"
    qtd: int
    preco: float                 # preço esperado (referência)
    stop: float | None = None    # obrigatório na compra


@dataclass
class Contexto:
    capital: float                         # patrimônio atual
    caixa: float                           # dinheiro disponível
    posicoes: dict[str, int] = field(default_factory=dict)    # ativo -> quantidade
    ordens_hoje: int = 0
    resultado_dia: float = 0.0             # R$ (negativo = perda)
    ligado: bool = True                    # robô liberado (/retomar)
    conectado: bool = True                 # heartbeat do cérebro e do MT5 em dia
    ultimo_preco: dict[str, float] = field(default_factory=dict)


@dataclass
class Veredito:
    aprovada: bool
    motivos: list[str]

    def __bool__(self) -> bool:
        return self.aprovada


def tamanho_posicao(capital: float, caixa: float, preco: float, stop: float, risco: Risco) -> int:
    """Quantidade inteira tal que a perda no stop não passe do risco por operação,
    respeitando o valor máximo por ordem e o caixa. 0 = não dá para comprar."""
    if preco <= 0 or stop <= 0 or stop >= preco:
        return 0
    por_risco = capital * risco.risco_por_operacao_pct / 100 / (preco - stop)
    por_valor = min(capital * risco.max_valor_por_ordem_pct / 100, caixa) / preco
    return max(0, math.floor(min(por_risco, por_valor)))


def stop_diario_atingido(resultado_dia: float, capital: float, risco: Risco) -> bool:
    return resultado_dia <= -capital * risco.stop_diario_pct / 100


def ativo_operavel(ativo: str, cfg: Configuracao) -> bool:
    raiz = ativo[:3]
    if raiz in cfg.ativos.get("futuros", {}):
        return raiz in cfg.futuros_operaveis()
    return cfg.opera_acoes() and bool(ACAO.match(ativo))


def validar(ordem: Ordem, ctx: Contexto, cfg: Configuracao) -> Veredito:
    r = cfg.risco
    motivos: list[str] = []
    m = motivos.append

    # sanidade (vale para compra e venda)
    if ordem.lado not in ("compra", "venda"):
        m(f"lado inválido: {ordem.lado!r}")
    if not isinstance(ordem.qtd, int) or isinstance(ordem.qtd, bool) or ordem.qtd <= 0:
        m(f"quantidade inválida: {ordem.qtd!r}")
    if not (isinstance(ordem.preco, (int, float)) and math.isfinite(ordem.preco) and ordem.preco > 0):
        m(f"preço inválido: {ordem.preco!r}")
    elif ordem.ativo in ctx.ultimo_preco:
        ref = ctx.ultimo_preco[ordem.ativo]
        if abs(ordem.preco / ref - 1) > DESVIO_MAXIMO_PRECO:
            m(f"preço R$ {ordem.preco:.2f} longe demais do último preço R$ {ref:.2f}")
    if motivos:
        return Veredito(False, motivos)

    if ordem.lado == "venda":
        tenho = ctx.posicoes.get(ordem.ativo, 0)
        if ordem.qtd > tenho:
            m(f"venda de {ordem.qtd} maior que a posição ({tenho}): o robô não vende a descoberto")
        return Veredito(not motivos, motivos)

    # compra: abre ou aumenta risco
    if not ctx.ligado:
        m("robô PARADO (/parar): não abre posição nova")
    if not ctx.conectado:
        m("sem conexão com o cérebro ou com o MT5: não abre posição nova")
    if stop_diario_atingido(ctx.resultado_dia, ctx.capital, r):
        m(f"stop diário atingido (perda de R$ {-ctx.resultado_dia:.2f} no dia)")
    if not ativo_operavel(ordem.ativo, cfg):
        m(f"{ordem.ativo} não é operável (config/ativos.yaml)")
    if ordem.stop is None:
        if r.stop_obrigatorio:
            m("compra sem stop: toda ordem precisa nascer com stop")
    elif not (0 < ordem.stop < ordem.preco):
        m(f"stop R$ {ordem.stop:.2f} precisa ficar abaixo do preço R$ {ordem.preco:.2f}")
    else:
        perda = (ordem.preco - ordem.stop) * ordem.qtd
        limite = ctx.capital * r.risco_por_operacao_pct / 100
        if perda > limite * TOLERANCIA_RISCO:
            m(f"perda no stop R$ {perda:.2f} passa do risco por operação (R$ {limite:.2f})")
    valor = ordem.preco * ordem.qtd
    if valor > ctx.capital * r.max_valor_por_ordem_pct / 100 * TOLERANCIA_RISCO:
        m(f"valor R$ {valor:.2f} passa de {r.max_valor_por_ordem_pct:g}% do capital")
    if valor > ctx.caixa:
        m(f"saldo insuficiente: ordem de R$ {valor:.2f}, caixa de R$ {ctx.caixa:.2f}")
    if ordem.ativo not in ctx.posicoes and len(ctx.posicoes) >= r.max_posicoes_abertas:
        m(f"já há {len(ctx.posicoes)} posições abertas (máximo {r.max_posicoes_abertas})")
    if ctx.ordens_hoje >= r.max_ordens_por_dia:
        m(f"limite de {r.max_ordens_por_dia} ordens por dia atingido")
    return Veredito(not motivos, motivos)
