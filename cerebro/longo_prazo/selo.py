"""Selo de um papel: regras fixas e visíveis (desenho, seções 4.1 e 4.2).

Só contas: recebe os indicadores e os limites, devolve o selo. A IA não passa por aqui.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from cerebro.longo_prazo.indicadores import Indicadores
from comum.config import PASTA_CONFIG, ErroConfiguracao

NIVEIS = ("aprovada", "quase", "atencao", "fora", "sem_dados")
ANOS_DE_LUCRO = 5
FOLGA = 1e-9   # para a borda exata (0,85 x 1,0) não reprovar por arredondamento do computador

# limites que são parte de um todo (fração entre 0 e 1)
FRACOES = ("dy_min_comum", "dy_min_financeira", "dy_min_fii", "queda_rendimento_max", "roe_min",
           "nota_aprovada", "nota_quase", "nota_atencao", "sem_dado_max", "alerta_dy_max")
OUTROS = ("anos_com_dividendo_min", "meses_pagos_min", "payout_max_comum",
          "payout_max_financeira", "divida_ebitda_max", "pvp_min", "pvp_max",
          "alerta_divida_ebitda")

# seções de metas, carteira e objetivo do mês (desenho, seções 2 e 3): campos em fração
SECOES = {"metas": ("dividendo_mes", "crescimento_min", "crescimento_max", "inflacao"),
          "carteira": ("ativo_max", "setor_max"),
          "objetivo": ("dy_min", "dy_max")}
# campos das mesmas seções em reais ou em quantidade
SECOES_OUTROS = {"carteira": ("patrimonio_min_limites",),
                 "objetivo": ("valor_padrao", "compra_min", "compras_max", "dias_dados_max")}

NOMES = {
    "dividendos": ("Dividendos em 12 meses", "Quanto o papel pagou em relação ao último preço."),
    "constancia": ("Constância", "Quem paga sempre tende a continuar pagando."),
    "sustentacao": ("Dividendo se sustenta", "Pagamento maior que a capacidade costuma cair."),
    "rentabilidade": ("Rentabilidade (ROE)", "Lucro que a empresa tira do próprio patrimônio."),
    "lucro": ("Lucro", "Lucro em todos os anos e crescendo mostra um negócio firme."),
    "divida": ("Dívida", "Anos de geração de caixa (EBITDA) para pagar a dívida."),
    "preco": ("Preço", "Pagar caro diminui o retorno. O preço justo é uma estimativa."),
}


@dataclass(frozen=True)
class Item:
    chave: str
    nome: str
    valor: str
    limite: str
    situacao: str   # passou | reprovou | sem_dado
    essencial: bool
    porque: str


@dataclass(frozen=True)
class Selo:
    nivel: str
    nota: float | None
    itens: tuple[Item, ...]
    alertas: tuple[str, ...]


def _problemas_secoes(dados: dict) -> list[str]:
    """Confere as seções metas, carteira e objetivo."""
    problemas = []
    for secao, campos in SECOES.items():
        valores = dados.get(secao)
        if not isinstance(valores, dict):
            problemas.append(f"falta a seção {secao}")
            continue
        problemas += [f"{secao}.{c} precisa ser um número maior que zero e no máximo 1 (15% se escreve 0.15)"
                      for c in campos if type(valores.get(c)) not in (int, float) or not 0 < valores[c] <= 1]
        problemas += [f"{secao}.{c} precisa ser um número maior que zero" for c in SECOES_OUTROS.get(secao, ())
                      if type(valores.get(c)) not in (int, float) or not valores[c] > 0]
    if problemas:
        return problemas
    if dados["metas"]["crescimento_min"] >= dados["metas"]["crescimento_max"]:
        problemas.append("metas.crescimento_min precisa ser menor que metas.crescimento_max")
    if dados["objetivo"]["dy_min"] >= dados["objetivo"]["dy_max"]:
        problemas.append("objetivo.dy_min precisa ser menor que objetivo.dy_max")
    if type(dados["objetivo"]["compras_max"]) is not int:
        problemas.append("objetivo.compras_max precisa ser um número inteiro")
    dias = dados["objetivo"]["dias_dados_max"]
    if type(dias) is not int or dias < 6:           # no Carnaval, o último preço chega a ter 5 dias
        problemas.append("objetivo.dias_dados_max precisa ser um número inteiro, no mínimo 6")
    setores = dados["carteira"].get("setores_classicos")
    if not (isinstance(setores, dict) and setores and all(
            isinstance(trechos, list) and trechos and all(isinstance(t, str) and t.strip() for t in trechos)
            for trechos in setores.values())):
        problemas.append("carteira.setores_classicos precisa ter setores no formato 'nome: [trecho]'")
    return problemas


def carregar_limites(caminho=None) -> dict:
    """Lê config/longo_prazo.yaml e confere os valores."""
    caminho = Path(caminho or PASTA_CONFIG / "longo_prazo.yaml")
    if not caminho.exists():
        raise ErroConfiguracao(f"Arquivo de configuração não encontrado: {caminho}")
    try:
        dados = yaml.safe_load(caminho.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as erro:
        raise ErroConfiguracao(f"{caminho.name} está mal escrito: confira 'chave: valor' "
                               f"em cada linha. Detalhe: {erro}") from erro
    if not isinstance(dados, dict):
        raise ErroConfiguracao(f"{caminho.name} precisa ser uma lista de 'chave: valor'.")
    faltando = [c for c in FRACOES + OUTROS if c not in dados]
    if faltando:
        raise ErroConfiguracao(f"{caminho.name}: faltam os campos {', '.join(faltando)}")
    problemas = [f"{c} precisa ser um número maior que zero" for c in FRACOES + OUTROS
                 if type(dados[c]) not in (int, float) or not dados[c] > 0]
    if not problemas:
        problemas = [f"{c} precisa ser no máximo 1 (6% se escreve 0.06)"
                     for c in FRACOES if dados[c] > 1]
        if dados["pvp_min"] >= dados["pvp_max"]:
            problemas.append("pvp_min precisa ser menor que pvp_max")
        if not dados["nota_atencao"] < dados["nota_quase"] < dados["nota_aprovada"]:
            problemas.append("precisa valer nota_atencao < nota_quase < nota_aprovada")
    problemas += _problemas_secoes(dados)
    if problemas:
        raise ErroConfiguracao(f"{caminho.name} inválido: " + "; ".join(problemas))
    return dados


# ---------- textos ----------

def _numero(v: float, casas: int = 2) -> str:
    """Formato brasileiro: 1.234,56."""
    return f"{v:,.{casas}f}".translate(str.maketrans(",.", ".,"))


def _curto(v: float) -> str:
    """Até 2 casas, sem zeros sobrando: 6 / 6,4 / 5,99."""
    return _numero(v).rstrip("0").rstrip(",")


def _pct(v: float) -> str:
    return _curto(v * 100) + "%"


def _reais(v: float) -> str:
    return "R$ " + _numero(v)


# ---------- itens ----------
ACOES_ATRASADAS = "a CVM ainda mostra a quantidade de ações de antes do desdobramento ou grupamento"

# Cada função devolve (passou, valor, limite); passou = None quando não há dado.

def _dividendos(ind: Indicadores, lim: dict):
    minimo = lim[f"dy_min_{ind.tipo}"]
    limite = f"mínimo {_pct(minimo)}"
    if ind.dy_12m is None:
        return None, "sem dado", limite
    return ind.dy_12m >= minimo - FOLGA, f"{_pct(ind.dy_12m)} ao ano", limite


def _constancia(ind: Indicadores, lim: dict):
    if ind.tipo == "fii":
        pagos, total, unidade = ind.meses_pagos_12, 12, "meses"
        minimo = lim["meses_pagos_min"]
    else:
        pagos, total, unidade = ind.anos_com_dividendo, 5, "anos"
        minimo = lim["anos_com_dividendo_min"]
    limite = f"mínimo {minimo} de {total} {unidade}"
    if pagos is None:
        return None, "sem dado", limite
    return pagos >= minimo, f"pagou em {pagos} de {total} {unidade}", limite


def _prejuizo(ind: Indicadores) -> bool:
    return ind.lucro_12m is not None and ind.lucro_12m < 0


def _sem_dado_por_acao(ind: Indicadores) -> str:
    return "sem dado" + (f": {ACOES_ATRASADAS}" if ind.acoes_atrasadas else "")


def _sustentacao(ind: Indicadores, lim: dict):
    if ind.tipo == "fii":
        return _rendimento(ind, lim)
    maximo = lim[f"payout_max_{ind.tipo}"]
    limite = f"paga no máximo {_pct(maximo)} do lucro"
    if _prejuizo(ind):
        return False, "prejuízo em 12 meses", limite
    if ind.payout is None:
        return None, _sem_dado_por_acao(ind), limite
    return 0 <= ind.payout <= maximo + FOLGA, f"paga {_pct(ind.payout)} do lucro", limite


def _rendimento(ind: Indicadores, lim: dict):
    queda_max = lim["queda_rendimento_max"]
    limite = f"queda de no máximo {_pct(queda_max)}"
    atual, antes = ind.rendimento_6m, ind.rendimento_6m_anterior
    if atual is None or antes is None or antes <= 0:
        return None, "sem dado", limite
    mudou = atual / antes - 1
    valor = f"{'subiu' if mudou >= 0 else 'caiu'} {_pct(abs(mudou))} em 6 meses"
    return mudou >= -queda_max - FOLGA, valor, limite


def _rentabilidade(ind: Indicadores, lim: dict):
    limite = f"mínimo {_pct(lim['roe_min'])}"
    if _prejuizo(ind):
        return False, "prejuízo em 12 meses", limite
    if ind.patrimonio is not None and ind.patrimonio < 0:
        return False, "patrimônio negativo", limite
    if ind.roe is None:
        return None, "sem dado", limite
    return ind.roe >= lim["roe_min"] - FOLGA, f"{_pct(ind.roe)} ao ano", limite


def _lucro(ind: Indicadores, lim: dict):
    limite = f"positivo nos {ANOS_DE_LUCRO} anos e o último maior que o primeiro"
    lucros = ind.lucros_anuais[-ANOS_DE_LUCRO:]
    if len(lucros) < ANOS_DE_LUCRO:
        return None, "sem dado", limite
    if min(lucros) <= 0:
        return False, "teve ano sem lucro", limite
    cresceu = lucros[-1] > lucros[0]
    return cresceu, "lucro em todos os anos, " + ("cresceu" if cresceu else "não cresceu"), limite


def _divida(ind: Indicadores, lim: dict):
    maximo = lim["divida_ebitda_max"]
    limite = f"no máximo {_curto(maximo)} vezes o EBITDA"
    if ind.divida_liquida is not None and ind.divida_liquida <= 0:
        return True, "caixa maior que a dívida", limite
    if _divida_sem_geracao(ind):
        return False, "EBITDA negativo ou zero, com dívida", limite
    vezes = _vezes_ebitda(ind)
    if vezes is None:
        return None, "sem dado", limite
    return vezes <= maximo + FOLGA, f"{_curto(vezes)} vezes o EBITDA", limite


def _divida_sem_geracao(ind: Indicadores) -> bool:
    """Tem dívida líquida e a operação não gera caixa para pagar."""
    return (ind.divida_liquida is not None and ind.divida_liquida > 0
            and ind.ebitda is not None and ind.ebitda <= 0)


def _vezes_ebitda(ind: Indicadores) -> float | None:
    """Dívida líquida ÷ EBITDA. None = sem dado, caixa líquido ou EBITDA sem sentido."""
    if ind.ebitda is not None and ind.ebitda <= 0:
        return None
    if ind.divida_liquida is not None and ind.ebitda is not None:
        if ind.divida_liquida > 0 and ind.ebitda > 0:
            return ind.divida_liquida / ind.ebitda
        return None
    # sem as duas partes, um índice negativo não diz se é caixa ou EBITDA negativo
    if ind.divida_ebitda is None or ind.divida_ebitda < 0:
        return None
    return ind.divida_ebitda


def _preco(ind: Indicadores, lim: dict):
    if ind.tipo == "fii":
        minimo, maximo = lim["pvp_min"], lim["pvp_max"]
        limite = f"entre {_numero(minimo)} e {_numero(maximo)}"
        if ind.pvp is None:
            return None, "sem dado", limite
        passou = minimo - FOLGA <= ind.pvp <= maximo + FOLGA
        return passou, f"{_numero(ind.pvp)} vezes o valor patrimonial", limite
    justo = ind.preco_justo
    if justo is None:
        limite = _sem_dado_por_acao(ind) if ind.acoes_atrasadas else "abaixo do preço justo"
    elif justo > 0:
        limite = f"abaixo de {_reais(justo)}"
    else:       # Graham não se aplica e o Bazin deu zero: nenhum preço seria justo, e a regra reprova
        negativo = ind.patrimonio is not None and ind.patrimonio < 0
        limite = f"não dá para calcular: {'patrimônio negativo' if negativo else 'prejuízo e nenhum dividendo'}"
    valor = "sem dado" if ind.preco is None else _reais(ind.preco)
    if ind.preco is None or justo is None:
        return None, valor, limite
    return ind.preco < justo - FOLGA, valor, limite


# chave: (conta, é essencial)
ACAO = {"dividendos": (_dividendos, True), "constancia": (_constancia, False),
        "sustentacao": (_sustentacao, True), "rentabilidade": (_rentabilidade, False),
        "lucro": (_lucro, False), "divida": (_divida, True), "preco": (_preco, True)}
REGRAS = {
    "comum": ACAO,
    "financeira": {c: r for c, r in ACAO.items() if c != "divida"},
    "fii": {c: ACAO[c] for c in ("dividendos", "constancia", "sustentacao", "preco")},
}


def _item(chave: str, conta, essencial: bool, ind: Indicadores, lim: dict) -> Item:
    passou, valor, limite = conta(ind, lim)
    situacao = "sem_dado" if passou is None else "passou" if passou else "reprovou"
    nome, porque = NOMES[chave]
    return Item(chave, nome, valor, limite, situacao, essencial, porque)


def _alertas(ind: Indicadores, lim: dict) -> tuple[str, ...]:
    alertas = []
    if _prejuizo(ind):
        alertas.append("Prejuízo nos últimos 12 meses")
    if ind.patrimonio is not None and ind.patrimonio < 0:
        alertas.append("Patrimônio líquido negativo")
    if ind.recuperacao_judicial:
        alertas.append("Empresa em recuperação judicial")
    if ind.dy_12m is not None and ind.dy_12m > lim["alerta_dy_max"] + FOLGA:
        alertas.append(f"Dividendo acima de {_pct(lim['alerta_dy_max'])} ao ano: "
                       "quase sempre preço em queda ou pagamento único")
    if ind.tipo == "comum":
        vezes = _vezes_ebitda(ind)
        if _divida_sem_geracao(ind):
            alertas.append("Tem dívida e o EBITDA é negativo ou zero")
        elif vezes is not None and vezes > lim["alerta_divida_ebitda"] + FOLGA:
            alertas.append(f"Dívida acima de {_curto(lim['alerta_divida_ebitda'])} vezes o EBITDA")
    return tuple(alertas)


def _nivel(itens: tuple[Item, ...], nota: float | None, alertas: int, lim: dict) -> str:
    """Do pior para o melhor: quando duas linhas servem, vale a primeira."""
    abaixo = nota is not None and nota < lim["nota_atencao"] - FOLGA
    if alertas >= 2 or (alertas and abaixo):
        return "fora"
    if alertas:
        return "atencao"
    faltam = sum(i.situacao == "sem_dado" for i in itens) / len(itens)
    if nota is None or faltam > lim["sem_dado_max"] + FOLGA:
        return "sem_dados"
    if abaixo:
        return "fora"
    if nota < lim["nota_quase"] - FOLGA:
        return "atencao"
    essenciais_ok = all(i.situacao == "passou" for i in itens if i.essencial)
    if essenciais_ok and nota >= lim["nota_aprovada"] - FOLGA:
        return "aprovada"
    return "quase"


def avaliar(ind: Indicadores, limites: dict) -> Selo:
    """A nota é a parte dos itens COM dado que passou; None se nenhum tem dado."""
    itens = tuple(_item(c, conta, essencial, ind, limites)
                  for c, (conta, essencial) in REGRAS[ind.tipo].items())
    com_dado = [i for i in itens if i.situacao != "sem_dado"]
    nota = sum(i.situacao == "passou" for i in com_dado) / len(com_dado) if com_dado else None
    alertas = _alertas(ind, limites)
    return Selo(_nivel(itens, nota, len(alertas), limites), nota, itens, alertas)
