"""Objetivo do mês: o que o Brendon procura e quanto vai investir (desenho, seção 3.1).

Guarda os pedidos em data/pessoal.db (lp_objetivos). Mudar o pedido grava uma linha nova: vale a última do mês.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import astuple, dataclass, fields, replace

from cerebro.financas.banco import validar_mes
from cerebro.investimentos.banco import LIMITE_VALOR, ErroCampo, agora
from cerebro.longo_prazo import busca
from cerebro.longo_prazo.selo import FOLGA, _curto, _pct, carregar_limites

TIPOS = ("acoes", "fiis", "ambos")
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
    return achados[0] if achados[0].mes == mes else replace(achados[0], mes=mes, origem="repetido")


# ---------- dentro ou fora da meta ----------

def _filtros_que_zeram(o: Objetivo, selos: list[dict], analise: dict | None, limites: dict) -> list[str]:
    """Cada filtro que, sozinho, já não deixa ninguém."""
    livre = Objetivo(o.mes, None, o.tipo, None, None, None, o.valor)
    acoes = replace(livre, tipo="acoes")
    frases = []
    if o.setor is not None:
        frases.append((replace(livre, setor=o.setor), f"é do setor {' ou '.join(busca.setores_pedidos(o))}"))
    if o.o_que_falta:
        frases.append((replace(livre, o_que_falta=True), "preenche o que falta na carteira"))
    if o.dy_min is not None:
        frases.append((replace(livre, dy_min=o.dy_min), f"paga {_pct(o.dy_min)} ao ano ou mais"))
    if o.tipo != "fiis" and o.pl_max is not None:
        frases.append((replace(acoes, pl_max=o.pl_max), f"tem P/L de no máximo {_curto(o.pl_max)}"))
    if o.tipo != "fiis" and o.roe_min is not None:
        frases.append((replace(acoes, roe_min=o.roe_min), f"tem ROE de {_pct(o.roe_min)} ou mais"))
    return [f"Hoje nenhum{'a ação' if so.tipo == 'acoes' else ' ativo'} {frase}." for so, frase in frases
            if busca.filtrar(replace(livre, tipo=so.tipo), selos, analise, limites)
            and not busca.filtrar(so, selos, analise, limites)]


def dentro_da_meta(o: Objetivo, selos: list[dict], analise: dict | None = None) -> tuple[bool, str]:
    """Se o pedido combina com as metas de longo prazo, e por quê.

    Fora = dividendo pedido baixo ou alto demais, ou nenhum ativo com selo Aprovada atende.
    `analise` só faz diferença quando o pedido é "o que falta na minha carteira"."""
    limites = carregar_limites()
    faixa, motivos = limites["objetivo"], []
    if o.dy_min is not None and o.dy_min < faixa["dy_min"] - FOLGA:
        motivos.append(f"Dividendo de {_pct(o.dy_min)} ao ano está abaixo de {_pct(faixa['dy_min'])}: "
                       "ajuda pouco na renda.")
    if o.dy_min is not None and o.dy_min > faixa["dy_max"] + FOLGA:
        motivos.append(f"Dividendo de {_pct(o.dy_min)} ao ano está acima de {_pct(faixa['dy_max'])}: costuma ser "
                       "armadilha, porque quase sempre é preço em queda ou pagamento único.")
    passaram = busca.filtrar(o, selos, analise, limites)
    aprovadas = sum(s["nivel"] == "aprovada" for s in passaram)
    zeram = _filtros_que_zeram(o, selos, analise, limites)
    if not aprovadas and not passaram and not zeram:
        algum = busca.filtrar(Objetivo(o.mes, None, o.tipo, None, None, None, o.valor), selos, analise, limites)
        motivos.append("Cada filtro tem quem atenda, mas hoje nenhum ativo atende a todos juntos." if algum
                       else "Ainda não há ativos avaliados desse tipo para conferir o pedido.")
    elif not aprovadas and passaram:
        motivos.append("Hoje nenhum ativo com selo Aprovada atende ao pedido.")
    atendem = f"{aprovadas} ativos com selo Aprovada atendem hoje." if aprovadas > 1 else \
        "1 ativo com selo Aprovada atende hoje."
    if motivos or not aprovadas:
        return False, " ".join(["Fora da meta de longo prazo.", *motivos, *zeram])
    return True, " ".join([f"Dentro da meta de longo prazo: {atendem}", *zeram])
