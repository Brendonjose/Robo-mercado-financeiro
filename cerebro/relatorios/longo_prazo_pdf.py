"""PDF do relatório do mês de longo prazo (A4), com o desenho do relatório pessoal.

Só mostra o que `ciclo.montar_relatorio` já calculou: nenhuma conta aqui.
"""

from __future__ import annotations

from cerebro.longo_prazo import textos
from cerebro.longo_prazo.analise import NOME_NIVEL
from cerebro.longo_prazo.selo import _curto, _pct
from cerebro.relatorios.pessoal_pdf import (APOIO, AZUL, AZUL_APOIO, AZUL_LINHA, BRANCO, FUNDO, GANHO, LARGURA, MARGEM,
                                            PERDA, TEXTO, UTIL, _Pdf, _rgb)
from comum.datas import data_br, mes_e_ano
from comum.dinheiro import brl

CORES_SELO = {"aprovada": GANHO, "quase": _rgb("#9A6A00"), "atencao": _rgb("#B85300"), "fora": PERDA, "sem_dados": APOIO}
CAPA = 104                      # altura da parte azul, em mm
FEITO_POR_IA = "Texto escrito por IA"


def _secao(pdf: _Pdf, titulo: str, explica: str = "", junto: float = 24) -> None:
    """Como `_Pdf.secao`, mas o primeiro assunto continua na capa."""
    if pdf.get_y() > 25:
        pdf.set_y(pdf.get_y() + 7)
        pdf.garantir(12 + (7 if explica else 0) + junto)
    pdf.start_section(titulo)
    pdf.escrever(MARGEM, pdf.get_y(), titulo, 17, "B")
    pdf.set_y(pdf.get_y() + 9)
    if explica:
        pdf.paragrafo(explica)


def _texto_da_ia(pdf: _Pdf, texto: str) -> None:
    pdf.garantir(18)
    pdf.escrever(MARGEM, pdf.get_y() + 1, FEITO_POR_IA, 9, "B", AZUL)
    pdf.set_y(pdf.get_y() + 6)
    pdf.paragrafo(texto)


def _capa(pdf: _Pdf, rel: dict) -> None:
    pdf.add_page()
    pdf.set_fill_color(*AZUL)
    pdf.rect(0, 0, LARGURA, CAPA, "F")
    pdf.escrever(MARGEM, 13, "Meu patrimônio", 12, "B", BRANCO)
    pdf.escrever(MARGEM, 13, f"Feito em {data_br(rel['feito_em'])}", 10, cor=AZUL_APOIO, direita=UTIL)
    pdf.escrever(MARGEM, 27, f"Longo prazo, {mes_e_ano(rel['mes'])}", 24, "B", BRANCO)
    if rel["compras"]:
        pdf.escrever(MARGEM, 43, "Compras sugeridas", 14, cor=AZUL_APOIO)
        pdf.dinheiro(MARGEM, 50, sum(c["total"] for c in rel["compras"]), 40, UTIL)
        pdf.escrever(MARGEM, 67, f"De {brl(rel['objetivo']['valor'])} para investir no mês", 11, cor=AZUL_APOIO)
    else:
        pdf.escrever(MARGEM, 43, "Este mês, espere", 28, "B", BRANCO)
        tamanho, passo = (12, 5.8) if len(pdf.quebrar(rel["espere"], UTIL, 12)) <= 3 else (10, 4.6)
        for n, linha in enumerate(pdf.quebrar(rel["espere"], UTIL, tamanho, maximo=4)):
            pdf.escrever(MARGEM, 56 + passo * n, linha, tamanho, cor=AZUL_APOIO, limpo=True)
    pdf.risco(76, AZUL_LINHA, .25)
    metas = textos.linhas_das_metas(rel["medidas"], rel["metas"])
    quadros = [*((nome, atual, f"Meta: {meta}") for nome, atual, meta in metas),
               ("Cabem no pedido", str(rel["total"]),
                f"Selos de {data_br(rel['data_selos'])}" if rel["data_selos"] else "Ainda sem selos")]
    for x, (nome, valor, nota) in zip((MARGEM, MARGEM + 58, MARGEM + 131), quadros):
        pdf.escrever(x, 81, nome, 10.5, cor=AZUL_APOIO)
        pdf.escrever(x, 87.5, valor, 14, "B", BRANCO)
        pdf.escrever(x, 95, nota, 9.5, cor=AZUL_APOIO)
    pdf.set_y(CAPA + 9)


def _pedido(pdf: _Pdf, rel: dict) -> None:
    o = rel["objetivo"]
    _secao(pdf, "O seu pedido", textos.origem_do_pedido(o))
    pdf.tabela([("O quê", 60, False), ("Resposta", 120, False)],
               [[campo, {"t": resposta[:1].upper() + resposta[1:], "b": True}] for campo, resposta in textos.linhas_do_pedido(o)])
    pdf.paragrafo(rel["dentro_da_meta"])


def _compras(pdf: _Pdf, rel: dict) -> None:
    if not rel["compras"]:
        return
    ia = rel.get("textos_ia") or {}
    _secao(pdf, "Sugestão de compra", junto=40)
    pdf.tabela([("Ativo", 76, False), ("Cotas", 20, True), ("Preço", 46, True), ("Total", 38, True)],
               [[{"t": c["ticker"], "sub": c["nome"], "b": True}, str(c["cotas"]),
                 {"t": brl(round(c["preco"] * 100)), "sub": f"de {data_br(c['data_preco'])}"}, {"t": brl(c["total"]), "b": True}]
                for c in rel["compras"]], ["Total", "", "", brl(sum(c["total"] for c in rel["compras"]))])
    for c in rel["compras"]:
        pdf.garantir(18)
        pdf.escrever(MARGEM, pdf.get_y() + 1, f"Por que {c['ticker']}", 11, "B")
        pdf.set_y(pdf.get_y() + 6.5)
        pdf.paragrafo(c["motivo"])
        if ia.get(c["ticker"]):
            _texto_da_ia(pdf, ia[c["ticker"]])
    pdf.paragrafo(textos.por_que_difere(rel["objetivo"]))
    pdf.paragrafo("O robô não compra nada. Depois de comprar na corretora, lance no Telegram com a quantidade e o preço que "
                  f"pagou, por exemplo: {textos.como_lancar(rel['compras'][0])}")


def _numeros(s: dict) -> list:
    ind = s["indicadores"]

    def mostra(campo: str, formato) -> dict | str:
        return {"t": "—", "cor": APOIO} if ind.get(campo) is None else formato(ind[campo])
    preco = {"t": brl(round(ind["preco"] * 100)) if ind.get("preco") is not None else "—",
             "sub": data_br(ind.get("data_preco") or s["data"])[:5]}
    return [mostra("dy_12m", _pct), mostra("pl", _curto), mostra("roe", _pct), preco]


def _empresas(pdf: _Pdf, rel: dict) -> None:
    """Cada empresa com o selo, os números e, embaixo, o que faltou: nunca só a cor."""
    itens, passaram = rel["lista"] or rel["proximos"], bool(rel["lista"])
    if not itens:
        _secao(pdf, "Empresas")
        pdf.frase("Ainda não há empresas para mostrar neste relatório.")
        return
    if passaram:
        _secao(pdf, "Quem atende ao pedido", f"{textos.contagem(rel['total'], rel.get('aprovadas'))}. Na ordem do selo e depois da nota"
                f"{'; no mesmo selo, ação e FII alternados' if rel['objetivo']['tipo'] == 'ambos' else ''}. Dividendo e ROE são por ano.", 30)
    else:
        _secao(pdf, "Os mais próximos do pedido", "Ninguém atende a tudo. Embaixo de cada um, o que faltou.", 30)
    colunas = [("Ativo", 84, False), ("Dividendo", 25, True), ("P/L", 18, True), ("ROE", 21, True), ("Preço", 32, True)]
    for n, s in enumerate(itens):
        motivo = textos.por_que_do_selo(s) if passaram else "; ".join(s["faltou"])
        linhas = pdf.quebrar(motivo, UTIL - 6, 9.5, maximo=6) if motivo else []
        ressalva = (rel.get("ressalvas") or {}).get(s["ticker"])
        linhas += pdf.quebrar(ressalva, UTIL - 6, 9.5) if ressalva else []
        nota = f", {round(100 * s['nota'])}% dos itens" if s["nota"] is not None else ""
        ativo = {"t": s["ticker"], "sub": s["nome"], "b": True}
        celulas, altura = pdf._medir(colunas, [ativo, *_numeros(s)])
        if pdf.garantir(altura + 9 + 4.5 * len(linhas)) or n == 0:
            pdf._cabecalho(colunas)
        pdf._linha(colunas, celulas, altura, risco=False)
        y = pdf.get_y()
        pdf.barra(MARGEM + 1.5, y + .3, 3, 3, CORES_SELO[s["nivel"]], 1.4)
        pdf.escrever(MARGEM + 6, y, NOME_NIVEL[s["nivel"]] + nota, 10, "B", CORES_SELO[s["nivel"]])
        y += 5
        for linha in linhas:
            pdf.escrever(MARGEM + 6, y, linha, 9.5, cor=APOIO, limpo=True)
            y += 4.5
        pdf.risco(y + 1.5)
        pdf.set_y(y + 1.8)
    resto = rel["total"] - len(itens)
    if passaram and resto:
        pdf.set_y(pdf.get_y() + 3)
        pdf.paragrafo(f"e mais {resto}, que também atendem ao pedido.")
    ia = rel.get("textos_ia") or {}
    sugeridos = {c["ticker"] for c in rel["compras"]}
    for s in itens:
        if ia.get(s["ticker"]) and s["ticker"] not in sugeridos:        # os sugeridos já têm o texto lá em cima
            pdf.subtitulo(s["ticker"], 18)
            _texto_da_ia(pdf, ia[s["ticker"]])


def _grupo(pdf: _Pdf, titulo: str, itens: list[dict], cor=TEXTO) -> None:
    if itens:
        pdf.subtitulo(titulo, 20)
        pdf.tabela([("O quê", 66, False), ("Detalhe", 114, False)],
                   [[{"t": i["titulo"], "b": True, "cor": cor}, {"t": i["texto"]}] for i in itens])


def _frases(pdf: _Pdf, titulo: str, frases: list[str]) -> None:
    if frases:
        pdf.subtitulo(titulo, 14)
        for f in frases:
            pdf.paragrafo(f"• {f}", depois=1.5)


def _carteira(pdf: _Pdf, rel: dict) -> None:
    a = rel["analise"]
    _secao(pdf, "Análise da sua carteira")
    _grupo(pdf, "O que falta", a["falta"])
    _grupo(pdf, "O que passou do limite", a["passou"])
    _grupo(pdf, "O que piorou em um mês", a["piorou"])
    _frases(pdf, "Para os próximos aportes", a["estrategia"])
    _frases(pdf, "O que não deu para medir", a["faltam"])
    if (rel.get("textos_ia") or {}).get("carteira"):
        _texto_da_ia(pdf, rel["textos_ia"]["carteira"])


def _fontes(pdf: _Pdf, rel: dict) -> None:
    _secao(pdf, "De quando são os dados")
    if rel["fontes"]:
        pdf.tabela([("Fonte", 90, False), ("Dados até", 90, False)],
                   [[f["nome"], {"t": textos.linha_da_fonte(f).removeprefix(f"{f['nome']}: "),
                                 "cor": PERDA if f["falhas"] else TEXTO}] for f in rel["fontes"]])
    else:
        pdf.frase("As fontes ainda não foram atualizadas nenhuma vez.")
    pdf.set_y(pdf.get_y() + 3)
    pdf.garantir(20)
    y = pdf.get_y()
    linhas = pdf.quebrar(textos.AVISO_FIXO, UTIL - 12, 11)
    pdf.barra(MARGEM, y, UTIL, 8 + 5.2 * len(linhas), FUNDO, 3)
    for n, linha in enumerate(linhas):
        pdf.escrever(MARGEM + 6, y + 4.4 + 5.2 * n, linha, 11, "B", limpo=True)


def gerar(rel: dict) -> bytes:
    pdf = _Pdf(f"Longo prazo, {mes_e_ano(rel['mes'])}")
    for parte in (_capa, _compras, _pedido, _empresas, _carteira, _fontes):
        parte(pdf, rel)
    pdf.numerar()
    return bytes(pdf.output())
