"""O que as telas do robô de longo prazo mostram, já arrumado para os templates e os gráficos.

As contas ficam em cerebro/longo_prazo: aqui só se junta, se escolhe a frase e se diz de quando é o dado.
None continua None até a tela, que escreve "Sem dado".
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from urllib.parse import urlsplit

from cerebro.financas import banco as fin
from cerebro.investimentos import carteira
from cerebro.investimentos.banco import ErroCampo, sem_acento
from cerebro.longo_prazo import (analise, busca, ciclo, ia, indicadores, mercado, metas, objetivo, pagina, precos, rotina, textos,
                                 universo)
from cerebro.longo_prazo.selo import ACOES_ATRASADAS, _curto, _numero, _pct, _reais, carregar_limites
from comum.datas import data_br, mes_e_ano
from comum.dinheiro import brl, centavos, quantidade
from comum.estado import FUSO

HORA_DA_CARGA = time(22, 15)    # deploy/robo-longo-prazo.timer, de segunda a sexta
DIAS_VELHO = 7
MAX_ACHADOS = 12
MAX_FATOS = 8
MAX_COTAS = 1_000_000
HISTORICO_CURTO = 15            # dias que podem faltar no começo do gráfico de 12 meses sem precisar de aviso
PERIODOS = {"mes": "Por mês", "ano": "Por ano"}
TIPOS = [("ambos", "Os dois"), ("acoes", "Ações"), ("fiis", "FIIs")]
SETOR_LIVRE, SETOR_FALTA = "", "falta"
SITUACOES = {"passou": ("ok", "Passou"), "reprovou": ("fechar", "Não passou"), "sem_dado": ("traco", "Sem dado")}
ICONE_NIVEL = {"aprovada": "ok", "quase": "quase", "atencao": "alerta", "fora": "fechar", "sem_dados": "traco"}
LUGARES = {"abaixo": "abaixo da meta", "dentro": "na meta", "acima": "acima da meta"}
PESOS = {"favor": ("passou", "ok", "Pesa a favor"), "contra": ("reprovou", "fechar", "Pesa contra"),
         "neutro": ("sem_dado", "traco", "Neutro")}     # cor, ícone e palavra
SITUACOES_IA = {
    "desligada": "estão desligados. Para ligar, siga o guia 15, do robô de longo prazo",
    "ligada": "estão ligados",
    "chave_invalida": "estão parados, porque a chave da Anthropic não foi aceita. Confira a chave no servidor, como no guia 15",
    "sem_credito": "estão parados, porque a conta da Anthropic está sem crédito. Eles voltam quando houver crédito",
    "limite": "estão parados, porque mais um pedido poderia passar do limite do mês"}
NOMES_CAMPO = {"dy_min": "dividendo"}       # campo do Objetivo -> campo do formulário


def agora() -> datetime:
    return datetime.now(FUSO)


@contextmanager
def abrir_mercado():
    con = mercado.conectar()
    try:
        universo.criar_tabelas(con)
        yield con
    finally:
        con.close()


# ---------------------------------------------------------------- de quando é o dado
def velho(dia: str | None, hoje: date) -> bool:
    return bool(dia) and (hoje - date.fromisoformat(dia[:10])).days > DIAS_VELHO


def _datado(texto: str, conferir: str | None, hoje: date) -> dict:
    """`conferir`: o dia que diz se o dado envelheceu."""
    return {"texto": texto, "velho": velho(conferir, hoje)}


def _da_cvm(con_m, fonte: str, frase: str, hoje: date) -> dict:
    """Balanço e informe já nascem com meses de idade: o que envelhece é a última consulta à CVM."""
    f = mercado.fontes(con_m).get(fonte)
    if not f or not f["ultima_ok"]:
        return _datado(frase, None, hoje)
    return _datado(f"{frase}. Última consulta à CVM em {data_br(f['ultima_ok'][:10])}", f["ultima_ok"], hoje)


def quando_roda(momento: datetime) -> str:
    dia = momento.date()
    if momento.time() >= HORA_DA_CARGA:
        dia += timedelta(days=1)
    while dia.weekday() > 4:
        dia += timedelta(days=1)
    dias = (dia - momento.date()).days
    return {0: "hoje", 1: "amanhã"}.get(dias, "na segunda-feira") + f", às {HORA_DA_CARGA:%H:%M}"


def primeira_carga(con_m) -> str:
    quando = quando_roda(agora())
    if mercado.fontes(con_m):
        return f"Ainda sem dados do mercado: a primeira carga começou e ainda não terminou. Ela continua {quando}."
    return f"Ainda sem dados do mercado. A primeira carga dos dados roda {quando}."


# ---------------------------------------------------------------- textos da IA: só o que já está guardado
def _texto_da_ia(con_m, chave: str, hoje: date) -> dict | None:
    """{"texto", "data"}; None se não há, e aí a tela não mostra nada no lugar."""
    guardado = ia.texto_guardado(con_m, chave)
    if not guardado:
        return None
    dia = guardado["criado_em"][:10]
    return {"texto": guardado["texto"], "data": _datado(f"{textos.FEITO_POR_IA} em {data_br(dia)}", dia, hoje)}


def _resumo_da_ia(con_m, protocolo: str) -> dict | None:
    resumo = ia.resumo_do_fato(con_m, protocolo)
    if not resumo:
        return None
    quando = f" em {data_br(resumo['criado_em'][:10])}" if resumo["criado_em"] else ""
    return resumo | {"rotulo": textos.FEITO_POR_IA + quando}


def _uso_da_ia(con_m, hoje: date) -> str:
    gasto, limite = ia.gasto_do_mes(con_m, hoje.isoformat()[:7]), carregar_limites()["ia"]["gasto_mes_max"]
    return (f"Os textos escritos por IA {SITUACOES_IA[ia.estado(con_m)]}. Gasto, no máximo, US$ {_numero(gasto)} em "
            f"{mes_e_ano(hoje.isoformat()[:7])}. O limite é de US$ {_curto(limite)} por mês.")


# ---------------------------------------------------------------- selo
def tem_selos(con_m) -> bool:
    return con_m.execute("SELECT 1 FROM lp_selos LIMIT 1").fetchone() is not None


def _selo(s: dict, limites: dict, data_selos: str | None = None) -> dict:
    """O selo com as marcas de cada regra e uma frase do que falta. `data_selos`: a dos outros selos da lista."""
    dy, motivo = s["indicadores"].get("dy_12m"), textos.por_que_do_selo(s)
    diz = "Dividendos em 12 meses" in motivo        # o motivo já traz o número: não repete
    paga = f"Paga {_pct(dy)} ao ano em dividendos." if dy is not None and not diz else ""
    return s | {"resumo": f"{paga} {motivo[:1].upper()}{motivo[1:]}".strip(),
                "ressalva": busca.ressalva_dividendo(s, limites),
                "fora_da_sugestao": pagina.dividendo_segura_a_sugestao(s, limites),
                "data_propria": s["data"] if data_selos and s["data"] < data_selos else None}


def frase_do_selo(s: dict) -> str:
    itens = s["itens"]
    nomes = {sit: [i["nome"] for i in itens if i["situacao"] == sit] for sit in SITUACOES}
    partes = [f"Passa em {len(nomes['passou'])} das {len(itens)} regras."]
    if nomes["reprovou"]:
        partes.append(f"Não passa em: {', '.join(nomes['reprovou'])}.")
    if nomes["sem_dado"]:
        partes.append(f"Está sem dado em: {', '.join(nomes['sem_dado'])}.")
    return " ".join(partes)


def periodos_do_selo(selos: list[dict], hoje: date) -> list[dict]:
    """Dias seguidos com o mesmo nível viram um período só, do mais antigo ao mais novo."""
    periodos: list[dict] = []
    for s in selos:
        if not periodos or periodos[-1]["nivel"] != s["nivel"]:
            periodos.append({"nivel": s["nivel"], "de": s["data"]})
    for p, seguinte in zip(periodos, [*(p["de"] for p in periodos[1:]), hoje.isoformat()]):
        p["ate"] = seguinte
        p["dias"] = (date.fromisoformat(seguinte) - date.fromisoformat(p["de"])).days
    return periodos


# ---------------------------------------------------------------- achar um papel
def _papeis_conhecidos(con, con_m) -> dict[str, dict]:
    """{ticker: {"nome", "setor", "nivel"}} do que tem selo e do que está na carteira."""
    da_carteira = rotina.papeis_da_carteira(con)
    achados = {t: {"nome": "", "setor": None, "nivel": None} for t in da_carteira}
    for s in rotina.selos_do_dia(con_m, da_carteira):
        achados[s["ticker"]] = {"nome": s["nome"] or "", "setor": s["setor"], "nivel": s["nivel"]}
    return achados


def _palavras(texto: str) -> list[str]:
    palavras = re.findall(r"[a-z0-9]+", sem_acento(texto).lower())
    return ["banco" if p == "bco" else p for p in palavras if p not in ("de", "do", "da", "dos", "das", "e")]


def procurar(con, con_m, q: str) -> list[dict]:
    """Papéis pelo código ou pelo nome. Cada palavra digitada precisa começar uma palavra do código ou do nome."""
    pedidas = _palavras(q[:60])
    if not pedidas:
        return []
    achados = []
    for ticker, x in _papeis_conhecidos(con, con_m).items():
        nome = _palavras(f"{ticker} {x['nome']}")
        if all(any(n.startswith(p) for n in nome) for p in pedidas):
            achados.append({"ticker": ticker, **x, "nome_nivel": analise.NOME_NIVEL.get(x["nivel"], "Ainda sem selo")})
    return sorted(achados, key=lambda a: (not a["ticker"].lower().startswith(pedidas[0]), a["ticker"]))[:MAX_ACHADOS]


def achar(con, con_m, ticker: str) -> tuple[str, dict | None] | None:
    """(código, selo mais novo ou None) do papel com página; None se não é conhecido."""
    ticker = ticker.strip().upper()
    selo = rotina.selo_atual(con_m, ticker)
    return (ticker, selo) if selo or ticker in rotina.papeis_da_carteira(con) else None


def _papel(con_m, ticker: str) -> universo.Papel:
    return next(p for p in universo.papeis(con_m, {ticker}) if p.ticker == ticker)


# ---------------------------------------------------------------- pedido do mês
def campos_do_pedido(o: objetivo.Objetivo) -> dict[str, str]:
    def pct(v):
        return "" if v is None else _curto(v * 100)
    return {"setor": SETOR_FALTA if o.o_que_falta else o.setor or SETOR_LIVRE, "tipo": o.tipo, "dividendo": pct(o.dy_min),
            "periodo": "ano", "pl_max": "" if o.pl_max is None else _curto(o.pl_max), "roe_min": pct(o.roe_min),
            "valor": brl(o.valor).removeprefix("R$ ")}


def opcoes_de_setor(selos: list[dict], atual: objetivo.Objetivo) -> list[tuple[str, str]]:
    nomes = sorted({analise.setor_do_selo(s) for s in selos} - {analise.SEM_SETOR}, key=sem_acento)
    juntos = [(atual.setor, " ou ".join(busca.setores_pedidos(atual)))] if atual.setor and atual.setor not in nomes else []
    return [(SETOR_LIVRE, "Qualquer um"), (SETOR_FALTA, "O que falta na minha carteira"), *juntos, *((n, n) for n in nomes)]


def _numero_digitado(campos: dict, nome: str) -> float | None:
    """Vazio = tanto faz."""
    texto = campos.get(nome, "").strip().removesuffix("%").strip()
    if not texto:
        return None
    try:
        return float(quantidade(texto))
    except ValueError as e:
        raise ErroCampo(nome, str(e)) from None


def ler_pedido(campos: dict, mes: str, setores: list[tuple[str, str]]) -> objetivo.Objetivo:
    """O pedido do formulário. ErroCampo com o nome do campo da tela."""
    setor = campos.get("setor", "")
    if setor not in dict(setores):
        raise ErroCampo("setor", "escolha um setor da lista")
    dy, pl, roe = (_numero_digitado(campos, n) for n in ("dividendo", "pl_max", "roe_min"))
    if dy is not None:
        dy = round(dy * (12 if campos.get("periodo") == "mes" else 1) / 100, 6)
    if not campos.get("valor", "").strip():
        raise ErroCampo("valor", "falta preencher o valor do mês")
    try:
        valor = centavos(campos["valor"])
    except ValueError as e:
        raise ErroCampo("valor", str(e)) from None
    return objetivo.Objetivo(mes, None if setor in (SETOR_LIVRE, SETOR_FALTA) else setor, campos.get("tipo", ""), dy, pl,
                             None if roe is None else round(roe / 100, 6), valor, o_que_falta=setor == SETOR_FALTA)


# ---------------------------------------------------------------- relatórios e decisões
def meses_com_relatorio(con) -> list[str]:
    ciclo.criar_tabelas(con)
    return [r[0] for r in con.execute("SELECT mes FROM lp_relatorios ORDER BY mes DESC")]


def decisao_aberta(con) -> dict:
    """O relatório mais novo, o único em que ainda se decide: {"mes", "papeis", "anotadas", "sugeridas": {ticker: cotas}}."""
    meses = meses_com_relatorio(con)
    if not meses:
        return {"mes": None, "papeis": [], "anotadas": {}, "sugeridas": {}}
    rel = ciclo.ler_relatorio(con, meses[0])
    return {"mes": meses[0], "papeis": rel["papeis"], "anotadas": ciclo.decisoes(con, meses[0]),
            "sugeridas": {c["ticker"]: c["cotas"] for c in rel["compras"]}}


def _nada_piorou(con_m, rel: dict) -> str:
    """O que dizer quando nenhum selo da carteira caiu: que ficou tudo igual ou que não há com o que comparar."""
    if pagina.ha_como_comparar(con_m, rel["analise"]["por_ativo"], date.fromisoformat(rel["feito_em"]), ciclo.DIAS_COMPARAR):
        return "Nenhum selo piorou em 30 dias."
    return "Ainda não há selos de 30 dias atrás para comparar."


def _dividendo_e_meta(atual: float | None, meta: float) -> tuple[str | None, str]:
    """Os dois números; perto da meta, com as casas que mostram que ainda não chegou."""
    if atual is None or atual >= meta or _pct(atual) != _pct(meta):
        return None if atual is None else _pct(atual), _pct(meta)
    return analise.pct_sem_empate(atual, meta)


def _arrumar(rel: dict, nada_piorou: str = "Nenhum selo piorou em 30 dias.") -> dict:
    """O relatório (de agora ou guardado) com o que a tela precisa a mais."""
    a, m, alvo = rel["analise"], rel["medidas"], rel["metas"]
    dividendo, cresceu = m["dividendo_mes"], m["crescimento_12m"]
    o, dia, limites = rel["objetivo"], rel["data_selos"], carregar_limites()
    texto_dividendo, texto_meta = _dividendo_e_meta(dividendo, alvo["dividendo_mes"])
    return rel | {
        "lista": [_selo(s, limites, dia) for s in rel["lista"]], "proximos": [_selo(s, limites, dia) for s in rel["proximos"]],
        "por_que_difere": textos.por_que_difere(o), "espere_titulo": textos.espere(rel)[0], "pedido": textos.linhas_do_pedido(o), "origem": textos.origem_do_pedido(o),
        "total_compras": sum(c["total"] for c in rel["compras"]),
        "faltam": list(dict.fromkeys([*m["faltam"], *a["faltam"]])),
        "grupos": [("O que falta", a["falta"], "Nada a apontar."), ("O que passou do limite", a["passou"], "Nada passou do limite."),
                   ("O que piorou", a["piorou"], nada_piorou)],
        "meta": {
            "dividendo": texto_dividendo, "alvo_dividendo": texto_meta,
            "andamento": pagina.andamento(dividendo, alvo["dividendo_mes"]),
            "bate_dividendo": dividendo is not None and dividendo >= alvo["dividendo_mes"],
            "crescimento": None if cresceu is None else _com_sinal(cresceu),
            "faixa": f"{_pct(alvo['crescimento_min'])} a {_pct(alvo['crescimento_max'])}",
            "lugar": LUGARES.get(pagina.lugar_na_faixa(cresceu, alvo["crescimento_min"], alvo["crescimento_max"])),
            "parte_dividendo": None if m["parte_dividendo"] is None else _com_sinal(m["parte_dividendo"]),
            "parte_preco": None if m["parte_preco"] is None else _com_sinal(m["parte_preco"]),
            "recebido": None if m["recebido_mes"] is None else _pct(m["recebido_mes"]), "valor": m["valor"],
            "inflacao": _pct(alvo["inflacao"])},
        "linhas_fontes": [textos.linha_da_fonte(f) for f in rel["fontes"]]}


def _com_sinal(fracao: float) -> str:
    n = round(100 * fracao, 1)
    return ("+" if n > 0 else "−" if n < 0 else "") + _curto(abs(n)) + "%"


def _precos_da_carteira(con, hoje: date) -> dict | None:
    """De quando são os preços que dão o peso de cada ativo de bolsa; o mais antigo decide o aviso."""
    dias = [p.data_cotacao for p in carteira.calcular(con, ate=hoje.isoformat()) if p.tipo != "Renda fixa" and p.data_cotacao]
    if not dias:
        return None
    de, ate = min(dias)[:10], max(dias)[:10]
    return _datado(f"Preços da carteira de {data_br(de)}" + (f" a {data_br(ate)}" if ate != de else ""), de, hoje)


def inicio(con, con_m, hoje: date) -> dict:
    """A página principal, com os dados de agora."""
    rel = ciclo.montar_relatorio(con, con_m, hoje)
    o = objetivo.efetivo(con, rel["mes"])
    selos = ciclo.ler_selos(con, con_m)
    passaram = busca.filtrar(o, selos, rel["analise"], carregar_limites())
    rel = _arrumar(rel | {"lista": busca.primeiros(o, passaram, ciclo.MAX_LISTA)} | busca.contar(passaram),
                   _nada_piorou(con_m, rel))
    datas = {"selos": _datado(f"Selos de {data_br(rel['data_selos'])}", rel["data_selos"], hoje)} if selos else {}
    if rel["compras"]:
        dia = min(c["data_preco"] for c in rel["compras"])
        datas["compras"] = _datado(f"Preços de {data_br(dia)}", dia, hoje)
    elif selos:
        datas["compras"] = datas["selos"]
    datas["carteira"] = _precos_da_carteira(con, hoje)
    return {"rel": rel, "carteira_ia": _texto_da_ia(con_m, "carteira", hoje), "uso_ia": _uso_da_ia(con_m, hoje),
            "tem_selos": bool(selos), "datas": datas, "sem_carga": None if selos else primeira_carga(con_m),
            "campos": campos_do_pedido(o), "setores": opcoes_de_setor(selos, o), "respondeu": o.origem == "brendon",
            "projecoes": metas.projecoes(rel["medidas"]["valor"], o.valor, hoje), "aporte": o.valor,
            "decisao": decisao_aberta(con), "relatorios": meses_com_relatorio(con)}


def relatorio(con, con_m, mes: str) -> dict | None:
    rel = ciclo.ler_relatorio(con, mes)
    if rel is None:
        return None
    aberta = decisao_aberta(con)
    anotadas = ciclo.decisoes(con, mes)
    datas = {"carteira": {"texto": f"Como estava em {data_br(rel['feito_em'])}", "velho": False}}
    if rel["data_selos"]:                   # velho para o dia do relatório, e não para hoje
        datas["selos"] = _datado(f"Selos de {data_br(rel['data_selos'])}", rel["data_selos"], date.fromisoformat(rel["feito_em"]))
    return {"rel": _arrumar(rel, _nada_piorou(con_m, rel)), "tem_selos": bool(rel["data_selos"]), "datas": datas,
            "relatorios": meses_com_relatorio(con),
            "decisao": aberta if aberta["mes"] == mes else {"mes": None, "papeis": [], "anotadas": anotadas}}


# ---------------------------------------------------------------- empresa
def link_da_cvm(link: str | None) -> str | None:
    """O próprio link, só se for https de um endereço da CVM."""
    if not link or re.search(r"[\s\\\x00-\x1f]", link):
        return None
    try:
        partes = urlsplit(link)
        porta = partes.port
    except ValueError:
        return None
    casa = partes.hostname or ""
    certo = partes.scheme == "https" and porta in (None, 443) and "@" not in partes.netloc
    return link if certo and (casa == "cvm.gov.br" or casa.endswith(".cvm.gov.br")) else None


def grande(reais: float | None) -> str | None:
    """'R$ 13,7 bilhões'."""
    if reais is None:
        return None
    for tamanho, nome in ((1e9, "bilhões"), (1e6, "milhões"), (1e3, "mil")):
        if abs(reais) >= tamanho:
            return f"{'−' if reais < 0 else ''}R$ {_numero(abs(reais) / tamanho, 1).removesuffix(',0')} {nome}"
    return f"{'−' if reais < 0 else ''}{_reais(abs(reais))}"


def _ou_nada(v, formato):
    return None if v is None else formato(v)


def _vezes(v: float) -> str:
    return _numero(v, 1)


def _quadros(ind: dict) -> list[dict]:
    """Os indicadores de hoje em grupos: [{"nome", "itens": [(rótulo, valor ou None, explicação)]}]."""
    if ind["tipo"] == "fii":
        vp = pagina.valor_patrimonial_da_cota(ind["preco"], ind["pvp"])
        return [{"nome": "Preço", "itens": [
            ("P/VP", _ou_nada(ind["pvp"], _numero), "Preço dividido pelo valor patrimonial da cota"),
            ("Valor patrimonial da cota", _ou_nada(vp, _reais), "Quanto vale a parte de cada cota no fundo")]},
            {"nome": "Rendimento", "itens": [
                ("Rendimento em 12 meses", _ou_nada(ind["dy_12m"], _pct), "Pago por cota, sobre o último preço"),
                ("Meses com pagamento", _ou_nada(ind["meses_pagos_12"], lambda n: f"{n} de 12"), "Nos últimos 12 meses")]}]
    preco = {"nome": "Preço", "itens": [
        ("P/L", _ou_nada(ind["pl"], _vezes), "Preço dividido pelo lucro por ação: em quantos anos o lucro paga o preço"),
        ("P/VP", _ou_nada(ind["pvp"], _vezes), "Preço dividido pelo patrimônio por ação")]}
    rentabilidade = {"nome": "Rentabilidade", "itens": [
        ("ROE", _ou_nada(ind["roe"], _pct), "Lucro sobre o patrimônio, por ano"),
        ("Lucro em 12 meses", grande(ind["lucro_12m"]), "")]}
    crescimento = {"nome": "Crescimento", "itens": [
        ("Lucro em 5 anos", _ou_nada(pagina.crescimento_do_lucro(ind["lucros_anuais"]), _com_sinal), "Último ano fechado contra o primeiro dos cinco"),
        ("Patrimônio", grande(ind["patrimonio"]), "")]}
    if ind["tipo"] == "financeira":
        return [preco, rentabilidade, crescimento]
    caixa = ind["divida_liquida"] is not None and ind["divida_liquida"] <= 0
    return [preco, rentabilidade, {"nome": "Dívida", "itens": [
        ("Dívida líquida / EBITDA", "Caixa maior que a dívida" if caixa else _ou_nada(ind["divida_ebitda"], _vezes),
         "Quantos anos de geração de caixa pagam a dívida"),
        ("Dívida líquida", grande(ind["divida_liquida"]), "Dívida menos o dinheiro em caixa")]}, crescimento]


def _historico(con_m, papel, hoje: date) -> list[dict]:
    """Os 5 anos em texto; vazio se nenhum ano tem dado de balanço."""
    linhas = indicadores.historico(con_m, papel, hoje)
    if all(x["lucro"] is None and x["patrimonio"] is None for x in linhas):
        return []
    return [{"ano": x["ano"], "receita": grande(x["receita"]), "lucro": grande(x["lucro"]), "patrimonio": grande(x["patrimonio"]),
             "roe": _ou_nada(x["roe"], _pct), "divida": _ou_nada(x["divida_ebitda"], _vezes),
             "dividendo": _ou_nada(x["dividendo"], _reais)} for x in linhas]


def _precos_por_ano(con_m, papel, hoje: date) -> list[dict]:
    """Preço, P/L e P/VP no fim de cada ano, em texto; vazio se não há preço guardado de nenhum."""
    linhas = pagina.precos_por_ano(con_m, papel, hoje)
    if all(x["preco"] is None for x in linhas):
        return []
    return [{"ano": x["ano"], "preco": _ou_nada(x["preco"], _reais), "pvp": _ou_nada(x["pvp"], _vezes),
             "pl": "Prejuízo" if x["prejuizo"] else _ou_nada(x["pl"], _vezes)} for x in linhas]


def _fatos(con_m, cnpj: str | None) -> list[dict]:
    if not cnpj:
        return []
    return [{"data": f["data"], "assunto": f["assunto"] or "Sem assunto informado", "link": link_da_cvm(f["link"]),
             "ia": _resumo_da_ia(con_m, f["protocolo"])}
            for f in con_m.execute("SELECT protocolo, data, assunto, link FROM lp_fatos WHERE cnpj = ? ORDER BY data DESC, protocolo DESC "
                                   "LIMIT ?", (cnpj, MAX_FATOS))]


def _justo(ind: dict) -> dict:
    justo = ind["preco_justo"]
    dif = pagina.distancia_do_justo(ind["preco"], justo)
    frase = None
    if ind.get("acoes_atrasadas"):          # selo guardado antes desta conferência não tem o campo
        frase = f"Sem dado: {ACOES_ATRASADAS}."
    elif dif is not None:
        frase = f"O preço está {_pct(abs(round(dif, 3)))} {'abaixo' if dif < 0 else 'acima'} da média."
    return {"bazin": _ou_nada(ind["bazin"], _reais), "graham": _ou_nada(ind["graham"], _reais), "media": "Não dá para calcular" if justo == 0 else _ou_nada(justo, _reais),
            "calculado": bool(justo),
            "frase": frase}


def _cotas(texto: str) -> int | None:
    """A quantidade que veio no endereço. Qualquer coisa estranha vale como nada."""
    return int(texto) if texto.isascii() and texto.isdigit() and len(texto) < 8 and 0 < int(texto) <= MAX_COTAS else None


def _na_carteira(con, ticker: str, ind: dict | None, valor: int, tipo: str | None, hoje: date, cotas: int | None,
                sugerida: int | None) -> dict:
    """`cotas`: a quantidade do endereço. Sem ela, simula a `sugerida` no relatório; sem as duas, o que cabe no valor
    do mês."""
    cotas = cotas or sugerida
    limite = carregar_limites()["carteira"]["ativo_max"]
    c = metas.com_a_compra(con, ticker, ind and ind["preco"], valor, hoje, cotas)

    def pct(v: float) -> str:
        return _numero(100 * v, 1) + "%"
    return c | {"texto_parte": pct(c["parte"]), "texto_depois": pct(c["parte_depois"]), "limite": _pct(limite),
                "passa": c["parte_depois"] > limite, "ja_passa": c["parte"] > limite, "valor_do_mes": valor,
                "origem": "sugestao" if cotas and cotas == sugerida else "endereco" if cotas else "valor",
                "unidade": "cotas" if tipo == "fii" else "ações"}


def empresa(con, con_m, ticker: str, selo: dict | None, hoje: date, cotas: str = "") -> dict:
    """A página de um papel. Sem selo ainda, só o que já se sabe da carteira. `cotas`: a quantidade a simular."""
    decisao, valor = decisao_aberta(con), objetivo.efetivo(con, hoje.isoformat()[:7]).valor
    base = {"ticker": ticker, "decisao": decisao, "listada": ticker in decisao["papeis"],
            "carteira": _na_carteira(con, ticker, selo and selo["indicadores"], valor, selo and selo["tipo"], hoje,
                                     _cotas(cotas), decisao["sugeridas"].get(ticker))}
    da_carteira = _precos_da_carteira(con, hoje)
    if selo is None:
        return base | {"selo": None, "nome": "", "datas": {"carteira": da_carteira},
                       "sem_carga": None if tem_selos(con_m) else primeira_carga(con_m)}
    ind, papel, fontes = selo["indicadores"], _papel(con_m, ticker), mercado.fontes(con_m)
    fii = selo["tipo"] == "fii"
    dia_preco, fatos_ate = ind.get("data_preco"), (fontes[rotina.FATOS]["dados_ate"] if rotina.FATOS in fontes else None)
    pagos = indicadores.pagamentos(con_m, papel, hoje)
    guardados = [dict(r) for r in con_m.execute("SELECT data, nivel FROM lp_selos WHERE ticker = ? ORDER BY data", (ticker,))]
    do_selo = f"Selo calculado em {data_br(selo['data'])}"
    de_preco = f"Preço de {data_br(dia_preco)}" if dia_preco else "Sem data do preço"
    balanco = f"{'Informe do fundo' if fii else 'Balanço'} de {data_br(ind['data_balanco'])}" if ind["data_balanco"] else "Sem balanço"
    limites = carregar_limites()
    volume_min = limites["negociacao"]["volume_min_dia"]
    return base | {
        "selo": _selo(selo, limites), "explicada": _texto_da_ia(con_m, f"empresa:{ticker}", hoje), "nome": selo["nome"] or ticker, "setor": selo["setor"], "fii": fii, "frase": frase_do_selo(selo),
        "preco": _ou_nada(ind["preco"], _reais), "dia_preco": dia_preco, "dy": _ou_nada(ind["dy_12m"], textos.dividendo_nos_dois),
        "dy_curto": _ou_nada(ind["dy_12m"], _pct), "dy_mes": _ou_nada(ind["dy_12m"], lambda v: _pct(v / 12)),
        "dificil": ind["volume_medio"] is not None and ind["volume_medio"] < volume_min, "volume_min": grande(volume_min),
        "volume": grande(ind["volume_medio"]), "quadros": _quadros(ind), "historico": [] if fii else _historico(con_m, papel, hoje),
        "anos_de_preco": [] if fii else _precos_por_ano(con_m, papel, hoje), "justo": _justo(ind), "pagos": pagos, "fatos": _fatos(con_m, papel.cnpj),
        "periodos": periodos_do_selo(guardados, max(hoje, date.fromisoformat(selo["data"]))),
        "datas": {
            "regras": _datado(do_selo, selo["data"], hoje),
            "indicadores": _da_cvm(con_m, rotina.INFORMES if fii else rotina.BALANCOS, balanco, hoje),
            "carteira": da_carteira,
            "dividendos": _datado(f"Pagamentos até {data_br(pagos['ate'])}", pagos["ate"], hoje) if pagos else None,
            "justo": _datado(de_preco, dia_preco, hoje),
            "fatos": _datado(f"Fatos até {data_br(fatos_ate)}", fatos_ate, hoje) if fatos_ate else None}}


# ---------------------------------------------------------------- gráficos
def _grafico(eixo: list[str], series: list[dict], frase: str | None = None, **campos) -> dict:
    """`publico`: dado de mercado, que o botão de esconder valores não esconde."""
    return {"numeros": {}, "frase": frase, "nota": None, "publico": True, "eixo": eixo, "series": series, **campos}


def _centavos(reais: float | None) -> int | None:
    return None if reais is None else round(100 * reais)


def grafico_preco(con_m, ticker: str, selo: dict | None, hoje: date) -> dict:
    dias = precos.fechamentos(con_m, ticker, hoje)
    curto = dias and (date.fromisoformat(dias[0][0]) - date.fromisoformat(metas.um_ano_antes(hoje))).days > HISTORICO_CURTO
    if len(dias) < 2:
        return _grafico([], [], "Ainda não há preços guardados deste papel para desenhar.")
    series = [{"nome": "Preço", "cor": "c1", "estilo": "area", "valores": [_centavos(v) for _, v in dias]}]
    justo = selo and selo["indicadores"]["preco_justo"]
    if justo:
        series.append({"nome": "Preço justo de hoje", "cor": "c3", "estilo": "tracejada", "valores": [_centavos(justo)] * len(dias)})
    return _grafico([d for d, _ in dias], series, passo="dia", formato="cota",
                    nota=f"Só há preços guardados desde {data_br(dias[0][0])}." if curto else None)


def grafico_dividendos(con_m, ticker: str, passo: str, hoje: date) -> dict:
    pagos = indicadores.pagamentos(con_m, _papel(con_m, ticker), hoje)
    if pagos is None:
        return _grafico([], [], "Sem dado dos dividendos deste papel.")
    linhas = pagos["meses" if passo == "mes" else "anos"]
    if not any(v for _, v in linhas):
        return _grafico([], [], "Não pagou nada nos últimos 12 meses." if passo == "mes" else f"Não pagou nada desde {linhas[0][0]}.")
    nota = None
    if passo == "ano":          # antes do primeiro pagamento do gráfico, não se sabe se não pagou ou se falta o dado
        nota = f"{linhas[-1][0]} vai até {data_br(pagos['ate'])}."
        primeiro = next(i for i, (_, v) in enumerate(linhas) if v)
        if primeiro:
            de, ate = linhas[0][0], linhas[primeiro - 1][0]
            nota += f" Nenhum pagamento guardado {f'em {de}' if de == ate else f'de {de} a {ate}'}."
            linhas = linhas[primeiro:]
    return _grafico([q for q, _ in linhas], [{"nome": "Pago por papel", "cor": "c2", "valores": [_centavos(v) for _, v in linhas]}],
                    passo=passo, formato="cota", nota=nota)


def grafico_resultado(con_m, ticker: str, conta: str, hoje: date) -> dict:
    linhas = indicadores.historico(con_m, _papel(con_m, ticker), hoje)
    nome, cor = ("Patrimônio", "c5") if conta == "patrimonio" else ("Lucro", "c1")
    valores = [_centavos(x["patrimonio" if conta == "patrimonio" else "lucro"]) for x in linhas]
    if all(v is None for v in valores):
        return _grafico([], [], f"Sem dado de {nome.lower()} nos últimos 5 anos.")
    faltam = [str(x["ano"]) for x, v in zip(linhas, valores) if v is None]
    return _grafico([str(x["ano"]) for x in linhas], [{"nome": nome, "cor": cor, "valores": valores}], passo="ano",
                    formato="grande", nota=f"Sem dado de {', '.join(faltam)}." if faltam else None)
