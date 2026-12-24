"""Teste histórico do selo: nada do futuro muda um selo do passado, o cofre não abre sozinho e as contas da carteira fecham."""

import json
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cerebro.longo_prazo.estudo import base, cofre, estatistica, mercado_total, prazo, rodar, simular
from cerebro.longo_prazo.estudo.momento import Historico, Opcoes
from cerebro.longo_prazo.selo import carregar_limites

HOJE = date(2018, 6, 19)
CNPJ = "11.111.111/0001-11"


def pregoes(inicio: date, fim: date) -> list[date]:
    return [d.date() for d in pd.bdate_range(inicio, fim)]


def tabela_de_precos(precos: dict[str, dict[date, float]], volume: float = 5e6) -> pd.DataFrame:
    linhas = [{"data": pd.Timestamp(d), "ticker": t, "nome": t, "isin": f"BR{t}", "fechamento": v, "media": v,
               "volume": volume, "quantidade": 1000} for t, dias in precos.items() for d, v in dias.items()]
    return pd.DataFrame(linhas).sort_values(["data", "ticker"])


def documento(fim: str, tipo: str, lucro: float, recebido: str, v1: str | None = None, versao: int = 1) -> tuple:
    """Empresa inventada: 100 milhões de ações, patrimônio de R$ 1 bi, sem dívida líquida."""
    meses = int(fim[5:7])
    valores = lambda x: [x, 1e9, 2 * x, -0.1 * x, 1e8, 2e8, 5 * x]     # noqa: E731
    ano_antes = f"{int(fim[:4]) - 1}{fim[4:]}"
    periodos = [[fim, meses, True, *valores(lucro)], [ano_antes, meses, False, *valores(lucro * 0.9)]]
    return (CNPJ, fim, tipo, versao, 0, 1e8, json.dumps([1e8]), json.dumps(periodos), recebido, v1 or recebido)


def banco(caminho: Path, documentos=(), pagamentos=(), desdobramentos=()) -> Path:
    con = sqlite3.connect(caminho)
    con.executescript(base.TABELAS)
    con.executemany(f"INSERT INTO documentos VALUES ({', '.join('?' * 10)})", documentos)
    con.execute("INSERT INTO cadastro VALUES (?, '2011-01-01', 'EMPRESA', 'Energia Elétrica', 'comum', 0)", (CNPJ,))
    con.execute("INSERT INTO codigos VALUES ('ABCD3', ?, 1, 'b3')", (CNPJ,))
    con.executemany("INSERT INTO ativos VALUES (?, ?)", [("ABCD3", "ABCD3"), ("WXYZ3", "WXYZ3")])
    con.executemany("INSERT INTO fontes VALUES (?, 1, 1)", [("ABCD3",), ("WXYZ3",)])
    con.executemany("INSERT INTO pagamentos VALUES ('ABCD3', ?, ?, 0, 'b3', 0)", pagamentos)
    con.executemany("INSERT INTO desdobramentos VALUES ('ABCD3', ?, ?, 'b3')", desdobramentos)
    con.commit()
    con.close()
    return caminho


ANUAIS = [documento(f"{a}-12-31", "dfp", 1.5e8 + 1e7 * (a - 2012), f"{a + 1}-03-20") for a in range(2012, 2018)]
TRIMESTRES = [documento("2017-03-31", "itr", 4e7, "2017-05-10"), documento("2018-03-31", "itr", 5e7, "2018-05-10")]
PAGOS = [(f"{a}-04-15", 1.0) for a in range(2012, 2019)]


def historico(pasta: Path, documentos, pagamentos, desdobramentos=(), precos=None, ate=date(2019, 12, 30), **k) -> Historico:
    pasta.mkdir(exist_ok=True)
    precos = precos or {"ABCD3": {d: 12.0 for d in pregoes(date(2017, 1, 2), ate)}}
    return Historico(banco(pasta / "b.db", documentos, pagamentos, desdobramentos), tabela_de_precos(precos), ate, **k)


def selo_de(h: Historico, dia: date = HOJE) -> dict:
    return next(s for s in h.selos_em(dia) if s["ticker"] == "ABCD3")


def test_selo_do_passado_usa_a_regra_de_verdade(tmp_path):
    s = selo_de(historico(tmp_path / "a", ANUAIS + TRIMESTRES, PAGOS))
    assert s["nivel"] == "aprovada" and s["liquido"]
    ind = s["indicadores"]
    assert ind["dy_12m"] == pytest.approx(1 / 12)
    assert ind["lucro_12m"] == pytest.approx(2.0e8 + 5e7 - 4e7)      # ano fechado + trimestre - mesmo trimestre do ano anterior


def test_mudar_o_futuro_nao_muda_o_selo_do_passado(tmp_path):
    antes = selo_de(historico(tmp_path / "a", ANUAIS + TRIMESTRES, PAGOS))
    futuro = [documento("2018-06-30", "itr", -9e9, "2018-08-10"), documento("2018-12-31", "dfp", -9e9, "2019-03-20"),
              documento("2018-03-31", "itr", 5e7, "2018-05-10")]
    precos = {"ABCD3": {d: 12.0 if d <= HOJE else 0.5 for d in pregoes(date(2017, 1, 2), date(2019, 12, 30))}}
    h = historico(tmp_path / "b", ANUAIS + TRIMESTRES[:1] + futuro, PAGOS + [("2018-06-20", 50.0), ("2019-04-15", 9.0)],
                  [("2018-06-20", 10.0)], precos)
    assert selo_de(h) == antes


def test_balanco_so_vale_depois_de_entregue_e_publicado(tmp_path):
    entregue = lambda dia: ANUAIS + TRIMESTRES[:1] + [documento("2018-03-31", "itr", 5e7, dia)]     # noqa: E731
    no_prazo = selo_de(historico(tmp_path / "a", entregue("2018-06-12"), PAGOS))
    tarde = selo_de(historico(tmp_path / "b", entregue("2018-06-13"), PAGOS))       # a CVM publica uma vez por semana
    assert no_prazo["indicadores"]["data_balanco"] == "2018-03-31"
    assert tarde["indicadores"]["data_balanco"] == "2017-12-31"


def test_balanco_corrigido_espera_a_entrega_da_correcao(tmp_path):
    docs = ANUAIS + TRIMESTRES[:1] + [documento("2018-03-31", "itr", 5e7, "2018-11-01", v1="2018-05-10", versao=2)]
    assert selo_de(historico(tmp_path / "a", docs, PAGOS))["indicadores"]["data_balanco"] == "2017-12-31"
    solto = historico(tmp_path / "b", docs, PAGOS, opcoes=Opcoes(data_da_primeira_versao=True))
    assert selo_de(solto)["indicadores"]["data_balanco"] == "2018-03-31"


def test_dividendo_fica_na_quantidade_do_dia_da_decisao(tmp_path):
    precos = {"ABCD3": {d: 24.0 if d < date(2018, 6, 1) else 12.0 for d in pregoes(date(2017, 1, 2), date(2019, 12, 30))}}
    pagos = [(d, 2.0) for d, _ in PAGOS]
    h = historico(tmp_path / "a", ANUAIS + TRIMESTRES, pagos, [("2018-06-01", 2.0)], precos)
    assert selo_de(h)["indicadores"]["dy_12m"] == pytest.approx(1 / 12)
    assert selo_de(h, date(2018, 5, 21))["indicadores"]["dy_12m"] == pytest.approx(2 / 24)


def test_lucro_antigo_vem_do_formulario_ja_entregue(tmp_path):
    h = historico(tmp_path / "a", ANUAIS[1:], PAGOS)
    assert len(selo_de(h, date(2017, 6, 19))["indicadores"]["lucros_anuais"]) == 5
    h.documentos[CNPJ] = [(d, x) for d, x in h.documentos[CNPJ] if x.data >= "2015"]
    assert len(selo_de(h, date(2017, 6, 19))["indicadores"]["lucros_anuais"]) == 3       # 2014 é o "ano anterior" de 2015
    # a troca de fonte só vale até 2009; a regra é testada com a data de hoje mudada
    h.anos_do_fre[CNPJ] = [{"recebido": "2010-08-01", "fim": f"{a}-12-31", "lucro": 1e8, "patrimonio": 1e9, "receita": 1e9}
                           for a in (2012, 2013)]
    assert len(selo_de(h, date(2017, 6, 19))["indicadores"]["lucros_anuais"]) == 5
    h.anos_do_fre[CNPJ] = [{**r, "recebido": "2017-06-20"} for r in h.anos_do_fre[CNPJ]]
    assert len(selo_de(h, date(2017, 6, 19))["indicadores"]["lucros_anuais"]) == 3


# ---------- cofre ----------

def test_o_cofre_nao_abre_sem_pedir(tmp_path):
    depois = date(2023, 1, 1)
    with pytest.raises(cofre.CofreFechado):
        base.montar(tmp_path / "x.db", tmp_path, tmp_path, tmp_path, depois)
    with pytest.raises(cofre.CofreFechado):
        historico(tmp_path / "a", ANUAIS, PAGOS, ate=depois)
    with pytest.raises(cofre.CofreFechado):
        mercado_total.montar(tmp_path / "a" / "b.db", pd.DataFrame(), depois)
    h = historico(tmp_path / "b", ANUAIS, PAGOS)
    with pytest.raises(cofre.CofreFechado):
        h.banco_em(depois)
    assert cofre.conferir(depois, abrir_cofre=True) == depois


def test_o_robo_de_verdade_nao_importa_o_estudo():
    raiz = Path(base.__file__).resolve().parents[3]
    usam = [a for pasta in ("cerebro", "comum", "executor") for a in (raiz / pasta).rglob("*.py")
            if a.parent.name != "estudo" and re.search(r"longo_prazo(\.| import .*)estudo", a.read_text(encoding="utf-8"))]
    assert usam == []


# ---------- carteira ----------

def tabelas(tmp_path, precos, pagamentos=(), desdobramentos=()) -> mercado_total.Tabelas:
    return mercado_total.montar(banco(tmp_path / "t.db", (), pagamentos, desdobramentos), tabela_de_precos(precos),
                                cofre.ABERTO_ATE)


def compra_tudo(coluna):
    return lambda s: [(coluna, 1e9)]


def test_desdobramento_nao_cria_nem_perde_dinheiro(tmp_path):
    dias = pregoes(date(2018, 1, 2), date(2018, 6, 29))
    precos = {"ABCD3": {d: 20.0 if d < date(2018, 4, 2) else 10.0 for d in dias}}
    tab = tabelas(tmp_path, precos, [("2018-03-01", 1.0), ("2018-05-02", 0.5)], [("2018-04-02", 2.0)])
    r = simular.simular(tab, np.zeros(len(tab.dias)), simular.meses(tab, dias[0], date(2018, 1, 31)), compra_tudo(0))
    papeis = 500 / (20 * (1 + simular.CUSTO))
    assert r.recebido.sum() == pytest.approx(papeis * 1.0 + 2 * papeis * 0.5)
    assert r.valor[-1] == pytest.approx(papeis * 20 + r.recebido.sum())


def test_quem_sai_da_bolsa_vira_dinheiro(tmp_path):
    dias = pregoes(date(2018, 1, 2), date(2018, 12, 28))
    precos = {"ABCD3": {d: 10.0 for d in dias if d < date(2018, 5, 2)}, "WXYZ3": {d: 5.0 for d in dias}}
    tab = tabelas(tmp_path, precos)
    calendario = simular.meses(tab, dias[0], date(2018, 1, 31))
    coluna = tab.ativos["ABCD3"]
    inteiro = simular.simular(tab, np.zeros(len(tab.dias)), calendario, compra_tudo(coluna))
    perde = simular.simular(tab, np.zeros(len(tab.dias)), calendario, compra_tudo(coluna), perda_na_saida=0.3)
    assert inteiro.valor[-1] == pytest.approx(500 / (1 + simular.CUSTO)) == inteiro.parado[-1]
    assert perde.valor[-1] == pytest.approx(0.7 * inteiro.valor[-1])
    indice = prazo.rendimento_total(tab, np.zeros(len(tab.dias)), 0.3)
    assert indice[-1, coluna] / indice[0, coluna] == pytest.approx(0.7)


def test_datas_da_decisao(tmp_path):
    dias = pregoes(date(2018, 1, 2), date(2018, 3, 30))
    tab = tabelas(tmp_path, {"ABCD3": {d: 10.0 for d in dias}})
    m = simular.meses(tab, dias[0], date(2018, 1, 31))[0]              # 20/01/2018 é sábado: relatório na segunda, 22
    assert (tab.dias[m.dados], tab.dias[m.compra]) == (date(2018, 1, 19), date(2018, 1, 23))


def _selo(ticker, setor, nivel="aprovada", preco=10.0) -> dict:
    return {"ticker": ticker, "ativo": ticker, "tipo": "comum", "setor": setor, "liquido": True, "nivel": nivel, "nota": 1.0,
            "itens": [], "alertas": [], "indicadores": {"preco": preco, "dy_12m": 0.08, "dy_12m_em_30_dias": 0.08}}


def test_robo_respeita_os_limites_e_espera(tmp_path):
    dias = pregoes(date(2016, 1, 4), date(2018, 12, 28))
    tab = tabelas(tmp_path, {t: {d: 10.0 for d in dias} for t in ("ABCD3", "WXYZ3")})
    calendario = simular.meses(tab, dias[0], date(2018, 12, 31))
    selos = [[_selo("ABCD3", "Energia Elétrica"), _selo("WXYZ3", "Bancos", "quase")] for _ in calendario]
    robo = simular.Robo(tab, selos, carregar_limites())
    r = simular.simular(tab, np.zeros(len(tab.dias)), calendario, robo)
    assert {c["coluna"] for c in r.compras} == {tab.ativos["ABCD3"]}
    assert sum(c["valor"] for c in r.compras) <= 0.15 * 5000 + 1       # um papel só: para no limite e espera
    assert robo.meses[-1]["compras"] == []
    sorteio = simular.Sorteio(tab, selos, carregar_limites(), 7)
    simular.simular(tab, np.zeros(len(tab.dias)), calendario, sorteio)
    assert [m["aprovadas"] for m in sorteio.meses] == [m["aprovadas"] for m in robo.meses]


def test_partes_iguais_investe_tudo(tmp_path):
    dias = pregoes(date(2018, 1, 2), date(2018, 6, 29))
    tab = tabelas(tmp_path, {t: {d: 10.0 for d in dias} for t in ("ABCD3", "WXYZ3")})
    calendario = simular.meses(tab, dias[0], date(2018, 6, 30))
    selos = [[_selo("ABCD3", "Bancos", "fora"), _selo("WXYZ3", None, "sem_dados")] for _ in calendario]
    r = simular.simular(tab, np.zeros(len(tab.dias)), calendario, simular.PartesIguais(tab, selos))
    assert r.parado[-1] == pytest.approx(0, abs=1e-6)
    assert r.valor[-1] == pytest.approx(r.aportes.sum() / (1 + simular.CUSTO))


# ---------- medidas ----------

def test_medidas_conhecidas():
    dias = [date(2018, 1, 1) + timedelta(days=i) for i in range(731)]
    retorno = np.full(731, 1.10 ** (1 / 365.25) - 1)
    retorno[0] = 0
    assert estatistica.ao_ano(retorno, dias) == pytest.approx(0.10, abs=1e-4)
    aportes = np.zeros(731)
    aportes[0] = 100
    assert estatistica.ao_ano_do_bolso(aportes, 100 * np.prod(1 + retorno), dias) == pytest.approx(0.10, abs=1e-4)
    assert estatistica.pior_queda(np.array([0.1, -0.5, 0.2])) == pytest.approx(-0.5)
    igual = estatistica.diferenca_ao_ano(retorno, retorno, dias)
    assert igual["media"] == igual["de"] == igual["ate"] == 0


def test_faixa_da_media_cobre_a_verdade():
    sorte = np.random.default_rng(3)
    dentro = 0
    for i in range(60):
        de, ate = estatistica.intervalo_da_media(sorte.normal(0, 1, 120), 6, 400, i)
        dentro += de <= 0 <= ate
    assert 45 <= dentro <= 60


def test_sem_dois_blocos_nao_ha_faixa():
    assert np.isnan(estatistica.intervalo_da_media(np.ones(23), 12)).all()


# ---------- leitura ----------

def test_capital_vale_o_aprovado_ate_o_dia():
    c = base.Capital([("x", "2010-05-01", "Capital Integralizado", 100), ("x", "2010-05-01", "Capital Emitido", 90),
                      ("x", "2012-05-01", "Capital Autorizado", 999), ("x", "2013-01-01", "Capital Emitido", 200)])
    assert (c.em("x", "2010-04-30"), c.em("x", "2012-12-31"), c.em("x", "2013-01-01"), c.em("y", "2013-01-01")) == (
        None, 100, 200, None)


def test_desdobramento_grande_precisa_do_salto_no_preco():
    dias = pregoes(date(2018, 1, 2), date(2018, 3, 30))
    precos = pd.DataFrame({"data": pd.to_datetime(dias), "fechamento": [20.0 if d < date(2018, 2, 1) else 10.0 for d in dias],
                           "quantidade": 1000.0})
    aceitos, recusados = base.juntar_desdobramentos(precos, [("2018-02-01", 2.0), ("2018-03-01", 5.0)], [("2018-02-02", 2.0)])
    assert aceitos == [("2018-02-01", 2.0, "b3")]
    assert recusados == [("2018-03-01", 5.0, "yahoo")]


def test_yahoo_volta_para_a_quantidade_da_epoca():
    assert base._na_quantidade_da_epoca([("2017-01-10", 0.5), ("2019-01-10", 0.5)], [("2018-01-01", 2.0)]) == {
        "2017-01-10": 1.0, "2019-01-10": 0.5}


def test_grupamento_antigo_aparece_no_preco_e_na_quantidade():
    dias = pregoes(date(2005, 1, 3), date(2005, 4, 29))
    corte = date(2005, 3, 1)
    df = pd.DataFrame({"data": pd.to_datetime(dias), "fechamento": [0.02 if d < corte else 20.4 for d in dias],
                       "quantidade": [1e9 if d < corte else 1e6 for d in dias]})
    assert base.desdobramentos_antigos(df, []) == [("2005-03-01", 1 / 1000, "preco")]
    assert base.desdobramentos_antigos(df, [("2005-03-02", 0.001, "b3")]) == []
    assert base.desdobramentos_antigos(df.assign(quantidade=1e6), []) == []      # subiu de verdade


def test_acoes_recebidas_em_cisao_entram_em_dinheiro_e_nao_como_dividendo(tmp_path):
    dias = pregoes(date(2018, 1, 2), date(2018, 6, 29))
    caminho = banco(tmp_path / "t.db")
    with sqlite3.connect(caminho) as con:
        con.execute("INSERT INTO em_acoes VALUES ('ABCD3', '2018-03-01', 'WXYZ3', 0.5, 'CIS RED CAP')")
    tab = mercado_total.montar(caminho, tabela_de_precos({t: {d: 10.0 for d in dias} for t in ("ABCD3", "WXYZ3")}),
                               cofre.ABERTO_ATE)
    assert tab.pago[:, tab.ativos["ABCD3"]].sum() == pytest.approx(5)
    assert tab.dividendo.sum() == 0


def test_selo_parcial_so_olha_os_dividendos():
    def selo(constancia: str, alertas=()) -> dict:
        itens = [{"chave": "dividendos", "situacao": "passou"}, {"chave": "constancia", "situacao": constancia},
                 {"chave": "lucro", "situacao": "reprovou"}]
        return _selo("ABCD3", None, "fora") | {"itens": itens, "alertas": list(alertas)}
    niveis = [s["nivel"] for s in rodar.so_dividendos([[selo("passou"), selo("reprovou"), selo("passou", ["x"])]])[0]]
    assert niveis == ["aprovada", "fora", "fora"]
