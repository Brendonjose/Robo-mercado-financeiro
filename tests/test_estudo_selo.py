"""Teste histórico do selo: nada do futuro muda um selo do passado, o cofre não abre sozinho e as contas da carteira fecham."""

import json
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cerebro.longo_prazo.estudo import base, cofre, estatistica, mercado_total, prazo, rodar, saltos, simular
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
    con.executemany("INSERT INTO pagamentos VALUES ('ABCD3', ?, ?, 0, 'b3', 0, ?)", [(d, v, v) for d, v in pagamentos])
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
        con.execute("INSERT INTO em_acoes VALUES ('ABCD3', '2018-03-01', 'BRWXYZ3', 0.5, 'CIS RED CAP')")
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


# ---------- emenda de 24/12/2026 ----------

def evento(rotulo: str, fator: str, recebe: str, dia: str = "28/02/2018") -> dict:
    return {"label": rotulo, "factor": fator, "assetIssued": recebe, "isinCode": "BRABCDACNOR1", "lastDatePrior": dia}


def test_bonificacao_em_outra_classe_nao_vira_mais_acoes_da_mesma():
    meus = {"BRABCDACNOR1"}
    assert base._fator_b3(evento("BONIFICACAO", "20,00", "BRABCDACNOR1"), meus) == pytest.approx(1.2)
    assert base._fator_b3(evento("BONIFICACAO", "20,00", "BRABCDR01OR2"), meus) == pytest.approx(1.2)    # recibo da mesma ação
    assert base._fator_b3(evento("BONIFICACAO", "20,00", "BRABCDACNPC9"), meus) is None
    assert base._recebe_em_acoes(evento("BONIFICACAO", "20,00", "BRABCDACNPC9"), meus) == ("BRABCDACNPC9", 0.2)
    assert base._recebe_em_acoes(evento("BONIFICACAO", "20,00", "BRABCDACNOR1"), meus) is None
    assert base._recebe_em_acoes(evento("REST CAP ACOES", "100,00", "BREXCOBDR000"), meus) == ("BREXCOBDR000", 1.0)
    assert base._recebe_em_acoes(evento("GRUPAMENTO", "0,10", "BRABCDACNOR1"), meus) is None


def _com_em_acoes(tmp_path, linhas, precos, desdobramentos=()) -> mercado_total.Tabelas:
    caminho = banco(tmp_path / "t.db", desdobramentos=desdobramentos)
    with sqlite3.connect(caminho) as con:
        con.executemany("INSERT INTO em_acoes VALUES ('ABCD3', '2018-03-01', ?, ?, ?)", linhas)
    return mercado_total.montar(caminho, tabela_de_precos(precos), cofre.ABERTO_ATE)


def test_recebido_em_papel_fora_da_base_entra_pelo_preco_dele(tmp_path):
    dias = pregoes(date(2018, 1, 2), date(2018, 6, 29))
    tab = _com_em_acoes(tmp_path, [("BRFORA3", 0.5, "BONIFICACAO")], {t: {d: 10.0 for d in dias} for t in ("ABCD3", "FORA3")})
    assert "FORA3" not in tab.ativos
    assert tab.pago.sum() == pytest.approx(5)


def test_recebido_sem_preco_nos_arquivos_vale_a_queda_do_dia(tmp_path):
    dias = pregoes(date(2018, 1, 2), date(2018, 6, 29))
    precos = {"ABCD3": {d: 10.0 if d < date(2018, 3, 1) else 7.0 for d in dias}, "FORA3": {d: 1.0 for d in dias}}
    tab = _com_em_acoes(tmp_path, [("BRNADA3", 1.0, "REST CAP ACOES")], precos)
    assert tab.pago.sum() == pytest.approx(3)
    (tmp_path / "b").mkdir()
    tab = _com_em_acoes(tmp_path / "b", [("BRNADA3", 1.0, "CIS RED CAP"), ("BRFORA3", 1.0, "CIS RED CAP")], precos)
    assert tab.pago.sum() == pytest.approx(3)       # 1 do papel com preço e 2 do resto da queda


def test_queda_nao_conta_quando_o_papel_sobe_ou_deixa_de_existir(tmp_path):
    dias = pregoes(date(2018, 1, 2), date(2018, 6, 29))
    sobe = {"ABCD3": {d: 10.0 if d < date(2018, 3, 1) else 11.0 for d in dias}}
    assert _com_em_acoes(tmp_path, [("BRNADA3", 1.0, "CIS RED CAP")], sobe).pago.sum() == 0
    (tmp_path / "b").mkdir()
    some = {"ABCD3": {d: 10.0 for d in dias if d < date(2018, 3, 1)}, "WXYZ3": {d: 10.0 for d in dias}}
    assert _com_em_acoes(tmp_path / "b", [("BRNADA3", 1.0, "CIS RED CAP")], some).pago.sum() == 0


def test_troca_de_codigo_a_mao_liga_o_novo_ao_antigo():
    trocas = pd.DataFrame({"antigo": ["AAAA4"], "novo": ["BBBB4"], "data": [pd.Timestamp("2015-01-05")]})
    a_mao = [("BBBB4", "BBBB54", "2018-01-02", 0.001)]
    juntas = base.juntar_trocas(trocas, a_mao)
    assert base.ligar_ativos(["AAAA4"], juntas, date(2017, 12, 31))["AAAA4"] == "BBBB4"
    assert base.ligar_ativos(["AAAA4"], juntas, date(2018, 1, 2))["AAAA4"] == "BBBB54"
    assert base.fatores_da_troca(["BBBB54", "BBBB4", "AAAA4"], a_mao) == [("2018-01-02", 0.001)]
    assert base.fatores_da_troca(["BBBB4", "AAAA4"], a_mao) == []


def test_codigo_que_volta_anos_depois_continua_ligado():
    trocas = pd.DataFrame({"antigo": ["VELH3", "NOVO3"], "novo": ["NOVO3", "VELH3"],
                           "data": pd.to_datetime(["2015-01-05", "2017-01-05"])})
    assert set(base.ligar_ativos(["VELH3"], trocas, date(2016, 1, 1)).values()) == {"NOVO3"}
    assert set(base.ligar_ativos(["VELH3"], trocas, date(2018, 1, 1)).values()) == {"VELH3"}


def test_fre_em_milhares_com_rotulo_de_unidade(tmp_path):
    con = sqlite3.connect(tmp_path / "x.db")
    con.executescript(base.TABELAS)
    con.executemany("INSERT INTO documentos VALUES (?, '2010-12-31', 'dfp', 1, 0, NULL, '[]', ?, '2011-03-01', '2011-03-01')", [
        (c, json.dumps([["2009-12-31", 12, False, 5e7, 1e9, 0, 0, 0, 0, 0]])) for c in ("mil", "certo", "milhao")])
    con.executemany("INSERT INTO anos_do_fre VALUES (?, ?, '2010-08-01', ?, ?, ?)", [
        ("mil", "2008-12-31", 4e4, 9e5, None), ("mil", "2009-12-31", 5e4, 1e6, 7e5),
        ("certo", "2008-12-31", -3e4, 9e8, 1e9), ("certo", "2009-12-31", 5e7, 1e9, 1e9),
        ("milhao", "2009-12-31", 50, 1000, 700), ("sem balanço", "2009-12-31", 5e4, 1e6, 1e6)])
    assert base.acertar_escala_do_fre(con) == {"mil": 1000, "milhao": 1_000_000}
    lidos = {(r[0], r[1][:4]): r[2:] for r in con.execute("SELECT cnpj, fim, lucro, patrimonio, receita FROM anos_do_fre")}
    assert lidos["mil", "2008"] == (4e7, 9e8, None) and lidos["mil", "2009"] == (5e7, 1e9, 7e8)
    assert lidos["certo", "2008"] == (-3e4, 9e8, 1e9) and lidos["milhao", "2009"] == (5e7, 1e9, 7e8)
    assert lidos["sem balanço", "2009"] == (5e4, 1e6, 1e6)


def _fontes(raiz: Path, fins: dict[str, str]) -> rodar.Pastas:
    """Arquivos inventados, cada fonte terminando num dia."""
    for pasta in ("publico/precos/b3_bruto", "publico/macro", "b3_especial"):
        (raiz / pasta).mkdir(parents=True)
    def tabela(fim: str, coluna: str) -> pd.DataFrame:
        dias = pd.bdate_range("2022-12-01", fim)
        return pd.DataFrame({"data": dias, coluna: 1.0})
    tabela(fins["precos"], "x").to_parquet(raiz / "publico/precos/b3_bruto/2022.parquet")
    tabela(fins["especial"], "x").to_parquet(raiz / "b3_especial/2022.parquet")
    tabela(fins["cdi"], "valor").to_parquet(raiz / "publico/macro/cdi_diario.parquet")
    tabela(fins["ibovespa"], "ibovespa").to_parquet(raiz / "publico/macro/ibovespa.parquet")
    for nome, coluna in (("cdi_antigo", "valor"), ("ibov_antigo", "ibovespa")):
        tabela("2022-12-02", coluna).to_parquet(raiz / f"{nome}.parquet")
    (raiz / "coleta.json").write_text(json.dumps({"balanços": fins["coleta"], "dividendos": "2022-12-30"}))
    return rodar.Pastas(raiz, raiz / "publico", False, date(2022, 12, 31))


FINS = {"precos": "2022-12-28", "especial": "2022-12-30", "cdi": "2022-12-27", "ibovespa": "2022-12-28", "coleta": "2022-12-29"}


def test_nenhuma_conta_passa_do_ultimo_dia_de_todas_as_fontes(tmp_path):
    p = _fontes(tmp_path, FINS)
    assert rodar.ultimo_dia_comum(p, rodar.PARTES["principal"]) == date(2022, 12, 27)
    with pytest.raises(rodar.DataAlemDosDados, match="27/12/2022"):
        rodar.conferir_datas(p, rodar.PARTES["principal"])
    p.ate = date(2022, 12, 27)
    rodar.conferir_datas(p, rodar.PARTES["principal"])


def test_cdi_e_ibovespa_nao_viram_zero_em_silencio(tmp_path):
    p = _fontes(tmp_path, FINS)
    assert len(rodar.ler_cdi(p, pregoes(date(2022, 12, 1), date(2022, 12, 27)))) == 19
    with pytest.raises(rodar.DataAlemDosDados):
        rodar.ler_cdi(p, pregoes(date(2022, 12, 1), date(2022, 12, 28)))
    with pytest.raises(rodar.DataAlemDosDados):
        rodar.ler_ibovespa(p, pregoes(date(2022, 12, 1), date(2022, 12, 29)))


def test_selo_guardado_so_vale_para_a_mesma_base_codigo_e_configuracao(tmp_path, monkeypatch):
    p = _fontes(tmp_path, FINS)
    parte = rodar.PARTES["principal"]
    (p.saida / parte.banco).write_bytes(b"base 1")
    contas = []
    monkeypatch.setattr(rodar, "_calcular", lambda dias, *a: contas.append(1) or [[] for _ in dias])
    tab = type("T", (), {"dias": [date(2022, 12, 1)]})
    pedir = lambda **k: rodar.calcular_selos(p, parte, tab, [simular.Mes("2022-12", 0, 0)], **k)     # noqa: E731
    pedir(), pedir()
    assert len(contas) == 1
    (p.saida / parte.banco).write_bytes(b"base 2")
    pedir(), pedir()
    assert len(contas) == 2
    pedir(opcoes=Opcoes(valor_da_b3=True))
    assert len(contas) == 3
    monkeypatch.setattr(rodar, "marca_do_codigo", lambda: "outro")
    pedir()
    assert len(contas) == 4


def test_valor_oficial_da_b3_so_quando_as_fontes_discordam():
    from cerebro.longo_prazo.dividendos import Pagamento
    p = lambda valor, yahoo, b3, duvida, capital=None: Pagamento("2018-01-02", valor, "ambas", yahoo, b3, capital, duvida)  # noqa: E731
    assert base.valor_da_b3(p(1.0, 1.0, 1.5, True)) == 1.5
    assert base.valor_da_b3(p(1.0, 1.0, 1.5, True, capital=0.2)) == pytest.approx(1.3)
    assert base.valor_da_b3(p(1.0, 1.0, 3.0, True)) == 1.0          # 3 vezes ou mais: quantidade trocada
    assert base.valor_da_b3(p(1.0, 1.0, 1.0, False)) == 1.0


def test_tratamento_da_b3_vale_no_selo_e_no_dinheiro(tmp_path):
    h = historico(tmp_path / "a", ANUAIS + TRIMESTRES, PAGOS)
    caminho = tmp_path / "a" / "b.db"
    with sqlite3.connect(caminho) as con:
        con.execute("UPDATE pagamentos SET valor_b3 = 1.5 * valor")
    dias = pregoes(date(2017, 1, 2), date(2019, 12, 30))
    precos = tabela_de_precos({"ABCD3": {d: 12.0 for d in dias}})
    com = Historico(caminho, precos, date(2019, 12, 30), opcoes=Opcoes(valor_da_b3=True))
    assert selo_de(h)["indicadores"]["dy_12m"] == pytest.approx(1 / 12)
    assert selo_de(com)["indicadores"]["dy_12m"] == pytest.approx(1.5 / 12)
    normal, oficial = (mercado_total.montar(caminho, precos, cofre.ABERTO_ATE, valor_da_b3=v) for v in (False, True))
    assert oficial.pago.sum() == pytest.approx(1.5 * normal.pago.sum())


def test_conferencia_de_saltos_so_mostra_papel_dia_e_fator(tmp_path):
    dias = pregoes(date(2018, 1, 2), date(2018, 6, 29))
    corte, queda = date(2018, 3, 1), date(2018, 5, 2)
    precos = tabela_de_precos({"ABCD3": {d: 20.0 if d < corte else 5.0 for d in dias},
                               "WXYZ3": {d: 20.0 if d < queda else 5.0 for d in dias}})
    precos.loc[(precos["ticker"] == "ABCD3") & (precos["data"] >= pd.Timestamp(corte)), "quantidade"] = 4000
    achados = saltos.conferir(banco(tmp_path / "s.db"), precos, dias[0], cofre.ABERTO_ATE)
    assert list(achados.columns) == ["papel", "dia", "eventos", "parece faltar"]
    assert achados.set_index("papel")["dia"].to_dict() == {"ABCD3": corte, "WXYZ3": queda}
    assert achados["parece faltar"].fillna(0).tolist() == [4, 0]       # o segundo caiu de verdade: a quantidade não mudou
    com = banco(tmp_path / "c.db", desdobramentos=[("2018-03-01", 4.0)])
    assert saltos.conferir(com, precos, dias[0], cofre.ABERTO_ATE)["papel"].tolist() == ["WXYZ3"]
    with pytest.raises(cofre.CofreFechado):
        saltos.conferir(com, precos, dias[0], date(2023, 1, 2))


def test_dividendo_da_b3_vale_pela_classe_que_o_papel_tinha_no_dia():
    from cerebro.coleta.b3_dividendos import Anuncio
    um = lambda v: Anuncio(((v, False),), True)     # noqa: E731
    lista = {("PNA", "2017-04-10"): um(1.0), ("ON", "2017-04-10"): um(9.0), ("ON", "2018-04-10"): um(2.0), ("PNA", "2018-04-10"): um(9.0)}
    achados = base._anuncios(lista, [("SUZB5", "2017-11-09"), ("SUZB3", "2018-12-28")])
    assert {d: a.parcelas[0][0] for d, a in achados.items()} == {"2017-04-11": 1.0, "2018-04-11": 2.0}


def test_cofre_so_mede_o_que_foi_congelado_e_uma_vez(tmp_path, monkeypatch):
    p = _fontes(tmp_path, FINS)
    p.abrir_cofre = True
    parte, papel = rodar.PARTES["principal"], tmp_path / "congelado.json"
    (p.saida / parte.banco).write_bytes(b"base")
    with pytest.raises(rodar.NaoCongelado):
        rodar.conferir_congelado(p, parte, papel)
    rodar.congelar(p, papel)
    rodar.conferir_congelado(p, parte, papel)
    p.ate = date(2022, 12, 26)
    with pytest.raises(rodar.NaoCongelado, match="ate"):
        rodar.conferir_congelado(p, parte, papel)
    p.ate = date(2022, 12, 31)
    monkeypatch.setattr(rodar, "marca_do_codigo", lambda: "outro")
    with pytest.raises(rodar.NaoCongelado, match="codigo"):
        rodar.conferir_congelado(p, parte, papel)
    monkeypatch.undo()
    pd.DataFrame({"data": [1]}).to_parquet(p.precos / "2022.parquet")
    with pytest.raises(rodar.NaoCongelado, match="b3_bruto"):
        rodar.conferir_congelado(p, parte, papel)
    rodar.congelar(p, papel)
    (p.saida / "resultado_principal.pkl").write_bytes(b"x")
    with pytest.raises(rodar.NaoCongelado, match="uma vez"):
        rodar.conferir_congelado(p, parte, papel)


def test_gravacao_cortada_no_meio_nao_deixa_resultado_pela_metade(tmp_path, monkeypatch):
    destino = tmp_path / "resultado_principal.pkl"

    def cortada(self, dados):
        with open(self, "wb") as f:
            f.write(dados[:2])
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(Path, "write_bytes", cortada)
        with pytest.raises(KeyboardInterrupt):
            rodar.gravar(destino, b"resultado")
    assert not destino.exists()
    rodar.gravar(destino, b"resultado")
    assert destino.read_bytes() == b"resultado" and list(tmp_path.iterdir()) == [destino]


def test_grupamento_em_dia_sem_negocio_nao_inventa_salto(tmp_path):
    dias = pregoes(date(2018, 1, 1), date(2018, 1, 31))
    velho = {d: 1.0 if d < date(2018, 1, 10) else 10.0 for d in dias if d not in (date(2018, 1, 10), date(2018, 1, 11))}
    tab = mercado_total.montar(
        banco(tmp_path / "t.db", (), (), [("2018-01-10", 0.1)]),
        tabela_de_precos({"ABCD3": velho, "WXYZ3": {d: 5.0 for d in dias}}), date(2018, 1, 31))
    assert tab.preco[:, tab.ativos["ABCD3"]] == pytest.approx(1.0)
