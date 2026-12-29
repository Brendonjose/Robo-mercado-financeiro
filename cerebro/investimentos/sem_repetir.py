"""Compara o que veio num arquivo com o que já está no site e grava só o que falta.

Vale para a planilha do dono, a Movimentação e a Negociação, em qualquer ordem, e para o que foi lançado à mão.

Compras e vendas: o que se compara é o TOTAL do ativo no dia, porque a B3 pode juntar as compras do dia num preço médio.
- Mesma quantidade e preço próximo (`preco_proximo`): já existe.
- Quantidade ou preço diferente no mesmo dia: não grava, vira dúvida com os dois números.
- Sem nada no mesmo dia, mas igual a um pregão de distância: é a mesma, com a data digitada errada, se o arquivo cobre o dia
  do site e não mostra nada nele. Se não cobre, podem ser duas compras: dúvida.
- Se por perto sobra no site algo que o arquivo devia mostrar e não mostra, também é dúvida. Igual em tudo menos na data, até
  uma semana.
- Linhas novas num dia em que todas as antigas, da mesma fonte, continuam iguais: grava as que faltam.

Dividendos: mesmo dia, valor igual com folga de 1 centavo e mesmo ativo, ou ativo vazio num dos lados (o que está no site
ganha o ativo). O JCP também casa quando um lado tem o valor bruto e o outro o líquido.

Cada linha do site casa uma vez só. Nada aqui mexe no saldo das contas.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta

from cerebro.investimentos import banco
from cerebro.investimentos.carteira import dias_entre
from cerebro.investimentos.importar_comum import chave_operacao, chave_provento, dia_br, duvida
from comum.calendario import tem_pregao
from comum.dinheiro import brl, quantidade_br

FOLGA_CENTAVOS = 2          # a planilha e o preço médio da B3 arredondam, cada um para um lado
FOLGA_PRECO = 0.005         # 0,5%: taxas embutidas no preço, preço médio digitado de cabeça
LIQUIDO_JCP = (0.85, 0.825)     # imposto de 15% até 2025 e de 17,5% em 2026
DIAS_PARECIDO = 7           # igual a poucos dias: pode ser o mesmo, digitado com outra data (a da liquidação, a do lançamento)

NAO_FACA_NADA = "não precisa fazer nada"


def vizinhos(a: str, b: str) -> bool:
    """No máximo um pregão de distância."""
    a, b = min(a, b), max(a, b)
    if dias_entre(a, b) > 10:
        return False
    dia = date.fromisoformat(a)
    return sum(tem_pregao(dia + timedelta(days=n)) for n in range(1, dias_entre(a, b) + 1)) <= 1


def preco_proximo(a: float, b: float) -> bool:
    return abs(a - b) <= max(FOLGA_CENTAVOS, FOLGA_PRECO * max(a, b)) + 1e-6


def _total(linhas) -> tuple[float, float | None]:
    """Quantidade e preço médio, em centavos (None se alguma linha não tem preço)."""
    q = sum(x["quantidade"] for x in linhas)
    return q, None if any(x["preco"] is None for x in linhas) else sum(x["valor"] for x in linhas) / q


def _mesmas(novas, antigas) -> bool:
    (q, preco), (q_ja, preco_ja) = _total(novas), _total(antigas)
    return abs(q - q_ja) < 1e-6 and (preco is None or preco_proximo(preco, preco_ja))


def _que_faltam(novas, antigas, origem: str) -> list | None:
    """As linhas novas de um dia em que as antigas são da mesma fonte e continuam todas lá. None se não é esse o caso."""
    tinha = Counter((o["quantidade"], o["preco"]) for o in antigas)
    if any(o["origem"] != origem for o in antigas) or tinha - Counter((x["quantidade"], x["preco"]) for x in novas):
        return None
    faltam = []
    for x in novas:
        if tinha[x["quantidade"], x["preco"]] > 0:
            tinha[x["quantidade"], x["preco"]] -= 1
        else:
            faltam.append(x)
    return faltam


def _chave_livre(con, tabela: str, base: str) -> str:
    n = 1
    while con.execute(f"SELECT 1 FROM {tabela} WHERE chave = ?", (f"{base}|{n}",)).fetchone():
        n += 1
    return f"{base}|{n}"


# ---------------------------------------------------------------- compras e vendas
def _gravar(con, linhas, origem: str, rel: dict) -> None:
    for x in linhas:
        chave = _chave_livre(con, "inv_operacoes", chave_operacao(x["data"], x["ticker"], x["operacao"], x["quantidade"], x["preco"]))
        banco.registrar_operacao(con, x["data"], x["ticker"], x["operacao"], x["quantidade"], x["preco"], corretora=x.get("corretora"),
                                 tipo=x.get("tipo", ""), nome=x.get("nome", ""), origem=origem, chave=chave, valor=x["valor"])
        rel["operacoes_novas"] += 1
        rel["operacoes"].append({k: x[k] for k in ("data", "ticker", "operacao", "quantidade", "preco", "valor")})


def _quanto(linhas) -> str:
    q, preco = _total(linhas)
    if preco is None:
        return f"{quantidade_br(q)} sem preço"
    return f"{quantidade_br(q)} {'sem custo' if preco == 0 else f'a {brl(round(preco))}'}{' (preço médio)' if len(linhas) > 1 and preco else ''}"


def _o_que_fazer(nome: str, dia: str, novas, antigas) -> str:
    (q, preco), (q_ja, preco_ja) = _total(novas), _total(antigas)
    falta = q - q_ja
    if abs(falta) < 1e-6:
        return "A quantidade já está certa. Se o preço do site estiver errado, apague em Compras e vendas e lance de novo com o do arquivo."
    if falta < 0:
        return (f"Confira na corretora. Se o arquivo estiver certo, apague em Compras e vendas o que está a mais no site; se o site "
                f"estiver certo, {NAO_FACA_NADA}.")
    diferenca = (q * preco - q_ja * preco_ja) / falta
    por = f" a {brl(round(diferenca))}" if diferenca >= 1 else ""
    return (f"Confira na corretora. Se o arquivo estiver certo, lance à mão a {nome} que falta: {quantidade_br(falta)}{por}, com a data "
            f"{dia_br(dia)}. Se o site estiver certo, {NAO_FACA_NADA}.")


def _no_mesmo_grupo(dia: str, dias) -> set[str]:
    """Os dias ligados a `dia`, de vizinho em vizinho."""
    grupo, novos = {dia}, {dia}
    while novos:
        novos = {d for d in dias if d not in grupo and any(vizinhos(d, x) for x in novos)}
        grupo |= novos
    return grupo


def _conferir_ativo(con, ticker: str, nome: str, dias: dict[str, list], no_site: dict[str, list], origem: str, periodo, rel) -> None:
    """Um ativo, só as compras ou só as vendas. `dias` e `no_site`: {dia: linhas}; o que casa sai dos dois."""
    todos, do_arquivo = {*dias, *no_site}, set(dias)

    def coberto(dia: str) -> bool:
        return periodo[0] <= dia <= periodo[1]

    def casar(dia: str, dia_site: str) -> bool:
        certas = [x for x in dias[dia] if not x.get("suspeita")]
        for grupo in (dias[dia], certas):
            if grupo and _mesmas(grupo, no_site[dia_site]):
                rel["operacoes_ja_existiam"] += len(grupo)
                del no_site[dia_site]
                dias[dia] = [] if grupo is dias[dia] else [x for x in dias[dia] if x.get("suspeita")]
                return True
        return False

    for dia in sorted(dias):
        if dia not in no_site or casar(dia, dia) or any(x.get("suspeita") for x in dias[dia]):
            continue
        faltam = _que_faltam(dias[dia], no_site[dia], origem)
        if faltam is not None:
            rel["operacoes_ja_existiam"] += len(dias[dia]) - len(faltam)
            _gravar(con, faltam, origem, rel)
            del no_site[dia]
            dias[dia] = []
    for dia in sorted(dias):
        for perto in sorted(d for d in no_site if d not in do_arquivo and vizinhos(d, dia)):
            quanto = _quanto(dias[dia]) if dias[dia] else ""
            if quanto and casar(dia, perto):
                texto = f"No arquivo é de {dia_br(dia)}, {quanto}. No site está em {dia_br(perto)}."
                if coberto(perto):
                    rel["outro_dia"].append(f"{nome.capitalize()} de {ticker}. {texto}")
                else:
                    duvida(rel, f"{ticker}, {nome} em {dia_br(dia)}", f"{texto} Pode ser a mesma ou outra, por isso não gravei.",
                           f"Se é a mesma, {NAO_FACA_NADA}. Se foram duas, lance à mão a de {dia_br(dia)}.")
    for dia in sorted(dias):
        certas = [x for x in dias[dia] if not x.get("suspeita")]
        titulo = f"{ticker}, {nome} em {dia_br(dia)}"
        grupo = _no_mesmo_grupo(dia, todos)
        sobras = [d for d in sorted(no_site) if coberto(d) and (d in grupo or dias_entre(d, dia) <= DIAS_PARECIDO and _mesmas(certas, no_site[d]))
                  ] if certas else []
        if certas and dia in no_site:
            duvida(rel, titulo, f"No arquivo: {_quanto(certas)}. No site: {_quanto(no_site[dia])}. Não gravei.",
                   _o_que_fazer(nome, dia, certas, no_site[dia]))
        elif certas and sobras:
            site = "; ".join(f"{_quanto(no_site[d])} em {dia_br(d)}" for d in sobras)
            duvida(rel, titulo, f"No arquivo: {_quanto(certas)}. No site há por perto {site}, que não bate com o arquivo. Pode ser a mesma, "
                   "lançada com outra data ou quantidade. Não gravei.",
                   f"Se são coisas diferentes, lance à mão a de {dia_br(dia)}. Se é a mesma, corrija a do site: apague em Compras e vendas "
                   "e lance de novo como está no arquivo.")
        elif certas:
            _gravar(con, certas, origem, rel)
        for x in dias[dia]:
            if x.get("suspeita"):
                duvida(rel, titulo if x["preco"] else f"{ticker}, saída sem preço", x["suspeita"], x["fazer"])


def gravar_operacoes(con, linhas: list[dict], origem: str, periodo: tuple[str, str], rel: dict, devolucoes: list[dict] = ()) -> None:
    """`linhas`: data, ticker, operacao, quantidade, preco e valor (centavos), e também corretora, nome e tipo. Com `suspeita` (o
    motivo) e `fazer`, a linha nunca é gravada: vira dúvida, a não ser que já esteja no site; só essas podem vir sem preço.
    `periodo`: primeiro e último dia que o arquivo cobre. `devolucoes`: entradas que não são compra (data, ticker, quantidade)."""
    grupos: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for x in linhas:
        rel["operacoes_lidas"] += 1
        grupos[x["ticker"], x["operacao"], x["valor"] == 0][x["data"]].append(x)
    for d in devolucoes:
        grupos[d["ticker"], "compra", False]            # mesmo sem linha para gravar, o site precisa ser olhado
    for (ticker, operacao, gratis), dias in grupos.items():
        no_site = defaultdict(list)
        for o in con.execute("SELECT * FROM inv_operacoes WHERE ticker = ? AND operacao = ? AND (valor = 0) = ?", (ticker, operacao, gratis)):
            no_site[o["data"]].append(o)
        _conferir_ativo(con, ticker, "entrada de cotas" if gratis else operacao, dict(dias), no_site, origem, periodo, rel)
        for d in devolucoes if operacao == "compra" and not gratis else ():
            dia = next((x for x in sorted(no_site) if d["ticker"] == ticker and vizinhos(x, d["data"])
                        and abs(_total(no_site[x])[0] - d["quantidade"]) < 1e-6), None)
            if dia:
                avisar_devolucao(rel, ticker, dia, no_site.pop(dia))


def avisar_devolucao(rel: dict, ticker: str, dia: str, linhas) -> None:
    duvida(rel, f"{ticker}, compra em {dia_br(dia)}", f"No site há uma compra de {_quanto(linhas)}. Pelo arquivo, pode ser a devolução de "
           "ações emprestadas, que não é compra.", "Se você não comprou nesse dia, apague essa compra em Compras e vendas.")


# ---------------------------------------------------------------- dividendos
def _bruto_e_liquido(a, b) -> bool:
    """Um é o JCP de antes do imposto e o outro o que caiu na conta."""
    menor, maior = sorted((a, b), key=lambda p: p["valor"])
    return menor["tipo"] == "JCP" and any(abs(round(maior["valor"] * f) - menor["valor"]) <= 1 for f in LIQUIDO_JCP)


def _semelhanca(novo: dict, ja: dict) -> tuple | None:
    """Quanto menor, mais parecidos. None se não são o mesmo pagamento."""
    if novo["ticker"] == ja["ticker"]:
        ativo = 0
    elif not ja["ticker"] or not novo["ticker"]:
        ativo = 1
    elif novo.get("deduzido"):                  # a planilha não dizia o ativo: o do site vale mais
        ativo = 2
    else:
        return None
    centavos = abs(novo["valor"] - ja["valor"])
    if centavos > 1 and not _bruto_e_liquido(novo, ja):
        return None
    return ativo, centavos > 1, novo["tipo"] != ja["tipo"], centavos, novo["quantidade"] != ja["quantidade"]


def gravar_proventos(con, linhas: list[dict], origem: str, rel: dict) -> None:
    """`linhas`: data, ticker (ou None), tipo, valor em centavos, quantidade e corretora."""
    rel["proventos_lidos"] += len(linhas)
    site = [dict(r) for r in con.execute("SELECT * FROM inv_proventos ORDER BY id")]
    por_dia = defaultdict(list)
    for j, p in enumerate(site):
        por_dia[p["data"]].append(j)
    pares = sorted((s, i, j) for i, x in enumerate(linhas) for j in por_dia[x["data"]] if (s := _semelhanca(x, site[j])) is not None)
    casados: dict[int, int] = {}
    usados = set()
    for _, i, j in pares:
        if i not in casados and j not in usados:
            casados[i] = j
            usados.add(j)
    sobras = [p for j, p in enumerate(site) if j not in usados]
    for i, x in enumerate(linhas):
        if i in casados:
            rel["proventos_ja_existiam"] += 1
            ja = site[casados[i]]
            if x["ticker"] and not ja["ticker"]:
                with con:
                    banco.garantir_ativo(con, x["ticker"])
                    con.execute("UPDATE inv_proventos SET ticker = ? WHERE id = ?", (x["ticker"], ja["id"]))
                rel["proventos_completados"] += 1
            continue
        banco.registrar_provento(con, x["data"], x["ticker"], x["tipo"], x["valor"], x["quantidade"], x["corretora"], origem=origem,
                                 chave=_chave_livre(con, "inv_proventos", chave_provento(x["data"], x["tipo"], x["valor"])))
        rel["proventos_novos"] += 1
        rel["proventos"].append({k: x[k] for k in ("data", "ticker", "tipo", "valor")})
        parecido = next((p for p in sobras if _pode_ser_o_mesmo(x, p)), None)
        if parecido:
            sobras.remove(parecido)
            duvida(rel, f"{x['ticker'] or 'Sem ativo'}, dividendo de {brl(x['valor'])} em {dia_br(x['data'])}",
                   f"Gravei, mas no site já havia {brl(parecido['valor'])} de {parecido['ticker'] or 'ativo não informado'} em "
                   f"{dia_br(parecido['data'])}.",
                   f"Se é o mesmo pagamento, apague um dos dois em Compras e vendas. Se são dois, {NAO_FACA_NADA}.")


def _pode_ser_o_mesmo(novo: dict, ja: dict) -> bool:
    """Data digitada em outro dia, ou ativo que a planilha deduziu errado: não dá para saber, então a página mostra."""
    if abs(novo["valor"] - ja["valor"]) > 1 and not _bruto_e_liquido(novo, ja):
        return False
    if novo["ticker"] == ja["ticker"]:
        return 0 < dias_entre(novo["data"], ja["data"][:10]) <= DIAS_PARECIDO
    return novo["data"] == ja["data"] and ja["origem"] == "planilha"
