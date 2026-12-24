"""Relatório pessoal de um período: contas a pagar, receitas e despesas, carteira, operações e dividendos.

`montar` junta os números num dicionário; `excel` e `pdf` transformam esse dicionário em arquivo. Todo total vem
das funções que as telas usam: aqui só se escolhe o período e se junta. O robô (conta demo) não entra.

Carteira, saldo e dívida são os do último dia do período. Se ele ainda não chegou, são os de hoje. Saldo e dívida
de um dia que passou vêm da foto diária: sem foto naquele dia ficam None, nunca um número calculado agora.
Valores em centavos.
"""

from __future__ import annotations

from datetime import date, timedelta

from cerebro.financas import apagar, banco as fin, gastos
from cerebro.financas import resumo as res_fin
from cerebro.investimentos import banco as inv
from cerebro.investimentos import carteira, desdobramentos, dividendos, evolucao
from comum.datas import data_br, mes_e_ano
from comum.dinheiro import brl

NOMES_ESPECIE = carteira.NOMES_ESPECIE

SEM_REGISTRO = "Sem registro nessa data"
DIAS_LISTA_COMPLETA = 62        # dois meses: acima disso o PDF resume e a lista completa fica no Excel


# ---------------------------------------------------------------- período
def _periodo(de: str, ate: str) -> dict:
    hoje = fin.hoje().isoformat()
    mes_inteiro = de[:7] == ate[:7] and de[8:] == "01" and ate == fin.dia_no_mes(ate[:7], 31)
    if mes_inteiro:
        titulo, arquivo = mes_e_ano(de).capitalize(), de[:7]
    elif de[4:] == "-01-01" and ate == f"{de[:4]}-12-31":
        titulo = arquivo = de[:4]
    elif de == ate:
        titulo, arquivo = data_br(de), de
    else:
        titulo, arquivo = f"De {data_br(de)} a {data_br(ate)}", f"{de}_a_{ate}"
    futuro = de > hoje
    subtitulo = "Este período ainda não começou" if futuro else f"Até {data_br(hoje)}" if ate > hoje else ""
    return {"de": de, "ate": ate, "hoje": hoje, "titulo": titulo, "subtitulo": subtitulo, "futuro": futuro,
            "em_aberto": ate >= hoje,
            "longo": (date.fromisoformat(ate) - date.fromisoformat(de)).days >= DIAS_LISTA_COMPLETA, "data_carteira": min(ate, hoje), "arquivo": f"relatorio_{arquivo}"}


def _previstos(con, p: dict) -> list[dict]:
    """Dividendos previstos nos meses do período, do mês atual em diante. A previsão é por mês inteiro."""
    if not p["em_aberto"]:
        return []
    atual, inicio, fim = p["hoje"][:7], p["de"][:7], p["ate"][:7]
    meses = 12 * (int(fim[:4]) - int(atual[:4])) + int(fim[5:]) - int(atual[5:]) + 1
    return [x for x in dividendos.previstos(con, p["hoje"], meses) if inicio <= x["mes"] <= fim]


# ---------------------------------------------------------------- números principais
def resumo(con, de: str, ate: str) -> dict:
    """Só os números principais, para a prévia da página: {"periodo", "resumo", "notas"}. É o começo de `montar`."""
    inv.criar_tabelas(con)
    return _resumir(con, _periodo(de, ate))[0]


def _resumir(con, p: dict) -> tuple[dict, dict, list, list, list, dict | None]:
    """(prévia, receitas e despesas, posições, dividendos recebidos, previstos, contas a pagar se o período está aberto)."""
    de, ate = p["de"], p["ate"]
    contas = gastos.resumo(con, de, ate)
    posicoes = carteira.calcular(con, ate=ate)
    totais = carteira.totais(posicoes)
    recebidos, previstos = dividendos.recebidos(con, de, ate), _previstos(con, p)
    a_pagar = _a_pagar(con, p) if p["em_aberto"] else None
    r = {"recebeu": contas["receitas"], "gastou": contas["despesas"], "sobrou": contas["sobra"],
         "investido": totais["valor_atual"], "colocado": totais["investido"],
         "rendimento": None if p["futuro"] else evolucao.rendimento(con, de, ate),
         "dividendos": sum(x["valor"] for x in recebidos), "previsto": sum(x["valor"] for x in previstos),
         "falta": a_pagar["falta"] if a_pagar else None, **_saldo_e_divida(con, p)}
    previa = {"periodo": p, "resumo": r, "notas": _notas(con, p, r, posicoes, previstos)}
    return previa, contas, posicoes, recebidos, previstos, a_pagar


def _saldo_e_divida(con, p: dict) -> dict:
    if p["em_aberto"]:
        return {"saldo": res_fin.saldo_contas(con), "divida": apagar.divida_total(con)["total"]}
    def da_foto(parte):               # uma parte que faltou na foto não apaga a outra
        return next((f[parte] for f in evolucao.total(con, p["ate"], p["ate"], serie=parte)), None)
    return {"saldo": da_foto("contas"), "divida": da_foto("dividas")}


def _sem_preco(posicoes) -> list[str]:
    return sorted(x.ticker for x in posicoes if not x.data_cotacao)


def _notas(con, p: dict, r: dict, posicoes, previstos) -> list[str]:
    """O que a pessoa precisa saber para ler os números."""
    notas, dia = [], data_br(p["data_carteira"])
    if p["ate"] > p["hoje"]:
        amanha = (date.fromisoformat(p["hoje"]) + timedelta(days=1)).isoformat()
        depois = gastos.resumo(con, max(p["de"], amanha), p["ate"])
        partes = [f"{brl(depois[k])} de {k}" for k in ("receitas", "despesas") if depois[k]]
        if partes:
            notas.append(f"As somas já incluem {' e '.join(partes)} com data depois de hoje.")
        notas.append(f"Carteira, saldo e dívida são os de hoje, {data_br(p['hoje'])}.")
    faltam = [nome for nome, k in (("saldo", "saldo"), ("dívida", "divida")) if r[k] is None]
    if faltam:
        primeira = next(iter(evolucao.total(con, None, None)), None)
        desde = f": o site guarda esses números desde {data_br(primeira['data'])}" if primeira and primeira["data"] > p["ate"] else ""
        notas.append(f"{' e '.join(faltam).capitalize()} não {'têm' if len(faltam) > 1 else 'tem'} registro em {dia}{desde}.")
    if em_aberto := desdobramentos.em_aberto(con, ate=p["data_carteira"]):
        notas.append(em_aberto)
    sem_preco = _sem_preco(posicoes)
    if sem_preco:
        notas.append(f"Sem preço de mercado em {dia}, vale o preço pago: {', '.join(sem_preco)}.")
    if r["previsto"]:
        notas.append(f"Dividendos previstos, fora do valor recebido: {brl(r['previsto'])}. {dividendos.NOTA_PREVISTO}")
        cortados = {m for m, corta in ((p["de"][:7], p["de"][8:] != "01"), (p["ate"][:7], p["ate"] < fin.dia_no_mes(p["ate"][:7], 31))) if corta}
        if cortados & {x["mes"] for x in previstos}:
            notas.append("A previsão de dividendos é do mês inteiro, não só dos dias escolhidos.")
    antigo = dividendos.provento_antigo(con, date.fromisoformat(p["data_carteira"]))
    if antigo and not p["futuro"]:
        notas.append(f"Último dividendo lançado em {data_br(antigo)}. O que entrou depois não aparece como recebido.")
    return notas


# ---------------------------------------------------------------- relatório inteiro
def _a_pagar(con, p: dict) -> dict:
    """Itens que vencem no período e, se hoje está nele, os que venceram antes e ainda não foram pagos.

    Dos atrasados conta só o que falta, como em `apagar.do_mes`."""
    de, ate = p["de"], p["ate"]
    n = 12 * (int(ate[:4]) - int(de[:4])) + int(ate[5:7]) - int(de[5:7]) + 1
    itens, atrasadas, aberto = [], [], de <= p["hoje"] <= ate
    for m in apagar.proximos(con, de[:7], n):               # lê o banco uma vez e diz quais meses têm conta
        if not m["total"]:
            continue
        r = apagar.do_mes(con, m["mes"])
        itens += [i for i in r["itens"] if de <= i["vencimento"] <= ate]
        if aberto and m["mes"] == p["hoje"][:7]:
            atrasadas = [i for i in r["atrasadas"] + r["itens"] if i["vencimento"] < de and i["situacao"] == "atrasada"]
    atraso = sum(i["falta"] for i in atrasadas)
    return {"itens": itens, "atrasadas": atrasadas, "total": sum(i["valor"] for i in itens) + atraso,
            "pago": sum(i["pago"] for i in itens), "falta": sum(i["falta"] for i in itens) + atraso}


def _receitas_por_categoria(con, de: str, ate: str, lancamentos: list[dict]) -> list[dict]:
    nomes = {x["categoria"] for x in lancamentos if x["tipo"] == "receita" and x["origem"] != "investimento"}
    somas = [{"categoria": n, "valor": gastos.resumo(con, de, ate, categoria=n)["receitas"]} for n in nomes]
    return sorted(somas, key=lambda x: (-x["valor"], x["categoria"]))


def _meses(contas: list[dict], recebidos: list[dict]) -> list[dict]:
    """Mês a mês: receitas e despesas da tela de gastos, mais os dividendos recebidos, sem pular mês no meio."""
    entrou: dict[str, int] = {}
    for x in recebidos:
        entrou[x["data"][:7]] = entrou.get(x["data"][:7], 0) + x["valor"]
    por_mes = {m["mes"]: m for m in contas}
    nomes = {*por_mes, *entrou}
    mes, meses = min(nomes, default=""), []
    while nomes and mes <= max(nomes):
        meses.append({"mes": mes, "receitas": 0, "despesas": 0, **por_mes.get(mes, {}), "dividendos": entrou.get(mes, 0)})
        mes = fin.somar_meses(mes, 1)
    return meses


def montar(con, de: str, ate: str) -> dict:
    """Tudo o que vai nos arquivos, uma entrada por parte do relatório. `de` e `ate` em AAAA-MM-DD, inclusos."""
    inv.criar_tabelas(con)
    p = _periodo(de, ate)
    previa, contas, posicoes, recebidos, previstos, a_pagar = _resumir(con, p)
    lancamentos = gastos.lancamentos(con, de, ate, limite=-1, mais_novos=False)["lancamentos"]
    operacoes = [{**dict(o), "total": carteira.total_da_operacao(o)} for o in reversed(inv.operacoes(con, de=de, ate=ate))]
    operacoes += [{**a, "operacao": a["especie"], "total": 0} for a in reversed(carteira.automaticos(con, de=de, ate=ate))]
    operacoes.sort(key=lambda o: o["data"])
    por_ativo = dividendos.por_ativo(recebidos, previstos)
    return {
        **previa,
        "meses": _meses(contas["meses"], recebidos),
        "categorias": {"despesas": contas["categorias"], "receitas": _receitas_por_categoria(con, de, ate, lancamentos)},
        "apagar": a_pagar or _a_pagar(con, p),
        "carteira": {"posicoes": posicoes, "totais": carteira.totais(posicoes), "alocacao": carteira.alocacao(posicoes),
                     "sem_preco": _sem_preco(posicoes)},
        "operacoes": {"itens": operacoes, "compras": sum(o["total"] for o in operacoes if o["operacao"] == "compra"),
                      "vendas": sum(o["total"] for o in operacoes if o["operacao"] == "venda")},
        "dividendos": {"recebidos": recebidos, "previstos": previstos, "por_ativo": por_ativo,
                       "total": dividendos.somar(por_ativo)},
        "lancamentos": {"itens": lancamentos}}


def excel(dados: dict) -> bytes:
    from cerebro.relatorios import pessoal_excel            # só carrega a biblioteca quando alguém baixa
    return pessoal_excel.gerar(dados)


def pdf(dados: dict) -> bytes:
    from cerebro.relatorios import pessoal_pdf
    return pessoal_pdf.gerar(dados)


# ---------------------------------------------------------------- textos que os dois arquivos usam
def situacao(item: dict) -> str:
    return {"paga": "Paga", "atrasada": "Atrasada"}.get(item["situacao"], "A pagar")


def nome_do_lancamento(x: dict) -> str:
    return x["descricao"].strip() or ("Transferência" if x["tipo"] == "transferencia" else "Sem descrição")


def nome_da_operacao(x: dict) -> str:
    return NOMES_ESPECIE.get(x["operacao"], x["operacao"].capitalize())


def fora_das_somas(x: dict) -> bool:
    """Transferência entre contas e dinheiro de investimento aparecem na lista, mas não são receita nem despesa."""
    return x["tipo"] == "transferencia" or x["origem"] == "investimento"
