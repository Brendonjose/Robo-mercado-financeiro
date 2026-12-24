"""Análise da carteira de longo prazo: o que falta, o que passou do limite e o que piorou (desenho, seção 3.3).

Só regras e só percentuais: nenhum valor em reais sai daqui, porque estes textos podem ir para a IA.
O robô corrige com dinheiro novo: diz para onde mandar os próximos aportes e nunca manda se desfazer de nada.
"""

from __future__ import annotations

from datetime import date

from cerebro.investimentos import banco, carteira
from cerebro.longo_prazo import metas
from cerebro.longo_prazo.selo import FOLGA, NIVEIS, _curto, _numero, _pct

MAXIMO_FALTA = 5
SEM_SETOR = "Sem setor"
SETOR_FII = banco.NOMES_TIPO["FII"]
RENDA_FIXA = "Renda fixa"
TIPO_DO_SELO = {"comum": "Ações", "financeira": "Ações", "fii": "FII"}
PREFIXO_CVM = "Emp. Adm. Part. - "      # holding: "Emp. Adm. Part. - Energia Elétrica" é energia elétrica
# títulos do que falta: a estratégia e a busca do mês (busca.py) reconhecem a falta por eles
FALTA_DIVIDENDOS = "Dividendos abaixo da meta"
FALTA_CRESCIMENTO = "Crescimento abaixo da meta"
FALTA_ACOES = "Nenhuma ação"
FALTA_FII = "Nenhum fundo imobiliário"
FALTA_CLASSICOS = "Setores que costumam pagar dividendos"
NOME_NIVEL = dict(zip(NIVEIS, ("Aprovada", "Quase lá", "Atenção", "Fora", "Sem dados")))


def _item(titulo: str, texto: str, numeros: dict) -> dict:
    return {"titulo": titulo, "texto": texto, "numeros": numeros}


def nome_do_setor(setor: str | None) -> str:
    """O setor da CVM sem o prefixo de holding; vazio vira "Sem setor"."""
    setor = (setor or "").strip().removeprefix(PREFIXO_CVM)
    return SEM_SETOR if not setor or banco.sem_acento(setor).startswith("sem setor") else setor


def setor_do_selo(selo: dict) -> str:
    """FIIs contam como um setor só."""
    return SETOR_FII if selo["tipo"] == "fii" else nome_do_setor(selo.get("setor"))


def _tipo_e_setor(p: carteira.Posicao, selo: dict | None) -> tuple[str, str]:
    tipo = TIPO_DO_SELO.get(selo["tipo"], p.tipo) if selo else p.tipo
    if tipo == "FII":
        return tipo, SETOR_FII
    if tipo == RENDA_FIXA:
        return tipo, RENDA_FIXA
    return tipo, nome_do_setor((selo or {}).get("setor"))


def _partes(valores: dict[str, int], total: int) -> dict[str, float]:
    """Fração de cada um no total, da maior para a menor."""
    return {k: v / total if total else 0.0 for k, v in sorted(valores.items(), key=lambda x: (-x[1], x[0]))}


# ---------- o que falta ----------

def _abaixo_da_meta(titulo: str, atual: float | None, meta: float, periodo: str) -> list[dict]:
    # compara com as casas que a tela mostra, para não dizer "0,8%, abaixo da meta de 0,8%"
    if atual is None or round(atual, 4) >= meta:
        return []
    pontos = _curto(100 * (meta - atual))       # diferença entre duas porcentagens é em pontos, não em %
    falta = "falta 1 ponto" if pontos == "1" else f"faltam {pontos} pontos"
    return [_item(titulo,
                  f"Está em {_pct(atual)} {periodo}. A meta é {_pct(meta)}: {falta}.",
                  {"atual": atual, "meta": meta, "falta": meta - atual})]


def tem_classico(setores: set[str], classicos: dict) -> bool:
    trechos = [banco.sem_acento(t) for lista in classicos.values() for t in lista]
    return any(t in banco.sem_acento(s) for s in setores for t in trechos)


def _falta(medidas: dict, tipos: list[str], setores_acoes: list[str], limites: dict) -> list[dict]:
    alvo = limites["metas"]
    itens = _abaixo_da_meta(FALTA_DIVIDENDOS, medidas["dividendo_mes"], alvo["dividendo_mes"], "ao mês")
    itens += _abaixo_da_meta(FALTA_CRESCIMENTO, medidas["crescimento_12m"], alvo["crescimento_min"], "em 12 meses")
    if "Ações" not in tipos:
        itens.append(_item(FALTA_ACOES, "A carteira não tem ações.", {"quantidade": 0}))
    if "FII" not in tipos:
        itens.append(_item(FALTA_FII, "A carteira não tem fundos imobiliários (FIIs).",
                           {"quantidade": 0}))
    classicos = limites["carteira"]["setores_classicos"]
    if not tem_classico(set(setores_acoes), classicos):
        texto = f"Não achei na carteira nenhum destes setores: {', '.join(classicos)}."
        sem_setor = setores_acoes.count(SEM_SETOR)
        if sem_setor:
            texto += f" Ações sem setor conhecido: {sem_setor}; alguma delas pode ser de um desses."
        itens.append(_item(FALTA_CLASSICOS, texto,
                           {"quantidade": 0, "sem_setor": sem_setor}))
    return itens[:MAXIMO_FALTA]


# ---------- o que passou do limite ----------

def _acima(partes: dict[str, float], limite: float, livres: set[str]) -> dict[str, float]:
    return {k: v for k, v in partes.items() if v > limite + FOLGA and k not in livres}


def sem_empate(a: float, b: float) -> tuple[str, str]:
    """Os dois números com as casas que faltarem para não parecerem iguais: 15,002 e 15, não 15 e 15."""
    for casas in range(2, 8):
        textos = tuple(_numero(v, casas).rstrip("0").rstrip(",") for v in (a, b))
        if textos[0] != textos[1]:
            break
    return textos


def pct_sem_empate(a: float, b: float) -> tuple[str, str]:
    a, b = sem_empate(a * 100, b * 100)
    return a + "%", b + "%"


def _pct_acima(v: float, limite: float) -> str:
    return pct_sem_empate(v, limite)[0]


def _passou(ativos: dict[str, float], setores: dict[str, float], lim: dict) -> list[dict]:
    itens = [_item(f"{t}: {_pct_acima(v, lim['ativo_max'])} da carteira",
                   f"O limite por ativo é {_pct(lim['ativo_max'])}. Reveja esta posição.",
                   {"parte": v, "limite": lim["ativo_max"]}) for t, v in ativos.items()]
    return itens + [_item(f"Setor {s}: {_pct_acima(v, lim['setor_max'])} da carteira",
                          f"O limite por setor é {_pct(lim['setor_max'])}. Reveja as posições deste setor.",
                          {"parte": v, "limite": lim["setor_max"]}) for s, v in setores.items()]


def passou_do_limite(analise: dict, ticker: str, setor: str) -> bool:
    """O ativo ou o setor dele está na lista `passou`? Reconhece pelo começo do título."""
    inicios = tuple(banco.sem_acento(t) + ": " for t in (ticker, f"Setor {setor}"))
    return any(banco.sem_acento(i["titulo"]).startswith(inicios) for i in analise["passou"])


# ---------- o que piorou ----------

def _caiu(antes: str, agora: str) -> bool:
    """Quem não tinha dados não tem com o que comparar; de "fora" para "sem dados" não é queda."""
    if antes == "sem_dados" or (antes, agora) == ("fora", "sem_dados"):
        return False
    return NIVEIS.index(agora) > NIVEIS.index(antes)


def _motivo(i: dict) -> str:
    """Um item do selo em texto, sem nenhum valor em reais (o preço das ações vem em reais)."""
    if "R$" not in i["valor"] + i["limite"]:
        return f"{i['nome']}: {i['valor']} ({i['limite']})"
    if i["situacao"] == "sem_dado":
        return f"{i['nome']}: sem dado para comparar com o preço justo"
    return f"{i['nome']}: não está abaixo do preço justo"


def so_alertas_novos(antes: dict, agora: dict) -> list[str]:
    """Os alertas novos, se só eles explicam a queda; vazio se há também uma regra que piorou."""
    return [] if _regras_que_pioraram(antes, agora) else [a for a in agora["alertas"] if a not in antes["alertas"]]


def _regras_que_pioraram(antes: dict, agora: dict) -> list[str]:
    era = {i["chave"]: i["situacao"] for i in antes["itens"]}
    return [_motivo(i) for i in agora["itens"]
            if (i["situacao"] == "reprovou" and era.get(i["chave"]) != "reprovou")
            or (i["situacao"] == "sem_dado" and era.get(i["chave"]) == "passou")]


def _motivos(antes: dict, agora: dict) -> str:
    """O que passou a reprovar, o que passava e ficou sem dado, e os alertas novos.
    Se nada disso explica a queda, tudo o que não passa hoje."""
    novos = _regras_que_pioraram(antes, agora) + [a for a in agora["alertas"] if a not in antes["alertas"]]
    if novos:
        return "Motivo: " + "; ".join(novos)
    hoje = [_motivo(i) for i in agora["itens"] if i["situacao"] != "passou"] + list(agora["alertas"])
    return "Hoje não passa em: " + "; ".join(hoje) if hoje else "O selo não informou o motivo"


def _piorou(selos: dict[str, dict], selos_antes: dict[str, dict], tickers) -> dict[str, dict]:
    itens = {}
    for t in tickers:
        antes, agora = selos_antes.get(t), selos.get(t)
        if not antes or not agora or not _caiu(antes["nivel"], agora["nivel"]):
            continue
        sem_dados = " Com os dados de hoje, não dá para avaliar." if agora["nivel"] == "sem_dados" else ""
        itens[t] = _item(f"{t}: de {NOME_NIVEL[antes['nivel']]} para {NOME_NIVEL[agora['nivel']]}",
                         f"{_motivos(antes, agora)}.{sem_dados} Reveja esta posição.",
                         {"nivel_antes": antes["nivel"], "nivel": agora["nivel"],
                          "nota_antes": antes["nota"], "nota": agora["nota"]})
    return itens


# ---------- estratégia ----------

def _estrategia(medidas: dict, tipos: list[str], falta: list[dict], acima: list[str], piorou: list[str],
                limites: dict) -> list[str]:
    alvo, lim = limites["metas"], limites["carteira"]
    titulos = {i["titulo"] for i in falta}
    frases = []
    ausentes = [nome for tipo, nome in (("Ações", "ações"), ("FII", "fundos imobiliários")) if tipo not in tipos]
    if ausentes:
        frases.append(f"Mande os próximos aportes primeiro para {' e '.join(ausentes)}, que a carteira ainda não tem.")
    if FALTA_CLASSICOS in titulos:
        frases.append("Nas próximas ações, comece por setores que costumam pagar dividendos: "
                      f"{', '.join(lim['setores_classicos'])}.")
    if FALTA_DIVIDENDOS in titulos:
        frases.append("Para subir os dividendos, prefira nos próximos aportes ativos com selo Aprovada que pagam "
                      f"mais de {_pct(12 * alvo['dividendo_mes'])} ao ano. Desconfie de quem paga acima de "
                      f"{_pct(limites['alerta_dy_max'])}.")
    if FALTA_CRESCIMENTO in titulos:
        frases.append("Para a carteira crescer mais, prefira nos próximos aportes empresas com selo Aprovada, "
                      "lucro crescendo e preço abaixo do preço justo.")
    if acima:
        frases.append(f"Deixe fora dos próximos aportes, até voltar ao limite: {', '.join(acima)}. "
                      "O dinheiro novo nos outros diminui o peso deles.")
    if piorou:
        frases.append(f"Antes de pôr mais dinheiro, reveja quem perdeu selo: {', '.join(piorou)}.")
    if not frases:
        medido = "" if None not in (medidas["dividendo_mes"], medidas["crescimento_12m"]) else ", no que deu para medir"
        frases.append(f"Nada falta nem passou do limite{medido}. Divida os próximos aportes sem passar de "
                      f"{_pct(lim['ativo_max'])} por ativo e {_pct(lim['setor_max'])} por setor.")
    return frases


def analisar(con, selos: list[dict], limites: dict, hoje: date | str, selos_antes: list[dict] | None = None) -> dict:
    """Compara a carteira com as metas e os limites. `por_ativo` e `por_setor` são frações da carteira inteira.

    `faltam`: o que não deu para medir (cotação, histórico, proventos).
    `selos_antes`: os selos de cerca de um mês atrás. Sem eles, `piorou` vem vazio porque não há comparação."""
    atuais = {s["ticker"]: s for s in selos}
    posicoes = carteira.calcular(con, ate=str(hoje)[:10])
    medidas = metas.medir(con, hoje)
    tipos, setores_acoes, renda_fixa = [], [], set()
    ativos: dict[str, int] = {}
    setores: dict[str, int] = {}
    for p in posicoes:
        tipo, setor = _tipo_e_setor(p, atuais.get(p.ticker))
        tipos.append(tipo)
        if tipo == "Ações":
            setores_acoes.append(setor)
        if tipo == RENDA_FIXA:
            renda_fixa.add(p.ticker)
        ativos[p.ticker] = p.valor_atual
        setores[setor] = setores.get(setor, 0) + p.valor_atual
    por_ativo, por_setor = _partes(ativos, medidas["valor"]), _partes(setores, medidas["valor"])
    lim = limites["carteira"]
    ativos_acima = _acima(por_ativo, lim["ativo_max"], renda_fixa)
    setores_acima = _acima(por_setor, lim["setor_max"], {RENDA_FIXA, SEM_SETOR})
    piorou = _piorou(atuais, {s["ticker"]: s for s in selos_antes or []}, por_ativo)
    falta = _falta(medidas, tipos, setores_acoes, limites)
    acima = [*ativos_acima, *(f"setor {s}" for s in setores_acima)]
    return {"falta": falta, "passou": _passou(ativos_acima, setores_acima, lim), "piorou": list(piorou.values()),
            "estrategia": _estrategia(medidas, tipos, falta, acima, list(piorou), limites),
            "por_ativo": por_ativo, "por_setor": por_setor, "faltam": medidas["faltam"]}
