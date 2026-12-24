"""Lança sozinho os desdobramentos, bonificações e grupamentos que o Yahoo mostra, depois de conferir, e avisa.

Nada é lançado só com a palavra do Yahoo. Serve de segunda prova uma destas:
- a lista oficial de eventos da B3 com o mesmo número (dá também o dia certo e diz se é bonificação);
- o salto do fechamento oficial da B3 (arquivos COTAHIST) entre um pregão e outro. Só para fatores inteiros, como 2 para
  1 ou 10 para 1: menos que isso se confunde com um dia agitado ou com uma cisão. O preço guardado do Yahoo não serve,
  porque foi refeito com o próprio fator que se quer conferir.
Sem prova, o aviso continua na tela com o motivo, e a conferência se repete na noite seguinte. A pessoa também pode
confirmar no site (`confirmar`).

Com prova, ainda falta saber se a pessoa já não pôs o evento na quantidade (compra com custo no lugar da bonificação,
planilha já corrigida). Isso carteira._conferir_lancados olha a cada leitura, também para o que já foi lançado: na dúvida
o evento sai da conta na hora, a tela mostra o motivo, e `avisar` manda uma mensagem.

O lançamento é uma linha em inv_desdobramentos (dia e fator). A quantidade é calculada por carteira.percorrer.
"""

from __future__ import annotations

import logging
import math
import threading
from collections import defaultdict
from contextlib import closing
from datetime import date, timedelta
from fractions import Fraction
from typing import Callable

from cerebro.coleta import b3_dividendos, cotahist
from cerebro.coleta.b3_dividendos import ErroB3, EventoCotas
from cerebro.financas.banco import transacao
from cerebro.investimentos import banco, carteira
from cerebro.investimentos.carteira import dias_entre, mesmo_fator
from comum import avisos, pessoal_db
from comum.calendario import tem_pregao
from comum.dinheiro import brl, quantidade_br
from comum.rede import ErroDownload

log = logging.getLogger("investimentos.desdobramentos")

FOLGA_PRECO = 0.10          # quanto a ação pode subir ou cair por conta própria no dia do evento
DIAS_PREGAO = 10            # mais que isso entre dois fechamentos, o salto pode ser de outra coisa
MAXIMO_NO_RESUMO = 30
ESPERA = 6                  # segundos que a resposta aguarda a conferência
SALTO = 1.4                 # preço 1,4 vez maior ou menor de um pregão para o outro pede explicação
CLASSES = {"3": "ACNOR", "4": "ACNPR", "5": "ACNPA", "6": "ACNPB", "7": "ACNPC", "8": "ACNPD", "11": ("CDA", "CTF")}    # o resto é BDR

SEM_B3 = "A lista oficial da B3 não respondeu, e só pelo preço não dá para ter certeza. O site tenta de novo todo dia às 20h."
SEM_PROVA = ("A lista oficial da B3 não mostra esse evento (ela só guarda o mais recente de cada tipo), e pelo preço não dá "
             "para ter certeza.")
DIFERENTE = "A lista oficial da B3 mostra um número diferente do que o Yahoo informa."
OUTRA_COISA = "A lista oficial da B3 mostra outro tipo de mudança na empresa nessa data."
FALTARIAM = "Com ele, faltariam cotas para uma venda que você lançou depois. Confira as compras e vendas deste ativo."
SO_FRACAO = "Pelas cotas que você tinha, não sobra nenhuma inteira: a fração é paga em dinheiro. Veja no extrato da corretora."

BuscarB3 = Callable[[str], "list[EventoCotas]"]
Fechamentos = Callable[[str, "list[int]"], "dict[str, float]"]


# ---------------------------------------------------------------- conferência
def _exato(fator: float) -> float:
    """0,333333 é 1/3: sem isso, 3.000 cotas virariam 999."""
    simples = float(Fraction(fator).limit_denominator(1000))
    return simples if abs(simples / fator - 1) < 1e-5 else fator


def _pregao_seguinte(dia: str) -> str:
    d = date.fromisoformat(dia) + timedelta(days=1)
    while not tem_pregao(d):
        d += timedelta(days=1)
    return d.isoformat()


def _pela_b3(evento: dict, lista: list[EventoCotas]) -> dict | str | None:
    """O lançamento, o motivo da recusa, ou None se a lista não fala dessa data."""
    classe = CLASSES.get(evento["ticker"][4:], "BDR")
    por_dia: dict[str, list[EventoCotas]] = defaultdict(list)
    for e in lista:
        if e.classe.startswith(classe) and dias_entre(e.data_com, evento["data"]) <= carteira.DIAS_PERTO:
            por_dia[_pregao_seguinte(e.data_com)].append(e)
    if not por_dia:
        return None
    for dia in sorted(por_dia, key=lambda d: dias_entre(d, evento["data"])):
        do_dia = [e for e in por_dia[dia] if e.fator]
        fator = math.prod(e.fator for e in do_dia)
        # grupamento junto com desdobramento: a fração sai entre um e outro, e o total não diz quanto sobrou
        if not do_dia or len({e.fator > 1 for e in do_dia}) > 1 or not mesmo_fator(fator, evento["fator"]):
            continue
        if dia > banco.agora()[:10]:
            return f"A B3 informa que só vale a partir de {_br(dia)}. O site lança nesse dia."
        return {"data": dia, "fator": _exato(fator), "especie": do_dia[0].especie, "prova": "b3"}
    return DIFERENTE if any(e.fator for do_dia in por_dia.values() for e in do_dia) else OUTRA_COISA


def _pelo_preco(evento: dict, fechamentos: dict[str, float]) -> dict | None:
    fator = _exato(evento["fator"])
    vezes = max(fator, 1 / fator)
    if vezes < 2 or abs(vezes - round(vezes)) > 1e-3:
        return None
    dias = sorted(fechamentos)
    saltos = [(abs(math.log(fechamentos[antes] / fechamentos[dia] / fator)), dia) for antes, dia in zip(dias, dias[1:])
              if dias_entre(dia, evento["data"]) <= carteira.DIAS_PERTO and dias_entre(antes, dia) <= DIAS_PREGAO
              and fechamentos[antes] > 0 and fechamentos[dia] > 0]
    erro, dia = min(saltos, default=(1, ""))
    if erro > FOLGA_PRECO:
        return None
    return {"data": dia, "fator": fator, "especie": "desdobramento" if fator > 1 else "grupamento", "prova": "preco"}


def _conferir(con, evento: dict, lista: list[EventoCotas] | None, fechamentos: Fechamentos) -> dict | str:
    """O que lançar, ou por que não dá."""
    if evento["depois"] <= 0:
        return SO_FRACAO
    achado = _pela_b3(evento, lista) if lista is not None else None
    if achado is None:
        ano = int(evento["data"][:4])
        achado = _pelo_preco(evento, fechamentos(evento["ticker"], [ano - 1, ano, ano + 1]))
    if isinstance(achado, dict) and carteira.venda_que_depende_do_evento(
            con, evento["ticker"], evento["data"], {"lancado": True, "data": achado["data"], "fator": achado["fator"]}):
        return FALTARIAM
    return achado or (SEM_B3 if lista is None else SEM_PROVA)


# ---------------------------------------------------------------- gravação
def _abertos(con) -> list[dict]:
    """Os que ninguém lançou e que as operações não põem em dúvida."""
    return [d for d in carteira.desdobramentos_pendentes(con) if d["lancamento"] == "falta"]


def _gravar(con, evento: dict, r: dict | str) -> bool:
    """Lança, ou guarda o motivo. False se, enquanto se conferia, alguém lançou, dispensou ou desfez."""
    with transacao(con):
        atual = next((d for d in _abertos(con) if d["ticker"] == evento["ticker"] and evento["data"] in d["datas"]), None)
        if atual is None:
            return False
        campos = {"data": evento["data"], "fator": evento["fator"], "especie": None, "prova": None, "motivo": None,
                  "situacao": "pendente", **({"motivo": r} if isinstance(r, str) else {**r, "situacao": "lancado"})}
        con.execute(
            "INSERT INTO inv_desdobramentos (ticker, data_yahoo, data, fator, especie, prova, motivo, situacao, criado_em) "
            "VALUES (:ticker, :data_yahoo, :data, :fator, :especie, :prova, :motivo, :situacao, :criado_em) "
            "ON CONFLICT (ticker, data_yahoo) DO UPDATE SET data = excluded.data, fator = excluded.fator, especie = excluded.especie, "
            "prova = excluded.prova, motivo = excluded.motivo, situacao = excluded.situacao",
            {**campos, "ticker": evento["ticker"], "data_yahoo": evento["data"], "criado_em": banco.agora()})
    return True


def lancar(con, buscar_b3: BuscarB3 | None = None, fechamentos: Fechamentos | None = None, so: set[str] | None = None) -> dict:
    """Confere e lança o que está pendente (`so`: só destes ativos). Devolve {"lancados": n, "pendentes": n}."""
    banco.criar_tabelas(con)
    buscar_b3, fechamentos = buscar_b3 or b3_dividendos.eventos_de_cotas, fechamentos or cotahist.fechamentos
    listas: dict[str, list[EventoCotas] | None] = {}
    fora_do_ar, lancados = False, 0
    for evento in _abertos(con):
        if so is not None and evento["ticker"] not in so:
            continue
        raiz = evento["ticker"][:4]
        if raiz not in listas:
            listas[raiz] = None
            try:
                if not fora_do_ar:              # uma espera por noite chega
                    listas[raiz] = buscar_b3(raiz)
            except ErroDownload as e:
                fora_do_ar = True
                log.warning("Lista de eventos da B3 fora do ar: %s", e)
            except ErroB3 as e:
                log.warning("Eventos de %s: %s", raiz, e)
        r = _conferir(con, evento, listas[raiz], fechamentos)
        if _gravar(con, evento, r) and isinstance(r, dict):
            lancados += 1
            log.info("%s de %s em %s lançado, fator %s (prova: %s)", r["especie"], evento["ticker"], r["data"], r["fator"], r["prova"])
    return {"lancados": lancados, "pendentes": len(carteira.desdobramentos_pendentes(con))}


REFEITO = {"lancado": True, "situacao": "lancado", "confirmado_ate": None}


def _especie(fator: float) -> str:
    return "grupamento" if fator < 1 else "bonificacao" if fator < 1.5 else "desdobramento"


def _ultima_operacao(con) -> int:
    return con.execute("SELECT COALESCE(MAX(id), 0) FROM inv_operacoes").fetchone()[0]


def _sem_faltar_cotas(con, ticker: str, dia: str, campos: dict, comeco: str) -> None:
    venda = carteira.venda_que_depende_do_evento(con, ticker, dia, campos)
    if venda:
        raise ValueError(f"{comeco}: faltariam cotas para a venda nº {venda['id']} de {ticker}, de {_br(venda['data'])}. "
                         "Confira essa venda em Compras e vendas.")


def desfazer(con, id_: int):
    """A quantidade volta a ser a de antes, e o site não lança esse evento de novo. None se ele não estava lançado.
    ValueError se faltariam cotas para uma venda."""
    banco.criar_tabelas(con)
    with transacao(con):
        r = con.execute("SELECT * FROM inv_desdobramentos WHERE id = ? AND situacao = 'lancado'", (id_,)).fetchone()
        if r is not None:
            _sem_faltar_cotas(con, r["ticker"], r["data"], {"lancado": False}, "Não desfiz")
            con.execute("UPDATE inv_desdobramentos SET situacao = 'desfeito', visto_em = ? WHERE id = ?", (banco.agora(), id_))
    return r


def _conferir_visto(visto: tuple[str, str] | None, hoje: float, ficaria: float) -> None:
    """`visto`: as quantidades que estavam na tela quando a pessoa tocou no botão."""
    if visto is not None and visto != (str(hoje), str(ficaria)):
        raise ValueError(f"Não lancei: as quantidades mudaram desde que a página foi aberta. Agora seria de {quantidade_br(hoje)} para "
                         f"{quantidade_br(ficaria)}. Confira e toque de novo.")


def refazer(con, id_: int, visto: tuple[str, str] | None = None) -> dict | None:
    """Volta a valer o que a pessoa desfez, com `hoje` e `ficaria`. Se nesse meio tempo ela lançou as cotas, recusa; se há
    dúvida, o evento fica suspenso e o aviso volta (`suspenso`). None e ValueError como em `desfazer`."""
    banco.criar_tabelas(con)
    with transacao(con):
        r = next((d for d in desfeitos(con) if d["ajuste"] == id_), None)
        if r is None:
            return None
        if r["na_lista"]:
            raise ValueError("Não lancei de novo: as cotas novas já estão na sua lista, sem custo, e contariam duas vezes.")
        _conferir_visto(visto, r["hoje"], r["ficaria"])
        _sem_faltar_cotas(con, r["ticker"], r["data"], REFEITO, "Não lancei de novo")
        con.execute("UPDATE inv_desdobramentos SET situacao = 'lancado', visto_em = ?, confirmado_ate = NULL WHERE id = ?", (banco.agora(), id_))
        # senão o aviso ficaria escondido se surgisse uma dúvida
        con.execute("DELETE FROM inv_avisos_dispensados WHERE ticker = ? AND data IN (?, ?)", (r["ticker"], r["data"], r["data_yahoo"]))
    return r


def confirmar(con, ticker: str, dia: str, visto: tuple[str, str] | None = None) -> dict | None:
    """Lança um evento pendente ou suspenso porque a pessoa conferiu e mandou. Devolve o aviso que estava na tela, ou
    None se ele já não estava aberto. ValueError se faltariam cotas para uma venda ou se as quantidades não são mais as que
    ela viu."""
    banco.criar_tabelas(con)
    with transacao(con):
        evento = next((d for d in carteira.desdobramentos_pendentes(con) if d["ticker"] == ticker and dia in d["datas"]), None)
        if evento is None:
            return None
        _conferir_visto(visto, evento["hoje"], evento["ficaria"])
        fator, agora = _exato(evento["fator"]), banco.agora()
        campos = {"lancado": True, "confirmado_ate": _ultima_operacao(con)}
        _sem_faltar_cotas(con, ticker, dia, campos, "Não lancei")
        especie = evento.get("especie") or _especie(fator)
        # quem mandou lançar já sabe: não precisa de mensagem nem do aviso na tela
        con.execute(
            "INSERT INTO inv_desdobramentos (ticker, data_yahoo, data, fator, situacao, especie, prova, criado_em, avisado_em, visto_em, "
            "confirmado_ate) VALUES (?, ?, ?, ?, 'lancado', ?, 'pessoa', ?, ?, ?, ?) ON CONFLICT (ticker, data_yahoo) DO UPDATE SET "
            "situacao = 'lancado', especie = excluded.especie, prova = 'pessoa', motivo = NULL, avisado_em = excluded.avisado_em, "
            "visto_em = excluded.visto_em, suspenso_em = NULL, confirmado_ate = excluded.confirmado_ate",
            (ticker, evento.get("data_yahoo") or evento["data"], evento["data"], fator, especie, agora, agora, agora, campos["confirmado_ate"]))
    return evento


def desfeitos(con) -> list[dict]:
    """Os desfeitos e os de aviso dispensado, no formato de uma operação sem dinheiro, para a lista de compras e vendas.

    Nos desfeitos: `hoje` e `ficaria` (cotas, se refizer), `suspenso` (refazer só traria o aviso de volta) e `na_lista` (a
    pessoa já lançou as cotas)."""
    vazio = {"id": None, "operacao": "ajuste", "corretora": None, "quantidade": 0.0, "preco": 0, "valor": 0, "taxas": 0}
    saida = [{**d, **vazio, "ajuste": None, "situacao": "dispensado", "especie": _especie(d["fator"])} for d in carteira.dispensados(con)]
    linhas = con.execute("SELECT * FROM inv_desdobramentos WHERE situacao = 'desfeito'").fetchall()
    cotas = {p.ticker: p.quantidade for p in carteira.calcular(con)} if linhas else {}
    for r in linhas:
        e, ficaria = carteira.simular(con, r["ticker"], r["data"], REFEITO)
        saida.append({**dict(r), **vazio, "ajuste": r["id"], "hoje": cotas.get(r["ticker"], 0.0), "ficaria": ficaria,
                      "suspenso": bool(e and e["suspenso"]), "na_lista": bool(e and e["lancamento"] == "pessoa")})
    return saida


def sao_outras_cotas(con, id_: int, ate: int) -> dict | None:
    """A pessoa respondeu que as compras parecidas com o evento (até a de número `ate`, a última que a tela mostrou) são
    outras cotas. Não pergunta mais delas. None se a pergunta já não estava aberta."""
    with transacao(con):
        a = next((a for a in carteira.automaticos(con) if a["ajuste"] == id_ and any(o["id"] == ate for o in a["parecidas"])), None)
        if a is not None:
            con.execute("UPDATE inv_desdobramentos SET confirmado_ate = ?, visto_em = ? WHERE id = ?", (ate, banco.agora(), id_))
    return a


def marcar_vistos(con, ids: list[int]) -> None:
    """O "Entendi" do site."""
    with transacao(con):
        con.executemany("UPDATE inv_desdobramentos SET visto_em = ? WHERE id = ? AND visto_em IS NULL", [(banco.agora(), i) for i in ids])


# ---------------------------------------------------------------- aviso
def _br(dia: str) -> str:
    """Dia e mês; de outro ano, com o ano."""
    return f"{dia[8:10]}/{dia[5:7]}" + ("" if dia[:4] == banco.agora()[:4] else f"/{dia[:4]}")


def muda(fator: float) -> str:
    """'cada cota virou 2', 'cada 10 cotas viraram 1', 'cada 100 cotas viraram 105'."""
    if fator > 1 and abs(fator - round(fator)) < 1e-6:
        return f"cada cota virou {round(fator)}"
    if fator < 1 and abs(1 / fator - round(1 / fator)) < 1e-3:
        return f"cada {quantidade_br(round(1 / fator))} cotas viraram 1"
    return f"cada 100 cotas viraram {quantidade_br(round(100 * fator, 2))}"


COMPARE = "Compare com a sua corretora."
SEM_CORRETORA = "Parte das cotas está sem corretora anotada e foi arredondada à parte: pode haver diferença de uma cota."
IMPOSTO = "Para o imposto de renda o custo pode ser outro, porque a empresa informa um valor por cota."


MESMA_COISA = {"desdobramento": "for o desdobramento", "bonificacao": "for a bonificação"}


def compras_parecidas(a: dict) -> str:
    """Pelo preço são compras comuns, mas têm a quantidade do evento: só a pessoa sabe."""
    if not a["parecidas"]:
        return ""
    lista = " e ".join(f"uma compra de {quantidade_br(o['quantidade'])} em {_br(o['data'])}" for o in a["parecidas"])
    return f"Você também tem {lista}: se {MESMA_COISA.get(a['especie'], 'for o mesmo evento')}, toque em Desfazer o automático em Investimentos; se não, em São outras cotas."


def texto(a: dict) -> str:
    """O que foi feito com um dos itens de `carteira.automaticos`."""
    partes = [f"{carteira.NOMES_ESPECIE[a['especie']]} de {a['ticker']} em {_br(a['data'])}: {muda(a['fator'])}.",
              f"Você tinha {quantidade_br(a['antes'])}, {'agora tem' if a['agora'] else 'passou a ter'} {quantidade_br(a['depois'])}."]
    if a["depois"] > 0:
        partes.append(f"O preço médio foi de {brl(round(a['pm_antes']))} para {brl(round(a['pm_depois']))}. O total investido não mudou.")
    if a["fracao"] > 1e-4:
        partes.append("Sobrou uma fração de cota, que costuma ser paga em dinheiro mais tarde. Esse valor não foi lançado.")
    if a["especie"] == "bonificacao":
        partes.append(f"As cotas novas entraram com custo zero. {IMPOSTO}")
    if a["a_parte"]:
        partes.append(SEM_CORRETORA)
    if a["avulsas"]:
        partes.append(f"Perto dessa data há também {quantidade_br(a['avulsas'])} sem custo na sua lista, que continuam somando. Se já eram "
                      "deste evento, apague essas ou desfaça este lançamento.")
    if a["parecidas"]:
        partes.append(compras_parecidas(a))
    if a["antigo"]:
        partes.append(COMPARE)
    return " ".join(partes)


def _mensagem(itens: list[dict]) -> str:
    if len(itens) == 1:
        return f"{texto(itens[0])}\n\nFoi lançado sozinho. Se estiver errado, desfaça em Investimentos, no site."
    linhas = [f"• {carteira.NOMES_ESPECIE[a['especie']]} de {a['ticker']} em {_br(a['data'])}: {quantidade_br(a['antes'])} → {quantidade_br(a['depois'])} cotas"
              for a in itens[:MAXIMO_NO_RESUMO]]
    if len(itens) > MAXIMO_NO_RESUMO:
        linhas.append(f"• e mais {len(itens) - MAXIMO_NO_RESUMO}")
    fim = ["O total investido não mudou, só a quantidade e o preço médio."]
    if any(a["fracao"] > 1e-4 for a in itens):
        fim.append("Fração de cota costuma ser paga em dinheiro mais tarde, e esse valor não foi lançado.")
    if any(a["especie"] == "bonificacao" for a in itens):
        fim.append(f"As bonificações entraram com custo zero. {IMPOSTO}")
    if any(a["a_parte"] for a in itens):
        fim.append("Onde há cotas sem corretora anotada, elas foram arredondadas à parte: pode haver diferença de uma cota.")
    fim += [f"{a['ticker']}: {compras_parecidas(a)}" for a in itens if a["parecidas"]][:5]
    if any(a["antigo"] for a in itens):
        fim.append(COMPARE)
    fim.append("Se algum estiver errado, desfaça em Investimentos, no site.")
    return "\n".join([f"Lancei sozinho {len(itens)} mudanças de quantidade nos seus investimentos:", *linhas, "", " ".join(fim)])


def _mensagem_suspensos(itens: list[dict]) -> str:
    linhas = [f"• {carteira.NOMES_ESPECIE[d['especie']]} de {d['ticker']} em {_br(d['data'])}: agora {quantidade_br(d['hoje'])} cotas. {d['motivo']}"
              for d in itens[:MAXIMO_NO_RESUMO // 3]]
    if len(itens) > len(linhas):
        linhas.append(f"• e mais {len(itens) - len(linhas)}")
    return "\n".join(["Tirei da conta o que eu tinha lançado sozinho, porque surgiu uma dúvida:", *linhas, "",
                      "Abra Investimentos, no site, compare com a sua corretora e toque em Lançar ou em Dispensar."])


def _mandar(con, itens: list[dict], coluna: str, mensagem: Callable[[list[dict]], str]) -> int:
    """Uma mensagem com os que ainda não têm `coluna`. Marca antes de enviar: duas rotinas juntas não mandam a mesma."""
    with transacao(con):
        meus = [a for a in itens if con.execute(
            f"UPDATE inv_desdobramentos SET {coluna} = ? WHERE id = ? AND {coluna} IS NULL", (banco.agora(), a["id_evento"])).rowcount]
    if not meus or avisos.enviar(mensagem(meus)):
        return len(meus)
    with transacao(con):        # não saiu: tenta na próxima vez
        con.executemany(f"UPDATE inv_desdobramentos SET {coluna} = NULL WHERE id = ?", [(a["id_evento"],) for a in meus])
    return 0


def avisar(con) -> int:
    """Conta no Telegram, uma vez só, o que foi lançado (numa mensagem) e o que saiu da conta (em outra). Devolve quantos
    eventos elas trouxeram. O que saiu e depois voltou é contado de novo, porque a quantidade mudou."""
    valem = [{**a, "id_evento": a["ajuste"]} for a in carteira.automaticos(con)]
    suspensos = [{**d, "id_evento": d["id"]} for d in carteira.desdobramentos_pendentes(con) if d["suspenso"]]
    with transacao(con):
        con.executemany("UPDATE inv_desdobramentos SET suspenso_em = NULL, avisado_em = NULL, visto_em = NULL "
                        "WHERE id = ? AND suspenso_em IS NOT NULL", [(a["ajuste"],) for a in valem])
    return _mandar(con, valem, "avisado_em", _mensagem) + _mandar(con, suspensos, "suspenso_em", _mensagem_suspensos)


def em_aberto(con, ticker: str | None = None, ate: str = "9999") -> str:
    """Uma frase para as telas que mostram números da carteira, se há evento pendente, em dúvida ou com uma compra parecida
    sem resposta. Vazio se não há."""
    abertos = carteira.desdobramentos_pendentes(con) + [a for a in carteira.automaticos(con) if a["parecidas"]]
    nomes = sorted({d["ticker"] for d in abertos if ticker in (None, d["ticker"]) and d["data"] <= ate})
    if not nomes:
        return ""
    lista = ", ".join(nomes[:3]) + (f" e mais {len(nomes) - 3}" if len(nomes) > 3 else "")
    return f"A quantidade de {lista} pode estar errada: falta conferir um desdobramento, bonificação ou grupamento em Investimentos."


# ---------------------------------------------------------------- no dia do evento
def saltos(con) -> list[dict]:
    """Ativos da carteira cujo preço mudou demais de um pregão para o outro sem nenhum evento conhecido que explique.
    Pode ser um desdobramento que o Yahoo ainda não informou. [{"ticker", "data", "antes", "agora"}], em centavos."""
    saida = []
    for p in carteira.calcular(con):
        c = con.execute("SELECT data, preco FROM inv_cotacoes WHERE ticker = ? AND fonte = 'yahoo' AND preco > 0 AND data IS NOT NULL",
                        (p.ticker,)).fetchone()
        r = c and con.execute("SELECT data, fechamento FROM inv_precos_dia WHERE ticker = ? AND data < ? AND fechamento > 0 "
                              "ORDER BY data DESC LIMIT 1", (p.ticker, c["data"])).fetchone()
        if not r or dias_entre(r["data"], c["data"]) > DIAS_PREGAO or abs(math.log(c["preco"] / (100 * r["fechamento"]))) < math.log(SALTO):
            continue
        if not con.execute("SELECT 1 FROM inv_eventos_cota WHERE ticker = ? AND tipo = 'desdobramento' AND data > ? UNION ALL "
                           "SELECT 1 FROM inv_desdobramentos WHERE ticker = ? AND data > ?", (p.ticker, r["data"]) * 2).fetchone():
            saida.append({"ticker": p.ticker, "data": c["data"], "antes": round(100 * r["fechamento"]), "agora": c["preco"]})
    return saida


def texto_salto(s: dict) -> str:
    caiu = s["agora"] < s["antes"]
    return (f"O preço de {s['ticker']} {'caiu' if caiu else 'subiu'} de {brl(s['antes'])} para {brl(s['agora'])} de um pregão para o outro. "
            f"Pode ser um {'desdobramento' if caiu else 'grupamento'}, que muda também a quantidade de cotas. Se for, o valor deste ativo "
            f"aparece {'menor' if caiu else 'maior'} que o real até a confirmação chegar. O site confere sozinho.")


def conferir_agora(con, so: set[str] | None = None) -> None:
    """Busca os eventos e preços, lança o que se confirma e avisa. É a parte da rotina da noite que o site e o Telegram
    também fazem. `so`: só destes ativos."""
    from cerebro.investimentos import historico
    for nome, etapa in (("histórico", lambda: historico.atualizar(con, so=so)), ("lançamento", lambda: lancar(con, so=so)),
                        ("aviso", lambda: avisar(con))):
        try:
            log.info("%s: %s", nome, etapa())
        except Exception:
            con.rollback()
            log.exception("Desdobramentos, %s: falhou", nome)


def rever(con, ticker: str | None = None, espera: float = ESPERA) -> None:
    """Uma operação mudou: se deixou um evento em aberto, busca agora o que falta (o preço da época, a lista da B3). Roda
    à parte e espera um pouco, para quem responde já mostrar a quantidade certa; se demorar, termina sozinho. No Telegram a
    espera é zero: um comando de cada vez, e o /parar não pode ficar atrás do Yahoo."""
    so = {d["ticker"] for d in carteira.desdobramentos_pendentes(con) if ticker in (None, d["ticker"])}
    if not so:
        return
    caminho = pessoal_db.CAMINHO_PADRAO

    def rodar() -> None:
        try:
            with closing(pessoal_db.conectar(caminho)) as outra:
                conferir_agora(outra, so)
        except Exception:
            log.exception("A conferência depois de uma operação falhou")
    linha = threading.Thread(target=rodar, daemon=True)
    linha.start()
    linha.join(espera)
