"""Dados dos gráficos (/dados/*): mesmos números dos cálculos, filtros e banco vazio."""

from datetime import date

import pytest

from cerebro.financas import apagar, banco as fin, dividas, fixas
from cerebro.investimentos import banco as inv, carteira, dividendos, evolucao
from cerebro.web import filtros
from tests.test_web import HOJE, _investir, con, site  # noqa: F401  (con e site são fixtures)

URLS = ["/dados/apagar", "/dados/proximos", "/dados/evolucao", "/dados/evolucao?serie=total",
        "/dados/evolucao?serie=liquido", "/dados/dividendos", "/dados/dividendos?ano=2027",
        "/dados/dividendos?ano=2026&mes=3", "/dados/alocacao", "/dados/variacao", "/dados/gastos"]


# ---------------------------------------------------------------- filtros
def test_periodo():
    p = lambda *a: filtros.periodo(*a, hoje=HOJE)       # noqa: E731
    assert p("7d", None, None) == ("2026-12-16", "2026-12-22")
    assert p("30d", None, None) == ("2026-11-23", "2026-12-22")
    assert p("6m", None, None) == ("2026-06-22", "2026-12-22")
    assert p("1a", None, None) == ("2025-12-22", "2026-12-22")
    assert p("tudo", None, None) == (None, "2026-12-22")
    assert p("datas", "2026-03-01", "2026-04-10") == ("2026-03-01", "2026-04-10")
    assert p("datas", "2026-04-10", "2026-03-01") == ("2026-03-01", "2026-04-10")
    assert p("datas", "", "2026-03-01") == (None, "2026-03-01")
    assert p("datas", "2026-03-01", "") == ("2026-03-01", "2026-12-22")
    assert filtros.periodo("6m", None, None, hoje=date(2026, 8, 31)) == ("2026-02-28", "2026-08-31")
    assert filtros.periodo("1a", None, None, hoje=date(2028, 2, 29)) == ("2027-02-28", "2028-02-29")


def test_periodo_invalido_nao_quebra(site):  # noqa: F811
    um_ano = ("2025-12-22", "2026-12-22")
    for args in [(None, None, None), ("xx", None, None), ("datas", None, None), ("datas", "31/02/2026", "abc")]:
        assert filtros.periodo(*args, hoje=HOJE) == um_ano, args
    for q in ["p=xx", "p=datas&de=2026-99-01&ate=zz", "p=datas", "passo=hora", "serie=nada", "tipo=nada", "p=1a&ativo=' OR 1=1"]:
        assert site.get(f"/dados/evolucao?{q}").status_code == 200, q
    for q in ["mes=2026-13", "mes=abc", "conta=xis", "origem=nada", "situacao=nada", "conta=99999999999999999999999"]:
        assert site.get(f"/dados/apagar?{q}").status_code == 200, q
    for q in ["ano=xis", "ano=0", "ano=99999", "mes=13", "mes=2026-13"]:
        assert site.get(f"/dados/dividendos?{q}").status_code == 200, q
    assert site.get("/dados/gastos?p=xx&conta=abc&categoria=nada").status_code == 200


def test_dados_abrem_vazios(site):  # noqa: F811
    for url in URLS:
        r = site.get(url)
        assert r.status_code == 200, url
        assert r.json()["frase"], url                    # diz o que falta em vez de um gráfico vazio


# ---------------------------------------------------------------- a pagar
@pytest.fixture
def contas_do_mes(con):  # noqa: F811
    a, b = [c["id"] for c in fin.contas(con)][:2]
    dividas.salvar(con, "Carro", "2026-12-01", 90_000, 12, 28, a)
    fixas.salvar(con, "Internet", 12_000, 5, b, "Contas da casa", "2026-12")
    return a, b


def test_apagar_igual_ao_calculo(site, con, contas_do_mes):  # noqa: F811
    r, d = apagar.do_mes(con, "2026-12", hoje=HOJE), site.get("/dados/apagar?mes=2026-12").json()
    assert d["numeros"] == {k: r[k] for k in ("falta", "pago", "total")} == {"falta": 102_000, "pago": 0, "total": 102_000}
    assert [i["id"] for i in d["itens"]] == [i["id"] for i in r["itens"]]


def test_filtro_muda_o_json(site, con, contas_do_mes):  # noqa: F811
    falta = lambda q: site.get(f"/dados/apagar?mes=2026-12&{q}").json()["numeros"]["falta"]      # noqa: E731
    a, b = contas_do_mes
    assert falta(f"conta={a}") == 90_000 and falta(f"conta={b}") == 12_000
    assert falta("origem=fixa") == 12_000 and falta("situacao=atrasada") == 12_000
    assert falta("conta=&origem=&situacao=") == 102_000
    prox = site.get("/dados/proximos?origem=parcela").json()
    assert prox["eixo"][0] == "2026-12" and len(prox["eixo"]) == 12
    assert prox["series"][0]["valores"] == [90_000] * 12
    _investir(con)
    _investir(con, "OMIC11", preco=10_000, hoje=11_000, qtd=10, tipo="FII")
    ultimo = lambda q: site.get(f"/dados/evolucao?{q}").json()["series"][0]["valores"][-1]        # noqa: E731
    assert ultimo("p=1a") == 360_000 and ultimo("tipo=FII") == 110_000 and ultimo("ativo=alfa3") == 250_000


# ---------------------------------------------------------------- investimentos
def test_evolucao_igual_ao_calculo(site, con):  # noqa: F811
    _investir(con)
    inv.registrar_provento(con, "2026-06-10", "ALFA3", "Dividendo", 5_000)
    d = site.get("/dados/evolucao?p=tudo&passo=mes").json()
    pontos = evolucao.serie(con, passo="mes")
    assert d["eixo"] == [x["data"] for x in pontos]
    assert [s["nome"] for s in d["series"]][:2] == ["Valor da carteira", "Quanto você colocou"]
    assert d["series"][0]["valores"] == [x["valor"] for x in pontos]
    r = evolucao.rendimento(con, None, HOJE.isoformat())
    assert d["numeros"] == {"valor": 250_000, "rendeu": r["valor"], "rendeu_pct": r["pct"]}
    assert r["valor"] == 55_000


def test_evolucao_do_total_diz_desde_quando(site, con):  # noqa: F811
    _investir(con)
    grava = lambda dia: con.execute("INSERT INTO pat_diario VALUES (?, 100000, 30000, 20000, 250000, '')", (dia,))    # noqa: E731
    grava("2026-12-20")
    con.commit()
    d = site.get("/dados/evolucao?serie=total").json()
    assert "20/12/2026" in d["frase"]                    # um ponto só: frase no lugar do gráfico
    grava("2026-12-21")
    con.commit()
    d = site.get("/dados/evolucao?serie=total").json()
    assert d["frase"] is None and "20/12/2026" in d["nota"] and d["series"][0]["valores"] == [350_000, 350_000]
    d = site.get("/dados/evolucao?serie=liquido").json()
    assert d["series"][0]["valores"] == [300_000, 300_000]
    assert d["numeros"]["rendeu"] is None                # rendimento é da carteira, não do saldo


def test_dividendos(site, con):  # noqa: F811
    _investir(con)
    con.executemany("INSERT INTO inv_eventos_cota VALUES ('ALFA3', ?, 'dividendo', ?)",
                    [("2025-12-29", 0.5), ("2026-03-10", 0.7)])
    con.commit()
    inv.registrar_provento(con, "2026-03-20", "ALFA3", "Dividendo", 7_000)
    inv.registrar_provento(con, "2026-04-20", None, "JCP", 900)
    d = site.get("/dados/dividendos?ano=2026").json()
    meses = dividendos.por_mes(con, 2026, HOJE)
    assert d["eixo"] == [m["mes"] for m in meses]
    assert [s["nome"] for s in d["series"]] == ["Recebido", "Previsto"]
    assert [s["valores"] for s in d["series"]] == [[m[k] for m in meses] for k in ("recebido", "previsto")]
    assert d["series"][1]["estilo"] == "previsto"
    assert d["nota"] == "Estimativa, valor bruto. O mês é aproximado."
    assert d["numeros"] == dividendos.ano(con, 2026, HOJE) == {"recebido": 7_900, "previsto": 5_000, "total": 12_900}
    d = site.get("/dados/dividendos").json()             # sem ano: 6 meses para trás e 6 para a frente
    assert (d["eixo"][0], d["eixo"][-1], len(d["eixo"])) == ("2026-07", "2027-06", 12)
    d = site.get("/dados/dividendos?ano=2026&mes=3").json()
    assert d["eixo"] == ["2026-03"] and [i["valor"] for i in d["itens"]] == [7_000]
    assert site.get("/dados/dividendos?ano=2026&tipo=FII").json()["frase"]


def test_alocacao_e_variacao(site, con):  # noqa: F811
    _investir(con)
    _investir(con, "OMIC11", preco=10_000, hoje=9_000, qtd=10, tipo="FII")
    pos = carteira.calcular(con)
    d = site.get("/dados/alocacao").json()
    assert [(i["nome"], i["valor"]) for i in d["itens"]] == [("Ações", 250_000), ("Fundos imobiliários", 90_000)]
    assert [i["cor"] for i in d["itens"]] == ["c1", "c2"]
    assert d["numeros"]["total"] == carteira.totais(pos)["valor_atual"]
    d = site.get("/dados/variacao").json()
    assert [(i["nome"], round(i["pct"]), i["valor"]) for i in d["itens"]] == [("ALFA3", 25, 50_000), ("OMIC11", -10, -10_000)]


def test_gastos_igual_ao_calculo(site, con):  # noqa: F811
    a, b = [c["id"] for c in fin.contas(con)][:2]
    for dia, valor, tipo, conta, cat in [("2026-11-10", 5_000, "despesa", a, "Mercado"), ("2026-12-02", 7_000, "despesa", a, "Mercado"),
                                         ("2026-12-03", 2_000, "despesa", b, "Lazer"), ("2026-12-05", 90_000, "receita", a, "Salário")]:
        fin.lancar(con, dia, "x", valor, tipo, conta, cat)
    fin.lancar(con, "2026-12-06", "x", 50_000, "transferencia", a, conta_destino_id=b)
    fin.lancar(con, "2026-12-07", "compra", 60_000, "despesa", a, "Outros", origem="investimento")
    d = site.get("/dados/gastos?p=datas&de=2026-11-01&ate=2026-12-31").json()
    assert d["eixo"] == ["2026-11", "2026-12"]
    por_mes = [fin.totais_mes(con, m) for m in d["eixo"]]
    assert [s["valores"] for s in d["series"]] == [[t["receitas"] for t in por_mes], [t["despesas"] for t in por_mes]]
    assert [(i["nome"], i["valor"]) for i in d["itens"]] == [("Mercado", 12_000), ("Lazer", 2_000)]
    assert d["numeros"] == {"receitas": 90_000, "despesas": 14_000, "sobra": 76_000}
    d = site.get(f"/dados/gastos?p=30d&conta={b}").json()
    assert d["numeros"]["despesas"] == 2_000 and d["numeros"]["receitas"] == 0
    assert site.get("/dados/gastos?p=1a&categoria=Mercado").json()["numeros"]["despesas"] == 12_000
