"""Lê os Excel da Área do Investidor da B3 (gratuitos): "Movimentação" e "Negociação".

- Negociação: Data do Negócio, Tipo de Movimentação (Compra/Venda), Mercado, Prazo/Vencimento, Instituição, Código de
  Negociação, Quantidade, Preço, Valor. Código fracionário (BBAS3F) vira o normal. Opções, termo e futuros ficam de fora.
- Movimentação: Entrada/Saída, Data, Movimentação, Produto ('BBAS3 - BANCO DO BRASIL S/A'), Instituição, Quantidade, Preço
  unitário, Valor da Operação. Dela saem os dividendos (Rendimento, Dividendo, JCP e Reembolso creditados) e, em
  "Transferência - Liquidação", as compras e vendas. A data ali é a da liquidação, dois pregões depois do negócio.

Empréstimo de ações usa o mesmo nome: a saída vem SEM preço e a devolução COM preço, igual a uma compra. Por isso
`_sem_emprestimos` acompanha o que saiu. Na dúvida, a linha não é gravada e aparece no resultado.

As colunas são achadas pelo nome; o arquivo pode ter as duas abas ou só uma. Quem evita repetir é sem_repetir.py.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from cerebro.financas.banco import transacao
from cerebro.investimentos import banco
from cerebro.investimentos.carteira import dias_entre
from cerebro.investimentos.importar_comum import (ErroArquivo, achar_cabecalho, coluna, dia_br, duvida, ler_abas, ler_centavos, ler_data,
                                                  ler_numero, relatorio, valor_em)
from cerebro.investimentos.sem_repetir import NAO_FACA_NADA, avisar_devolucao, gravar_operacoes, gravar_proventos, vizinhos
from comum.calendario import tem_pregao
from comum.dinheiro import brl, quantidade_br

CABECALHO_NEGOCIACAO = ["data do negocio", "codigo de negociacao", "quantidade", "preco"]
CABECALHO_MOVIMENTACAO = ["entrada", "movimentacao", "produto", "data"]
EVENTOS_PROVENTO = ("rendimento", "dividendo", "juros sobre capital proprio", "reembolso")
MERCADOS_IGNORADOS = ("opc", "termo", "futuro")
CODIGO = re.compile(r"[A-Z][A-Z0-9][A-Z]{2}(?:[3-8]|11|3[1-9])")       # ação, unit, fundo ou BDR; direito e recibo não
PREGOES_ATE_LIQUIDAR = 2
DIAS_EMPRESTIMO = 7         # a linha "Empréstimo" vem até uma semana antes ou depois da saída ou da volta das ações

# por que ficou de fora: (começo do nome da movimentação, motivo)
MOTIVOS = (
    (("transferencia",), "Transferência de custódia: as mesmas ações mudaram de corretora ou de carteira"),
    (("emprestimo",), "Empréstimo de ações: não é compra nem venda"),
    (("bonificacao", "fracao", "leilao de fracao", "desdobr", "grupamento"),
     "Bonificação, desdobramento e fração: o site confere e lança a quantidade nova sozinho. O dinheiro da fração não é lançado"),
    (("atualizacao", "direito", "cessao de direito", "solicitacao de subscricao", "recibo de subscricao"),
     "Atualizações e direitos de subscrição: se você comprou cotas novas numa subscrição, lance a compra à mão"),
)
TRANSFERIDOS = "Dividendos que só mudaram de lugar: o pagamento de verdade está em outra linha"
SO_EMPRESTIMO = MOTIVOS[1][1]


def dia_do_negocio(liquidacao: str) -> str:
    dia, faltam = date.fromisoformat(liquidacao), PREGOES_ATE_LIQUIDAR
    while faltam:
        dia -= timedelta(days=1)
        faltam -= tem_pregao(dia)
    return dia.isoformat()


def _codigo(texto) -> str | None:
    t = banco.normalizar_ticker(texto)
    return t if CODIGO.fullmatch(t) else None


# ---------------------------------------------------------------- Negociação
def _negociacao(con, linhas, i, mapa, rel) -> None:
    jd = coluna(mapa, "data do negocio", "data")
    jtipo = coluna(mapa, "tipo de movimentacao", "tipo")
    jm, jinst = coluna(mapa, "mercado"), coluna(mapa, "instituicao")
    jc = coluna(mapa, "codigo de negociacao", "codigo")
    jq, jp, jv = coluna(mapa, "quantidade"), coluna(mapa, "preco"), coluna(mapa, "valor")
    ops = []
    for n_linha, linha in enumerate(linhas[i + 1:], i + 2):
        op = banco.sem_acento(valor_em(linha, jtipo))
        if op not in ("compra", "venda"):
            continue
        if any(p in banco.sem_acento(valor_em(linha, jm)) for p in MERCADOS_IGNORADOS):
            rel["linhas_ignoradas"]["Mercado de opções/termo/futuro"] += 1
            continue
        crua = valor_em(linha, jd)
        data = ler_data(crua)
        ticker = banco.normalizar_ticker(valor_em(linha, jc))
        q, preco = ler_numero(valor_em(linha, jq)), ler_numero(valor_em(linha, jp))
        if not data or not ticker or not q or not preco:
            _linha_incompleta(rel, "Negociação", n_linha, crua)
            continue
        if _menos_de_um_centavo(rel, ticker, data, q, preco):
            continue
        ops.append(_operacao(data, ticker, op, q, preco, ler_centavos(valor_em(linha, jv)), valor_em(linha, jinst)))
    if ops:
        dias = [x["data"] for x in ops]
        gravar_operacoes(con, ops, "b3", (min(dias), max(dias)), rel)


def _operacao(data, ticker, operacao, q, preco, valor, instituicao, nome="") -> dict:
    """`preco` em reais ou None, `valor` em centavos ou None."""
    q, centavos = abs(q), round(abs(preco) * 100) if preco else None
    return {"data": data, "ticker": ticker, "operacao": operacao, "quantidade": q, "preco": centavos,
            "valor": None if centavos is None else abs(valor) if valor else round(q * abs(preco) * 100),
            "corretora": banco.normalizar_corretora(instituicao), "nome": nome}


def _linha_incompleta(rel, aba: str, n_linha: int, data) -> None:
    motivo = "Falta a data, o código, a quantidade ou o preço" if ler_data(data) or not data else f"A data {str(data)[:20]} não existe"
    duvida(rel, f"Linha {n_linha} da {aba}", f"{motivo}, e ela não entrou.",
           "Abra o arquivo, veja o que é essa linha e, se for compra, venda ou dividendo, lance à mão.")


def _menos_de_um_centavo(rel, ticker: str, data: str, q: float, preco) -> bool:
    if not preco or round(abs(preco) * 100):
        return False
    duvida(rel, f"{ticker}, {dia_br(data)}",
           f"{quantidade_br(abs(q))} com preço menor que um centavo. O site não guarda esse preço, e não gravei.",
           "Veja na corretora o que foi. Se mudou suas cotas, lance à mão.")
    return True


# ---------------------------------------------------------------- Movimentação
def _movimentacao(con, linhas, i, mapa, rel) -> None:
    jes, jd = coluna(mapa, "entrada/saida", "entrada"), coluna(mapa, "data")
    jmov, jprod = coluna(mapa, "movimentacao"), coluna(mapa, "produto")
    jinst, jq = coluna(mapa, "instituicao"), coluna(mapa, "quantidade")
    jp, jv = coluna(mapa, "preco"), coluna(mapa, "valor da operacao", "valor")
    liquidacoes, emprestimos, provs, dias = [], defaultdict(list), [], []
    for n_linha, linha in enumerate(linhas[i + 1:], i + 2):
        nome = " ".join(str(valor_em(linha, jmov) or "").split())
        mov = banco.sem_acento(nome)
        if not mov:
            continue
        entrou = banco.sem_acento(valor_em(linha, jes)) in ("credito", "entrada")
        crua, produto = valor_em(linha, jd), str(valor_em(linha, jprod) or "")
        data = ler_data(crua)
        ticker, q = _codigo(produto), ler_numero(valor_em(linha, jq))
        valor = ler_centavos(valor_em(linha, jv))
        if data:
            dias.append(data)
        if mov.startswith("transferencia") and "liquidacao" in mov:
            preco = ler_numero(valor_em(linha, jp))
            if not data or not q or not produto:
                _linha_incompleta(rel, "Movimentação", n_linha, crua)
            elif not ticker:
                duvida(rel, f"{produto[:40]}, {dia_br(data)}", f"{'Entrada' if entrou else 'Saída'} de {quantidade_br(abs(q))}. O código não é "
                       "de ação, fundo ou BDR, e não gravei.", "Se foi uma compra ou venda que você quer acompanhar, lance à mão.")
            elif not _menos_de_um_centavo(rel, ticker, data, q, preco):
                partes = produto.split(" - ", 1)
                liquidacoes.append({**_operacao(dia_do_negocio(data), ticker, "compra" if entrou else "venda", q, preco, valor,
                                                valor_em(linha, jinst), partes[1].strip() if len(partes) > 1 else ""), "liquidacao": data})
        elif mov in EVENTOS_PROVENTO and entrou and not data:
            _linha_incompleta(rel, "Movimentação", n_linha, crua)
        elif mov in EVENTOS_PROVENTO and entrou and valor and valor > 0:
            provs.append({"data": data, "ticker": banco.normalizar_ticker(produto) if re.match(r"[A-Z0-9]{4}\d{1,2}\b", produto) else None,
                          "tipo": banco.normalizar_tipo_provento(mov), "valor": valor, "quantidade": q,
                          "corretora": banco.normalizar_corretora(valor_em(linha, jinst))})
        else:
            if mov.startswith("emprestimo") and data and ticker:
                emprestimos[ticker].append(data)
            rel["linhas_ignoradas"][_motivo(mov, nome, entrou)] += 1
    if not dias:
        return
    inicio, fim = min(dias), max(dias)
    ops, devolucoes = _sem_emprestimos(con, liquidacoes, emprestimos, inicio, rel)
    gravar_operacoes(con, ops, "b3", (dia_do_negocio(inicio), dia_do_negocio(fim)), rel, devolucoes)
    _devolucao_que_virou_compra(con, inicio, fim, rel)
    gravar_proventos(con, provs, "b3", rel)


def _motivo(mov: str, nome: str, entrou: bool) -> str:
    if "transferid" in mov:
        return TRANSFERIDOS
    if mov in EVENTOS_PROVENTO:
        return f"{nome} {'sem valor' if entrou else 'devolvido (débito)'}: confira no extrato da corretora"
    return next((motivo for comecos, motivo in MOTIVOS if mov.startswith(comecos)),
                f"{nome}: o site não lança esse tipo de movimento. Se ele mudou suas cotas, lance à mão")


# ---------------------------------------------------------------- empréstimo de ações
def _sem_emprestimos(con, liquidacoes: list[dict], sinais: dict[str, list[str]], inicio: str, rel) -> tuple[list[dict], list[dict]]:
    """(compras e vendas, devoluções de empréstimo). `sinais`: dias com linha "Empréstimo", por ativo.

    A entrada só é compra se não puder ser a volta de ações que saíram sem preço, neste arquivo ou num anterior."""
    ops, devolucoes = [], []
    for r in con.execute("SELECT * FROM inv_emprestimos WHERE devolvido_em IS NULL AND NOT certo").fetchall():
        if _a_mao(con, r["ticker"], "venda", dia_do_negocio(r["data"]), r["quantidade"]):        # a pessoa respondeu: foi venda
            con.execute("DELETE FROM inv_emprestimos WHERE id = ?", (r["id"],))
    por_ativo = defaultdict(list)
    for x in liquidacoes:
        por_ativo[x["ticker"]].append(x)
    for ticker, linhas in por_ativo.items():
        # as que saíram e ainda não voltaram. As de um arquivo anterior nunca dão certeza: pode faltar um pedaço no meio
        fora = [{"id": r["id"], "dia": r["data"], "quantidade": r["quantidade"], "certo": False, "perguntado": r["perguntado_em"]} for r in con.execute(
            "SELECT * FROM inv_emprestimos WHERE ticker = ? AND data < ? AND (devolvido_em IS NULL OR devolvido_em >= ?) ORDER BY data, id",
            (ticker, inicio, inicio))]
        ja_saiu, ordem = bool(fora), Counter()
        partes, talvez = [], []         # voltas menores que o empréstimo; empréstimos que elas podem ter fechado

        def perto(dia: str) -> bool:
            return any(dias_entre(dia, s) <= DIAS_EMPRESTIMO for s in sinais[ticker])
        saidas = [x for x in linhas if x["operacao"] == "venda" and x["preco"] is None]
        # no mesmo dia a volta vem antes: na renovação, as ações voltam e saem de novo
        for x in sorted(linhas, key=lambda x: (x["liquidacao"], x["operacao"] == "venda")):
            dia, q = x["liquidacao"], x["quantidade"]
            if x["operacao"] == "venda" and x["preco"] is not None:
                ops.append(x)
            elif x["operacao"] == "venda":
                ordem[dia, q] += 1
                saiu = _anotar_saida(con, ticker, dia, q, ordem[dia, q], perto(dia))
                certo = saiu["certo"]
                if certo or not _a_mao(con, ticker, "venda", x["data"], q):
                    ja_saiu = True
                    fora.append(saiu)
                else:                                               # a pessoa respondeu: foi venda
                    con.execute("DELETE FROM inv_emprestimos WHERE id = ?", (saiu["id"],))
                if certo:
                    rel["emprestimos"].append(f"{dia_br(dia)}: {quantidade_br(q)} {ticker} emprestadas")
                else:
                    ops.append({**x, "suspeita": f"Saíram {quantidade_br(q)} em {dia_br(dia)}, sem preço e sem linha de empréstimo por perto. "
                                "Não gravei como venda.", "fazer": f"Veja na corretora. Se você vendeu, lance a venda à mão, com a data "
                                f"{dia_br(x['data'])}. Se emprestou ou mudou de corretora, {NAO_FACA_NADA}."})
            elif _a_mao(con, ticker, "compra", x["data"], q):       # a pessoa respondeu: foi compra
                ops.append(x)
            else:
                ativos = [f for f in fora if not _ja_perguntou(f, dia)]
                volta, por = _que_voltaram(fora, ativos, q), f" a {brl(x['preco'])}" if x["preco"] else ""
                if volta and all(f["certo"] and f in ativos for f in volta):
                    rel["voltaram"].append(f"{quantidade_br(q)} {ticker}{por}, em {dia_br(dia)}. Se era compra, a data dela é "
                                           f"{dia_br(x['data'])}.")
                    devolucoes.append(x)
                    motivo = None
                else:
                    motivo = _por_que_nao_e_compra(x, volta, ativos, talvez, saidas, perto(dia) or (not ja_saiu and any(
                        s <= dia for s in sinais[ticker])) or (not ja_saiu and sinais[ticker] and any(s["quantidade"] == q for s in saidas)))
                if volta:
                    partes = []
                elif ativos and q < sum(f["quantidade"] for f in ativos):
                    partes.append(q)
                    if volta := _que_voltaram(ativos, ativos, sum(partes)):     # em partes, voltou tudo
                        partes, talvez = [], talvez + [f["quantidade"] for f in volta]
                elif ativos:                    # maior: pergunta uma vez. O que já está no site não vira pergunta
                    if not _no_site(con, ticker, "compra", x["data"], q):
                        for f in ativos:
                            f["perguntado"] = dia
                        con.executemany("UPDATE inv_emprestimos SET perguntado_em = ? WHERE id = ?", [(dia, f["id"]) for f in ativos])
                elif q in talvez:
                    talvez.remove(q)
                fora = [f for f in fora if f not in volta]
                con.executemany("UPDATE inv_emprestimos SET devolvido_em = ? WHERE id = ?", [(dia, f["id"]) for f in volta])
                if motivo is None:
                    continue
                ops.append({**x, "suspeita": f"Entraram {quantidade_br(q)}{por} em {dia_br(dia)}. {motivo} "
                            "Não gravei.", "fazer": f"Veja na corretora. Se foi compra, lance à mão com a data {dia_br(x['data'])}. Se foi "
                            f"devolução, {NAO_FACA_NADA}."} if motivo else x)
    return ops, devolucoes


def _ja_perguntou(f: dict, dia: str) -> bool:
    """Uma entrada maior, de um dia anterior, já virou dúvida: ela pode ter sido a volta. As do mesmo dia ainda perguntam."""
    return bool(f["perguntado"]) and f["perguntado"] < dia


def _que_voltaram(fora: list[dict], ativos: list[dict], q: float) -> list[dict]:
    """As saídas que uma entrada de `q` fecha: uma do mesmo tamanho, ou todas as ativas juntas."""
    iguais = sorted((f for f in fora if abs(f["quantidade"] - q) < 1e-6), key=lambda f: (f not in ativos, not f["certo"]))
    if iguais:
        return iguais[:1]
    return list(ativos) if ativos and abs(sum(f["quantidade"] for f in ativos) - q) < 1e-6 else []


def _no_site(con, ticker: str, operacao: str, dia: str, q: float) -> list:
    return [r for r in con.execute("SELECT data, origem FROM inv_operacoes WHERE ticker = ? AND operacao = ? AND quantidade = ?",
                                   (ticker, operacao, q)) if vizinhos(r["data"], dia)]


def _a_mao(con, ticker: str, operacao: str, dia: str, q: float) -> bool:
    """A pessoa lançou essa operação: a palavra dela vale mais do que a suspeita de empréstimo."""
    return any(r["origem"] not in ("b3", "planilha") for r in _no_site(con, ticker, operacao, dia, q))


def _por_que_nao_e_compra(x: dict, volta: list[dict], fora: list[dict], talvez: list[float], saidas: list[dict], sinal: bool) -> str:
    """Vazio se é compra."""
    if volta:
        return f"Pode ser a volta das ações que saíram sem preço em {dia_br(volta[0]['dia'])} (emprestadas), e não uma compra."
    if fora:
        total, desde = sum(f["quantidade"] for f in fora), dia_br(fora[0]["dia"])
        if total > x["quantidade"]:
            return f"Pode ser a volta de uma parte das ações emprestadas em {desde}, e não uma compra."
        return (f"As {quantidade_br(total)} que saíram sem preço em {desde} (emprestadas) ainda não tinham voltado. Pode ser a volta delas, "
                "com mais cotas por causa de um desdobramento ou bonificação, e não uma compra.")
    if x["quantidade"] in talvez:
        return "Ações emprestadas podem ter voltado em partes antes, ou de uma vez agora."
    if sinal or any(s["liquidacao"] == x["liquidacao"] and s["quantidade"] == x["quantidade"] for s in saidas):
        return "Pode ser a volta de ações emprestadas antes do começo deste arquivo, e não uma compra."
    return "" if x["preco"] else "Elas vieram sem preço."


def _anotar_saida(con, ticker: str, dia: str, q: float, ordem: int, certo: bool) -> dict:
    """`certo` vale para sempre: outro arquivo pode cortar a linha do empréstimo."""
    chave = (ticker, dia, q, ordem)
    con.execute("INSERT OR IGNORE INTO inv_emprestimos (ticker, data, quantidade, ordem) VALUES (?, ?, ?, ?)", chave)
    r = con.execute("SELECT * FROM inv_emprestimos WHERE ticker = ? AND data = ? AND quantidade = ? AND ordem = ?", chave).fetchone()
    if certo and not r["certo"]:
        con.execute("UPDATE inv_emprestimos SET certo = 1 WHERE id = ?", (r["id"],))
    return {"id": r["id"], "dia": dia, "quantidade": q, "certo": bool(certo or r["certo"]), "perguntado": r["perguntado_em"]}


def _devolucao_que_virou_compra(con, inicio: str, fim: str, rel) -> None:
    """O arquivo da volta foi enviado antes do da ida: sozinha, a volta é igual a uma compra."""
    for e in con.execute("SELECT * FROM inv_emprestimos WHERE devolvido_em IS NULL AND data BETWEEN ? AND ?", (inicio, fim)).fetchall():
        compra = con.execute("SELECT * FROM inv_operacoes WHERE ticker = ? AND operacao = 'compra' AND origem = 'b3' AND quantidade = ? "
                             "AND data > ? ORDER BY data LIMIT 1", (e["ticker"], e["quantidade"], dia_do_negocio(fim))).fetchone()
        if compra:
            avisar_devolucao(rel, e["ticker"], compra["data"], [compra])


# ---------------------------------------------------------------- o arquivo
def _reconhecer(linhas) -> tuple | None:
    """(função que lê a aba, linha do cabeçalho, colunas)."""
    for obrigatorias, ler in ((CABECALHO_NEGOCIACAO, _negociacao), (CABECALHO_MOVIMENTACAO, _movimentacao)):
        i, mapa = achar_cabecalho(linhas, obrigatorias)
        if i is not None:
            return ler, i, mapa
    return None


def reconhece(abas) -> str:
    """O nome do arquivo da B3, ou vazio."""
    achadas = {r[0] for _, linhas in abas if (r := _reconhecer(linhas))}
    return " e ".join(nome for ler, nome in ((_movimentacao, "Movimentação"), (_negociacao, "Negociação")) if ler in achadas)


def importar_b3(con, caminho: Path | str) -> dict:
    banco.criar_tabelas(con)
    rel = {**relatorio(), "abas": [], "linhas_ignoradas": Counter(), "emprestimos": [], "voltaram": []}
    try:
        abas = ler_abas(caminho)
    except ErroArquivo as e:
        rel["erros"].append(str(e))
        return rel
    achadas = [(titulo, linhas, r) for titulo, linhas in abas if (r := _reconhecer(linhas))]
    # a Negociação vem antes: tem o dia certo e cada negócio separado
    with transacao(con):
        for titulo, linhas, (ler, i, mapa) in sorted(achadas, key=lambda a: a[2][0] is not _negociacao):
            rel["abas"].append(titulo)
            ler(con, linhas, i, mapa, rel)
    if not rel["abas"]:
        rel["erros"].append("Não reconheci o arquivo: esperava o Excel de Negociação ou de Movimentação da Área do Investidor da B3.")
    rel["linhas_ignoradas"] = dict(rel["linhas_ignoradas"])
    return rel
