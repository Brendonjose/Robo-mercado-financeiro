"""Compara o que veio num arquivo com o que já está no site e grava só o que falta.

Vale para a planilha do dono, a Movimentação e a Negociação, em qualquer ordem, e para o que foi lançado à mão.

Compras e vendas: o que se compara é o TOTAL do ativo no dia, porque a B3 pode juntar as compras do dia num preço médio.
- Mesma quantidade e preço próximo (`preco_proximo`): já existe.
- Quantidade ou preço diferente no mesmo dia: não grava, vira dúvida com os dois números.
- Sem nada no mesmo dia, mas igual a um pregão de distância: é a mesma, com a data digitada errada, se o arquivo cobre o dia
  do site e não mostra nada nele. Se não cobre, podem ser duas compras: dúvida.
- Se por perto sobra no site algo que o arquivo devia mostrar e não mostra, também é dúvida. Com a mesma quantidade, até uma
  semana.
- Corretoras da lista do site e diferentes: não é a mesma. Grava e mostra, a não ser que o arquivo tenha as duas. Se uma delas está
  fora da lista, o nome pode ser só outro jeito de escrever: já existe, e os nomes diferentes viram dúvida.
- Linhas novas num dia em que todas as antigas, da mesma fonte, continuam iguais: grava as que faltam.

Dividendos: mesmo dia, valor igual com folga de 1 centavo e mesmo ativo, ou ativo vazio num dos lados (o que está no site
ganha o ativo). O JCP também casa quando um lado tem o valor bruto e o outro o líquido. A soma das partes do dia também vale. Valor só
parecido, com um dos lados digitado: dúvida.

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
PARECIDO = 0.05             # dividendo digitado com erro: até 5% ou 5 centavos
PARECIDO_CENTAVOS = 5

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


def _corretoras(linhas) -> set[str]:
    """As da lista do site; vazio para "Outra", para nome fora da lista e para quem não diz."""
    return {banco.corretora_da_lista(x["corretora"]) for x in linhas}


def _nome_corretora(x) -> str:
    nome = banco.sem_acento(x["corretora"])
    return banco.corretora_da_lista(nome) or ("" if nome == "outra" else nome)


def _nomes_diferentes(novas, antigas) -> str:
    """Os dois nomes, se nenhum pode ser o outro abreviado. Vazio se podem ser a mesma, ou se falta algum."""
    a, b = ({_nome_corretora(x) for x in linhas} for linhas in (novas, antigas))
    if "" in a | b or any(set(x.split()) <= set(y.split()) or set(y.split()) <= set(x.split()) for x in a for y in b):
        return ""
    return f"No arquivo a corretora é {_onde(novas)}; no site, {_onde(antigas)}"


def _onde(linhas) -> str:
    return " e ".join(sorted({x["corretora"] for x in linhas}))


def _outra_corretora(novas, antigas) -> bool:
    """Todas da lista do site, e nenhuma em comum."""
    a, b = _corretoras(novas), _corretoras(antigas)
    return bool(a and b) and "" not in a | b and not a & b


def _da_mesma_corretora(novas, antigas) -> list:
    """As antigas que podem ser das corretoras das novas."""
    conhecidas = _corretoras(novas)
    return [o for o in antigas if "" in conhecidas or _corretoras([o]) <= conhecidas | {""}]


def _que_faltam(novas, antigas, origem: str) -> list | None:
    """As linhas novas de um dia em que as antigas são da mesma fonte e continuam todas lá. None se não é esse o caso."""
    def chave(x):
        return x["quantidade"], x["preco"], _nome_corretora(x)
    tinha = Counter(map(chave, antigas))
    if any(o["origem"] != origem for o in antigas) or tinha - Counter(map(chave, novas)):
        return None
    faltam = []
    for x in novas:
        if tinha[chave(x)] > 0:
            tinha[chave(x)] -= 1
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
        banco.registrar_operacao(con, x["data"], x["ticker"], x["operacao"], x["quantidade"], x["preco"], corretora=x["corretora"],
                                 tipo=x.get("tipo", ""), nome=x.get("nome", ""), origem=origem, chave=chave, valor=x["valor"], commit=False)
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

    def tirar(dia: str, linhas) -> None:
        if resto := [o for o in no_site[dia] if o not in linhas]:
            no_site[dia] = resto
        else:
            del no_site[dia]

    def casar(dia: str, dia_site: str) -> bool:
        certas = [x for x in dias[dia] if not x.get("suspeita")]
        for grupo in (dias[dia], certas):
            nomes = {_nome_corretora(x) for x in grupo}
            # as outras do dia só ficam de lado se dizem que são de outra corretora
            do_nome = [o for o in no_site[dia_site] if _nome_corretora(o) in nomes] if all(map(_nome_corretora, no_site[dia_site])) else []
            for antigas in (no_site[dia_site], do_nome, _da_mesma_corretora(grupo, no_site[dia_site])):
                if grupo and antigas and not _outra_corretora(grupo, antigas) and _mesmas(grupo, antigas):
                    rel["operacoes_ja_existiam"] += len(grupo)
                    if nomes := _nomes_diferentes(grupo, antigas):
                        duvida(rel, f"{ticker}, {nome} em {dia_br(dia)}", f"{_quanto(grupo)}. {nomes}. Contei como a mesma e não gravei.",
                               f"Se é a mesma, {NAO_FACA_NADA}. Se foram duas, lance à mão a do arquivo, com a corretora dela.")
                    tirar(dia_site, antigas)
                    dias[dia] = [] if grupo is dias[dia] else [x for x in dias[dia] if x.get("suspeita")]
                    return True
        return False

    for dia in sorted(dias):
        if dia not in no_site or casar(dia, dia) or any(x.get("suspeita") for x in dias[dia]):
            continue
        antigas = _da_mesma_corretora(dias[dia], no_site[dia])
        faltam = _que_faltam(dias[dia], antigas, origem) if antigas else None
        if faltam is not None:
            rel["operacoes_ja_existiam"] += len(dias[dia]) - len(faltam)
            _gravar(con, faltam, origem, rel)
            tirar(dia, antigas)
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
        # a data da liquidação, que é a que aparece na B3, pode ter sido digitada no lugar da do negócio
        liquidacao = {x.get("liquidacao") for x in certas}
        sobras = [d for d in sorted(no_site) if not _outra_corretora(certas, no_site[d]) and (
            coberto(d) and d in grupo or _total(certas)[0] == _total(no_site[d])[0] and (
                coberto(d) and dias_entre(d, dia) <= DIAS_PARECIDO or d in liquidacao and no_site[d][0]["origem"] != "b3"))] if certas else []
        if certas and dia in no_site and _outra_corretora(certas, no_site[dia]):
            _gravar(con, certas, origem, rel)
            duvida(rel, titulo, f"Gravei {_quanto(certas)} ({_onde(certas)}), mas no site já havia {_quanto(no_site[dia])} no mesmo dia "
                   f"({_onde(no_site[dia])}).",
                   f"Se foram duas, {NAO_FACA_NADA}. Se é a mesma, apague uma das duas em Compras e vendas.")
        elif certas and dia in no_site:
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
def _mesmo_valor(novos, antigos) -> bool:
    """A soma dos dois lados é igual, com folga de 1 centavo por linha. Se tudo é JCP, um lado pode ter o bruto e o outro o líquido."""
    a, b = sum(p["valor"] for p in novos), sum(p["valor"] for p in antigos)
    folga = max(len(novos), len(antigos))
    return abs(a - b) <= folga or (all(p["tipo"] == "JCP" for p in [*novos, *antigos])
                                   and any(abs(round(max(a, b) * f) - min(a, b)) <= folga for f in LIQUIDO_JCP))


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
    if _outra_corretora([novo], [ja]) or not _mesmo_valor([novo], [ja]):
        return None
    return ativo, _nome_corretora(novo) != _nome_corretora(ja), novo["tipo"] != ja["tipo"], abs(novo["valor"] - ja["valor"]), novo["quantidade"] != ja["quantidade"]


def _somados(faltam: list[dict], sobras: list[dict]) -> tuple[list[dict], list[dict]] | None:
    """Um dividendo que um lado tem inteiro e o outro em partes, no mesmo dia: (linhas novas, linhas do site)."""
    for um_so, partes, novo_e_um in ((sobras, faltam, False), (faltam, sobras, True)):
        for p in um_so:
            # do lado do site, o ativo pode estar vazio
            do_dia = [x for x in partes if x["data"] == p["data"]
                      and (x["ticker"] == p["ticker"] or not (x if novo_e_um else p)["ticker"])]
            for grupo in (do_dia, [x for x in do_dia if x["tipo"] == p["tipo"]]):
                if len(grupo) > 1 and len({x["ticker"] for x in grupo}) == 1 and not _outra_corretora(grupo, [p]) and _mesmo_valor(grupo, [p]):
                    return ([p], grupo) if novo_e_um else (grupo, [p])
    return None


def _gravar_provento(con, x: dict, origem: str, rel: dict) -> None:
    banco.registrar_provento(con, x["data"], x["ticker"], x["tipo"], x["valor"], x["quantidade"], x["corretora"], origem=origem,
                             chave=_chave_livre(con, "inv_proventos", chave_provento(x["data"], x["tipo"], x["valor"])), commit=False)
    rel["proventos_novos"] += 1
    rel["proventos"].append({k: x[k] for k in ("data", "ticker", "tipo", "valor")})


def _ja_existe(con, novos: list[dict], antigos: list[dict], rel: dict) -> None:
    rel["proventos_ja_existiam"] += len(novos)
    ticker = novos[0]["ticker"]
    for ja in antigos:
        if ticker and not ja["ticker"]:
            banco.garantir_ativo(con, ticker)
            con.execute("UPDATE inv_proventos SET ticker = ? WHERE id = ?", (ticker, ja["id"]))
            rel["proventos_completados"] += 1
        rel["proventos_iguais"].append({**{k: ja[k] for k in ("data", "tipo", "valor")}, "ticker": ja["ticker"] or ticker})


def gravar_proventos(con, linhas: list[dict], origem: str, rel: dict) -> None:
    """`linhas`: data, ticker (ou None), tipo, valor em centavos, quantidade e corretora."""
    rel["proventos_lidos"] += len(linhas)
    site = [dict(r) for r in con.execute("SELECT * FROM inv_proventos ORDER BY id")]
    por_dia = defaultdict(list)
    for j, p in enumerate(site):
        por_dia[p["data"]].append(j)
    pares = sorted((s, i, j) for i, x in enumerate(linhas) for j in por_dia[x["data"]] if (s := _semelhanca(x, site[j])) is not None)
    casados, usados = set(), set()
    for _, i, j in pares:
        if i not in casados and j not in usados:
            casados.add(i)
            usados.add(j)
            x = linhas[i]
            if nomes := _nomes_diferentes([x], [site[j]]):
                duvida(rel, f"{x['ticker'] or 'Sem ativo'}, dividendo de {brl(x['valor'])} em {dia_br(x['data'])}",
                       f"{nomes}. Contei como o mesmo e não gravei.",
                       f"Se é o mesmo, {NAO_FACA_NADA}. Se são dois, lance à mão o do arquivo, com a corretora dele.")
            _ja_existe(con, [x], [site[j]], rel)
    faltam = [x for i, x in enumerate(linhas) if i not in casados]
    sobras = [p for j, p in enumerate(site) if j not in usados]
    while somados := _somados(faltam, sobras):
        _ja_existe(con, *somados, rel)
        faltam = [x for x in faltam if not any(x is y for y in somados[0])]
        sobras = [p for p in sobras if not any(p is y for y in somados[1])]
    for x in faltam:
        titulo = f"{x['ticker'] or 'Sem ativo'}, dividendo de {brl(x['valor'])} em {dia_br(x['data'])}"
        if parecido := min((p for p in sobras if _valor_parecido(x, p, origem)), key=lambda p: p["tipo"] != x["tipo"], default=None):
            sobras.remove(parecido)
            duvida(rel, titulo, f"No arquivo: {brl(x['valor'])}. No site, no mesmo dia: {brl(parecido['valor'])}. Não gravei.",
                   f"Se é o mesmo pagamento, {NAO_FACA_NADA}. Se são dois, lance à mão o de {brl(x['valor'])}.")
            continue
        _gravar_provento(con, x, origem, rel)
        if parecido := next((p for p in sobras if _pode_ser_o_mesmo(x, p)), None):
            sobras.remove(parecido)
            onde = [f" ({p['corretora']})" if _outra_corretora([x], [parecido]) else "" for p in (x, parecido)]
            duvida(rel, titulo, f"Gravei{onde[0]}, mas no site já havia {brl(parecido['valor'])} de {parecido['ticker'] or 'ativo não informado'} "
                   f"em {dia_br(parecido['data'])}{onde[1]}.",
                   f"Se é o mesmo pagamento, apague um dos dois em Compras e vendas. Se são dois, {NAO_FACA_NADA}.")


def _valor_parecido(novo: dict, ja: dict, origem: str) -> bool:
    """Digitado com um errinho. Entre duas linhas da B3 a diferença é de verdade."""
    return (all(novo[k] == ja[k] for k in ("data", "ticker")) and not origem == ja["origem"] == "b3"
            and not _outra_corretora([novo], [ja]) and abs(novo["valor"] - ja["valor"]) <= max(PARECIDO_CENTAVOS, PARECIDO * ja["valor"]))


def _pode_ser_o_mesmo(novo: dict, ja: dict) -> bool:
    """Data digitada em outro dia, outra corretora ou ativo que a planilha deduziu errado: não dá para saber, então a página mostra."""
    if not _mesmo_valor([novo], [ja]):
        return False
    if novo["ticker"] == ja["ticker"] or not ja["ticker"] and ja["origem"] not in ("b3", "planilha"):
        return dias_entre(novo["data"], ja["data"][:10]) <= DIAS_PARECIDO
    return novo["data"] == ja["data"] and ja["origem"] == "planilha"
