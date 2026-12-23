"""Objetivo do mês: o que o Brendon procura e quanto vai investir (desenho, seção 3.1).

Guarda os pedidos em data/pessoal.db (lp_objetivos). Mudar o pedido grava uma linha nova: vale a última do mês.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import astuple, dataclass, fields, replace
from functools import partial
from itertools import combinations

from cerebro.financas.banco import validar_mes
from cerebro.investimentos.banco import LIMITE_VALOR, ErroCampo, agora
from cerebro.longo_prazo import busca
from cerebro.longo_prazo.analise import SEM_SETOR, pct_sem_empate, setor_do_selo
from cerebro.longo_prazo.selo import FOLGA, _curto, _pct, carregar_limites

TIPOS = ("acoes", "fiis", "ambos")
NOMES = {"acoes": "ações", "fiis": "fundos imobiliários", "ambos": "ações e fundos imobiliários"}
NENHUM = {"acoes": "nenhuma ação", "fiis": "nenhum fundo imobiliário", "ambos": "nenhum ativo"}
ORIGENS = ("brendon", "repetido", "padrao")


@dataclass(frozen=True)
class Objetivo:
    """None = tanto faz. dy_min (por ano) e roe_min em fração: 0.08 = 8%."""

    mes: str                    # AAAA-MM
    setor: str | None           # nome oficial, ou vários juntos por busca.juntar_setores
    tipo: str                   # acoes | fiis | ambos
    dy_min: float | None
    pl_max: float | None        # não se aplica a FII
    roe_min: float | None       # não se aplica a FII
    valor: int                  # centavos
    o_que_falta: bool = False   # só o tipo ou setor que a carteira ainda não tem
    origem: str = "brendon"     # brendon | repetido | padrao


CAMPOS = ", ".join(f.name for f in fields(Objetivo))


# ---------- guardar e ler ----------

def criar_tabelas(con: sqlite3.Connection) -> None:
    con.execute("""
    CREATE TABLE IF NOT EXISTS lp_objetivos (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        mes         TEXT NOT NULL,
        setor       TEXT,
        tipo        TEXT NOT NULL,
        dy_min      REAL,
        pl_max      REAL,
        roe_min     REAL,
        valor       INTEGER NOT NULL,       -- centavos
        o_que_falta INTEGER NOT NULL DEFAULT 0,
        origem      TEXT NOT NULL,
        criado_em   TEXT NOT NULL
    )""")


def _conferir(o: Objetivo) -> None:
    validar_mes(o.mes)
    if o.tipo not in TIPOS:
        raise ErroCampo("tipo", "O tipo precisa ser ações, FIIs ou os dois.")
    if o.origem not in ORIGENS:
        raise ErroCampo("origem", "A origem do pedido não é conhecida.")
    for campo, nome in (("dy_min", "dividendo mínimo"), ("roe_min", "ROE mínimo")):
        v = getattr(o, campo)
        if v is not None and not 0 <= v <= 1:
            raise ErroCampo(campo, f"O {nome} precisa estar entre 0% e 100% ao ano.")
    if o.pl_max is not None and not (o.pl_max > 0 and math.isfinite(o.pl_max)):
        raise ErroCampo("pl_max", "O P/L máximo precisa ser maior que zero.")
    if type(o.valor) is not int or not 0 <= o.valor <= LIMITE_VALOR:
        raise ErroCampo("valor", "O valor do mês precisa ser zero ou mais, e no máximo R$ 1 bilhão.")


def gravar(con: sqlite3.Connection, o: Objetivo) -> None:
    _conferir(o)
    criar_tabelas(con)
    with con:
        con.execute(f"INSERT INTO lp_objetivos ({CAMPOS}, criado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (*astuple(o), agora()))


def _ler(con: sqlite3.Connection, resto: str, valores: tuple = ()) -> list[Objetivo]:
    criar_tabelas(con)
    lidos = [Objetivo(*linha) for linha in con.execute(f"SELECT {CAMPOS} FROM lp_objetivos {resto}", valores)]
    return [replace(o, o_que_falta=bool(o.o_que_falta)) for o in lidos]


def atual(con: sqlite3.Connection, mes: str) -> Objetivo | None:
    achados = _ler(con, "WHERE mes = ? ORDER BY id DESC LIMIT 1", (mes,))
    return achados[0] if achados else None


def historico(con: sqlite3.Connection) -> list[Objetivo]:
    """Todos os pedidos, do mais novo ao mais antigo. O primeiro de cada mês é o que vale."""
    return _ler(con, "ORDER BY mes DESC, id DESC")


def efetivo(con: sqlite3.Connection, mes: str) -> Objetivo:
    """O pedido do mês; sem ele, o do último mês que teve pedido; sem nenhum, o padrão (sem filtros). Só lê."""
    achados = _ler(con, "WHERE mes <= ? ORDER BY mes DESC, id DESC LIMIT 1", (mes,))
    if not achados:
        valor = round(carregar_limites()["objetivo"]["valor_padrao"] * 100)
        return Objetivo(mes, None, "ambos", None, None, None, valor, origem="padrao")
    achado = achados[0]
    if achado.mes == mes:
        return achado
    # padrão guardado continua padrão: ninguém pediu aquilo
    return replace(achado, mes=mes, origem="padrao" if achado.origem == "padrao" else "repetido")


# ---------- dentro ou fora da meta ----------

def _livre(o: Objetivo, tipo: str) -> Objetivo:
    """O mesmo pedido sem nenhum filtro."""
    return Objetivo(o.mes, None, tipo, None, None, None, o.valor)


def _frase_setor(o: Objetivo, avaliados: list[dict]) -> str:
    """Por que ninguém é do setor pedido."""
    pedidos = " ou ".join(busca.setores_pedidos(o))
    parecidos = [n for p in busca.setores_pedidos(o) for n in busca.achar_setor(p, avaliados)]
    if parecidos:
        return f"Não há setor com o nome {pedidos}; o mais parecido é {parecidos[0]}."
    if all(setor_do_selo(s) == SEM_SETOR for s in avaliados):
        return f"Hoje não há dado de setor de {NOMES[o.tipo]}."
    return f"Hoje {NENHUM[o.tipo]} é do setor {pedidos}."


def _frase_numero(tipo: str, campo: str, nome: str, frase: str, avaliados: list[dict]) -> str:
    """Por que ninguém atende a um mínimo ou máximo. Prejuízo é dado: explica a falta do P/L."""
    sem_dado = sum(s["indicadores"].get(campo) is None
                   and not (campo == "pl" and busca.teve_prejuizo(s["indicadores"])) for s in avaliados)
    if sem_dado == len(avaliados):
        return f"Hoje não há dado de {nome} de {NOMES[tipo]}."
    return f"Hoje {NENHUM[tipo]} {frase}{f' ({sem_dado} sem dado)' if sem_dado else ''}."


def _filtros_que_zeram(o: Objetivo, selos: list[dict], analise: dict | None,
                       limites: dict) -> tuple[list[str], bool]:
    """Frases sobre cada filtro que, sozinho, já não deixa ninguém, e se algum deles explica o pedido inteiro.

    P/L e ROE só valem para ações: com os dois tipos no pedido, podem tirar as ações e deixar os FIIs."""
    frases, explica = [], False

    def conferir(filtro: dict, tipo: str, frase) -> None:
        nonlocal explica
        avaliados = busca.filtrar(_livre(o, tipo), selos, None, limites)
        if avaliados and not busca.filtrar(replace(_livre(o, tipo), **filtro), selos, analise, limites):
            frases.append(frase(avaliados))
            explica |= not busca.filtrar(replace(_livre(o, o.tipo), **filtro), selos, analise, limites)

    if o.setor is not None:
        conferir({"setor": o.setor}, o.tipo, lambda avaliados: _frase_setor(o, avaliados))
    if o.o_que_falta:
        frase = (f"Hoje {NENHUM[o.tipo]} preenche o que falta na carteira." if busca.ausentes_pedidos(o, analise) else
                 f"Nada falta na carteira que {NOMES[o.tipo]} possam preencher: escolha um setor ou \"qualquer um\".")
        conferir({"o_que_falta": True}, o.tipo, lambda _: frase)
    if o.dy_min is not None:
        conferir({"dy_min": o.dy_min}, o.tipo, partial(
            _frase_numero, o.tipo, "dy_12m", "dividendo", f"paga {_pct(o.dy_min)} ao ano ou mais"))
    if o.tipo != "fiis" and o.pl_max is not None:
        conferir({"pl_max": o.pl_max}, "acoes", partial(
            _frase_numero, "acoes", "pl", "P/L", f"tem P/L de no máximo {_curto(o.pl_max)}"))
    if o.tipo != "fiis" and o.roe_min is not None:
        conferir({"roe_min": o.roe_min}, "acoes", partial(
            _frase_numero, "acoes", "roe", "ROE", f"tem ROE de {_pct(o.roe_min)} ou mais"))
    return frases, explica


def filtros_para_afrouxar(o: Objetivo, selos: list[dict], analise: dict | None = None) -> list[str]:
    """Os filtros que deixam o pedido sem ninguém: setor, dy_min, pl_max, roe_min. [] se alguém atende.

    São os da menor mudança que resolve; se há mais de uma tão pequena, entram todas. "tipo" só entra quando nem
    sem filtro nenhum aparece alguém."""
    limites = carregar_limites()
    livre = {"setor": {"setor": None, "o_que_falta": False}, "dy_min": {"dy_min": None}, "pl_max": {"pl_max": None},
             "roe_min": {"roe_min": None}}
    ativos = [f for f, campos in livre.items() if any(getattr(o, c) != v for c, v in campos.items())]

    def resolve(filtros: tuple[str, ...]) -> bool:
        campos = {c: v for f in filtros for c, v in livre[f].items()}
        return bool(busca.filtrar(replace(o, **campos), selos, analise, limites))

    for n in range(len(ativos) + 1):
        servem = [grupo for grupo in combinations(ativos, n) if resolve(grupo)]
        if servem:
            return [f for f in ativos if any(f in grupo for grupo in servem)]
    return ["tipo", *ativos]


def _fora_da_faixa(dy: float | None, faixa: dict) -> list[str]:
    if dy is not None and dy < faixa["dy_min"] - FOLGA:
        pedido, limite = pct_sem_empate(dy, faixa["dy_min"])
        return [f"Dividendo de {pedido} ao ano está abaixo de {limite}: ajuda pouco na renda."]
    if dy is not None and dy > faixa["dy_max"] + FOLGA:
        pedido, limite = pct_sem_empate(dy, faixa["dy_max"])
        return [f"Dividendo de {pedido} ao ano está acima de {limite}: costuma ser armadilha, "
                "porque quase sempre é preço em queda ou pagamento único."]
    return []


def dentro_da_meta(o: Objetivo, selos: list[dict], analise: dict | None = None) -> tuple[bool, str]:
    """Se o pedido combina com as metas de longo prazo, e por quê.

    Fora = dividendo pedido baixo ou alto demais, ou ninguém com selo Aprovada atende.
    `analise` é obrigatória quando o pedido é "o que falta na minha carteira"."""
    limites = carregar_limites()
    motivos = _fora_da_faixa(o.dy_min, limites["objetivo"])
    if not selos:
        falta = "Ainda sem dados do mercado para conferir o pedido."
        return False, " ".join(["Fora da meta de longo prazo.", *motivos, falta]) if motivos else falta
    passaram = busca.filtrar(o, selos, analise, limites)
    aprovadas = sum(s["nivel"] == "aprovada" for s in passaram)
    zeram, explica = _filtros_que_zeram(o, selos, analise, limites)
    if passaram and not aprovadas:
        zeram.append(f"Hoje {NENHUM[o.tipo]} com selo Aprovada atende ao pedido.")
    elif not busca.filtrar(_livre(o, o.tipo), selos, None, limites):
        zeram.append(f"Ainda não há avaliação de {NOMES[o.tipo]} para conferir o pedido.")
    elif not passaram and not explica:
        zeram.append(f"Hoje {NENHUM[o.tipo]} atende a todos os filtros juntos.")
    if motivos or not aprovadas:
        return False, " ".join(["Fora da meta de longo prazo.", *motivos, *zeram])
    atendem = f"{aprovadas} ativos com selo Aprovada atendem" if aprovadas > 1 else "1 ativo com selo Aprovada atende"
    return True, " ".join([f"Dentro da meta de longo prazo: {atendem} hoje.", *zeram])
