"""Dividendos da lista oficial da B3 e a junção com os do Yahoo. Tudo inventado, sem internet."""

import base64
import json
import sqlite3
from datetime import date, timedelta

import pytest

from cerebro.coleta import b3_dividendos as b3
from cerebro.longo_prazo import dividendos as dv
from cerebro.longo_prazo import mercado, rotina, universo
from tests.test_rotina_lp import quebra

HOJE = date(2026, 12, 23)


@pytest.fixture
def con(tmp_path):
    c = mercado.conectar(tmp_path / "longo_prazo.db")
    universo.criar_tabelas(c)
    yield c
    c.close()


# ---------- site de mentira ----------

def linha(data_com, valor, classe="ON", preco="10,00", tipo="DIVIDENDO"):
    """Uma linha como a B3 manda. Data em dia/mês/ano e valor com vírgula."""
    return {"typeStock": classe, "dateApproval": None, "valueCash": valor, "ratio": "1", "corporateAction": tipo,
            "lastDatePriorEx": data_com, "closingPricePriorExDate": preco}


class Site:
    """{raiz: (nome, linhas)}. Guarda o que foi pedido. `antigos`: {nome que a empresa já teve: linhas}."""

    def __init__(self, empresas, por_pagina=b3.POR_PAGINA):
        self.empresas, self.por_pagina, self.pedidos, self.cai = empresas, por_pagina, [], set()
        self.antigos, self.sem_nomes = {}, False

    def __call__(self, url):
        metodo, corpo = url.rsplit("/", 2)[1:]
        p = json.loads(base64.b64decode(corpo))
        if metodo == "GetListedSupplementCompany":
            raiz = p["issuingCompany"]
            self.pedidos.append(f"nome {raiz}")
            if self.sem_nomes:
                raise ConnectionError("fora do ar")
            r = [{"tradingName": f"{self.empresas[raiz][0]}   "}] if raiz in self.empresas else []
        else:
            [(raiz, linhas)] = [(r, ls) for r, (n, ls) in self.empresas.items()
                                if n.replace("/", "").replace(".", "") == p["tradingName"]] or [
                                    ("?", self.antigos.get(p["tradingName"], []))]
            self.pedidos.append(f"lista {raiz}")
            inicio = (p["pageNumber"] - 1) * self.por_pagina
            r = {"page": {"totalRecords": len(linhas), "totalPages": -(-len(linhas) // self.por_pagina)},
                 "results": linhas[inicio:inicio + self.por_pagina]}
        if raiz in self.cai or "todas" in self.cai:
            raise ConnectionError("fora do ar")
        return json.dumps(r).encode()


def baixar_b3(con, site, tickers, prioritarios=(), hoje=HOJE):
    return dv.atualizar_da_b3(con, tickers, prioritarios, hoje, site, pausa=0)


def yahoo(con, *pagos, ticker="AAAA3", desdobramentos=(), hoje=HOJE):
    with con:
        con.execute("INSERT OR REPLACE INTO lp_dividendos_busca VALUES (?, ?)", (ticker, hoje.isoformat()))
        con.execute("DELETE FROM lp_desdobramentos WHERE ticker = ?", (ticker,))
        con.executemany("INSERT INTO lp_desdobramentos VALUES (?, ?, ?)", [(ticker, *d) for d in desdobramentos])
        dv.gravar(con, ticker, hoje, dict(pagos))


def guardados(con, ticker="AAAA3"):
    return [tuple(r) for r in con.execute(
        "SELECT data, ROUND(valor, 6), fonte FROM lp_dividendos WHERE ticker = ? ORDER BY data", (ticker,))]


def juntos(con, *linhas, ticker="AAAA3"):
    baixar_b3(con, Site({ticker[:4]: ("INVENTADA", list(linhas))}), [ticker])
    return guardados(con, ticker)


# ---------- junção ----------

def test_mesmo_pagamento_nas_duas_fontes_conta_uma_vez(con):
    """A B3 dá o último dia COM direito (sexta 08/05); o Yahoo, o primeiro sem (segunda 11/05)."""
    yahoo(con, ("2026-05-11", 0.5))
    assert juntos(con, linha("08/05/2026", "0,5000123")) == [("2026-05-11", 0.5, "ambas")]


def test_pagamento_de_uma_fonte_so_entra(con):
    yahoo(con, ("2026-05-11", 0.5))
    assert juntos(con, linha("26/04/2024", "2,753976596")) == [
        ("2024-04-29", 2.753977, "b3"), ("2026-05-11", 0.5, "yahoo")]


def test_yahoo_soma_os_pagamentos_do_mesmo_dia(con):
    """Duas parcelas iguais são dois pagamentos de verdade, não linha repetida."""
    yahoo(con, ("2026-05-11", 0.8))
    linhas = [linha("08/05/2026", "0,3"), linha("08/05/2026", "0,3"), linha("08/05/2026", "0,2", tipo="JRS CAP PROPRIO")]
    assert juntos(con, *linhas) == [("2026-05-11", 0.8, "ambas")]


def test_valor_da_b3_vai_para_a_quantidade_de_hoje(con):
    """Quem tinha o papel na véspera do desdobramento recebe pela quantidade antiga."""
    yahoo(con, ("2024-05-02", 0.25), desdobramentos=[("2024-05-02", 2.0), ("2025-03-10", 0.1)])
    assert juntos(con, linha("30/04/2024", "0,05"), linha("10/06/2024", "0,3"), linha("10/06/2025", "0,3")) == [
        ("2024-05-02", 0.25, "ambas"), ("2024-06-11", 3.0, "b3"), ("2025-06-11", 0.3, "b3")]


def test_cada_classe_tem_o_seu_valor(con):
    linhas = [linha("08/05/2026", v, c) for v, c in (("1,0", "ON"), ("1,1", "PN"), ("1,2", "PNB"), ("5,4", "UNT"))]
    tickers = ["AAAA3", "AAAA4", "AAAA6", "AAAA11"]
    for t in tickers:
        yahoo(con, ticker=t)
    site = Site({"AAAA": ("INVENTADA", linhas)})
    baixar_b3(con, site, tickers)
    assert [guardados(con, t)[0][1] for t in tickers] == [1.0, 1.1, 1.2, 5.4]
    assert site.pedidos == ["nome AAAA", "lista AAAA"]              # um pedido por empresa, não por papel


def test_valor_diferente_no_mesmo_dia_fica_o_menor_e_avisa_uma_vez(con, caplog):
    yahoo(con, ("2026-05-11", 1.0), ("2026-08-11", 0.5))
    linhas = [linha("08/05/2026", "1,5"), linha("10/08/2026", "0,4")]
    assert juntos(con, *linhas) == [("2026-05-11", 1.0, "ambas"), ("2026-08-11", 0.4, "ambas")]
    assert caplog.text.count("AAAA3") == 2
    caplog.clear()
    yahoo(con, ("2026-05-11", 1.0), ("2026-08-11", 0.5))            # na noite seguinte, nada mudou
    assert "AAAA3" not in caplog.text
    assert [tuple(r) for r in con.execute("SELECT valor_yahoo, valor_b3 FROM lp_dividendos ORDER BY data")] == [
        (1.0, 1.5), (0.5, 0.4)]


def test_yahoo_que_soma_so_parte_das_parcelas_perde_para_a_b3(con, caplog):
    """Casos reais: PETR4 em 11/2022 (faltou uma de quatro) e CLSC4 em 06/2024 (duas de quatro iguais)."""
    yahoo(con, ("2022-11-22", 1.748708), ("2024-06-27", 1.13907))
    linhas = [linha("21/11/2022", v) for v in ("1,15582", "1,60019", "0,51863", "0,07426")]
    linhas += [linha("26/06/2024", "0,569535")] * 4
    assert juntos(con, *linhas) == [("2022-11-22", 3.3489, "ambas"), ("2024-06-27", 2.27814, "ambas")]
    assert "fica o menor" not in caplog.text


def test_parte_das_parcelas_tem_tolerancia_de_1_por_cento(con, caplog):
    yahoo(con, ("2026-05-11", 1.009), ("2026-08-11", 1.012))
    linhas = [linha(d, v) for d in ("08/05/2026", "10/08/2026") for v in ("1,0", "0,5")]
    assert juntos(con, *linhas) == [("2026-05-11", 1.5, "ambas"), ("2026-08-11", 1.012, "ambas")]
    assert caplog.text.count("fica o menor") == 1


# ---------- devolução de capital: não é dividendo ----------

def capital(data_com, valor, tipo="REST CAP DIN", **outros):
    return linha(data_com, valor, tipo=tipo, **outros)


def com_capital(con):
    return [tuple(r) for r in con.execute(
        "SELECT data, ROUND(valor, 6), fonte, ROUND(capital, 6), valor_yahoo FROM lp_dividendos ORDER BY data")]


@pytest.mark.parametrize("tipo", ["REST CAP DIN", "REDUCAO DE CAPITAL", "Restituição de Capital", "AMORTIZACAO"])
def test_devolucao_de_capital_fica_marcada_e_nao_conta(con, tipo):
    yahoo(con, ("2026-05-11", 2.0))
    juntos(con, capital("08/05/2026", "2,0", tipo), capital("30/04/2024", "3,0", tipo))
    assert com_capital(con) == [("2024-05-02", 0, "b3", 3.0, None), ("2026-05-11", 0, "ambas", 2.0, 2.0)]


@pytest.mark.parametrize("no_yahoo", [2.5, 0.5, 2.0, 0.3])
def test_devolucao_junto_com_dividendo_so_o_dividendo_conta(con, no_yahoo):
    """O Yahoo pode trazer os dois somados, só um deles ou só uma parcela do dividendo."""
    yahoo(con, ("2026-05-11", no_yahoo))
    juntos(con, capital("08/05/2026", "2,0"), linha("08/05/2026", "0,3"), linha("08/05/2026", "0,2"))
    assert com_capital(con) == [("2026-05-11", 0.5, "ambas", 2.0, no_yahoo)]


def test_devolucao_nao_apaga_outro_dividendo_do_yahoo(con):
    """Valores que não batem são pagamentos diferentes, no mesmo dia ou em dia vizinho."""
    yahoo(con, ("2026-05-11", 0.4), ("2026-08-13", 0.7))
    juntos(con, capital("08/05/2026", "2,0"), capital("10/08/2026", "3,0"))
    assert com_capital(con) == [("2026-05-11", 0.4, "ambas", 2.0, 0.4), ("2026-08-11", 0, "b3", 3.0, None),
                                ("2026-08-13", 0.7, "yahoo", None, 0.7)]


def test_devolucao_continua_marcada_quando_o_yahoo_atualiza(con):
    yahoo(con, ("2026-05-11", 2.0))
    juntos(con, capital("08/05/2026", "2,0"))
    yahoo(con, ("2026-05-11", 2.0))
    assert com_capital(con) == [("2026-05-11", 0, "ambas", 2.0, 2.0)]


def test_data_com_poucos_dias_de_diferenca_e_o_mesmo_pagamento(con):
    """Feriado que o calendário não conhece ou bonificação que só o Yahoo desconta: não conta duas vezes."""
    yahoo(con, ("2023-11-20", 0.39), ("2024-06-10", 0.355))
    assert juntos(con, linha("17/11/2023", "0,39"), linha("11/06/2024", "0,37")) == [
        ("2023-11-20", 0.39, "ambas"), ("2024-06-10", 0.355, "ambas")]


def test_ultimo_pregao_do_ano_cai_no_ano_seguinte(con):
    """Em 2022 o último pregão foi 29/12: o primeiro dia sem direito é 02/01/2023."""
    yahoo(con)
    assert juntos(con, linha("29/12/2022", "0,37"), linha("29/12/2025", "0,2")) == [
        ("2023-01-02", 0.37, "b3"), ("2025-12-30", 0.2, "b3")]


def test_pagador_mensal_nao_perde_nem_repete_mes(con):
    """Valor igual todo mês: o Yahoo não tem abril, a B3 não tem maio. São dois pagamentos."""
    yahoo(con, *[(f"2026-{m:02d}-02", 0.1) for m in (2, 3, 5, 6)])
    linhas = [linha(d, "0,1") for d in ("30/01/2026", "27/02/2026", "31/03/2026", "29/05/2026")]
    datas = [d[:7] for d, _, _ in juntos(con, *linhas)]
    assert datas == ["2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]


def test_mesmo_valor_unico_com_um_mes_de_diferenca_e_erro_de_data(con):
    """Caso real (ARML3, 2022): 0,04499 em 04/04 no Yahoo e em 04/05 na B3, e nunca mais esse valor."""
    yahoo(con, ("2022-04-04", 0.04499), ("2023-04-04", 0.2))
    assert juntos(con, linha("03/05/2022", "0,04499299"), linha("03/04/2023", "0,2")) == [
        ("2022-04-04", 0.04499, "ambas"), ("2023-04-04", 0.2, "ambas")]


def test_anunciado_que_ainda_da_direito_nao_entra(con):
    yahoo(con)
    linhas = [linha("22/12/2026", "0,1"), linha("23/12/2026", "0,2"), linha("15/01/2027", "0,3")]
    assert juntos(con, *linhas) == [("2026-12-23", 0.1, "b3")]
    yahoo(con, hoje=date(2026, 12, 28))                             # a data chegou: entra sem baixar de novo
    assert [v for _, v, _ in guardados(con)] == [0.1, 0.2]


def test_pagamento_de_antes_de_o_papel_ser_negociado_nao_entra_sozinho(con):
    """Sem preço na B3, a empresa ainda não tinha ação na bolsa (PASS3) ou a data está errada (NATU3)."""
    yahoo(con, ("2026-05-11", 0.5))
    assert juntos(con, linha("10/06/2025", "2,1", preco="0,00"), linha("08/05/2026", "0,5", preco=None)) == [
        ("2026-05-11", 0.5, "ambas")]


def test_mais_velho_que_a_janela_do_yahoo_nao_entra(con):
    yahoo(con)
    assert juntos(con, linha("29/12/2020", "0,1"), linha("30/12/2020", "0,2")) == [("2021-01-04", 0.2, "b3")]


def test_b3_antes_do_yahoo_espera_os_desdobramentos(con):
    """Sem resposta do Yahoo não se sabe se desdobrou: a lista fica guardada e entra depois."""
    assert juntos(con, linha("30/04/2024", "0,5")) == []
    yahoo(con, desdobramentos=[("2025-03-10", 2.0)])
    assert guardados(con) == [("2024-05-02", 0.25, "b3")]


def test_yahoo_atualizado_nao_apaga_o_que_veio_da_b3(con):
    yahoo(con, ("2026-05-11", 0.5))
    juntos(con, linha("26/04/2024", "2,75"))
    r = {"precos": [("2026-12-22", 10.0)], "dividendos": [("2026-05-11", 0.6)], "desdobramentos": []}
    universo.atualizar_dividendos(con, ["AAAA3"], lambda t, d: r, pausa=0)
    assert guardados(con) == [("2024-04-29", 2.75, "b3"), ("2026-05-11", 0.6, "yahoo")]


# ---------- banco ----------

def test_tabela_que_ja_existia_ganha_as_colunas_e_mantem_os_dados(tmp_path):
    velho = sqlite3.connect(tmp_path / "longo_prazo.db")
    velho.execute("CREATE TABLE lp_dividendos (ticker TEXT, data TEXT, valor REAL, PRIMARY KEY (ticker, data))")
    velho.execute("INSERT INTO lp_dividendos VALUES ('AAAA3', '2026-05-11', 0.5)")
    velho.execute("CREATE TABLE lp_dividendos_busca (ticker TEXT PRIMARY KEY, ultima_ok TEXT NOT NULL)")
    velho.execute("INSERT INTO lp_dividendos_busca VALUES ('AAAA3', '2026-12-22')")
    velho.commit()
    velho.close()
    con = mercado.conectar(tmp_path / "longo_prazo.db")
    for _ in range(2):
        universo.criar_tabelas(con)
    assert juntos(con, linha("08/05/2026", "0,5"), linha("26/04/2024", "2,75")) == [
        ("2024-04-29", 2.75, "b3"), ("2026-05-11", 0.5, "ambas")]
    con.close()


# ---------- leitura da B3 ----------

def test_le_todas_as_paginas_e_tira_os_pontos_do_nome():
    site = Site({"AAAA": ("INV S/A.", [linha(f"{d:02d}/03/2026", "1.234,5") for d in range(1, 6)])}, por_pagina=2)
    nome, pagos = b3.buscar("AAAA", None, "2021-01-01", site, pausa=0)
    assert nome == "INV S/A." and len(pagos) == 5 and pagos["ON", "2026-03-01"] == b3.Anuncio(((1234.5, False),), True)
    assert site.pedidos == ["nome AAAA"] + ["lista AAAA"] * 3


def test_empresa_que_mudou_de_nome_e_procurada_de_novo():
    site = Site({"AAAA": ("NOVO NOME", [linha("02/03/2026", "1,0")])})
    nome, pagos = b3.buscar("AAAA", "NOME VELHO", "2021-01-01", site, pausa=0)
    assert nome == "NOVO NOME" and len(pagos) == 1


@pytest.mark.parametrize("resposta", [
    b"<html>manutencao</html>", b"", b"null", b"[]", b'{"results": []}',
    json.dumps({"page": {"totalRecords": None, "totalPages": None}, "results": None}).encode(),
    json.dumps({"page": {"totalRecords": 2, "totalPages": 1}, "results": [linha("02/03/2026", "1,0")]}).encode(),
    json.dumps({"page": {"totalRecords": 1, "totalPages": 1}, "results": [{"outro": 1}]}).encode(),
    json.dumps({"page": {"totalRecords": 1, "totalPages": 1}, "results": [linha("2026-03-02", "1,0")]}).encode(),
    json.dumps({"page": {"totalRecords": 1, "totalPages": 1}, "results": [linha("02/03/2026", "n/d")]}).encode(),
])
def test_formato_diferente_e_erro(resposta):
    with pytest.raises(b3.ErroB3):
        b3.buscar("AAAA", "INVENTADA", "2021-01-01", lambda url: resposta, pausa=0)


@pytest.mark.parametrize("campo", ["valueCash", "ratio", "closingPricePriorExDate"])
@pytest.mark.parametrize("texto", ["0.50", "2.753976596", "1.234", "1,234.56", "12.34,5", "-1,0", "1e3", "nan", "1,", " "])
def test_numero_em_outro_formato_e_erro(campo, texto):
    site = Site({"AAAA": ("INVENTADA", [{**linha("02/03/2026", "1,0"), campo: texto}])})
    with pytest.raises(b3.ErroB3):
        b3.buscar("AAAA", "INVENTADA", "2021-01-01", site, pausa=0)


@pytest.mark.parametrize("texto, valor", [("0,50", 0.5), ("1.234,5", 1234.5), ("1234,5", 1234.5), ("12.345.678,9", 12345678.9), ("3", 3)])
def test_numero_no_formato_brasileiro(texto, valor):
    site = Site({"AAAA": ("INVENTADA", [linha("02/03/2026", texto)])})
    assert b3.buscar("AAAA", "INVENTADA", "2021-01-01", site, pausa=0)[1]["ON", "2026-03-02"].parcelas == ((valor, False),)


def test_linha_antiga_ilegivel_nao_atrapalha():
    site = Site({"AAAA": ("INVENTADA", [linha("02/03/1995", "?"), linha("02/03/2026", "1,0")])})
    assert list(b3.buscar("AAAA", None, "2021-01-01", site, pausa=0)[1]) == [("ON", "2026-03-02")]


# ---------- quando buscar ----------

def _empresas(con, quantas, linhas=()):
    tickers = [f"AA{chr(65 + n // 26)}{chr(65 + n % 26)}3" for n in range(quantas)]
    for t in tickers:
        yahoo(con, ticker=t)
    return tickers, Site({t[:4]: (f"NOME {t}", list(linhas) or [linha("02/03/2026", "1,0")]) for t in tickers})


def _listas(site):
    pedidos, site.pedidos = [p[6:] for p in site.pedidos if p.startswith("lista")], []
    return pedidos


def test_carteira_todo_dia_e_os_outros_a_cada_7_dias_espalhados(con):
    tickers, site = _empresas(con, 25)
    baixar_b3(con, site, tickers, {"AAAC3"})
    assert len(_listas(site)) == 25                                 # primeira noite: todas
    baixar_b3(con, site, tickers, {"AAAC3"})
    assert _listas(site) == []                                      # segunda rodada no mesmo dia
    vezes = {t[:4]: 0 for t in tickers}
    for n in range(1, 15):
        dia = HOJE + timedelta(days=n)
        if dia.weekday() < 5:
            baixar_b3(con, site, tickers, {"AAAC3"}, dia)
            pedidos = _listas(site)
            assert pedidos[0] == "AAAC" and len(pedidos) <= 6       # um quinto por noite, mais a da carteira
            assert n >= 7 or pedidos == ["AAAC"]
            for p in pedidos:
                vezes[p] += 1
    assert all(vezes.values())


def test_fii_e_bdr_nao_sao_pedidos_a_b3(con):
    site = Site({})
    assert dv.atualizar_da_b3(con, ["AURA33", "BOVA1"], (), HOJE, site, pausa=0) == 0 and site.pedidos == []


def test_b3_fora_para_depois_de_10_falhas_e_nao_apaga_nada(con):
    tickers, site = _empresas(con, 15)
    baixar_b3(con, site, tickers)
    antes = {t: guardados(con, t) for t in tickers}
    site.cai, site.pedidos = {"todas"}, []
    with pytest.raises(RuntimeError, match="10 falhas seguidas"):
        baixar_b3(con, site, tickers, tickers, HOJE + timedelta(days=1))
    assert len(site.pedidos) == 10 and {t: guardados(con, t) for t in tickers} == antes
    assert all(a for a in antes.values())


def test_poucas_empresas_e_nenhuma_responde_tambem_e_falha(con):
    tickers, site = _empresas(con, 2)
    site.cai = {"todas"}
    with pytest.raises(RuntimeError, match="0 de 2"):
        baixar_b3(con, site, tickers)


def test_uma_empresa_com_erro_nao_impede_as_outras(con):
    tickers, site = _empresas(con, 3)
    site.cai = {tickers[0][:4]}
    assert baixar_b3(con, site, tickers) == 2 and guardados(con, tickers[2])


def test_menos_da_metade_responde_e_falha_mas_guarda_o_que_veio(con):
    tickers, site = _empresas(con, 5)
    site.cai = {t[:4] for t in tickers[:3]}
    with pytest.raises(RuntimeError, match="2 de 5"):
        baixar_b3(con, site, tickers)
    assert guardados(con, tickers[4])


# ---------- empresa que troca de nome ----------

def _noites(con, site, tickers, quantas, prioritarios=()):
    for n in range(1, quantas + 1):
        dia = HOJE + timedelta(days=n)
        if dia.weekday() < 5:
            baixar_b3(con, site, tickers, prioritarios, dia)
            yield dia


def test_nome_antigo_que_ainda_responde_e_trocado_em_um_mes(con):
    """Caso real (CCR, hoje Motiva): o nome antigo continua respondendo, só que sem os pagamentos novos."""
    velhas = [linha("26/04/2024", "1,0"), linha("05/11/2024", "2,0")]
    yahoo(con)
    site = Site({"AAAA": ("NOME VELHO", velhas)})
    baixar_b3(con, site, ["AAAA3"])
    site.antigos["NOME VELHO"] = velhas
    site.empresas["AAAA"] = ("NOME NOVO", [linha("06/11/2024", "2,0"), linha("04/09/2026", "3,0")])
    list(_noites(con, site, ["AAAA3"], 35))
    # o de 04/2024 só estava na lista antiga e fica; o de 11/2024 mudou um dia e conta uma vez só
    assert guardados(con) == [("2024-04-29", 1.0, "b3"), ("2024-11-07", 2.0, "b3"), ("2026-09-08", 3.0, "b3")]
    assert con.execute("SELECT nome FROM lp_b3_empresas").fetchone()[0] == "NOME NOVO"


def test_nomes_sao_conferidos_uma_vez_por_mes_espalhados(con):
    tickers, site = _empresas(con, 60)
    baixar_b3(con, site, tickers)
    vezes = {t[:4]: 0 for t in tickers}
    site.pedidos = []
    for _ in _noites(con, site, tickers, 50, tickers[:5]):
        nomes = [p[5:] for p in site.pedidos if p.startswith("nome")]
        site.pedidos = []
        assert len(nomes) <= 3                                      # 60 empresas em 20 noites
        for r in nomes:
            vezes[r] += 1
    assert set(vezes.values()) <= {1, 2, 3}


def test_conferencia_do_nome_fora_do_ar_nao_segura_a_lista_mas_aparece(con):
    tickers, site = _empresas(con, 3)
    baixar_b3(con, site, tickers)
    site.sem_nomes = True
    for t in tickers:
        nome, linhas = site.empresas[t[:4]]
        site.empresas[t[:4]] = (nome, [*linhas, linha("10/08/2026", "0,7")])
    with pytest.raises(RuntimeError, match="nome"):
        baixar_b3(con, site, tickers, tickers, HOJE + timedelta(days=14))
    assert all(len(guardados(con, t)) == 2 for t in tickers)


def test_nome_novo_ainda_sem_lista_continua_com_o_antigo(con):
    tickers, site = _empresas(con, 1)
    baixar_b3(con, site, tickers)
    site.antigos["NOME AAAA3"] = site.empresas["AAAA"][1]
    site.empresas["AAAA"] = ("NOME NOVO", [])
    assert baixar_b3(con, site, tickers, tickers, HOJE + timedelta(days=14)) == 1
    assert "nome AAAA" in site.pedidos[2:]
    assert con.execute("SELECT nome FROM lp_b3_empresas").fetchone()[0] == "NOME AAAA3"


# ---------- pagamento passado não some ----------

def _duas_listas(con, antes, depois):
    yahoo(con)
    juntos(con, *antes)
    baixar_b3(con, Site({"AAAA": ("INVENTADA", depois)}), ["AAAA3"], ["AAAA3"], HOJE + timedelta(days=1))
    return guardados(con)


def test_lista_mais_curta_nao_apaga_pagamento_passado(con, caplog):
    pagos = _duas_listas(con, [linha("26/04/2024", "2,0"), linha("08/05/2026", "0,5"), linha("08/05/2026", "0,6", "PN")],
                         [linha("08/05/2026", "0,4")])
    assert pagos == [("2024-04-29", 2.0, "b3"), ("2026-05-11", 0.4, "b3")]          # o valor corrigido entra
    assert "2024-04-26" in caplog.text
    assert con.execute("SELECT COUNT(*) FROM lp_dividendos_b3 WHERE classe = 'PN'").fetchone()[0] == 1


def test_anuncio_futuro_cancelado_pode_sair(con):
    _duas_listas(con, [linha("08/05/2026", "0,5"), linha("15/01/2027", "0,3")], [linha("08/05/2026", "0,5")])
    assert [r[0] for r in con.execute("SELECT data_com FROM lp_dividendos_b3")] == ["2026-05-08"]


@pytest.mark.parametrize("depois, ficam", [
    ([], []),                                                       # cancelado
    ([linha("23/12/2026", "0,7")], [("2026-12-28", 0.7, "b3")]),    # adiado 8 dias, com o valor corrigido
])
def test_anuncio_cancelado_ou_adiado_entre_duas_leituras_sai(con, depois, ficam):
    """Lido no dia 10, quando ainda era futuro, e de novo no dia 17 ou 28, quando a data já passou."""
    sempre = linha("08/05/2026", "0,5")
    yahoo(con)
    for dia, linhas in ((10, [sempre, linha("15/12/2026", "0,3")]), (17, [sempre, *depois]), (28, [sempre, *depois])):
        baixar_b3(con, Site({"AAAA": ("INVENTADA", linhas)}), ["AAAA3"], ["AAAA3"], date(2026, 12, dia))
    yahoo(con, hoje=date(2026, 12, 28))
    assert guardados(con) == [("2026-05-11", 0.5, "b3"), *ficam]


def test_anuncio_ja_guardado_nao_e_a_data_nova_do_que_sumiu(con):
    """Paga igual todo mês: some novembro, e dezembro, que já se conhecia, não é novembro com a data corrigida."""
    yahoo(con)
    novembro, dezembro = linha("13/11/2026", "0,1"), linha("15/12/2026", "0,1")
    for dia, linhas in ((10, [novembro, dezembro]), (17, [dezembro])):
        baixar_b3(con, Site({"AAAA": ("INVENTADA", linhas)}), ["AAAA3"], ["AAAA3"], date(2026, 12, dia))
    assert guardados(con) == [("2026-11-16", 0.1, "b3"), ("2026-12-16", 0.1, "b3")]


def test_unico_anuncio_futuro_cancelado_deixa_a_lista_vazia_sem_erro(con):
    yahoo(con)
    for dia, linhas in ((10, [linha("15/12/2026", "0,3")]), (17, [])):
        assert baixar_b3(con, Site({"AAAA": ("INVENTADA", linhas)}), ["AAAA3"], ["AAAA3"], date(2026, 12, dia)) == 1
    assert guardados(con) == []


def test_pagamento_que_passou_entre_duas_leituras_fica_protegido_na_seguinte(con):
    yahoo(con)
    sempre, novo = linha("08/05/2026", "0,5"), linha("15/12/2026", "0,3")
    for dia, linhas in ((10, [sempre, novo]), (17, [sempre, novo]), (24, [sempre])):
        baixar_b3(con, Site({"AAAA": ("INVENTADA", linhas)}), ["AAAA3"], ["AAAA3"], date(2026, 12, dia))
    assert guardados(con) == [("2026-05-11", 0.5, "b3"), ("2026-12-16", 0.3, "b3")]


@pytest.mark.parametrize("depois, ficam", [({}, []), ({"2026-12-24": 0.7}, [("2026-12-24", 0.7, "yahoo")])])
def test_anuncio_que_o_yahoo_cancela_ou_adia_sai(con, depois, ficam):
    for dia, pagos in ((10, {"2026-05-11": 0.5, "2026-12-16": 0.3}), (28, {"2026-05-11": 0.5, **depois})):
        with con:
            dv.gravar_do_yahoo(con, "AAAA3", date(2026, 12, dia), pagos, {})
            con.execute("INSERT OR REPLACE INTO lp_dividendos_busca VALUES ('AAAA3', ?)", (f"2026-12-{dia}",))
    assert guardados(con) == [("2026-05-11", 0.5, "yahoo"), *ficam]


def test_primeira_leitura_sem_nenhuma_anterior(con):
    with con:
        dv.gravar_do_yahoo(con, "AAAA3", HOJE, {"2026-05-11": 0.5}, {"2026-10-01": 2.0})
        con.execute("INSERT INTO lp_dividendos_busca VALUES ('AAAA3', '2026-12-23')")
    assert juntos(con, linha("26/04/2024", "2,0"), linha("15/01/2027", "0,3")) == [
        ("2024-04-29", 1.0, "b3"), ("2026-05-11", 0.5, "yahoo")]


@pytest.mark.parametrize("nova, valor", [("12/05/2026", "0,5"), ("06/05/2026", "0,55"), ("20/05/2026", "0,5")])
def test_b3_corrige_a_data_e_o_pagamento_nao_fica_duas_vezes(con, nova, valor):
    """O de fevereiro tem o mesmo valor: mesmo assim é o de maio que andou."""
    pagos = _duas_listas(con, [linha("09/02/2026", "0,5"), linha("08/05/2026", "0,5")],
                         [linha("09/02/2026", "0,5"), linha(nova, valor)])
    assert len(pagos) == 2 and pagos[1][1] == float(valor.replace(",", "."))


def test_data_corrigida_para_o_dia_de_outro_pagamento(con):
    pagos = _duas_listas(con, [linha("08/05/2026", "0,5"), linha("11/05/2026", "0,3")],
                         [linha("11/05/2026", "0,3"), linha("11/05/2026", "0,5")])
    assert pagos == [("2026-05-12", 0.8, "b3")]


def test_pagador_mensal_perde_um_mes_quando_sai_o_proximo(con):
    """Valor igual todo mês: o mês novo não é o antigo com a data corrigida."""
    pagos = _duas_listas(con, [linha("30/09/2026", "0,1"), linha("30/10/2026", "0,1")],
                         [linha("30/09/2026", "0,1"), linha("30/11/2026", "0,1")])
    assert [d for d, _, _ in pagos] == ["2026-10-01", "2026-11-03", "2026-12-01"]


def do_yahoo(con, *pagos, desdobramentos=()):
    r = {"precos": [("2026-12-22", 10.0)], "dividendos": list(pagos), "desdobramentos": list(desdobramentos)}
    assert universo.atualizar_dividendos(con, ["AAAA3"], lambda t, d: r, pausa=0)["ok"] == 1


def test_yahoo_sem_dividendos_nao_apaga_os_que_so_ele_tinha(con, caplog):
    do_yahoo(con, ("2024-05-02", 0.25), ("2026-05-11", 0.5), desdobramentos=[("2025-03-10", 2.0)])
    juntos(con, linha("10/06/2024", "0,3"))
    do_yahoo(con)
    assert guardados(con) == [("2024-05-02", 0.25, "yahoo"), ("2024-06-11", 0.15, "b3"), ("2026-05-11", 0.5, "yahoo")]
    assert "2026-05-11" in caplog.text


def test_yahoo_vazio_nao_apaga_o_desdobramento_usado_na_b3(con):
    do_yahoo(con, desdobramentos=[("2025-03-10", 2.0)])
    juntos(con, linha("10/06/2024", "0,3"))
    do_yahoo(con)
    assert guardados(con) == [("2024-06-11", 0.15, "b3")]


def test_pagamento_que_sobrou_do_yahoo_acompanha_desdobramento_novo(con):
    do_yahoo(con, ("2024-05-02", 0.4), ("2026-05-11", 0.5))
    do_yahoo(con, ("2026-05-11", 0.25), desdobramentos=[("2026-10-01", 2.0)])
    assert guardados(con) == [("2024-05-02", 0.2, "yahoo"), ("2026-05-11", 0.25, "yahoo")]


@pytest.mark.parametrize("nova, valor", [("2026-05-13", 0.5), ("2026-05-08", 0.55), ("2026-05-20", 0.5)])
def test_yahoo_corrige_a_data_ou_o_valor(con, nova, valor):
    do_yahoo(con, ("2026-02-10", 0.5), ("2026-05-11", 0.5))
    do_yahoo(con, ("2026-02-10", 0.6), (nova, valor))
    assert guardados(con) == [("2026-02-10", 0.6, "yahoo"), (nova, valor, "yahoo")]


def test_yahoo_corrige_desdobramento_errado(con):
    do_yahoo(con, ("2024-05-02", 0.25), desdobramentos=[("2025-03-10", 2.0)])
    do_yahoo(con, ("2024-05-02", 0.5))
    assert guardados(con) == [("2024-05-02", 0.5, "yahoo")]
    assert con.execute("SELECT COUNT(*) FROM lp_desdobramentos").fetchone()[0] == 0


def test_lista_que_esvaziou_nao_apaga_o_que_ja_havia(con, caplog):
    tickers, site = _empresas(con, 2)
    baixar_b3(con, site, tickers)
    site.empresas["AAAA"] = (site.empresas["AAAA"][0], [])
    baixar_b3(con, site, tickers, tickers, HOJE + timedelta(days=1))
    assert guardados(con, "AAAA3") == [("2026-03-03", 1.0, "b3")] and "AAAA" in caplog.text


def test_empresa_sem_dividendo_nenhum_nao_e_erro(con):
    tickers, site = _empresas(con, 1)
    site.empresas["AAAA"] = ("NUNCA PAGOU", [])
    assert baixar_b3(con, site, tickers) == 1


# ---------- rotina da noite ----------

def _no_mercado(con, ticker, tipo="acao"):
    con.execute("INSERT INTO lp_mercado VALUES (?, ?, 'N', 'BRAAAAACNOR1', '2026-12-23', 10, 5e6)", (ticker, tipo))
    con.commit()


def _yahoo_vazio(ticker, desde):
    return {"precos": [("2026-12-23", 10.0)], "dividendos": [], "desdobramentos": []}


def _rede(monkeypatch, site):
    monkeypatch.setattr(universo.time, "sleep", lambda s: None)
    return rotina.Rede(quebra, quebra, _yahoo_vazio, site)


def test_rotina_busca_as_acoes_na_b3_e_anota_a_fonte(con, monkeypatch):
    _no_mercado(con, "AAAA3")
    _no_mercado(con, "FFFF11", "fii")
    site = Site({"AAAA": ("INVENTADA", [linha("26/04/2024", "2,75")]), "FFFF": ("FUNDO", [])})
    r = rotina.rodar(con, HOJE, rede=_rede(monkeypatch, site))
    assert rotina.DIVIDENDOS_B3 in r["ok"] and site.pedidos == ["nome AAAA", "lista AAAA"]
    assert guardados(con) == [("2024-04-29", 2.75, "b3")]
    assert mercado.fontes(con)[rotina.DIVIDENDOS_B3]["dados_ate"] == HOJE.isoformat()


def test_b3_fora_aparece_nas_fontes_e_o_selo_sai_com_o_yahoo(con, monkeypatch):
    _no_mercado(con, "AAAA3")
    r = rotina.rodar(con, HOJE, rede=_rede(monkeypatch, quebra))
    assert rotina.DIVIDENDOS_B3 in r["erros"] and rotina.DIVIDENDOS in r["ok"] and r["selos"] == 1
    assert mercado.fontes(con)[rotina.DIVIDENDOS_B3]["falhas_seguidas"] == 1


def test_na_internet_de_verdade_a_b3_esta_ligada():
    assert rotina.REDE.baixar_b3 is b3.baixar
