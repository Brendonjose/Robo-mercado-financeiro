"""Dados dos gráficos em JSON (/dados/*). O navegador só desenha: toda conta vem dos módulos de cálculo.

Dinheiro sempre em centavos. Formato comum das respostas:
- `passo` (dia, mes ou ano): o que cada ponto da linha representa; decide o texto do eixo;
- `eixo` (AAAA-MM-DD ou AAAA-MM) e `series` [{nome, cor, estilo, valores}] para linha e barras;
- `itens` para lista, alocação e variação;
- `numeros`: totais que a página mostra ao lado do gráfico (data-valor);
- `frase`: preenchida quando não há o que desenhar; a tela mostra a frase no lugar do gráfico;
- `nota`: explicação curta para mostrar embaixo.
Filtro inválido é ignorado. `/api/*` não pode ser usado aqui: o Caddy manda para a API do robô.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta

from fastapi import APIRouter

from cerebro.financas import apagar, banco as fin, gastos as consulta
from cerebro.investimentos import banco as inv
from cerebro.investimentos import carteira, cotacoes, dividendos, evolucao
from cerebro.web import filtros
from cerebro.web.base import data_br, mes_por_extenso
from comum import pessoal_db

router = APIRouter(prefix="/dados")

ORIGENS = {"parcela": "Parcelas", "fixa": "Contas fixas", "fatura": "Faturas de cartão"}
SITUACOES = {"atrasada": "Atrasadas", "a pagar": "A pagar", "paga": "Pagas"}
PASSOS = {"dia": "Por dia", "mes": "Por mês", "ano": "Por ano"}
SERIES = {"investido": "Investimentos", "total": "Investimentos + saldo", "liquido": "Total menos dívidas"}
MEDIDAS = {"pct": "Em %", "valor": "Em R$"}
NOMES_TIPO = inv.NOMES_TIPO
CORES_TIPO = {tipo: f"c{n}" for n, tipo in enumerate(inv.TIPOS_ATIVO, start=1)}
NOTA_PREVISTO = dividendos.NOTA_PREVISTO
DIAS_PRECO_PARADO = 5           # fim de semana mais feriado não é preço parado
ATRASO_ACEITO = timedelta(minutes=10)     # entre o preço mais novo e o de outro ativo, no mesmo pregão
ESPERA_PRECOS = 5               # segundos que a página espera o Yahoo antes de receber o que já há


@contextmanager
def abrir():
    """Banco pessoal com as tabelas de finanças e de investimentos."""
    with fin.sessao() as con:
        inv.criar_tabelas(con)
        yield con


def _resposta(numeros: dict, frase: str | None = None, **campos) -> dict:
    return {"numeros": numeros, "frase": frase, "nota": campos.pop("nota", None), **campos}


def filtros_apagar(conta, origem, situacao) -> dict:
    return {"conta_id": filtros.inteiro(conta), "origem": filtros.escolha(origem, ORIGENS),
            "situacao": filtros.escolha(situacao, SITUACOES)}


# ---------------------------------------------------------------- a pagar
@router.get("/apagar")
def a_pagar(mes: str = "", conta: str = "", origem: str = "", situacao: str = ""):
    m = filtros.mes(mes)
    with abrir() as con:
        r = apagar.do_mes(con, m, **filtros_apagar(conta, origem, situacao))
    frase = None if r["itens"] or r["atrasadas"] else f"Nenhuma conta para pagar em {mes_por_extenso(m)}."
    return _resposta({k: r[k] for k in ("falta", "pago", "total")}, frase, mes=m, itens=r["itens"],
                     atrasadas=r["atrasadas"])


@router.get("/proximos")
def proximos(conta: str = "", origem: str = "", situacao: str = ""):
    with abrir() as con:
        meses = apagar.proximos(con, fin.mes_atual(), **filtros_apagar(conta, origem, situacao))
        divida = apagar.divida_total(con)
    serie = lambda nome, chave, **extra: {"nome": nome, "valores": [m[chave] for m in meses], **extra}  # noqa: E731
    return _resposta({"divida": divida["total"], "parcelas": divida["parcelas"], "cartoes": divida["cartoes"]},
                     None if any(m["total"] for m in meses) else "Nada a pagar nos próximos 12 meses.",
                     nota="Toque num mês para ver as contas dele. Soma parcelas, contas fixas e o que já está nas "
                          "faturas; gasto futuro no cartão não entra.",
                     eixo=[m["mes"] for m in meses],
                     series=[serie("Falta pagar", "falta", cor="c1"), serie("Já pago", "pago", so_tabela=True),
                             serie("Total do mês", "total", so_tabela=True)])


# ---------------------------------------------------------------- investimentos
def _evolucao_total(con, serie: str, de: str | None, ate: str, passo: str) -> dict:
    pontos = evolucao.total(con, de, ate, passo, serie)
    primeira = next(iter(evolucao.total(con, None, None, serie=serie)), None)
    nota = frase = None
    if primeira:
        nota = (f"Saldo e dívidas só têm dado desde {data_br(primeira['data'])}, quando o sistema começou a "
                "guardar uma foto por dia.")
    if len(pontos) < 2:
        frase = ("O saldo e as dívidas passam a ser guardados uma vez por dia. " + (
            f"Há dado desde {data_br(primeira['data'])}; escolha um período com pelo menos dois dias."
            if primeira else "O gráfico aparece depois de dois dias."))
    return _resposta({"valor": pontos[-1][serie] if pontos else None, "rendeu": None, "rendeu_pct": None}, frase,
                     nota=nota, passo=passo, eixo=[x["data"] for x in pontos],
                     series=[{"nome": SERIES[serie], "cor": "c1", "estilo": "area",
                              "valores": [x[serie] for x in pontos]}])


@router.get("/evolucao")
def evolucao_(p: str = "", de: str = "", ate: str = "", passo: str = "", tipo: str = "", ativo: str = "",
              serie: str = ""):
    inicio, fim = filtros.periodo(p, de, ate)
    passo = filtros.escolha(passo, PASSOS, "dia")
    serie = filtros.escolha(serie, SERIES, "investido")
    tipos = [tipo] if tipo in inv.TIPOS_ATIVO else None
    tickers = [ativo.strip()] if ativo.strip() else None
    with abrir() as con:
        if serie != "investido":
            return _evolucao_total(con, serie, inicio, fim, passo)
        pontos = evolucao.serie(con, inicio, fim, passo, tipos, tickers)
        r = evolucao.rendimento(con, inicio, fim, tipos, tickers)
    cdi = evolucao.ler_cdi() if pontos and pontos[0]["cdi"] is not None else None
    series = [{"nome": "Valor da carteira", "cor": "c1", "estilo": "area", "valores": [x["valor"] for x in pontos]},
              {"nome": "Quanto você colocou", "cor": "apoio", "estilo": "tracejada",
               "valores": [x["colocado"] for x in pontos]}]
    if pontos and pontos[0]["cdi"] is not None:
        series.append({"nome": "Se estivesse no CDI", "cor": "c3", "estilo": "linha",
                       "valores": [x["cdi"] for x in pontos]})
    nota = frase = None
    if cdi is not None and len(cdi):
        ultimo = str(cdi.index.max())[:10]
        nota = f"Taxa do CDI publicada até {data_br(ultimo)}{'; depois dela, repete a última' if ultimo < pontos[-1]['data'] else ''}."
    if len(pontos) < 2:
        frase = ("Só há um ponto neste período. Escolha um período maior ou veja por dia." if pontos
                 else "Nenhum investimento com este filtro no período escolhido.")
    return _resposta({"valor": pontos[-1]["valor"] if pontos else None, "rendeu": r["valor"], "rendeu_pct": r["pct"]},
                     frase, nota=nota, passo=passo, eixo=[x["data"] for x in pontos], series=series)


@router.get("/alocacao")
def alocacao():
    with abrir() as con:
        posicoes = carteira.calcular(con)
    itens = [{"nome": NOMES_TIPO.get(a["tipo"], a["tipo"]), "tipo": a["tipo"], "valor": a["valor"], "pct": a["pct"],
              "cor": CORES_TIPO[a["tipo"]]} for a in carteira.alocacao(posicoes)]
    return _resposta({"total": carteira.totais(posicoes)["valor_atual"]},
                     None if itens else "Nenhum investimento na carteira.", itens=itens)


@router.get("/variacao")
def variacao(tipo: str = "", medida: str = ""):
    """Quanto cada ativo da carteira variou sobre o que custou, do maior ganho à maior perda.
    `medida`: pct (padrão) ou valor, o que a barra mostra e a ordem segue."""
    medida = filtros.escolha(medida, MEDIDAS, "pct")
    with abrir() as con:
        posicoes = [x for x in carteira.calcular(con) if not (tipo in inv.TIPOS_ATIVO and x.tipo != tipo)]
    itens = [{"nome": x.ticker, "tipo": x.tipo, "pct": x.resultado_pct, "valor": x.resultado}
             for x in posicoes if x.resultado_pct is not None]
    t = carteira.totais(posicoes)
    return _resposta({"resultado": t["resultado"], "resultado_pct": t["resultado_pct"]},
                     None if itens else "Nenhum investimento na carteira.",
                     itens=sorted(itens, key=lambda i: (-i[medida], i["nome"])), medida=medida)


def precos_parados(posicoes, hoje: date) -> dict | None:
    """Ativos de bolsa sem preço novo há dias (Yahoo fora do ar): {"desde", "tickers"}."""
    velhos = [p for p in posicoes if p.tipo != "Renda fixa" and p.data_cotacao
              and (hoje - date.fromisoformat(p.data_cotacao)).days > DIAS_PRECO_PARADO]
    return {"desde": min(p.data_cotacao for p in velhos), "tickers": sorted(p.ticker for p in velhos)} if velhos else None


def _momento_do_preco(p, guardada) -> tuple[str, datetime | None]:
    """De quando é o preço de `p`: ("pregao", quando chegou), ("fechamento", logo depois do fim do pregão) ou
    ("dia", None) quando só se sabe o dia. `guardada`: a linha dele em inv_cotacoes."""
    fim = datetime.combine(date.fromisoformat(p.data_cotacao), cotacoes.FECHA, inv.FUSO) + timedelta(minutes=1)
    if guardada is None or guardada["data"] != p.data_cotacao:
        return "fechamento", fim                    # veio do histórico, que só guarda fechamento
    if not guardada["preco_em"]:
        return "dia", None
    em = datetime.fromisoformat(guardada["preco_em"])
    if em >= fim:
        return "fechamento", fim
    return ("pregao", em) if em.date() == fim.date() and cotacoes.bolsa_aberta(em) else ("dia", None)


def _atrasados(da_bolsa, momentos: dict) -> tuple[str, datetime | None, list[str]]:
    """(tipo e momento do preço mais novo, quem ficou para trás: "ATIVO (hora ou dia)", do mais antigo ao mais novo)."""
    dia = max(p.data_cotacao for p in da_bolsa)
    tipo, novo = max((momentos[p.ticker] for p in da_bolsa if p.data_cotacao == dia),
                     key=lambda m: m[1].timestamp() if m[1] else 0)
    atrasados = []
    for p in da_bolsa:
        em = momentos[p.ticker][1]
        if p.data_cotacao < dia or (novo and (em is None or novo - em > ATRASO_ACEITO)):
            hora = f"{em:%H:%M}" if em and p.data_cotacao == dia else ""
            atrasados.append((p.data_cotacao, hora, p.ticker))
    return tipo, novo, [f"{t} ({hora or data_br(d)})" for d, hora, t in sorted(atrasados)]


def textos_precos(con, posicoes, hoje: date) -> dict:
    """De quando são os preços: {"atualizado_em", "nota_curta", "nota"}. Vazios sem ativo de bolsa na carteira.
    `atualizado_em`: quando chegou o preço mais novo; se só se sabe o dia dele, o dia."""
    da_bolsa = [p for p in posicoes if p.tipo != "Renda fixa"]
    if not da_bolsa:
        return {"atualizado_em": "", "nota_curta": "", "nota": ""}
    atraso = "com atraso de 15 minutos"
    sozinho = f"O site busca sozinho toda noite e, com ele aberto durante o pregão, a cada minuto, {atraso}."
    com_preco = [p for p in da_bolsa if p.data_cotacao]
    if not com_preco:
        return {"atualizado_em": "", "nota_curta": "Ainda sem preço da bolsa: vale o que custou",
                "nota": f"Os preços ainda não foram buscados, e por isso cada ativo vale o que custou. {sozinho}"}
    guardadas = {r["ticker"]: r for r in con.execute("SELECT ticker, data, preco_em FROM inv_cotacoes")}
    tipo, novo, atrasados = _atrasados(com_preco, {p.ticker: _momento_do_preco(p, guardadas.get(p.ticker)) for p in com_preco})
    nova = max(p.data_cotacao for p in com_preco)
    em = max((guardadas[p.ticker]["preco_em"] or "" for p in com_preco if p.ticker in guardadas), default="")
    if tipo == "pregao":
        curta = f"Preços de {data_br(nova)} às {novo:%H:%M}, {atraso}"
        sozinho = sozinho.replace(f", {atraso}", "")          # já está dito
    else:
        curta = f"{'Fechamento' if tipo == 'fechamento' else 'Preço'} de {data_br(nova)}"
    parados, sem_preco = precos_parados(posicoes, hoje), [p.ticker for p in da_bolsa if p.cotacao is None]
    if parados and not atrasados:
        nota = f"Sem preço novo desde {data_br(parados['desde'])}: {_ate_tres(parados['tickers'])}. Vale o último preço conhecido."
    else:
        nota = f"{curta}, do Yahoo Finance."
    if atrasados:
        nota += f" Com preço atrasado, valendo o último conhecido: {_ate_tres(atrasados)}."
        curta += f". {len(atrasados)} {'ativo' if len(atrasados) == 1 else 'ativos'} com preço atrasado"
    nota += f" {sozinho}"
    if sem_preco:
        nota += f" Sem preço, valendo o custo: {', '.join(sem_preco)}."
    return {"atualizado_em": em if em[:10] >= nova else nova, "nota_curta": curta, "nota": nota}


def _ate_tres(nomes: list[str]) -> str:
    return ", ".join(nomes[:3]) + (f" e mais {len(nomes) - 3}" if len(nomes) > 3 else "")


@router.get("/precos")
def precos():
    """Preço e valor de cada ativo agora. Com a bolsa aberta, também busca no Yahoo (no máximo uma vez por minuto)
    e espera um pouco por ele; se demorar, responde com o que tem e `buscando` avisa que vale pedir de novo logo."""
    aberta = cotacoes.bolsa_aberta(datetime.fromisoformat(inv.agora()))
    if aberta:
        cotacoes.atualizador.pedir()[0].wait(ESPERA_PRECOS)
    buscando = cotacoes.atualizador.buscando            # antes de ler: o que chegar depois disto vem no próximo pedido
    hoje = fin.hoje()
    with abrir() as con:
        posicoes = carteira.calcular(con)
        rendeu = evolucao.rendimento(con, f"{hoje.year}-01-01", hoje.isoformat())
        textos = textos_precos(con, posicoes, hoje)
    t, partes = carteira.totais(posicoes), carteira.participacao(posicoes)
    return {"aberta": aberta, "buscando": buscando, **textos,
            "patrimonio": {"valor": t["valor_atual"], "investido": t["investido"], "resultado": t["resultado"],
                           "resultado_pct": t["resultado_pct"], "rendeu_ano": rendeu["valor"], "rendeu_ano_pct": rendeu["pct"]},
            "por_tipo": {a["tipo"]: a["valor"] for a in carteira.alocacao(posicoes)},
            "posicoes": [{"ticker": p.ticker, "tipo": p.tipo, "preco": p.cotacao, "data": p.data_cotacao,
                          "valor": p.valor_atual, "resultado": p.resultado, "resultado_pct": p.resultado_pct,
                          "parte": partes[p.ticker]} for p in posicoes]}


@router.get("/dividendos")
def dividendos_(ano: str = "", mes: str = "", tipo: str = "", ativo: str = "", passo: str = ""):
    """Recebido e previsto por mês. Sem `ano`: 5 meses antes do atual e 6 depois. `ano=tudo`: do primeiro
    provento até o fim da previsão. `mes` (1 a 12, com `ano`): só aquele mês, com a lista do que o compõe.
    `passo=ano`: uma barra por ano, sem olhar `ano` nem `mes`."""
    hoje = fin.hoje()
    n_ano, n_mes = filtros.inteiro(ano, 2000, 2100), filtros.inteiro(mes, 1, 12)
    filtro = {"tipos_ativo": [tipo] if tipo in inv.TIPOS_ATIVO else None,
              "tickers": [ativo.strip()] if ativo.strip() else None}
    itens = None
    if passo == "ano":
        with abrir() as con:
            anos = dividendos.por_ano(con, hoje, **filtro)
        return _barras_dividendos(dividendos.somar(anos), [a["ano"] for a in anos], anos, passo="ano")
    with abrir() as con:
        if n_ano:
            meses = dividendos.por_mes(con, n_ano, hoje, **filtro)
            numeros = dividendos.ano(con, n_ano, hoje, **filtro)
        elif ano == "tudo":
            meses, numeros = dividendos.por_mes(con, None, hoje, **filtro), None
        else:
            inicio, fim = fin.somar_meses(fin.mes_atual(), -5), fin.somar_meses(fin.mes_atual(), 6)
            meses = [m for a in range(int(inicio[:4]), int(fim[:4]) + 1)
                     for m in dividendos.por_mes(con, a, hoje, **filtro) if inicio <= m["mes"] <= fim]
            numeros = None
        if n_ano and n_mes:
            alvo = f"{n_ano}-{n_mes:02d}"
            meses, numeros = [m for m in meses if m["mes"] == alvo], None
            itens = itens_do_mes(con, alvo, hoje, filtro)
    if numeros is None:
        recebido, previsto = sum(m["recebido"] for m in meses), sum(m["previsto"] for m in meses)
        numeros = {"recebido": recebido, "previsto": previsto, "total": recebido + previsto}
    extra = {} if itens is None else {"itens": itens}
    return _barras_dividendos(numeros, [m["mes"] for m in meses], meses, **extra)


def _barras_dividendos(numeros: dict, eixo: list[str], pontos: list[dict], **extra) -> dict:
    return _resposta(numeros, None if numeros["total"] else "Nenhum dividendo recebido ou previsto aqui.",
                     nota=NOTA_PREVISTO if numeros["previsto"] else None, eixo=eixo,
                     series=[{"nome": nome, "cor": "c2", "estilo": estilo, "pilha": "dividendos",
                              "valores": [x[chave] for x in pontos]}
                             for nome, chave, estilo in (("Recebido", "recebido", "cheia"),
                                                         ("Previsto", "previsto", "previsto"))], **extra)


def itens_do_mes(con, mes: str, hoje: date, filtro: dict) -> list[dict]:
    recebidos = [{**r, "situacao": "recebido"} for r in dividendos.recebidos(con, f"{mes}-01", f"{mes}-31", **filtro)]
    faltam = 12 * (int(mes[:4]) - hoje.year) + int(mes[5:]) - hoje.month + 1
    previstos = [{**r, "situacao": "previsto"} for r in dividendos.previstos(con, hoje, max(faltam, 0), **filtro)
                 if r["mes"] == mes]
    return recebidos + previstos


# ---------------------------------------------------------------- gastos
@router.get("/gastos")
def gastos(p: str = "", de: str = "", ate: str = "", categoria: str = "", conta: str = "", q: str = ""):
    inicio, fim, _ = filtros.periodo_gastos(p, de, ate)
    with abrir() as con:
        r = consulta.resumo(con, inicio, fim, categoria.strip() or None, filtros.inteiro(conta), q)
    mostrar = ["receitas", "despesas"]
    if categoria.strip():               # uma categoria é de gasto ou de entrada: a outra soma e a sobra não diriam nada
        mostrar = ["receitas"] if r["receitas"] and not r["despesas"] else ["despesas"]
    numeros = {k: r[k] if k in mostrar or len(mostrar) == 2 else None for k in ("receitas", "despesas", "sobra")}
    return _resposta(numeros,
                     None if r["meses"] else "Nenhuma receita ou despesa neste período.",
                     eixo=[m["mes"] for m in r["meses"]],
                     series=[{"nome": k.capitalize(), "cor": {"receitas": "c1", "despesas": "c3"}[k], "estilo": "cheia",
                              "valores": [m[k] for m in r["meses"]]} for k in mostrar],
                     itens=[{"nome": c["categoria"], "valor": c["valor"], "pct": None, "cor": "c3"}
                            for c in r["categorias"]])
