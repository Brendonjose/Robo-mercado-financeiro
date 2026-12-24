"""Busca do mês: quem atende ao pedido, quem chegou perto e as compras sugeridas (desenho, seção 3.2).

Só contas sobre os selos já prontos. O robô só sugere: nenhuma ordem sai daqui.
Sem dado nunca passa num filtro pedido nem vira sugestão.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from itertools import zip_longest
from typing import TYPE_CHECKING

from cerebro.investimentos.banco import sem_acento
from cerebro.longo_prazo import analise as regras
from cerebro.longo_prazo.selo import ANOS_DE_LUCRO, FOLGA, NIVEIS, _curto, _pct, carregar_limites

if TYPE_CHECKING:
    from cerebro.longo_prazo.objetivo import Objetivo

SEM_DADO = math.inf         # distância de quem não tem o dado: o mais longe possível
ENTRE_SETORES = " | "       # Objetivo.setor pode ter vários nomes oficiais num texto só
PALAVRAS_SOLTAS = {"setor", "empresa", "de", "do", "da", "dos", "das", "e", "o", "a", "os", "as"}
PLURAIS = (("oes", "ao"), ("ais", "al"), ("eis", "el"), ("res", "r"), ("ns", "m"), ("s", ""))
LETRAS_MIN = 4              # "telecom" já acha "Telecomunicações"; menos letras que isso só valem se a palavra for igual
RAIZ_DO_CODIGO = 4          # TAEE3, TAEE4 e TAEE11 são a mesma empresa
AUSENTES = (regras.FALTA_ACOES, regras.FALTA_FII, regras.FALTA_CLASSICOS)
MOTIVOS = {regras.FALTA_ACOES: "a carteira ainda não tem ações",
           regras.FALTA_FII: "a carteira ainda não tem fundos imobiliários",
           regras.FALTA_CLASSICOS: "é de um setor que costuma pagar dividendos e que não achei na carteira",
           regras.FALTA_DIVIDENDOS: "paga mais que a meta de dividendos",
           regras.FALTA_CRESCIMENTO: f"o lucro cresceu em {ANOS_DE_LUCRO} anos"}


@dataclass(frozen=True)
class Compra:
    ticker: str
    cotas: int
    preco: float        # reais
    total: int          # centavos
    motivo: str


@dataclass(frozen=True)
class _Falta:
    """Um filtro que o ativo não atende. `distancia` é relativa ao que foi pedido."""

    texto: str
    distancia: float
    escolha: bool = False       # setor ou o que falta: não dá para afrouxar aos poucos


# ---------- o que falta na carteira ----------

def _preenche(s: dict, lacuna: str, limites: dict) -> bool:
    """O ativo ajuda neste item de analise["falta"]?"""
    ind, fii = s["indicadores"], s["tipo"] == "fii"
    if lacuna == regras.FALTA_FII:
        return fii
    if lacuna == regras.FALTA_ACOES:
        return not fii
    if lacuna == regras.FALTA_CLASSICOS:
        return not fii and regras.tem_classico({regras.setor_do_selo(s)}, limites["carteira"]["setores_classicos"])
    if lacuna == regras.FALTA_DIVIDENDOS:
        return ind.get("dy_12m") is not None and ind["dy_12m"] > 12 * limites["metas"]["dividendo_mes"] + FOLGA
    if lacuna == regras.FALTA_CRESCIMENTO:
        return any(i["chave"] == "lucro" and i["situacao"] == "passou" for i in s["itens"])
    return False


def _lacunas(analise: dict) -> list[str]:
    return [i["titulo"] for i in analise["falta"]]


def ausentes_pedidos(o: Objetivo, analise: dict | None) -> list[str]:
    """Tipos e setores que faltam na carteira e cabem no tipo pedido. Vazio = nada falta: ninguém preenche."""
    if analise is None:
        raise ValueError("O pedido é o que falta na carteira: sem a análise da carteira não dá para filtrar.")
    fora = {"acoes": {regras.FALTA_FII}, "fiis": {regras.FALTA_ACOES, regras.FALTA_CLASSICOS}}.get(o.tipo, set())
    return [t for t in _lacunas(analise) if t in AUSENTES and t not in fora]


# ---------- setor ----------

def juntar_setores(nomes: list[str]) -> str | None:
    """Vários nomes oficiais no formato de Objetivo.setor. Lista vazia = None (tanto faz)."""
    return ENTRE_SETORES.join(nomes) or None


def setores_pedidos(o: Objetivo) -> list[str]:
    return [regras.nome_do_setor(n) for n in (o.setor or "").split(ENTRE_SETORES.strip()) if n.strip()]


def _singular(palavra: str) -> str:
    if len(palavra) >= LETRAS_MIN:
        for plural, singular in PLURAIS:
            if palavra.endswith(plural):
                return palavra.removesuffix(plural) + singular
    return palavra


def _palavras(texto: str) -> list[str]:
    """'Setor de Bancos' -> ['banco']."""
    palavras = [_singular(p) for p in re.findall(r"[a-z0-9]+", sem_acento(texto))]
    return [p for p in palavras if p not in PALAVRAS_SOLTAS]


def _contem(nome: str, procuradas: list[str]) -> bool:
    """Todas as palavras procuradas estão no nome, inteiras ou pelo começo?"""
    do_nome = _palavras(nome)
    return all(any(n == p or (len(p) >= LETRAS_MIN and n.startswith(p)) for n in do_nome) for p in procuradas)


def _um_setor(texto: str, oficiais: list[str], limites: dict) -> list[str]:
    """Os nomes oficiais que combinam; o exato vem primeiro."""
    procuradas = _palavras(regras.nome_do_setor(texto)) if texto.strip() else []
    if procuradas == ["fii"]:
        procuradas = _palavras(regras.SETOR_FII)
    if not procuradas:
        return []
    escrito = " ".join(procuradas)
    sinonimos = {nome: trechos for nome, trechos in limites["carteira"]["setores_classicos"].items()
                 if _contem(nome, procuradas) or any(sem_acento(t) in escrito for t in trechos)}
    sinonimos |= {nome: s["cvm"] for nome, s in limites.get("sinonimos_setor", {}).items()
                  if _contem(" ".join(s["digitado"]), procuradas)}
    achados = [n for n in oficiais if _contem(n, procuradas) or regras.tem_classico({n}, sinonimos)]
    return sorted(achados, key=lambda n: (_palavras(n) != procuradas, sem_acento(n)))


def achar_setor(texto: str, selos: list[dict]) -> list[str]:
    """Nomes oficiais, entre os setores dos selos, que combinam com o que a pessoa escreveu.

    Os setores clássicos e os sinônimos do yaml ajudam: "seguro" acha "Seguradoras". "Energia e bancos" são dois
    setores, na ordem escrita; "petróleo e gás" é um só, porque existe um nome oficial com a frase inteira."""
    limites = carregar_limites()
    oficiais = list({sem_acento(n): n for n in map(regras.setor_do_selo, selos) if n != regras.SEM_SETOR}.values())
    todas = _palavras(regras.nome_do_setor(texto))
    if any(_contem(n, todas) for n in oficiais):
        return _um_setor(texto, oficiais, limites)
    partes = re.split(r",|\be\b", texto, flags=re.IGNORECASE)
    return list(dict.fromkeys(n for parte in partes for n in _um_setor(parte, oficiais, limites)))


# ---------- filtros ----------

def _do_tipo(o: Objetivo, s: dict) -> bool:
    return o.tipo == "ambos" or (o.tipo == "fiis") == (s["tipo"] == "fii")


def _minimo(nome: str, valor: float | None, pedido: float | None) -> list[_Falta]:
    if pedido is None or (valor is not None and valor >= pedido - FOLGA):
        return []
    if valor is None:
        return [_Falta(f"{nome} sem dado; você pediu no mínimo {_pct(pedido)} ao ano", SEM_DADO)]
    tem, quer = regras.pct_sem_empate(valor, pedido)
    return [_Falta(f"{nome} está em {tem}; você pediu no mínimo {quer} ao ano", (pedido - valor) / (pedido or 1))]


def teve_prejuizo(ind: dict) -> bool:
    return ind.get("lucro_12m") is not None and ind["lucro_12m"] < 0


def _pl(ind: dict, pedido: float | None) -> list[_Falta]:
    valor = ind.get("pl")
    if pedido is None or (valor is not None and valor <= pedido + FOLGA):
        return []
    if valor is None:
        porque = "Sem P/L, porque teve prejuízo" if teve_prejuizo(ind) else "P/L sem dado"
        return [_Falta(f"{porque}; você pediu no máximo {_curto(pedido)}", SEM_DADO)]
    tem, quer = regras.sem_empate(valor, pedido)
    return [_Falta(f"P/L está em {tem}; você pediu no máximo {quer}", (valor - pedido) / pedido)]


def _o_que_faltou(o: Objetivo, s: dict, ausentes: list[str] | None, limites: dict) -> list[_Falta]:
    ind, setor, faltou = s["indicadores"], regras.setor_do_selo(s), []
    pedidos = setores_pedidos(o)
    if pedidos and sem_acento(setor) not in map(sem_acento, pedidos):
        faltou.append(_Falta(f"O setor é {setor}; você pediu {' ou '.join(pedidos)}", 1, escolha=True))
    if ausentes is not None and not any(_preenche(s, t, limites) for t in ausentes):
        faltou.append(_Falta("Não é de um tipo ou setor que preenche o que falta na carteira", 1, escolha=True))
    faltou += _minimo("Dividendo", ind.get("dy_12m"), o.dy_min)
    if s["tipo"] != "fii":          # FII não tem P/L nem ROE
        faltou += _pl(ind, o.pl_max) + _minimo("ROE", ind.get("roe"), o.roe_min)
    return faltou


def _ordem(s: dict) -> tuple:
    """Selo, depois nota, depois dividendo; quem não tem o dado vai para o fim."""
    nota, dy = s["nota"], s["indicadores"].get("dy_12m")
    return (NIVEIS.index(s["nivel"]), -nota if nota is not None else 1, -dy if dy is not None else 1, s["ticker"])


def filtrar(o: Objetivo, selos: list[dict], analise: dict | None, limites: dict | None = None) -> list[dict]:
    """Os que atendem ao pedido, de qualquer nível de selo, do melhor para o pior.

    `analise` é obrigatória quando o pedido é "o que falta na minha carteira"; se nada falta, ninguém passa."""
    limites, ausentes = limites or carregar_limites(), ausentes_pedidos(o, analise) if o.o_que_falta else None
    return sorted((s for s in selos if _do_tipo(o, s) and not _o_que_faltou(o, s, ausentes, limites)), key=_ordem)


def primeiros(o: Objetivo, passaram: list[dict], n: int = 10) -> list[dict]:
    """Os `n` primeiros da lista. Pedido com os dois tipos: dentro de cada selo, uma ação, um FII, uma ação..., cada
    grupo na ordem que já tinha. Sem isso os FIIs, que pagam mais dividendo, tomam a lista toda. Quando um grupo acaba,
    segue o outro. O selo vem antes: nenhum "Quase lá" passa na frente de um Aprovada."""
    if o.tipo != "ambos":
        return passaram[:n]
    lista = []
    for nivel in NIVEIS:
        acoes, fiis = ([s for s in passaram if s["nivel"] == nivel and (s["tipo"] == "fii") == fii] for fii in (False, True))
        lista += [s for par in zip_longest(acoes, fiis) for s in par if s is not None]
    return lista[:n]


def contar(passaram: list[dict]) -> dict:
    return {"total": len(passaram), "aprovadas": sum(s["nivel"] == "aprovada" for s in passaram)}


def mais_proximos(o: Objetivo, selos: list[dict], n: int = 5, analise: dict | None = None,
                  limites: dict | None = None) -> list[dict]:
    """Quem chegou mais perto do pedido, sempre do tipo pedido, com `faltou` em português.

    Primeiro os do setor pedido, depois quem falhou em menos filtros, depois quem errou por menos.
    `analise` é obrigatória quando o pedido é "o que falta na minha carteira"; se nada falta, a lista vem vazia."""
    limites, ausentes = limites or carregar_limites(), ausentes_pedidos(o, analise) if o.o_que_falta else None
    if ausentes == []:
        return []
    perto = []
    for s in selos:
        faltou = _o_que_faltou(o, s, ausentes, limites) if _do_tipo(o, s) else []
        if faltou:
            chave = (any(f.escolha for f in faltou), len(faltou), sum(f.distancia for f in faltou), _ordem(s))
            perto.append((chave, {**s, "faltou": [f.texto for f in faltou]}))
    return [s for _, s in sorted(perto, key=lambda x: x[0])[:n]]


# ---------- dividendo que está saindo da conta ----------

def cai_do_minimo(s: dict, limites: dict) -> bool:
    """Ação que hoje paga o mínimo do selo e deixa de pagar em 30 dias, se nada novo for pago. Sem dado = não se sabe."""
    ind = s["indicadores"]
    dy, depois = ind.get("dy_12m"), ind.get("dy_12m_em_30_dias")
    if s["tipo"] == "fii" or dy is None or depois is None:
        return False
    minimo = limites[f"dy_min_{s['tipo']}"] - FOLGA
    return depois < minimo <= dy


_cai_do_minimo = cai_do_minimo      # nome antigo, até o site trocar


def ressalva_dividendo(s: dict, limites: dict) -> str | None:
    """Uma frase para mostrar ao lado da ação cujo dividendo do ano engana. None = nada a dizer."""
    ind, lim = s["indicadores"], limites["indicadores"]
    if cai_do_minimo(s, limites):
        hoje, depois = regras.pct_sem_empate(ind["dy_12m"], ind["dy_12m_em_30_dias"])
        return (f"Atenção: o dividendo de 12 meses cai de {hoje} para {depois} em {lim['dividendo_dias_a_frente']} dias, "
                "se não vier outro pagamento, porque pagamento antigo sai da conta.")
    maior = ind.get("maior_pagamento_12m")
    if s["tipo"] != "fii" and maior is not None and maior >= lim["pagamento_unico_min"] - FOLGA:
        return "Quase todo o dividendo do ano veio de um pagamento só."
    return None


# ---------- sugestão de compra ----------

def _centavos(s: dict) -> int:
    """Preço em centavos; 0 = sem preço que sirva."""
    preco = s["indicadores"].get("preco")
    return round(preco * 100) if preco is not None and math.isfinite(preco) and preco > 0 else 0


def _espaco(tem: float, patrimonio: float, limite: float, piso: float) -> float:
    """Quanto ainda cabe, em centavos, para `tem` ficar no limite.

    A base é o maior entre a carteira já com a compra e o piso."""
    com_a_compra = math.inf if limite >= 1 else (limite * patrimonio - tem) / (1 - limite)
    return max(limite * piso - tem, com_a_compra)


class _Cesta:
    """As compras do mês enquanto são montadas: {ticker: (selo, cotas, motivo)}."""

    def __init__(self, valor: int, analise: dict, limites: dict, patrimonio: int):
        self.livre, self.patrimonio, self.lim = valor, patrimonio, limites["carteira"]
        self.piso = 100 * self.lim["patrimonio_min_limites"]
        self.ativos = {t: v * patrimonio for t, v in analise["por_ativo"].items()}
        self.setores: dict[str, float] = {}
        for nome, v in analise["por_setor"].items():
            self.setores[sem_acento(nome)] = self.setores.get(sem_acento(nome), 0) + v * patrimonio
        self.no_setor: dict[str, int] = {}          # já comprado neste mês
        self.itens: dict[str, tuple[dict, int, str]] = {}

    def cotas_que_cabem(self, s: dict) -> int:
        """Pelo dinheiro que sobrou e pelos dois limites. Conta como se só o ativo, ou só o setor, fosse
        comprado: assim o limite vale mesmo se o Brendon não fizer as outras compras."""
        ticker, setor, preco = s["ticker"], sem_acento(regras.setor_do_selo(s)), _centavos(s)
        ja_ativo = self.itens[ticker][1] * preco if ticker in self.itens else 0
        ja_setor = self.no_setor.get(setor, 0)
        cabe = min(self.livre,
                   _espaco(self.ativos.get(ticker, 0) + ja_ativo, self.patrimonio + ja_ativo,
                           self.lim["ativo_max"], self.piso),
                   _espaco(self.setores.get(setor, 0) + ja_setor, self.patrimonio + ja_setor,
                           self.lim["setor_max"], self.piso))
        return max(0, math.floor((cabe + 0.01) / preco))        # 0,01 centavo de folga para a borda exata

    def comprar(self, s: dict, cotas: int, motivo: str = "") -> None:
        antes = self.itens.get(s["ticker"], (s, 0, motivo))
        self.itens[s["ticker"]] = (s, antes[1] + cotas, antes[2])
        setor, total = sem_acento(regras.setor_do_selo(s)), cotas * _centavos(s)
        self.no_setor[setor] = self.no_setor.get(setor, 0) + total
        self.livre -= total


def _ressalvas(s: dict, ajuda: list[str], analise: dict, limites: dict) -> str:
    """O que não dá para saber por causa de ativos da carteira sem setor conhecido. FII sempre tem setor."""
    if s["tipo"] == "fii":
        return ""
    texto = ""
    sem_setor = next((i["numeros"].get("sem_setor") for i in analise["falta"]
                      if i["titulo"] == regras.FALTA_CLASSICOS), 0)
    if sem_setor and regras.FALTA_CLASSICOS in ajuda:
        texto += f" Ações sem setor conhecido na carteira: {sem_setor}; alguma pode ser de um desses."
    parte = analise["por_setor"].get(regras.SEM_SETOR, 0)
    if parte > 0:
        texto += (f" Atenção: {_pct(parte)} da carteira está em ativos sem setor conhecido, que não entram na conta "
                  f"do limite de {_pct(limites['carteira']['setor_max'])} por setor.")
    return texto


def _motivo(s: dict, ajuda: list[str], analise: dict, limites: dict) -> str:
    dy = s["indicadores"].get("dy_12m")
    texto = "Selo Aprovada" + (f", paga {_pct(dy)} ao ano em dividendos." if dy is not None else ".")
    texto += f" Ajuda no que falta: {'; '.join(MOTIVOS[t] for t in ajuda)}." if ajuda else ""
    dividendo = ressalva_dividendo(s, limites)
    return texto + _ressalvas(s, ajuda, analise, limites) + (f" {dividendo}" if dividendo else "")


def _montar(quantas: int, minimo: int, candidatos: list[dict], analise: dict, cesta: _Cesta,
            limites: dict) -> _Cesta | None:
    """Tenta `quantas` compras de pelo menos `minimo` centavos cada. None = não deu.

    Preferência: tipo ou setor que a carteira não tem, depois as metas que estão baixas, depois a ordem da lista."""
    restam, pendentes = list(candidatos), _lacunas(analise)
    while restam and len(cesta.itens) < quantas:
        ajuda = {s["ticker"]: [t for t in pendentes if _preenche(s, t, limites)] for s in restam}
        melhor = max(restam, key=lambda s: (sum(t in AUSENTES for t in ajuda[s["ticker"]]), len(ajuda[s["ticker"]])))
        restam.remove(melhor)
        preco, parte = _centavos(melhor), cesta.livre // (quantas - len(cesta.itens))
        precisa, cabem = max(1, math.ceil(minimo / preco)), cesta.cotas_que_cabem(melhor)
        if cabem < precisa:
            continue
        cesta.comprar(melhor, min(cabem, max(precisa, parte // preco)),
                      _motivo(melhor, ajuda[melhor["ticker"]], analise, limites))
        # tipo ou setor já atendido não puxa outra compra igual
        pendentes = [t for t in pendentes if t not in AUSENTES or t not in ajuda[melhor["ticker"]]]
        raiz = melhor["ticker"][:RAIZ_DO_CODIGO]
        restam = [s for s in restam if s["ticker"][:RAIZ_DO_CODIGO] != raiz]
    if len(cesta.itens) < quantas:
        return None
    for s, _, _ in list(cesta.itens.values()):                  # a sobra vira mais cotas, na ordem de preferência
        cesta.comprar(s, cesta.cotas_que_cabem(s))
    return cesta


def sugerir(o: Objetivo, passaram: list[dict], analise: dict, limites: dict, patrimonio: int) -> list[Compra]:
    """De 0 a 3 compras em cotas inteiras que cabem no valor do mês, só de selo Aprovada.

    `patrimonio`: valor da carteira inteira em centavos (metas.medir()["valor"]). Vem separado porque a análise
    só tem percentuais. Divide em mais de uma compra só se cada uma tiver um valor que faça diferença."""
    alvo = limites["objetivo"]
    candidatos = [s for s in passaram if s["nivel"] == "aprovada" and _centavos(s)
                  and not cai_do_minimo(s, limites)
                  and regras.setor_do_selo(s) != regras.SEM_SETOR       # sem o setor não dá para conferir o limite
                  and not regras.passou_do_limite(analise, s["ticker"], regras.setor_do_selo(s))]
    minimo = round(100 * alvo["compra_min"])
    tentativas = [(n, minimo) for n in range(alvo["compras_max"], 0, -1)] + [(1, 1)]
    for quantas, piso in tentativas:
        cesta = _montar(quantas, piso, candidatos, analise,
                        _Cesta(o.valor, analise, limites, patrimonio), limites)
        if cesta:
            return [Compra(s["ticker"], cotas, _centavos(s) / 100, cotas * _centavos(s), motivo)
                    for s, cotas, motivo in cesta.itens.values()]
    return []
