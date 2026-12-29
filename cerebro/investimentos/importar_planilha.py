"""Importa a planilha "Controle de Patrimônio" (Excel do dono) para a carteira.

Abas usadas (encontradas pelo nome, sem ligar para acento/maiúscula):
- "Operações - B3": Operação, Data, Código, Quantidade, Cotação, Nome Empresa, Tipo, Total.
  O Código pode vir como '#VALUE!' (fórmula de "tipo de dado ação" do Excel que quebrou):
  aí o código é recuperado pelo NOME, usando o mapa nome -> código da aba "Consolidado - B3".
- "Proventos - B3": Produto, Pagamento, Tipo de Evento, Instituição, Quantidade, Valor líquido, Tipo.
  Sem Produto válido, o ativo é DEDUZIDO pela quantidade de cotas que você tinha na data
  (só quando um único ativo do mesmo tipo bate). Senão fica "sem ativo" (entra nos totais).
  Blocos colados por cima de outros (mesma linha repetida em blocos diferentes) contam 1 vez.
- "Consolidado - B3": usada para o mapa de nomes e para CONFERIR cotas e preço médio.

Importar de novo, ou depois dos arquivos da B3, não duplica: quem compara é sem_repetir.py.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from cerebro.investimentos import banco, carteira
from cerebro.investimentos.importar_comum import (ErroArquivo, achar_cabecalho, coluna, duvida, ler_abas, ler_centavos, ler_data,
                                                  ler_numero, relatorio, ticker_valido, valor_em)
from cerebro.investimentos.sem_repetir import gravar_operacoes, gravar_proventos
from comum.dinheiro import brl, quantidade_br

# Nomes que às vezes não estão no Consolidado (empresa vendida ou comprada depois).
NOMES_CONHECIDOS = {
    "b3 s.a - brasil, bolsa, balcao": "B3SA3",
    "b3 s.a. - brasil, bolsa, balcao": "B3SA3",
}


ABAS = ("consolidado", "operac", "provento")
CABECALHO_OPERACOES = ["operacao", "data", "nome"]
CABECALHO_PROVENTOS = ["pagamento", "valor liquido"]


def _norm_nome(texto) -> str:
    return " ".join(banco.sem_acento(texto).split())


def _aba(abas, palavra: str) -> list[tuple] | None:
    """As linhas da primeira aba que tem a palavra no nome."""
    return next((linhas for titulo, linhas in abas if palavra in banco.sem_acento(titulo)), None)


def reconhece(abas) -> bool:
    return (achar_cabecalho(_aba(abas, "operac") or [], CABECALHO_OPERACOES)[0] is not None
            or achar_cabecalho(_aba(abas, "provento") or [], CABECALHO_PROVENTOS)[0] is not None)


def ler_consolidado(linhas) -> tuple[dict[str, str], dict[str, dict]]:
    """-> (nome normalizado -> código, código -> {"nome", "cotas", "preco_medio", "total", "tipo"})."""
    linhas = linhas or []
    i, mapa = achar_cabecalho(linhas, ["codigo", "nome"])
    if i is None:
        return {}, {}
    jc, jn = coluna(mapa, "codigo de negociacao", "codigo"), coluna(mapa, "nome")
    jq, jpm = coluna(mapa, "cotas"), coluna(mapa, "preco medio")
    jt, jtipo = coluna(mapa, "total aquisicao"), coluna(mapa, "tipo")
    nomes, posicao = {}, {}
    for linha in linhas[i + 1:]:
        cod = ticker_valido(valor_em(linha, jc))
        nome = valor_em(linha, jn)
        if not cod:
            continue
        if nome:
            nomes[_norm_nome(nome)] = cod
        q = ler_numero(valor_em(linha, jq))
        if cod in posicao:          # código repetido no consolidado: soma (as fórmulas somariam igual)
            continue
        posicao[cod] = {"nome": nome, "cotas": q, "preco_medio": ler_numero(valor_em(linha, jpm)),
                        "total": ler_numero(valor_em(linha, jt)), "tipo": valor_em(linha, jtipo)}
    return nomes, posicao


def _ler_operacoes(linhas, nomes: dict[str, str], rel: dict) -> list[dict]:
    i, mapa = achar_cabecalho(linhas, CABECALHO_OPERACOES)
    if i is None:
        rel["erros"].append("Aba de operações sem o cabeçalho esperado (Operação, Data, Nome Empresa).")
        return []
    jop, jd, jc = coluna(mapa, "operacao"), coluna(mapa, "data"), coluna(mapa, "codigo")
    jq = coluna(mapa, "quantidade2", "quantidade executada", "quantidade")
    jp = coluna(mapa, "cotacao", "preco")
    jn, jt, jtot = coluna(mapa, "nome"), coluna(mapa, "tipo"), coluna(mapa, "total")
    saida = []
    sem_codigo: Counter = Counter()
    for n_linha, linha in enumerate(linhas[i + 1:], i + 2):
        op = banco.sem_acento(valor_em(linha, jop))
        if op not in ("compra", "venda"):
            continue
        data = ler_data(valor_em(linha, jd))
        q = ler_numero(valor_em(linha, jq))
        preco = ler_numero(valor_em(linha, jp))
        nome = valor_em(linha, jn) or ""
        if not data or not q or preco is None or preco < 0 or (preco == 0 and op == "venda"):
            duvida(rel, f"Linha {n_linha} da aba de operações", "Falta a data, a quantidade ou o preço, e ela não entrou.",
                   "Complete a linha na planilha e envie de novo.")
            continue
        cod = ticker_valido(valor_em(linha, jc))
        if not cod:
            chave_nome = _norm_nome(nome)
            cod = nomes.get(chave_nome) or NOMES_CONHECIDOS.get(chave_nome)
        if not cod:
            sem_codigo[str(nome).strip() or f"(linha {n_linha} sem nome)"] += 1
            continue
        q = abs(q)
        preco_c = round(preco * 100)        # preço 0 = bonificação/desdobramento (só soma cotas)
        total = ler_numero(valor_em(linha, jtot))
        valor = round(abs(total) * 100) if total else round(q * preco_c)
        if preco_c == 0:
            rel["bonificacoes"] = rel.get("bonificacoes", 0) + 1
        saida.append({"data": data, "ticker": cod, "operacao": op, "quantidade": q, "preco": preco_c,
                      "valor": valor, "nome": str(nome).strip(), "tipo": banco.classificar(cod, nome, dica=valor_em(linha, jt) or "")})
    rel["operacoes_sem_codigo"] = dict(sem_codigo)
    return saida


def _ler_proventos(linhas, rel: dict) -> list[dict]:
    i, mapa = achar_cabecalho(linhas or [], CABECALHO_PROVENTOS)
    if i is None:
        if linhas is not None:
            rel["erros"].append("Aba de proventos sem o cabeçalho esperado (Pagamento, Valor líquido).")
        return []
    jprod, jd = coluna(mapa, "produto"), coluna(mapa, "pagamento")
    jev, jinst = coluna(mapa, "tipo de evento", "evento"), coluna(mapa, "instituicao")
    jq, jv, jt = coluna(mapa, "quantidade"), coluna(mapa, "valor liquido"), coluna(mapa, "tipo")
    brutas = []
    bloco, anterior = 0, None
    for linha in linhas[i + 1:]:
        data = ler_data(valor_em(linha, jd))
        valor = ler_centavos(valor_em(linha, jv))
        if not data or not valor or valor <= 0:
            continue
        if anterior and data > anterior:      # a lista vem da mais nova para a mais velha:
            bloco += 1                        # se a data "volta a subir", começou outro bloco colado
        anterior = data
        prod = str(valor_em(linha, jprod) or "").strip().upper()
        tk = ticker_valido(prod)
        if not tk and len(prod) > 5 and ticker_valido(prod[:-1]):   # ex.: 'HGLG11L'
            tk = ticker_valido(prod[:-1])
        brutas.append({"bloco": bloco, "data": data, "valor": valor, "ticker": tk,
                       "tipo": banco.normalizar_tipo_provento(valor_em(linha, jev)),
                       "quantidade": ler_numero(valor_em(linha, jq)),
                       "corretora": banco.normalizar_corretora(valor_em(linha, jinst)),
                       "dica": banco.sem_acento(valor_em(linha, jt))})
    # mesma linha em blocos diferentes = colagem repetida; no mesmo bloco = pagamentos de verdade
    por_chave: dict[tuple, dict[int, list]] = defaultdict(lambda: defaultdict(list))
    for p in brutas:
        k = (p["data"], p["tipo"], p["valor"], p["quantidade"], p["corretora"])
        por_chave[k][p["bloco"]].append(p)
    saida, repetidas = [], 0
    for k, blocos in por_chave.items():
        maior = max(blocos.values(), key=len)
        saida.extend(maior)
        repetidas += sum(len(v) for v in blocos.values()) - len(maior)
    rel["proventos_repetidos_na_planilha"] = repetidas
    saida.sort(key=lambda p: p["data"])
    return saida


def _candidatos(prov: dict, posicoes: dict[str, carteira.Posicao]) -> set[str]:
    """Ativos cuja quantidade em carteira (na data ou até 60 dias antes) bate com a do provento,
    filtrados pelo tipo de evento: FII/ETF pagam rendimento; ações pagam dividendo e JCP."""
    q = prov["quantidade"]
    if not q:
        return set()
    d = date.fromisoformat(prov["data"])
    dias = [(d - timedelta(days=n)).isoformat() for n in (0, 15, 30, 45, 60)]
    cand = {t for t, p in posicoes.items() if any(abs(p.quantidade_em(x) - q) < 1e-6 for x in dias)}
    tipos = {"FII", "ETF"} if prov["tipo"] == "Rendimento" else {"Ações", "BDR"}
    filtrados = {t for t in cand if posicoes[t].tipo in tipos}
    return filtrados or cand


def deduzir_ativos(provs: list[dict], posicoes: dict[str, carteira.Posicao]) -> None:
    """Preenche p["ticker"] quando dá para saber com segurança razoável.

    1ª passada: um único ativo com a mesma quantidade de cotas na data.
    2ª passada (empate): o candidato cujo valor por cota já pago antes (proventos identificados
    do mesmo tipo) fica a até 20% deste; só se for um só."""
    pendentes = []
    for p in provs:
        if p["ticker"]:
            continue
        cand = _candidatos(p, posicoes)
        if len(cand) == 1:
            p["ticker"], p["deduzido"] = cand.pop(), True
        elif cand:
            pendentes.append((p, cand))
    por_cota: dict[tuple, list[float]] = defaultdict(list)
    for p in provs:
        if p["ticker"] and p["quantidade"]:
            por_cota[(p["ticker"], p["tipo"])].append(p["valor"] / p["quantidade"])
    for p, cand in pendentes:
        unit = p["valor"] / p["quantidade"]
        bons = {t for t in cand if any(abs(u - unit) <= 0.2 * max(u, unit) for u in por_cota[(t, p["tipo"])])}
        if len(bons) == 1:
            p["ticker"], p["deduzido"] = bons.pop(), True


def conferir(con, consolidado: dict[str, dict]) -> list[dict]:
    """Compara cotas e preço médio calculados com os do Consolidado da planilha."""
    calc = {p.ticker: p for p in carteira.calcular(con)}
    difs = []
    for t in sorted(set(calc) | set(consolidado)):
        p, c = calc.get(t), consolidado.get(t)
        q_calc = p.quantidade if p else 0
        pm_calc = round(p.preco_medio / 100, 2) if p else None
        q_plan = (c or {}).get("cotas") or 0
        pm_plan = round(c["preco_medio"], 2) if c and c.get("preco_medio") else None
        if abs(q_calc - q_plan) > 1e-6 or (pm_calc and pm_plan and abs(pm_calc - pm_plan) > 0.01):
            difs.append({"ticker": t, "cotas_calculadas": q_calc, "cotas_planilha": q_plan,
                         "pm_calculado": pm_calc, "pm_planilha": pm_plan})
    return difs


def importar_planilha(con, caminho: Path | str) -> dict:
    """Importa operações e proventos. Devolve um relatório (dicionário)."""
    banco.criar_tabelas(con)
    rel = {**relatorio(), "operacoes_sem_codigo": {}, "proventos_repetidos_na_planilha": 0, "proventos_sem_ativo": 0,
           "conferencia": []}
    try:
        abas = ler_abas(caminho, lambda titulo: any(p in banco.sem_acento(titulo) for p in ABAS))
    except ErroArquivo as e:
        rel["erros"].append(str(e))
        return rel
    nomes, consolidado = ler_consolidado(_aba(abas, "consolidado"))
    linhas_ops = _aba(abas, "operac")
    if linhas_ops is None:
        rel["erros"].append("Não achei a aba de operações (ex.: 'Operações - B3').")
    ops = _ler_operacoes(linhas_ops, nomes, rel) if linhas_ops is not None else []
    provs = _ler_proventos(_aba(abas, "provento"), rel)

    # a planilha é o histórico inteiro: o que veio antes da primeira linha dela também foi olhado
    gravar_operacoes(con, ops, "planilha", ("", max((o["data"] for o in ops), default="")), rel)
    posicoes = {p.ticker: p for p in carteira.calcular(con, incluir_zeradas=True)}
    deduzir_ativos(provs, posicoes)
    rel["proventos_sem_ativo"] = sum(1 for p in provs if not p["ticker"])
    gravar_proventos(con, provs, "planilha", rel)

    if consolidado:
        rel["conferencia"] = conferir(con, consolidado)
    return rel


def observacoes(rel: dict) -> list[str]:
    """O que contar da planilha além das listas, uma frase por item."""
    partes = []
    n = rel.get("proventos_repetidos_na_planilha")
    if n:
        partes.append(f"{n} linha de provento repetida na planilha (bloco colado duas vezes) foi ignorada." if n == 1 else
                      f"{n} linhas de proventos repetidas na planilha (blocos colados duas vezes) foram ignoradas.")
    n = rel.get("proventos_sem_ativo")
    if n:
        partes.append(f"{n} provento ficou sem ativo identificado (entra nos totais)." if n == 1 else
                      f"{n} proventos ficaram sem ativo identificado (entram nos totais).")
    if rel.get("operacoes_sem_codigo"):
        nomes = ", ".join(f"{n} ({q})" for n, q in rel["operacoes_sem_codigo"].items())
        partes.append(f"Sem código, não importadas: {nomes}. Lance à mão com o código certo.")
    diferentes = rel.get("conferencia") or []
    if diferentes:
        partes.append("Este ativo não bate com a aba Consolidado:" if len(diferentes) == 1 else
                      f"Estes {len(diferentes)} ativos não batem com a aba Consolidado:")
        partes += [_diferenca(d) for d in diferentes]
    return partes + rel["erros"]


def _diferenca(d: dict) -> str:
    aqui, planilha = d["cotas_calculadas"], d["cotas_planilha"]
    if abs(aqui - planilha) > 1e-6:
        return f"{d['ticker']}: {quantidade_br(aqui)} {'cota' if aqui == 1 else 'cotas'} aqui, {quantidade_br(planilha)} na planilha."
    pm = [brl(round(100 * d[k])) for k in ("pm_calculado", "pm_planilha")]
    return f"{d['ticker']}: preço médio de {pm[0]} aqui, {pm[1]} na planilha."
