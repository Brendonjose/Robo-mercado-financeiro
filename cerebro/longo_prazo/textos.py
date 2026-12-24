"""Textos do relatório do mês de longo prazo: a mensagem do Telegram e as frases que o PDF e a conversa também usam.

Só escreve o que `ciclo.montar_relatorio` calculou: nenhuma conta aqui.
"""

from __future__ import annotations

from datetime import datetime

from cerebro.longo_prazo import busca, objetivo
from cerebro.longo_prazo.analise import NOME_NIVEL
from cerebro.longo_prazo.selo import _curto, _pct
from comum.config import env
from comum.datas import data_br, mes_e_ano
from comum.dinheiro import brl

LIMITE_MENSAGEM = 4000
AVISO_FIXO = "Isto é uma sugestão feita com dados públicos, não é recomendação de investimento. A decisão é sua."
FEITO_POR_IA = "Texto escrito por IA"
ICONES = {"aprovada": "🟢", "quase": "🟡", "atencao": "🟠", "fora": "🔴", "sem_dados": "⚪"}
DECISOES = {"comprar": "Vou comprar", "nao_quero": "Não quero", "acompanhar": "Acompanhar"}


POR_QUE_DIFERE = ("As sugestões podem não ser as primeiras da lista: a lista segue o selo e a nota, e a sugestão escolhe o que "
                  "ajuda a sua carteira e cabe no valor do mês.")
NINGUEM_PASSA = "Hoje nenhum ativo passa nesse pedido."


def por_que_difere(o: dict) -> str:
    alterna = " No mesmo selo, a lista alterna ações e fundos imobiliários." if o["tipo"] == "ambos" else ""
    return POR_QUE_DIFERE + alterna


def contagem(total: int, aprovadas: int | None) -> str:
    """`aprovadas` None = relatório guardado antes de essa conta existir."""
    cabem = f"{total} {'cabe' if total == 1 else 'cabem'} no pedido"
    if aprovadas is None:
        return cabem
    return f"{aprovadas or 'Nenhum'} com selo Aprovada, de {cabem.replace(' cabe', ' que cabe', 1)}"


def ressalva_curta(ressalva: str | None) -> str:
    """A frase de `busca.ressalva_dividendo` em poucas palavras, para o Telegram; "" se não há."""
    if not ressalva:
        return ""
    for longo, curto in (("Atenção: o dividendo de 12 meses cai", "Dividendo cai"),
                         (", se não vier outro pagamento, porque pagamento antigo sai da conta", " sem novo pagamento"),
                         ("Quase todo o dividendo do ano veio de um pagamento só", "Dividendo quase todo de um pagamento só")):
        ressalva = ressalva.replace(longo, curto)
    return f" ⚠️ {ressalva}"


def por_que_do_selo(s: dict) -> str:
    """O que não deixou o selo ser melhor; "" se passou em tudo."""
    partes = list(s["alertas"])
    partes += [f"{i['nome']}: {i['valor']} ({i['limite']})" for i in s["itens"] if i["situacao"] == "reprovou"]
    sem_dado = [i["nome"] for i in s["itens"] if i["situacao"] == "sem_dado"]
    if sem_dado:
        partes.append(f"sem dado de {', '.join(sem_dado)}")
    return "; ".join(partes)


def dividendo_nos_dois(dy: float) -> str:
    return f"{_pct(dy)} ao ano ({_pct(dy / 12)} ao mês)"


def linhas_do_pedido(o: dict) -> list[tuple[str, str]]:
    """O pedido em português: [(campo, resposta)]."""
    livre = "tanto faz"
    setor = "o que falta na carteira" if o["o_que_falta"] else " ou ".join(
        busca.setores_pedidos(objetivo.Objetivo(**o))) or "qualquer um"
    linhas = [("Setor", setor), ("Tipo", objetivo.NOMES[o["tipo"]]),
              ("Dividendo mínimo", livre if o["dy_min"] is None else dividendo_nos_dois(o["dy_min"]))]
    if o["tipo"] != "fiis":
        linhas += [("P/L máximo", livre if o["pl_max"] is None else _curto(o["pl_max"])),
                   ("ROE mínimo", livre if o["roe_min"] is None else _pct(o["roe_min"]))]
    return linhas + [("Valor do mês", brl(o["valor"]))]


def origem_do_pedido(o: dict) -> str:
    return {"repetido": "Sem resposta neste mês: repeti o seu último pedido.",
            "padrao": "Sem pedido seu até agora: usei só as metas da carteira, sem filtros."}.get(o["origem"], "")


def linhas_das_metas(medidas: dict, alvo: dict) -> list[tuple[str, str, str]]:
    """[(meta, como está, quanto é a meta)]."""
    def medido(v: float | None, periodo: str) -> str:
        return "não deu para medir" if v is None else f"{_pct(v)} {periodo}"
    return [("Dividendos", medido(medidas["dividendo_mes"], "ao mês"), f"{_pct(alvo['dividendo_mes'])} ao mês"),
            ("Crescimento, já com dividendos", medido(medidas["crescimento_12m"], "em 12 meses"),
             f"{_pct(alvo['crescimento_min'])} a {_pct(alvo['crescimento_max'])} ao ano")]


def linha_da_fonte(f: dict) -> str:
    texto = f"{f['nome']}: {data_br(f['ate']) if f['ate'] else 'sem dados'}"
    if f["falhas"]:
        texto += f" (fora do ar há {f['falhas']} {'dia' if f['falhas'] == 1 else 'dias'})"
    return texto


def como_lancar(c: dict) -> str:
    preco = f"{c['preco']:.2f}".replace(".", ",")
    return f"/compra {c['ticker']} {c['cotas']} {preco}"


def resposta_da_decisao(rel: dict, ticker: str, decisao: str, repetida: bool) -> str:
    comeco = f"“{DECISOES[decisao]}” {'já estava anotado' if repetida else 'anotado'} para {ticker}."
    if decisao != "comprar":
        return comeco
    sugerida = next((c for c in rel["compras"] if c["ticker"] == ticker), None)
    exemplo = f", por exemplo:\n{como_lancar(sugerida)}" if sugerida else f":\n/compra {ticker} quantidade preço"
    return (f"{comeco} {'' if sugerida else 'Ele não está nas compras sugeridas deste mês. '}"
            "Eu não comprei nada: a compra é com você, na corretora. Depois de comprar, lance aqui com a quantidade e o "
            f"preço que pagou{exemplo}")


def dados_parados(desde: str) -> str:
    return f"dados parados desde {data_br(desde)[:5]}. Com selo ou preço velho, não sugiro compra."


def espere(rel: dict) -> tuple[str, str]:
    """O título e o motivo de não haver sugestão, iguais no Telegram, no PDF e no site."""
    return f"Este mês, espere{':' if rel.get('parado_desde') else '.'}", rel["espere"]


def link_do_site(mes: str) -> str | None:
    dominio = env("PAINEL_DOMINIO")
    return f"https://{dominio}/longo-prazo/relatorio/{mes}" if dominio else None


def _cortar(texto: str, n: int) -> str:
    texto = " ".join(texto.split())
    # corta entre palavras: "R$ 1.234" pela metade viraria outro número
    return texto if len(texto) <= n else texto[:n].rsplit(" ", 1)[0][:n - 1].rstrip() + "…"


def _cabeca(rel: dict, n: int) -> list[str]:
    """Pedido e compras sugeridas."""
    o, ia, ressalvas = rel["objetivo"], rel.get("textos_ia") or {}, rel.get("ressalvas") or {}
    linhas = [f"📬 Relatório de {mes_e_ano(rel['mes'])}", "",
              "🎯 Seu pedido: " + _cortar("; ".join(f"{a}: {b}" for a, b in linhas_do_pedido(o)), 2 * n)]
    linhas += [origem_do_pedido(o)] if origem_do_pedido(o) else []
    if not rel["compras"]:
        return [*linhas, "", f"🛒 {' '.join(espere(rel))}"]
    linhas += ["", "🛒 Sugestão de compra"]
    for c in rel["compras"]:
        ressalva = ressalvas.get(c["ticker"])
        motivo = c["motivo"].replace(ressalva, "") if ressalva else c["motivo"]     # sai curta, no fim, sem ser cortada
        linhas.append(f"• {c['cotas']} {c['ticker']} a {brl(round(c['preco'] * 100))} (preço de {data_br(c['data_preco'])}) "
                      f"= {brl(c['total'])}. {_cortar(motivo, 2 * n)}{ressalva_curta(ressalva)}")
        if ia.get(c["ticker"]):
            linhas.append(f"  🤖 {FEITO_POR_IA}: {_cortar(ia[c['ticker']], n)}")
    total = sum(c["total"] for c in rel["compras"])
    return [*linhas, f"Total: {brl(total)} de {brl(o['valor'])}.", por_que_difere(o),
            f"Depois de comprar na corretora, lance com {como_lancar(rel['compras'][0])}"]


def _lista(rel: dict, n: int) -> list[str]:
    ressalvas = {t: ressalva_curta(r) for t, r in (rel.get("ressalvas") or {}).items()}
    if not rel["lista"]:
        return ["", "🏢 Ninguém atende ao pedido. Os mais próximos:",
                *(f"{ICONES[s['nivel']]} {s['ticker']}: {_cortar('; '.join(s['faltou']), n)}{ressalvas.get(s['ticker'], '')}"
                  for s in rel["proximos"])
                ] if rel["proximos"] else []
    linhas = ["", f"🏢 {contagem(rel['total'], rel.get('aprovadas'))}"]
    for s in rel["lista"]:
        motivo = por_que_do_selo(s)
        linhas.append(f"{ICONES[s['nivel']]} {s['ticker']}, {NOME_NIVEL[s['nivel']]}"
                      + (f". {_cortar(motivo, n)}" if motivo else "")
                      + ressalvas.get(s["ticker"], ""))
    resto = rel["total"] - len(rel["lista"])
    return linhas + ([f"e mais {resto}"] if resto else [])


def _carteira_e_metas(rel: dict, n: int) -> list[str]:
    a, linhas = rel["analise"], ["", "📊 Sua carteira"]
    for titulo, grupo in (("Falta", a["falta"]), ("Passou do limite", a["passou"]), ("Piorou", a["piorou"])):
        if grupo:
            linhas.append(f"{titulo}: " + "; ".join(_cortar(i["titulo"], n) for i in grupo))
    linhas += [f"➡️ {_cortar(t, n)}" for t in a["estrategia"][:3]]
    linhas += [f"❔ {_cortar(t, n)}" for t in a["faltam"][:3]]
    if len(a["faltam"]) > 3:
        linhas.append(f"e mais {len(a['faltam']) - 3} no PDF")
    if (rel.get("textos_ia") or {}).get("carteira"):
        linhas.append(f"🤖 {FEITO_POR_IA}: {_cortar(rel['textos_ia']['carteira'], 2 * n)}")
    return [*linhas, "", "🏁 Metas",
            *(f"{nome}: {atual} (meta {meta})" for nome, atual, meta in linhas_das_metas(rel["medidas"], rel["metas"]))]


def tentativa(proxima: datetime | None) -> str:
    return f"Tento de novo em {proxima:%d/%m}, às {proxima.hour}h." if proxima else "O prazo acabou: não tento de novo."


def _pe(rel: dict, com_pdf: bool, proxima: datetime | None) -> list[str]:
    linhas = ["", "👇 Os botões só anotam a sua decisão: o robô não compra nada."] if rel["papeis"] else []
    linhas += ["", "🗓️ Dados até: " + ("; ".join(map(linha_da_fonte, rel["fontes"])) or "sem registro das fontes")
               + (f". Selos de {data_br(rel['data_selos'])}." if rel["data_selos"] else ".")]
    link = link_do_site(rel["mes"])
    if not com_pdf:
        linhas.append(f"⚠️ O PDF não pôde ser enviado agora. {tentativa(proxima)}")
    if link:
        linhas.append(f"🔗 {link}")
    return [*linhas, "", AVISO_FIXO]


def texto_telegram(rel: dict, com_pdf: bool = True, era_para: datetime | None = None,
                   proxima: datetime | None = None) -> str:
    """O resumo do relatório. Se não cabe na mensagem, as frases compridas são encurtadas; o completo está no PDF.

    `era_para`: quando ele devia ter saído, se está atrasado. `proxima`: a próxima tentativa do PDF que falhou."""
    atraso = [f"⏳ Este relatório está atrasado: era para ter saído em {era_para:%d/%m}."] if era_para else []
    pe = "\n".join(_pe(rel, com_pdf, proxima))
    for n in (300, 200, 140, 100, 70, 45):
        texto = "\n".join([*atraso, *_cabeca(rel, n), *_lista(rel, n), *_carteira_e_metas(rel, n)])
        if len(texto) + 1 + len(pe) <= LIMITE_MENSAGEM:
            return f"{texto}\n{pe}"
    return f"{texto[:LIMITE_MENSAGEM - len(pe) - 2]}…\n{pe}"


def botoes_decisao(rel: dict) -> list[list[tuple[str, str]]]:
    """Uma linha por papel do relatório: "TAEE11: comprar", "não quero", "acompanhar"."""
    nomes = {"comprar": "{}: comprar", "nao_quero": "não quero", "acompanhar": "acompanhar"}
    return [[(nome.format(t), f"lpd|{rel['mes']}|{t}|{decisao}") for decisao, nome in nomes.items()] for t in rel["papeis"]]
