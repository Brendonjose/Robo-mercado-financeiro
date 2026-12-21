"""Comandos do Telegram de finanças pessoais e dívidas.

/gasto 50 mercado nubank   despesa (valor, descrição/categoria, conta opcional pelo nome)
/receita 3000 salario itau receita
/saldo                     saldo por conta e resumo do mês
/dividas                   o que vence no mês e total restante
/pagar 3                   paga a próxima parcela da dívida 3
/desfazer 12               apaga o lançamento 12

Cada função texto_* recebe a lista de palavras e devolve o texto da resposta;
o banco é aberto na hora (caminho padrão, ou `caminho` nos testes).
"""
from __future__ import annotations

from cerebro.financas import banco, dividas
from comum.dinheiro import brl, centavos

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
        valor = centavos(palavras[0])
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
    linhas = ["Saldo das contas"]
    linhas += [f"{c['nome']}: {brl(c['saldo'])}" for c in cs]
    linhas.append(f"Total: {brl(sum(c['saldo'] for c in cs))}")
    linhas += ["", f"Mês {banco.mes_atual()[5:7]}/{banco.mes_atual()[:4]}",
               f"Receitas: {brl(t['receitas'])}", f"Despesas: {brl(t['despesas'])}",
               f"Sobra: {brl(t['sobra'], sinal=True)}"]
    return "\n".join(linhas)


def texto_dividas(palavras: list[str] | None = None, caminho=None) -> str:
    with banco.sessao(caminho) as con:
        abertas = dividas.listar(con, incluir_quitadas=False)
    if not abertas:
        return "Nenhuma dívida em aberto."
    linhas = ["Dívidas em aberto"]
    for d in abertas:
        situacao = {"PAGAR": f"vence {_d(d['proximo_vencimento'])}",
                    "ATRASADA": f"ATRASADA desde {_d(d['proximo_vencimento'])}",
                    "PAGO": "mês pago"}[d["status"]]
        linhas.append(f"#{d['id']} {d['descricao']}: {brl(d['valor_parcela'])} "
                      f"({d['pagas']}/{d['qtd_parcelas']}) · {situacao}")
    falta_mes = sum(d["valor_parcela"] for d in abertas if d["status"] in ("PAGAR", "ATRASADA"))
    linhas += ["", f"A pagar este mês: {brl(falta_mes)}",
               f"Total restante: {brl(sum(d['total_restante'] for d in abertas))}",
               "Pagar uma parcela: /pagar <número>"]
    return "\n".join(linhas)


def texto_pagar(palavras: list[str], caminho=None) -> str:
    if not palavras or not palavras[0].lstrip("#").isdigit():
        return "Use assim: /pagar 3  (o número aparece em /dividas)"
    with banco.sessao(caminho) as con:
        try:
            lid, d = dividas.pagar(con, int(palavras[0].lstrip("#")))
        except ValueError as e:
            return str(e)
        l = banco.lancamento(con, lid)
    fim = "Dívida quitada!" if d["restantes"] == 0 else \
        f"Faltam {d['restantes']} parcelas ({brl(d['total_restante'])}), termina em {d['mes_final'][5:7]}/{d['mes_final'][:4]}."
    return (f"Parcela paga, lançamento #{lid}: {brl(l['valor'])} na conta {l['conta']}.\n"
            f"{l['descricao']}\n{fim}\nErrou? /desfazer {lid}")


def texto_desfazer(palavras: list[str], caminho=None) -> str:
    if not palavras or not palavras[0].lstrip("#").isdigit():
        return "Use assim: /desfazer 12  (o número vem na confirmação do lançamento)"
    with banco.sessao(caminho) as con:
        l = banco.excluir(con, int(palavras[0].lstrip("#")))
    if not l:
        return f"Lançamento #{palavras[0].lstrip('#')} não existe."
    return f"Apagado #{l['id']}: {brl(l['valor'])} · {l['descricao']} · {l['conta']}."


def registrar(app, protegido) -> None:
    from telegram.ext import CommandHandler
    app.add_handler(CommandHandler("gasto", protegido(texto_gasto, com_args=True)))
    app.add_handler(CommandHandler("receita", protegido(texto_receita, com_args=True)))
    app.add_handler(CommandHandler("saldo", protegido(texto_saldo, com_args=True)))
    app.add_handler(CommandHandler("dividas", protegido(texto_dividas, com_args=True)))
    app.add_handler(CommandHandler("pagar", protegido(texto_pagar, com_args=True)))
    app.add_handler(CommandHandler("desfazer", protegido(texto_desfazer, com_args=True)))
