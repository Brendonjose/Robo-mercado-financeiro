"""Comandos do Telegram da carteira de longo prazo.

/compra BBAS3 10 25,50 [xp]      /venda BBAS3 5 30 [xp]
/provento BBAS3 12,34 [dividendo|jcp|rendimento] [xp]
/carteira    /proventos    /desfazerinv <nº>

Cada função recebe a lista de palavras depois do comando e devolve o texto da resposta.
O banco é aberto na hora (lê pessoal_db.CAMINHO_PADRAO na chamada).

Se a corretora informada for uma conta do tipo carteira (Rico, XP), o dinheiro sai ou entra nela.
"""
from __future__ import annotations

from contextlib import closing

from cerebro.financas import banco as fin
from cerebro.investimentos import banco, carteira, desdobramentos
from comum import pessoal_db
from comum.dinheiro import brl, centavos, quantidade, quantidade_br

AJUDA_OPERACAO = "Use: /{cmd} BBAS3 10 25,50 [corretora]"
AJUDA_PROVENTO = "Use: /provento BBAS3 12,34 [dividendo|jcp|rendimento] [corretora]"


def _con():
    con = pessoal_db.conectar()
    banco.criar_tabelas(con)
    return closing(con)


def _frase(e: ValueError) -> str:
    return f"{str(e).rstrip('.')[:1].upper()}{str(e).rstrip('.')[1:]}."


def _linha_quantidade(con, ticker: str | None = None, compra: int | None = None) -> str:
    """O que pode estar errado na quantidade: um evento em aberto, ou a compra recém-lançada parecer as cotas de um já lançado."""
    frases = [desdobramentos.compras_parecidas(a) for a in carteira.automaticos(con, ticker)
              if compra and any(o["id"] == compra for o in a["parecidas"])] or [desdobramentos.em_aberto(con, ticker)]
    return "".join(f"\n⚠️ {f}" for f in frases if f)


def _separar_ativo(con, args: list[str]) -> list[str]:
    """Junta as palavras do nome quando ele é de um ativo cadastrado: TESOURO IPCA 2035 5,00."""
    cadastrados = {r["ticker"].upper() for r in con.execute("SELECT ticker FROM inv_ativos")}
    for n in range(len(args) - 1, 1, -1):
        nome = " ".join(args[:n]).upper()
        if nome in cadastrados:
            return [nome, *args[n:]]
    return args


def _conta_corretora(con, corretora: str | None) -> int | None:
    """Conta do tipo carteira com o nome da corretora ('Rico' acha 'Rico' ou 'Rico Investimentos').
    Na dúvida (nenhuma ou mais de uma), None: não mexe em saldo."""
    alvo = fin.normalizar(corretora or "")
    if not alvo:
        return None
    fin.criar_tabelas(con)
    contas = [(fin.normalizar(c["nome"]), c["id"]) for c in fin.contas(con) if c["tipo"] == "carteira"]
    iguais = [i for nome, i in contas if nome == alvo] or [i for nome, i in contas if nome.startswith(alvo + " ")]
    return iguais[0] if len(iguais) == 1 else None


def _linha_saldo(con, conta_id: int | None) -> str:
    c = next((c for c in fin.contas(con) if c["id"] == conta_id), None) if conta_id else None
    return f"\nSaldo em {c['nome']}: {brl(c['saldo'])}" if c else ""


def _operacao(args: list[str], operacao: str) -> str:
    cmd = operacao
    with _con() as con:
        args = _separar_ativo(con, args)
        if len(args) < 3:
            return AJUDA_OPERACAO.format(cmd=cmd)
        try:
            ticker, q, preco = args[0], quantidade(args[1]), centavos(args[2])
        except ValueError as e:
            return f"{_frase(e)} {AJUDA_OPERACAO.format(cmd=cmd)}"
        corretora = banco.normalizar_corretora(" ".join(args[3:])) if len(args) > 3 else None
        conta_id = _conta_corretora(con, corretora)
        try:
            id_ = banco.registrar_operacao(con, banco.agora()[:10], ticker, operacao, q, preco,
                                           corretora=corretora, origem="telegram", conta_id=conta_id)
        except ValueError as e:
            return f"Não gravei: {str(e).rstrip('.')}."
        t = banco.codigo_do_ativo(con, ticker)
        desdobramentos.rever(con, t, espera=0)
        saldo = _linha_saldo(con, conta_id)
        pos = {p.ticker: p for p in carteira.calcular(con, incluir_zeradas=True)}
        em_duvida = _linha_quantidade(con, t, id_)
    p = pos.get(t)
    linha_pos = ""
    if p is not None:
        linha_pos = (f"\nPosição: {quantidade_br(p.quantidade)} cotas, PM {brl(round(p.preco_medio))}"
                     if p.quantidade > 0 else "\nPosição zerada.")
        if operacao == "venda":
            linha_pos += f"\nLucro realizado no ativo: {brl(p.lucro_realizado, sinal=True)}"
    return (f"✅ {operacao.capitalize()} nº {id_}: {quantidade_br(q)} {t} a {brl(preco)} = {brl(round(q * preco))}"
            f"{' (' + corretora + ')' if corretora else ''}{linha_pos}{em_duvida}{saldo}\nPara apagar: /desfazerinv {id_}")


def texto_compra(args: list[str]) -> str:
    return _operacao(args, "compra")


def texto_venda(args: list[str]) -> str:
    return _operacao(args, "venda")


def texto_provento(args: list[str]) -> str:
    with _con() as con:
        args = _separar_ativo(con, args)
        if len(args) < 2:
            return AJUDA_PROVENTO
        try:
            valor = centavos(args[1])
        except ValueError as e:
            return f"{_frase(e)} {AJUDA_PROVENTO}"
        ticker = banco.codigo_do_ativo(con, args[0])
        tipo = "Rendimento" if ticker.endswith("11") else "Dividendo"
        resto = args[2:]

        def corretora_conhecida(palavras: list[str]) -> str | None:
            c = banco.normalizar_corretora(" ".join(palavras))
            return c if c in banco.CORRETORAS or _conta_corretora(con, c) else None

        corretora = corretora_conhecida(resto)
        if resto and not corretora:         # a primeira palavra é o tipo; o resto, a corretora
            tipo = banco.normalizar_tipo_provento(resto[0])
            corretora = corretora_conhecida(resto[1:])
        conta_id = _conta_corretora(con, corretora)
        try:
            id_ = banco.registrar_provento(con, banco.agora()[:10], ticker, tipo, valor,
                                           corretora=corretora, origem="telegram", conta_id=conta_id)
        except ValueError as e:
            return f"Não gravei: {str(e).rstrip('.')}."
        saldo = _linha_saldo(con, conta_id)
        mes = carteira.proventos_do_mes(con)
    return (f"✅ Provento nº {id_}: {tipo} de {ticker}, {brl(valor)}.\nNo mês: {brl(mes)}{saldo}"
            f"\nPara apagar: /desfazerinv p{id_}")


def texto_carteira(args: list[str] | None = None) -> str:
    with _con() as con:
        pos = carteira.calcular(con)
        p12, em_duvida = carteira.proventos_12m(con), _linha_quantidade(con)
    if not pos:
        return "Carteira vazia. Lance com /compra BBAS3 10 25,50 ou importe a planilha no site."
    tot = carteira.totais(pos)
    linhas = ["📈 Carteira de longo prazo"]
    for p in pos[:10]:
        pct = 100 * p.valor_atual / (tot["valor_atual"] or 1)
        res = f" {p.resultado_pct:+.1f}%".replace(".", ",") if p.resultado_pct is not None and p.cotacao else ""
        linhas.append(f"{p.ticker}: {brl(p.valor_atual)} ({pct:.0f}%){res}")
    if len(pos) > 10:
        linhas.append(f"... e mais {len(pos) - 10} ativos")
    pct_tot = f" ({tot['resultado_pct']:+.1f}%)".replace(".", ",") if tot["resultado_pct"] is not None else ""
    linhas += ["", f"Total: {brl(tot['valor_atual'])}", f"Investido: {brl(tot['investido'])}",
               f"Resultado: {brl(tot['resultado'], sinal=True)}{pct_tot}", f"Proventos 12m: {brl(p12)}"]
    datas = sorted(p.data_cotacao for p in pos if p.data_cotacao)
    if datas:
        linhas.append(f"Cotação mais antiga: {datas[0][8:10]}/{datas[0][5:7]}")
    return "\n".join(linhas) + em_duvida


def texto_proventos(args: list[str] | None = None) -> str:
    with _con() as con:
        mes = carteira.proventos_do_mes(con)
        meses = carteira.proventos_por_mes(con, 12)
        p12 = carteira.proventos_12m(con)
    nomes = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
    linhas = [f"💰 Proventos do mês: {brl(mes)}", f"Últimos 12 meses: {brl(p12)}", ""]
    for m in meses:
        if m["valor"]:
            linhas.append(f"{nomes[int(m['mes'][5:7]) - 1]}/{m['mes'][2:4]}: {brl(m['valor'])}")
    return "\n".join(linhas)


def texto_desfazer(args: list[str]) -> str:
    """/desfazerinv 12 apaga a operação 12; /desfazerinv p7 apaga o provento 7."""
    if not args:
        return "Use: /desfazerinv <nº da operação> (ou p<nº> para provento)"
    alvo = args[0].strip().lower().lstrip("#")
    provento = alvo.startswith("p")
    alvo = alvo[1:] if provento else alvo
    if not alvo.isdigit():
        return "Número inválido. Use: /desfazerinv 12 (operação) ou /desfazerinv p7 (provento)"
    try:
        with _con() as con:
            r = None if provento else con.execute("SELECT ticker FROM inv_operacoes WHERE id = ?", (int(alvo),)).fetchone()
            ok = (banco.apagar_provento if provento else banco.apagar_operacao)(con, int(alvo))
            if r is not None:
                desdobramentos.rever(con, r["ticker"], espera=0)
            em_duvida = _linha_quantidade(con, r["ticker"]) if r is not None else ""
    except ValueError as e:
        return str(e)
    nome = "Provento" if provento else "Operação"
    return f"🗑️ {nome} nº {alvo} apagado(a).{em_duvida}" if ok else f"{nome} nº {alvo} não existe."


def registrar(app, protegido) -> None:
    from telegram.ext import CommandHandler

    app.add_handler(CommandHandler("compra", protegido(texto_compra, com_args=True)))
    app.add_handler(CommandHandler("venda", protegido(texto_venda, com_args=True)))
    app.add_handler(CommandHandler("provento", protegido(texto_provento, com_args=True)))
    app.add_handler(CommandHandler("carteira", protegido(texto_carteira, com_args=True)))
    app.add_handler(CommandHandler("proventos", protegido(texto_proventos, com_args=True)))
    app.add_handler(CommandHandler("desfazerinv", protegido(texto_desfazer, com_args=True)))
