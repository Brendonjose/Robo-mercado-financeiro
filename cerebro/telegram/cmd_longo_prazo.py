"""Conversa do robô de longo prazo no Telegram: o objetivo do mês e as decisões do relatório (desenho, seção 3.1).

/objetivo      começa (ou recomeça) as perguntas do mês
/longoprazo    resumo: pedido, metas e quem passa hoje

A conversa fica em data/pessoal.db (lp_conversa): continua depois de um reinício do bot, e o agendamento pode mandar
a primeira pergunta. O dado de cada botão leva o mês, o número da conversa e a pergunta: botão velho é reconhecido e
não grava nada. O pedido só vale depois do Confirmar.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
import sqlite3
import zlib
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import cached_property, wraps

from cerebro.investimentos import banco as inv
from cerebro.investimentos.banco import sem_acento
from cerebro.longo_prazo import analise as regras
from cerebro.longo_prazo import busca, ciclo, mercado, metas, objetivo, textos, vigia
from cerebro.longo_prazo.objetivo import Objetivo
from cerebro.longo_prazo.selo import carregar_limites
from cerebro.telegram import comandos
from comum import pessoal_db
from comum.datas import mes_e_ano
from comum.dinheiro import brl, quantidade
from comum.estado import FUSO

log = logging.getLogger("telegram_bot")

PASSOS = ("setor", "tipo", "dividendo", "pl", "roe", "valor", "fim")
CAMPO = {"setor": "setor", "tipo": "tipo", "dividendo": "dy_min", "pl": "pl_max", "roe": "roe_min", "valor": "valor"}
Botoes = list[list[tuple[str, str]]]

LIVRE = "Tanto faz"
TIPOS = {"acoes": "Só ações", "fiis": "Só fundos imobiliários (FIIs)", "ambos": "Os dois"}
DIVIDENDOS = (6, 8, 9.6, 12)                    # % ao ano
PLS, ROES = (6, 10, 15), (10, 12, 15, 20)
VALORES = (30000, 50000, 100000)                # centavos
PL_MAXIMO = 1000                                # acima disso, é erro de digitação
MAX_SETORES = 8                                 # botões de setor numa mensagem
PULAR = {"tanto faz", "pular", "qualquer", "qualquer um", "qualquer uma"}
# palavras que podem acompanhar o número digitado; qualquer outra é sinal de que não era uma resposta
SOLTAS = {"por", "ao", "a", "de", "r", "real", "reais", "pl", "p", "l", "roe", "uns", "x", "vez", "vezes"}
PISO = {"pelo", "menos", "no", "minimo"}        # nos mínimos: "pelo menos 8%"
TETO = {"ate", "no", "maximo"}                  # no P/L: "até 10"
MES, ANO = {"mes", "mensal", "mensais", "am"}, {"ano", "anual", "anuais", "aa"}
NAO_PASSA = "Não entendi"


@dataclass(frozen=True)
class Resposta:
    texto: str
    botoes: Botoes = field(default_factory=list)

    def teclado(self):
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        if not self.botoes:
            return None
        return InlineKeyboardMarkup([[InlineKeyboardButton(nome, callback_data=dado) for nome, dado in linha]
                                     for linha in self.botoes])


class _DeNovo(Exception):
    """A resposta não serviu: explica e continua na mesma pergunta. `opcoes`: botões no lugar dos normais."""

    def __init__(self, texto: str, opcoes: Botoes | None = None):
        super().__init__(texto)
        self.texto, self.opcoes = texto, opcoes


def _agora() -> datetime:
    return datetime.now(FUSO)


def _mes() -> str:
    return _agora().strftime("%Y-%m")


# ---------- a conversa guardada ----------

@dataclass(frozen=True)
class Conversa:
    mes: str
    vez: int            # aumenta a cada recomeço: separa os botões de agora dos antigos
    passo: str
    respostas: dict     # campos de Objetivo já respondidos
    aberta: bool


def _criar_tabela(con: sqlite3.Connection) -> None:
    con.execute("""
    CREATE TABLE IF NOT EXISTS lp_conversa (
        mes TEXT PRIMARY KEY,
        vez INTEGER NOT NULL,
        passo TEXT NOT NULL,
        respostas TEXT NOT NULL,        -- JSON
        aberta INTEGER NOT NULL)""")


def _ler(con: sqlite3.Connection, mes: str) -> Conversa | None:
    _criar_tabela(con)
    c = con.execute("SELECT * FROM lp_conversa WHERE mes = ?", (mes,)).fetchone()
    return Conversa(c["mes"], c["vez"], c["passo"], json.loads(c["respostas"]), bool(c["aberta"])) if c else None


def _guardar(con: sqlite3.Connection, c: Conversa) -> Conversa:
    with con:
        con.execute("INSERT OR REPLACE INTO lp_conversa VALUES (?, ?, ?, ?, ?)",
                    (c.mes, c.vez, c.passo, json.dumps(c.respostas, ensure_ascii=False), int(c.aberta)))
    return c


def _nova(con: sqlite3.Connection, mes: str) -> Conversa:
    velha = _ler(con, mes)
    return _guardar(con, Conversa(mes, velha.vez + 1 if velha else 1, PASSOS[0], {}, True))


def sem_confirmacao(con: sqlite3.Connection, mes: str) -> Objetivo | None:
    """O pedido com o que ele respondeu e não confirmou; o resto, tanto faz. None se não respondeu nada."""
    c = _ler(con, mes)
    if c is None or not c.aberta or not c.respostas.keys() - {"achados"}:
        return None
    return _pedido(c, _Dados(con))


def encerrar(con: sqlite3.Connection, mes: str) -> None:
    """O robô assumiu o pedido: texto solto volta a ficar sem resposta."""
    _criar_tabela(con)
    with con:
        con.execute("UPDATE lp_conversa SET aberta = 0 WHERE mes = ?", (mes,))


# ---------- dados ----------

class _Dados:
    """Selos e análise da carteira, lidos só quando a pergunta precisa. Sem a rotina da noite, a conversa segue."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    @cached_property
    def _mercado(self) -> tuple[list[dict], dict | None]:
        inv.criar_tabelas(self.con)
        try:
            with closing(mercado.conectar()) as con_m:
                selos = ciclo.ler_selos(self.con, con_m)
                return selos, ciclo.analisar_carteira(self.con, con_m, selos, carregar_limites(), _agora().date())
        except Exception:
            if vigia.problema():
                raise
            log.exception("Os selos não puderam ser lidos")
            return [], regras.analisar(self.con, [], carregar_limites(), _agora().date())

    @property
    def selos(self) -> list[dict]:
        return self._mercado[0]

    @property
    def analise(self) -> dict:
        return self._mercado[1]

    @cached_property
    def setores(self) -> list[str]:
        """Nomes oficiais, em ordem alfabética."""
        return sorted({regras.setor_do_selo(s) for s in self.selos} - {regras.SEM_SETOR}, key=sem_acento)

    @cached_property
    def valor_padrao(self) -> int:
        return objetivo.efetivo(self.con, _mes()).valor


def _pedido(c: Conversa, dados: _Dados) -> Objetivo:
    """O pedido com o que já foi respondido; o resto, tanto faz."""
    o = Objetivo(c.mes, None, "ambos", None, None, None, dados.valor_padrao)
    return replace(o, **{k: v for k, v in c.respostas.items() if k != "achados"})


# ---------- botões ----------

def _codigo(texto: str) -> str:
    """Nome de setor pode não caber nos 64 bytes do botão: vai um código curto."""
    return f"{zlib.crc32(texto.encode()):08x}"


def _numero(v: float) -> str:
    return f"{v:g}".replace(".", ",")


def _enderecar(c: Conversa, opcoes: Botoes) -> Botoes:
    return [[(nome, f"lp|{c.mes}|{c.vez}|{c.passo}|{valor}") for nome, valor in linha] for linha in opcoes]


def _aos_pares(opcoes: list[tuple[str, str]]) -> Botoes:
    return [opcoes[n:n + 2] for n in range(0, len(opcoes), 2)]


def _opcoes(passo: str, dados: _Dados) -> Botoes:
    livre = [(LIVRE, "livre")]
    if passo == "setor":
        classicos = [(nome[:1].upper() + nome[1:], "c" + _codigo(nome))
                     for nome in carregar_limites()["carteira"]["setores_classicos"] if busca.achar_setor(nome, dados.selos)]
        return [[("Qualquer um (tanto faz)", "livre")], [("O que falta na minha carteira", "falta")], *_aos_pares(classicos)]
    if passo == "tipo":
        return [[(nome, valor)] for valor, nome in TIPOS.items()] + [livre]
    if passo == "dividendo":
        return [[(textos.dividendo_nos_dois(v / 100), f"a{v:g}")] for v in DIVIDENDOS] + [livre]
    if passo == "pl":
        return [[(f"Até {v}", str(v)) for v in PLS], livre]
    if passo == "roe":
        return [[(f"{v}%", str(v)) for v in ROES], livre]
    if passo == "valor":
        valores = sorted({*VALORES, dados.valor_padrao})
        return [*_aos_pares([(brl(v), str(v)) for v in valores]), [(f"{LIVRE} ({brl(dados.valor_padrao)})", "livre")]]
    if passo == "ninguem":
        return [[("Afrouxar", "afrouxar"), ("Manter", "sim")], [("Refazer", "refazer")]]
    return [[("Confirmar", "sim"), ("Refazer", "refazer")]]


# ---------- perguntas ----------

PERGUNTAS = {
    "setor": "Qual setor? Toque num botão ou escreva o nome (ex.: saneamento).",
    "tipo": "Que tipo: ações, fundos imobiliários (FIIs) ou os dois?",
    "dividendo": "Qual o dividendo mínimo? Os botões são por ano. Se escrever outro número, diga se é por mês ou por ano "
                 "(ex.: 0,8 por mês).",
    "pl": "Qual o P/L máximo? É o preço dividido pelo lucro por ação: quanto menor, mais barata. Não vale para FII. "
          "Toque num botão ou escreva o número.",
    "roe": "Qual o ROE mínimo? É o lucro sobre o patrimônio da empresa, por ano (é o que você chama de ROI). "
           "Não vale para FII. Toque num botão ou escreva o número.",
    "valor": "Quanto vai investir neste mês? Toque num botão ou escreva o valor.",
}


def _resumo_do_pedido(c: Conversa, dados: _Dados) -> str:
    o = _pedido(c, dados)
    passaram = busca.filtrar(o, dados.selos, dados.analise)
    limites = carregar_limites()
    linhas = [f"📋 Seu pedido de {mes_e_ano(c.mes)}", *(f"{a}: {b}" for a, b in textos.linhas_do_pedido(vars(o))), "",
              objetivo.dentro_da_meta(o, dados.selos, dados.analise)[1]]
    if passaram:
        linhas.append(f"Hoje: {textos.contagem(**busca.contar(passaram))}.")
    elif dados.selos:
        linhas.append(textos.NINGUEM_PASSA)
        proximos = busca.mais_proximos(o, dados.selos, ciclo.MAX_PROXIMOS, dados.analise)
        linhas += ["Os mais próximos:"] if proximos else []
        linhas += [f"• {s['ticker']}: {'; '.join(s['faltou'])}{textos.ressalva_curta(busca.ressalva_dividendo(s, limites))}"
                   for s in proximos]
    return "\n".join([*linhas, "", "Afrouxar volta só ao que não deixou ninguém passar. Manter guarda o pedido assim mesmo."
                      if _ninguem_passa(c, dados) else "Confirmar guarda o pedido. Refazer começa de novo."])


def _ninguem_passa(c: Conversa, dados: _Dados) -> bool:
    return bool(dados.selos) and not busca.filtrar(_pedido(c, dados), dados.selos, dados.analise)


def _perguntar(c: Conversa, dados: _Dados) -> Resposta:
    if c.passo != "fim":
        return Resposta(PERGUNTAS[c.passo], _enderecar(c, _opcoes(c.passo, dados)))
    opcoes = _opcoes("ninguem" if _ninguem_passa(c, dados) else "fim", dados)
    return Resposta(_resumo_do_pedido(c, dados), _enderecar(c, opcoes))


def pergunta_do_mes(con: sqlite3.Connection, mes: str) -> Resposta:
    """A pergunta em que a conversa do mês está; se não há conversa aberta, começa uma."""
    c = _ler(con, mes)
    return _perguntar(c if c and c.aberta else _nova(con, mes), _Dados(con))


# ---------- entender a resposta ----------
# Cada função devolve os campos de Objetivo, ou levanta _DeNovo.

def _campos_livres(passo: str, dados: _Dados) -> dict:
    return {"setor": {"setor": None, "o_que_falta": False}, "tipo": {"tipo": "ambos"}, "dividendo": {"dy_min": None},
            "pl": {"pl_max": None}, "roe": {"roe_min": None}, "valor": {"valor": dados.valor_padrao}}[passo]


def _um_numero(texto: str, extras: set[str] = frozenset()) -> tuple[float, set[str]]:
    """O único número do texto e as palavras em volta. ValueError se há dois números ou palavra que não combina."""
    texto = re.sub(r"\ba\.\s?([ma])\b\.?", r"a\1", sem_acento(texto).lower().replace("−", "-"))     # "a.m." -> "am"
    numeros = re.findall(r"-?\d(?:[\d.,]*\d)?", texto)
    palavras = set(re.findall(r"[a-z]+|%", re.sub(r"-?\d[\d.,]*", " ", texto)))
    if len(numeros) != 1 or palavras - SOLTAS - extras or ("menos" in palavras) != ("pelo" in palavras):
        raise ValueError(texto)
    return quantidade(numeros[0]), palavras


def _dividendo(por_ano: float) -> dict:
    """`por_ano` em %. Por mês vira por ano vezes 12, sem juros."""
    if not 0 < por_ano <= 100:
        raise ValueError(por_ano)
    return {"dy_min": round(por_ano / 100, 6)}


def _dividendo_digitado(texto: str) -> dict:
    n, palavras = _um_numero(texto, MES | ANO | PISO | {"%"})
    if palavras & MES:
        return _dividendo(12 * n)
    campos = _dividendo(n)
    if palavras & ANO or 12 * n > 100:          # 9,6% por mês seria 115% ao ano: só pode ser por ano
        return campos
    raise _DeNovo(f"{_numero(n)}% é por mês ou por ano?",
                  [[(f"Por mês: dá {_numero(round(12 * n, 4))}% ao ano", f"m{n!r}")],
                   [(f"Por ano: dá {_numero(round(n / 12, 2))}% ao mês", f"a{n!r}")]])


def _faixa(campo: str, n: float, maximo: float, divide: int = 1) -> dict:
    if not 0 < n <= maximo:
        raise ValueError(n)
    return {campo: round(n / divide, 6)}


def _roe_digitado(texto: str) -> dict:
    n, palavras = _um_numero(texto, ANO | PISO | {"%"})
    campos = _faixa("roe_min", n, 100, divide=100)
    if n >= 1 or "%" in palavras:
        return campos
    inteiro = round(100 * n, 4)                 # 0,15 costuma ser 15% escrito em fração
    raise _DeNovo(f"Você quis dizer {_numero(inteiro)}%?",
                  [[(f"Sim, {_numero(inteiro)}%", repr(inteiro)), (f"Não, é {_numero(n)}%", repr(n))]])


def _valor_digitado(texto: str) -> dict:
    n, palavras = _um_numero(texto, MES | {"mil"})
    return _valor(round(n * (1000 if "mil" in palavras else 1) * 100))


def _valor(v: int) -> dict:
    if not 0 <= v <= inv.LIMITE_VALOR:
        raise ValueError(v)
    return {"valor": v}


def _tipo_digitado(texto: str) -> dict:
    t = sem_acento(texto).lower()
    acoes, fiis = "aco" in t or "acao" in t, "fii" in t or "fundo" in t
    if "dois" in t or "ambos" in t or (acoes and fiis):
        return {"tipo": "ambos"}
    if not acoes and not fiis:
        raise ValueError(texto)
    return {"tipo": "acoes" if acoes else "fiis"}


def _dos_setores(nomes: list[str]) -> dict:
    """O setor já diz o tipo: FII é um setor só, e os outros são de ações."""
    campos = {"setor": busca.juntar_setores(nomes), "o_que_falta": False}
    fiis = regras.SETOR_FII in nomes
    if fiis and len(nomes) > 1:
        return campos
    return {**campos, "tipo": "fiis" if fiis else "acoes"}


def _botoes_de_setor(nomes: list[str]) -> Botoes:
    return [[(nome, "n" + _codigo(nome))] for nome in nomes[:MAX_SETORES]]


def _setor_digitado(texto: str, con: sqlite3.Connection, c: Conversa, dados: _Dados) -> dict:
    """Nunca segue direto: uma palavra pode ter achado só parte do que ele quis dizer."""
    sair = [[(LIVRE, "livre")]]
    if not dados.setores:
        raise _DeNovo("Ainda não tenho a lista de setores: ela chega com a rotina da noite.",
                      [[("O que falta na minha carteira", "falta")], *sair])
    achados = busca.achar_setor(texto, dados.selos)
    if not achados:
        simples = {sem_acento(nome): nome for nome in dados.setores}
        perto = [simples[n] for n in difflib.get_close_matches(sem_acento(texto), simples, 4, 0.4)]
        classicos = [n for nome in carregar_limites()["carteira"]["setores_classicos"]
                     for n in busca.achar_setor(nome, dados.selos)]
        opcoes = list(dict.fromkeys([*perto, *classicos])) or dados.setores
        raise _DeNovo(f"Não achei o setor “{texto[:40]}”. Escolha um destes ou escreva de outro jeito.",
                      _botoes_de_setor(opcoes) + sair)
    _guardar(con, replace(c, respostas={**c.respostas, "achados": achados}))
    if len(achados) == 1:
        raise _DeNovo(f"Setor que achei: {achados[0]}. É esse? Se não for, escreva de outro jeito.",
                      [[(f"Sim, {achados[0]}", "n" + _codigo(achados[0]))], *sair])
    nomes = "\n".join(f"• {n}" for n in achados[:20]) + (f"\ne mais {len(achados) - 20}" if len(achados) > 20 else "")
    raise _DeNovo(f"Setores que achei:\n{nomes}\nQuer todos ou só um? Se não for isso, escreva de outro jeito.",
                  [[(f"Todos os {len(achados)}", "t" + _codigo(busca.juntar_setores(achados)))],
                   *_botoes_de_setor(achados), *sair])


def _setor_do_botao(valor: str, c: Conversa, dados: _Dados) -> dict:
    if valor == "falta":
        return {"setor": None, "o_que_falta": True}
    tipo, codigo = valor[:1], valor[1:]
    achados = c.respostas.get("achados") or []
    if tipo == "t" and achados and _codigo(busca.juntar_setores(achados)) == codigo:
        return _dos_setores(achados)
    if tipo == "n":
        nomes = [n for n in dados.setores if _codigo(n) == codigo]
    else:
        nomes = [n for nome in carregar_limites()["carteira"]["setores_classicos"] if tipo == "c" and _codigo(nome) == codigo
                 for n in busca.achar_setor(nome, dados.selos)]
    if not nomes:
        raise _DeNovo("Esse botão era de outra busca de setor. Escolha de novo.")
    return _dos_setores(nomes)


def _entender_texto(texto: str, con: sqlite3.Connection, c: Conversa, dados: _Dados) -> dict:
    if c.passo == "fim":
        raise _DeNovo(f"{NAO_PASSA}. Toque num dos botões.")
    if sem_acento(texto).lower().strip(" .!") in PULAR:
        return _campos_livres(c.passo, dados)
    if c.passo == "setor":
        return _setor_digitado(texto, con, c, dados)
    try:
        if c.passo == "tipo":
            return _tipo_digitado(texto)
        if c.passo == "dividendo":
            return _dividendo_digitado(texto)
        if c.passo == "pl":
            return _faixa("pl_max", _um_numero(texto, TETO)[0], PL_MAXIMO)
        return _roe_digitado(texto) if c.passo == "roe" else _valor_digitado(texto)
    except ValueError:
        raise _DeNovo(f"{NAO_PASSA} “{texto[:40]}”.") from None


def _entender_botao(valor: str, c: Conversa, dados: _Dados) -> dict:
    if valor == "livre":
        return _campos_livres(c.passo, dados)
    if c.passo == "setor":
        return _setor_do_botao(valor, c, dados)
    if c.passo == "tipo":
        return {"tipo": valor}
    if c.passo == "dividendo":
        return _dividendo(float(valor[1:]) * (12 if valor[0] == "m" else 1))
    if c.passo == "pl":
        return _faixa("pl_max", float(valor), PL_MAXIMO)
    if c.passo == "roe":
        return _faixa("roe_min", float(valor), 100, divide=100)
    return _valor(int(valor))


# ---------- andar ----------

def _seguinte(respostas: dict) -> str:
    """A primeira pergunta ainda sem resposta (o setor já responde o tipo). FII não tem P/L nem ROE."""
    nao_vale = {"pl", "roe"} if respostas.get("tipo") == "fiis" else set()
    return next((p for p in PASSOS[:-1] if CAMPO[p] not in respostas and p not in nao_vale), PASSOS[-1])


def _afrouxar(con: sqlite3.Connection, c: Conversa, dados: _Dados) -> Resposta:
    """Pergunta de novo só o que não deixou ninguém passar. Conversa de número novo: o resumo de antes não vale mais."""
    tirar = set(objetivo.filtros_para_afrouxar(_pedido(c, dados), dados.selos, dados.analise))
    if "setor" in tirar:
        tirar |= {"o_que_falta"} | ({"tipo"} if c.respostas.get("setor") else set())        # o tipo veio do setor
    respostas = {k: v for k, v in c.respostas.items() if k not in tirar}
    return _perguntar(_guardar(con, replace(c, vez=c.vez + 1, respostas=respostas, passo=_seguinte(respostas))), dados)


def _aviso_da_meta(antes: Conversa, depois: Conversa, dados: _Dados) -> str:
    """Uma linha se esta resposta bateu de frente com a meta de longo prazo; o que já foi dito não se repete."""
    (_, era), (dentro, frase) = (objetivo.dentro_da_meta(_pedido(c, dados), dados.selos, dados.analise)
                                 for c in (antes, depois))
    return "" if dentro or frase == era else f"⚠️ {frase}"


ROTULOS = {"setor": "Setor", "tipo": "Tipo", "dividendo": "Dividendo mínimo", "pl": "P/L máximo", "roe": "ROE mínimo",
           "valor": "Valor do mês"}


def _andar(con: sqlite3.Connection, c: Conversa, campos: dict, dados: _Dados) -> Resposta:
    """Guarda a resposta, repete o que foi entendido e faz a pergunta seguinte."""
    respostas = {k: v for k, v in {**c.respostas, **campos}.items() if k != "achados"}
    if respostas.get("tipo") == "fiis":
        respostas = {k: v for k, v in respostas.items() if k not in ("pl_max", "roe_min")}
    nova = _guardar(con, replace(c, respostas=respostas, passo=_seguinte(respostas)))
    ditos = dict(textos.linhas_do_pedido(vars(_pedido(nova, dados))))
    linhas = [f"✅ {ROTULOS[c.passo]}: {ditos[ROTULOS[c.passo]]}."]
    if c.passo == "setor" and "tipo" in campos:
        linhas.append(f"Esse setor é só de {ditos['Tipo']}, então já marquei o tipo.")
    linhas += filter(None, [_aviso_da_meta(c, nova, dados)])
    r = _perguntar(nova, dados)
    return Resposta("\n".join([*linhas, "", r.texto]), r.botoes)


def _de_novo(c: Conversa, erro: _DeNovo, dados: _Dados) -> Resposta:
    if erro.opcoes is not None:
        return Resposta(erro.texto, _enderecar(c, erro.opcoes))
    r = _perguntar(c, dados)
    return Resposta(erro.texto if c.passo == "fim" else f"{erro.texto} {r.texto}", r.botoes)


def _confirmar(con: sqlite3.Connection, c: Conversa, dados: _Dados) -> Resposta:
    objetivo.gravar(con, _pedido(c, dados))
    _guardar(con, replace(c, aberta=False))
    return Resposta(f"✅ Pedido de {mes_e_ano(c.mes)} guardado. {ciclo.frase_da_entrega(con, c.mes, _agora())} "
                    "Para mudar, mande /objetivo.")


# ---------- entradas do bot ----------

def _con():
    con = pessoal_db.conectar()
    ciclo.criar_tabelas(con)
    return closing(con)


def _explica(acao):
    """Arquivo dos limites ou banco estragado: a resposta diz qual é e onde está o conserto."""
    @wraps(acao)
    def com_explicacao(*args):
        try:
            return acao(*args)
        except Exception:
            ruim = vigia.problema()
            if not ruim:
                raise
            log.exception("Longo prazo parado")
            return Resposta(f"⚠️ {ruim.texto}")
    return com_explicacao


@_explica
def comecar() -> Resposta:
    """/objetivo: começa as perguntas do mês de novo. O pedido que já existe vale até o Confirmar."""
    with _con() as con:
        mes = _mes()
        tem = objetivo.atual(con, mes) is not None
        r = _perguntar(_nova(con, mes), _Dados(con))
    comeco = f"🎯 Pedido de {mes_e_ano(mes)}." + (" O pedido que você já tem vale até você confirmar o novo." if tem else "")
    return Resposta(f"{comeco}\n\n{r.texto}", r.botoes)


@_explica
def responder_texto(texto: str) -> Resposta | None:
    """Texto digitado. None = não há conversa aberta neste mês: o bot fica quieto, como sempre."""
    with _con() as con:
        c = _ler(con, _mes())
        if c is None or not c.aberta:
            return None
        dados = _Dados(con)
        try:
            return _andar(con, c, _entender_texto(texto, con, c, dados), dados)
        except _DeNovo as erro:
            return _de_novo(c, erro, dados)


def _botao_da_conversa(con: sqlite3.Connection, mes: str, vez: int, passo: str, valor: str) -> Resposta:
    if mes != _mes():
        return Resposta(f"Este botão é do pedido de {mes_e_ano(mes)}. Nada mudou. Para o pedido deste mês, mande /objetivo.")
    c = _ler(con, mes)
    if c is None or vez != c.vez:
        return Resposta("Este botão é de uma conversa antiga. Nada mudou. Responda à última pergunta ou mande /objetivo.")
    if not c.aberta:
        return Resposta("Este pedido já foi encerrado. Nada mudou. Para fazer outro, mande /objetivo.")
    if passo != c.passo:
        return Resposta("Essa pergunta já foi respondida. Para recomeçar, mande /objetivo.")
    dados = _Dados(con)
    if passo == "fim":
        if valor == "afrouxar":
            return _afrouxar(con, c, dados)
        return _confirmar(con, c, dados) if valor == "sim" else _perguntar(_nova(con, mes), dados)
    try:
        return _andar(con, c, _entender_botao(valor, c, dados), dados)
    except _DeNovo as erro:
        return _de_novo(c, erro, dados)


@_explica
def responder_botao(dado: str) -> Resposta:
    """Toque num botão: "lp|mês|vez|pergunta|valor" na conversa e "lpd|mês|código|decisão" no relatório."""
    antigo = Resposta("Este botão é antigo e não vale mais. Nada mudou.")
    partes = dado.split("|")
    with _con() as con:
        if len(partes) == 5 and partes[0] == "lp" and partes[2].isdigit():
            return _botao_da_conversa(con, partes[1], int(partes[2]), *partes[3:])
        if len(partes) == 4 and partes[0] == "lpd":
            try:
                return Resposta(ciclo.decidir(con, *partes[1:]))
            except ValueError:
                return antigo
    return antigo


@_explica
def texto_resumo() -> Resposta | str:
    """/longoprazo: o pedido que vale, como a carteira está frente às metas e quem passa hoje."""
    with _con() as con:
        mes, dados, limites = _mes(), _Dados(con), carregar_limites()
        o = objetivo.efetivo(con, mes)
        passaram = busca.filtrar(o, dados.selos, dados.analise)
        linhas = [f"🌳 Longo prazo, {mes_e_ano(mes)}", "", "🎯 Pedido", *(f"{a}: {b}" for a, b in textos.linhas_do_pedido(vars(o)))]
        linhas += filter(None, [textos.origem_do_pedido(vars(o))])
        linhas += ["", "🏁 Metas", *(f"{nome}: {atual} (meta {meta})" for nome, atual, meta in
                                     textos.linhas_das_metas(metas.medir(con, _agora().date()), limites["metas"]))]
        hoje = f"Hoje: {textos.contagem(**busca.contar(passaram))}" if passaram else textos.NINGUEM_PASSA
        linhas += ["", f"🏢 {hoje if dados.selos else 'Ainda sem dados do mercado.'}"]
        parado = ciclo.parados_desde(dados.selos, _agora().date(), limites)
        linhas += [f"⏳ Este mês, espere: {textos.dados_parados(parado)}"] if parado else []
        linhas += [f"{textos.ICONES[s['nivel']]} {s['ticker']}, {regras.NOME_NIVEL[s['nivel']]}"
                   + textos.ressalva_curta(busca.ressalva_dividendo(s, limites))
                   for s in busca.primeiros(o, passaram, ciclo.MAX_LISTA)]
        if len(passaram) > ciclo.MAX_LISTA:
            linhas.append(f"e mais {len(passaram) - ciclo.MAX_LISTA}")
        return "\n".join([*linhas, "", ciclo.frase_da_entrega(con, mes, _agora()), "Para mudar o pedido, mande /objetivo."])


def registrar(app, protegido, chat_configurado: str) -> None:
    from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler, filters

    async def atender(update, context, acao) -> None:
        """Só o chat autorizado, como nos comandos; estranho fica sem resposta."""
        chat = update.effective_chat
        if chat is None or not comandos.chat_autorizado(chat.id, chat_configurado):
            log.warning("Botão ou texto RECUSADO de chat não autorizado %s", chat.id if chat else "?")
            return
        try:
            r = acao()
        except Exception:
            log.exception("A conversa do objetivo do mês falhou")
            r = Resposta("⚠️ Não consegui fazer isso agora. O erro ficou registrado no log do servidor.")
        if r is not None:
            await context.bot.send_message(chat_id=chat.id, text=r.texto[:textos.LIMITE_MENSAGEM], reply_markup=r.teclado())

    async def botao(update, context) -> None:
        try:
            await update.callback_query.answer()        # sem isso, o botão fica girando
        except Exception as e:                          # toque de antes de um reinício: o Telegram não aceita mais
            log.info("Toque antigo, sem confirmação do Telegram: %s", type(e).__name__)
        await atender(update, context, lambda: responder_botao(update.callback_query.data or ""))

    async def texto(update, context) -> None:
        await atender(update, context, lambda: responder_texto(update.message.text))

    app.add_handler(CommandHandler("objetivo", protegido(comecar)))
    app.add_handler(CommandHandler("longoprazo", protegido(texto_resumo)))
    app.add_handler(CallbackQueryHandler(botao))
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND, texto))
