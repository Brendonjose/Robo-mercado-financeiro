"""Comandos do Telegram de finanças pessoais e dívidas.

/gasto 50 mercado nubank   despesa (valor, descrição/categoria, conta opcional pelo nome)
/receita 3000 salario itau receita
/saldo                     saldo por conta e resumo do mês
/dividas                   contas do mês (parcelas, fixas e faturas) e total devido
/pagar 3                   paga a próxima parcela da dívida 3
/quitar consignado         quanto custa quitar hoje e quanto economiza (só consulta)
/desfazer 12               apaga o lançamento 12 (se for um pagamento, desfaz ele inteiro)

Cada função texto_* recebe a lista de palavras e devolve o texto da resposta;
o banco é aberto na hora (caminho padrão, ou `caminho` nos testes).
"""
from __future__ import annotations

import re

from cerebro.financas import apagar, banco, dividas, quitacao, resumo
from comum.dinheiro import ValorAlto, brl, centavos, limitar

AJUDA_GASTO = "Use assim: /gasto 50 mercado nubank  (valor, o que foi, conta opcional)"
AJUDA_RECEITA = "Use assim: /receita 3000 salario itau  (valor, o que foi, conta opcional)"


def _d(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}"


def _separar(con, palavras: list[str]) -> tuple[dict | None, list[str]]:
    """Tira das palavras o nome de uma conta (aceita nomes de duas palavras: 'mercado pago')."""
    nomes = {banco.normalizar(c["nome"]): c for c in banco.contas(con)}
    norm = [banco.normalizar(p) for p in palavras]
    for tam in (2, 1):                        # nome composto primeiro
        for i in range(len(norm) - tam, -1, -1):   # do fim para o começo: a conta costuma vir no fim
            trecho = " ".join(norm[i:i + tam])
            c = nomes.get(trecho)
            if c is None and tam == 1 and len(trecho) >= 4:      # 'brades' -> Bradesco
                c = next((v for k, v in nomes.items() if " " not in k and k.startswith(trecho)), None)
            if c is not None:
                return c, palavras[:i] + palavras[i + tam:]
    return None, palavras


def _lancar(palavras: list[str], tipo: str, caminho=None) -> str:
    ajuda = AJUDA_GASTO if tipo == "despesa" else AJUDA_RECEITA
    if not palavras:
        return ajuda
    try:
        valor = limitar(centavos(palavras[0]))
    except ValorAlto as e:
        return f"{e}\n{ajuda}"
    except ValueError:
        return f"Não entendi o valor \"{palavras[0]}\".\n{ajuda}"
    if valor <= 0:
        return f"O valor precisa ser maior que zero.\n{ajuda}"
    with banco.sessao(caminho) as con:
        conta, resto = _separar(con, palavras[1:])
        if conta is None:
            conta = banco.conta_padrao(con)
        descricao = " ".join(resto).strip()
        categoria = banco.categorizar(con, descricao, tipo) if descricao else "Outros"
        descricao = descricao[:1].upper() + descricao[1:] if descricao else categoria
        lid = banco.lancar(con, banco.hoje().isoformat(), descricao, valor, tipo, conta["id"],
                           categoria=categoria, origem="telegram")
        l = banco.lancamento(con, lid)
    nome = "Gasto" if tipo == "despesa" else "Receita"
    return (f"{nome} #{lid} gravado: {brl(valor)}\n"
            f"{l['descricao']} · {l['categoria']} · {l['conta']} · {_d(l['data'])}\n"
            f"Errou? /desfazer {lid}")


def texto_gasto(palavras: list[str], caminho=None) -> str:
    return _lancar(palavras, "despesa", caminho)


def texto_receita(palavras: list[str], caminho=None) -> str:
    return _lancar(palavras, "receita", caminho)


def texto_saldo(palavras: list[str] | None = None, caminho=None) -> str:
    with banco.sessao(caminho) as con:
        cs = banco.contas(con)
        t = banco.totais_mes(con, banco.mes_atual())
        total = resumo.saldo_contas(con)
    linhas = ["Saldo das contas"]
    linhas += [f"{c['nome']}: {brl(c['saldo'])}" for c in cs if c["tipo"] != "cartao"]
    linhas.append(f"Total: {brl(total)}")
    cartoes = [f"{c['nome']}: {brl(c['saldo'])}" for c in cs if c["tipo"] == "cartao"]
    if cartoes:
        linhas += ["", "Cartões (fora do total)", *cartoes]
    linhas += ["", f"Mês {banco.mes_atual()[5:7]}/{banco.mes_atual()[:4]}",
               f"Receitas: {brl(t['receitas'])}", f"Despesas: {brl(t['despesas'])}",
               f"Sobra: {brl(t['sobra'], sinal=True)}"]
    return "\n".join(linhas)


def _linha_item(i: dict, atrasada_de_outro_mes: bool = False) -> str:
    nome = f"#{i['ref_id']} {i['descricao']}" if i["origem"] == "parcela" else i["descricao"]
    vence = f"venceu {_d(i['vencimento'])}/{i['vencimento'][:4]}" if atrasada_de_outro_mes else \
        "mês pago" if i["situacao"] == "paga" else \
        f"vence {_d(i['vencimento'])}" + (", atrasada" if i["situacao"] == "atrasada" else "")
    return f"{nome} ({i['detalhe']}): {brl(i['falta'] or i['valor'])} · {vence}"


def texto_dividas(palavras: list[str] | None = None, caminho=None) -> str:
    """Os mesmos números da tela "A pagar" do site. Os totais vêm primeiro."""
    mes = banco.mes_atual()
    with banco.sessao(caminho) as con:
        r, total = apagar.mes_e_divida(con, mes)
        abertas = dividas.listar(con, incluir_quitadas=False)
        contas = {c["id"]: c for c in banco.contas(con, so_ativas=False)}
    if not (r["itens"] or r["atrasadas"] or abertas or total["total"]):
        return "Nenhuma dívida em aberto e nenhuma conta a pagar neste mês."
    linhas = [f"A pagar em {mes[5:7]}/{mes[:4]}: {brl(r['falta'])}",
              f"Total do mês: {brl(r['total'])} · já pago: {brl(r['pago'])}",
              f"Total restante: {brl(total['total'])} "
              f"(parcelas {brl(total['parcelas'])}, cartões {brl(total['cartoes'])})",
              "Pagar uma parcela: /pagar <número>"]
    if r["atrasadas"]:
        linhas += ["", "Atrasadas de meses anteriores"] + [_linha_item(i, True) for i in r["atrasadas"]]
    if r["itens"]:
        linhas += ["", "Neste mês"] + [_linha_item(i) for i in r["itens"]]
    if abertas:
        linhas += ["", "Dívidas em aberto"]
        linhas += [f"#{d['id']} {d['descricao']}: faltam {d['restantes']} de {d['qtd_parcelas']}, "
                   f"{brl(d['total_restante'])}"
                   + (f" · na fatura do {banco.cartao_por_extenso(d['conta'])}" if apagar.tem_fatura(contas.get(d["conta_id"]), d["proxima_mes"]) else "") for d in abertas]
    return "\n".join(linhas)


def _numero(palavras: list[str]) -> int | None:
    """'#12' -> 12; None se não é um número que caiba no banco."""
    t = palavras[0].lstrip("#") if palavras else ""
    return int(t) if re.fullmatch(r"[0-9]{1,18}", t) else None


def texto_pagar(palavras: list[str], caminho=None) -> str:
    numero = _numero(palavras)
    if numero is None:
        return "Use assim: /pagar 3  (o número aparece em /dividas)"
    with banco.sessao(caminho) as con:
        try:
            lid, d = dividas.pagar(con, numero)
        except ValueError as e:
            return str(e)
        l = banco.lancamento(con, lid)
    fim = "Dívida quitada!" if d["restantes"] == 0 else \
        f"Faltam {d['restantes']} parcelas ({brl(d['total_restante'])}), termina em {d['mes_final'][5:7]}/{d['mes_final'][:4]}."
    return (f"Parcela paga, lançamento #{lid}: {brl(l['valor'])} na conta {l['conta']}.\n"
            f"{l['descricao']}\n{fim}\nErrou? /desfazer {lid}")


def _simulada(d: dict, s: dict | None) -> str:
    nome = f"#{d['id']} {d['descricao']}"
    if not s:
        return f"{nome}: ainda sem os juros. Abra a dívida no site e informe para ver quanto custa quitar."
    if not s["economia"]:
        return f"{nome}: quitar hoje não economiza nada, custa os mesmos {brl(s['valor'])} que faltam."
    vencidas = "\nTem parcela vencida: aqui ela vale o valor cheio, sem a multa." if s["vencidas"] else ""
    return f"{nome}\nQuitar hoje: cerca de {brl(s['valor'])}\nVocê economiza {brl(s['economia'])}{vencidas}"


def texto_quitar(palavras: list[str] | None = None, caminho=None) -> str:
    """Só consulta. Sem nada, todas as dívidas em aberto; com o número ou parte do nome, só ela."""
    numero, nome = _numero(palavras or []), " ".join(palavras or [])
    with banco.sessao(caminho) as con:
        todas = quitacao.simular_todas(con)
    if not todas:
        return "Nenhuma dívida em aberto."
    partes = banco.normalizar(nome).split()

    def combina(descricao: str) -> bool:
        if partes:
            return all(p in banco.normalizar(descricao) for p in partes)
        return nome in descricao                        # só desenho (emoji) some no `normalizar`
    achadas = [x for x in todas if x[0]["id"] == numero] or [x for x in todas if combina(x[0]["descricao"])]
    if not achadas:
        return f"Não achei dívida em aberto com \"{nome}\".\nMande /quitar sozinho para ver todas."
    linhas = [_simulada(d, s) for d, s in achadas]
    if any(s for _, s in achadas):
        linhas.insert(0, "Estimativa para hoje. Confirme o valor com o banco antes de pagar.")
    return "\n\n".join(linhas)


def texto_desfazer(palavras: list[str], caminho=None) -> str:
    numero = _numero(palavras)
    if numero is None:
        return "Use assim: /desfazer 12  (o número vem na confirmação do lançamento)"
    try:
        with banco.sessao(caminho) as con:
            l = banco.excluir(con, numero)
    except ValueError as e:
        return f"Não apaguei #{numero}. {e}"
    if not l:
        return f"Lançamento #{numero} não existe."
    fim = "\nFazia parte de um pagamento da fatura: confira em /dividas." if l["pagamento"] == "fatura" else \
        "\nEra a quitação de uma dívida: as parcelas voltaram para A pagar." if l["pagamento"] == "quitacao" else ""
    return f"Apagado #{l['id']}: {brl(l['valor'])} · {l['descricao']} · {l['conta']}.{fim}"


def registrar(app, protegido) -> None:
    from telegram.ext import CommandHandler
    app.add_handler(CommandHandler("gasto", protegido(texto_gasto, com_args=True)))
    app.add_handler(CommandHandler("receita", protegido(texto_receita, com_args=True)))
    app.add_handler(CommandHandler("saldo", protegido(texto_saldo, com_args=True)))
    app.add_handler(CommandHandler("dividas", protegido(texto_dividas, com_args=True)))
    app.add_handler(CommandHandler("pagar", protegido(texto_pagar, com_args=True)))
    app.add_handler(CommandHandler("quitar", protegido(texto_quitar, com_args=True)))
    app.add_handler(CommandHandler("desfazer", protegido(texto_desfazer, com_args=True)))
