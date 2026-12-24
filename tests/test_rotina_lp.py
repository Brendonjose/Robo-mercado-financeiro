"""Rotina da noite do robô de longo prazo e avisos. Tudo inventado; internet e Telegram de mentira."""

import json
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from cerebro.coleta import cotahist, cvm
from cerebro.investimentos import banco
from cerebro.longo_prazo import avisos_mes, mercado, rotina, selo, universo
from comum import config, pessoal_db

HOJE = date(2026, 12, 23)
CNPJ, FUNDO = "11.111.111/0001-11", "22.222.222/0001-22"


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(cotahist, "PASTA_PRECOS", tmp_path / "acoes")
    monkeypatch.setattr(cotahist, "PASTA_FIIS", tmp_path / "fiis")
    monkeypatch.setattr(universo.time, "sleep", lambda s: None)
    monkeypatch.setattr(rotina.avisos, "enviar", lambda *a, **k: pytest.fail("mensagem de verdade num teste"))
    monkeypatch.setattr(rotina.requests, "head", lambda *a, **k: pytest.fail("internet num teste"))
    monkeypatch.setattr(cvm.rede.requests, "get", lambda *a, **k: pytest.fail("internet num teste"))
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    c = mercado.conectar(tmp_path / "longo_prazo.db")
    universo.criar_tabelas(c)
    yield c
    c.close()


# ---------- cenário ----------

def papel_no_mercado(con, ticker="AAAA3", dia="2026-12-23", volume=5e6, tipo="acao", preco=10.0):
    con.execute("INSERT OR REPLACE INTO lp_mercado VALUES (?, ?, ?, 'BRAAAAACNOR1', ?, ?, ?)",
                (ticker, tipo, f"NOME {ticker}", dia, preco, volume))
    con.commit()


def empresa(con, ticker="AAAA3", cnpj=CNPJ):
    con.execute("INSERT OR REPLACE INTO lp_empresas VALUES (?, 'Inventada S.A.', 'Bancos', 'financeira', 0)", (cnpj,))
    con.execute("INSERT OR REPLACE INTO lp_codigos VALUES (?, ?, 1)", (ticker, cnpj))
    con.commit()


def gravar_selo(con, ticker, dia, nivel, alertas=(), pregao=None, itens=()):
    con.execute("INSERT OR REPLACE INTO lp_selos VALUES (?, ?, 'Inventada', 'comum', 'Setor', ?, 0.7, ?, ?, ?)",
                (dia, ticker, nivel, json.dumps(list(itens)), json.dumps(list(alertas)),
                 json.dumps({"pregao": pregao or dia})))
    con.commit()


def serie(con, ticker, *niveis, fim=HOJE, alertas=()):
    """Um selo por dia, o último em `fim`."""
    for n, nivel in enumerate(reversed(niveis)):
        gravar_selo(con, ticker, (fim - timedelta(days=n)).isoformat(), nivel, alertas)


def fato(con, protocolo, dia="2026-12-22", cnpj=CNPJ, assunto="Assunto inventado"):
    con.execute("INSERT INTO lp_fatos (protocolo, cnpj, data, assunto) VALUES (?, ?, ?, ?)",
                (protocolo, cnpj, dia, assunto))
    con.commit()


class Telegram:
    def __init__(self, funciona=True):
        self.textos, self.funciona = [], funciona

    def __call__(self, texto):
        self.textos.append(texto)
        return self.funciona


def avisar(con, hoje=HOJE, carteira=("AAAA3",), lista=(), telegram=None):
    telegram = telegram or Telegram()
    p = pessoal_db.conectar()
    avisos_mes.enviar_do_dia(con, p, hoje, None if carteira is None else set(carteira), set(lista), telegram)
    p.close()
    return telegram.textos


def montar(con, hoje=HOJE):
    p = pessoal_db.conectar()
    try:
        return avisos_mes.montar(con, p, hoje, {"AAAA3"}, set())
    finally:
        p.close()


def ja_rodou(con):
    """A primeira noite, que só aprende o que já existia."""
    fato(con, "antigo", "2026-12-01")
    mercado.fonte_ok(con, rotina.FATOS, "2026-12-01")
    assert avisar(con, HOJE - timedelta(days=9)) == []


def quebra(*a):
    raise ConnectionError("sem internet")


def sem_rede():
    return rotina.Rede(quebra, quebra, quebra)


# ---------- etapas ----------

def test_uma_etapa_falha_e_as_outras_rodam(con):
    papel_no_mercado(con)
    feitas = []
    r = rotina.rodar(con, HOJE, {"A": quebra, "B": lambda: feitas.append("B") or "2026-12-20"})
    assert feitas == ["B"] and list(r["erros"]) == ["A"] and r["selos"] == 1
    f = mercado.fontes(con)
    assert f["A"]["falhas_seguidas"] == 1 and "sem internet" in f["A"]["erro"]
    assert f["B"]["dados_ate"] == "2026-12-20" and f["B"]["falhas_seguidas"] == 0


def test_etapa_que_quebra_no_meio_nao_grava_pela_metade(con):
    papel_no_mercado(con)

    def meio():
        con.execute("INSERT INTO lp_empresas VALUES ('x', 'x', 'x', 'comum', 0)")
        quebra()
    rotina.rodar(con, HOJE, {"A": meio})
    assert not con.execute("SELECT 1 FROM lp_empresas").fetchone()


def test_sem_internet_mantem_selo_anterior_com_a_data(con):
    papel_no_mercado(con, dia="2026-12-22")
    ontem = HOJE - timedelta(days=1)
    rotina.rodar(con, ontem, {"A": lambda: "2026-12-22"})
    r = rotina.rodar(con, HOJE, rede=sem_rede())
    assert len(r["erros"]) >= 5 and r["selos"] == 0
    assert [(s["ticker"], s["data"]) for s in rotina.selos_do_dia(con)] == [("AAAA3", "2026-12-22")]


def test_cvm_e_yahoo_fora_mas_com_pregao_novo_faz_o_selo(con):
    papel_no_mercado(con, dia="2026-12-22")
    rotina.rodar(con, HOJE - timedelta(days=1), {"A": lambda: "x"})
    papel_no_mercado(con, dia="2026-12-23")
    assert rotina.rodar(con, HOJE, {"A": quebra})["selos"] == 1
    assert rotina.selo_atual(con, "AAAA3")["data"] == "2026-12-23"


def test_sem_a_pasta_dos_fiis_os_selos_usam_o_ultimo_preco(con, tmp_path):
    papel_no_mercado(con, "FFFF11", dia="2026-12-22", tipo="fii", preco=90.0)
    linha = {"data": pd.Timestamp("2026-12-23"), "ticker": "AAAA3", "nome": "AAAA", "especi": "ON",
             "isin": "BRAAAAACNOR1", "fechamento": 11.0, "volume": 5e6}
    cotahist.acrescentar(pd.DataFrame([linha]).reindex(columns=cotahist.COLUNAS), tmp_path / "acoes")
    r = rotina.rodar(con, HOJE, da_carteira={"AAAA3"}, rede=sem_rede())
    assert rotina.PRECOS not in r["erros"] and r["selos"] == 2
    assert rotina.selo_atual(con, "FFFF11")["indicadores"]["preco"] == 90.0
    assert rotina.selo_atual(con, "AAAA3")["indicadores"]["data_preco"] == "2026-12-23"


# ---------- arquivos da CVM ----------

class CVM:
    """Servidor de mentira: `marcas` tem a versão de cada arquivo; o que não está lá é 404."""

    def __init__(self, marcas):
        self.marcas, self.baixados = marcas, []

    def rede(self):
        return rotina.Rede(lambda url: self.marcas.get(_nome(url)), self.baixar, quebra)

    def baixar(self, url):
        self.baixados.append(_nome(url))
        return b"conteudo"


def _nome(url):
    return url.rsplit("/", 1)[1][:-4]


def _todos(ate=2026, marca="v1"):
    nomes = [f"dfp_cia_aberta_{a}" for a in range(2020, ate + 1)]
    nomes += [f"{n}_{a}" for n in ("itr_cia_aberta", "fca_cia_aberta", "ipe_cia_aberta", "inf_mensal_fii")
              for a in range(2025, ate + 1)]
    return dict.fromkeys(nomes, marca)


@pytest.fixture
def leitores(monkeypatch):
    """No lugar da leitura de verdade (testada em test_cvm.py), só pede os mesmos arquivos."""
    def cia(*tipos):
        def ler(con, anos, baixar):
            for ano in anos if isinstance(anos, list) else [anos]:
                for t in tipos:
                    baixar(cvm.URL_CIA.format(tipo=t.upper(), nome=f"{t}_cia_aberta_{ano}"))
        return ler
    monkeypatch.setattr(cvm, "atualizar_balancos", cia("dfp", "itr"))
    monkeypatch.setattr(cvm, "atualizar_cadastro", cia("fca"))
    monkeypatch.setattr(cvm, "atualizar_fatos", cia("ipe"))
    monkeypatch.setattr(cvm, "atualizar_fiis", lambda con, anos, baixar: [
        baixar(cvm.URL_FII.format(nome=f"inf_mensal_fii_{a}")) for a in anos])


def test_primeira_carga_tudo_e_depois_so_o_que_mudou(con, leitores):
    papel_no_mercado(con)
    site = CVM(_todos())
    r = rotina.rodar(con, HOJE, rede=site.rede())
    assert sorted(site.baixados) == sorted(_todos()) and not [e for e in r["erros"] if "CVM" in e]
    site.baixados.clear()
    rotina.rodar(con, HOJE + timedelta(days=1), rede=site.rede())
    assert site.baixados == []
    site.marcas |= {"itr_cia_aberta_2026": "v2", "dfp_cia_aberta_2021": "v2"}
    rotina.rodar(con, HOJE + timedelta(days=2), rede=site.rede())
    assert site.baixados == ["itr_cia_aberta_2026"]                 # ano velho já carregado não se olha mais


def test_fonte_sem_versao_baixa_no_maximo_uma_vez_por_dia(con, leitores):
    papel_no_mercado(con)
    site = CVM(_todos(marca=""))
    rotina.rodar(con, HOJE, rede=site.rede())
    site.baixados.clear()
    rotina.rodar(con, HOJE, rede=site.rede())
    assert site.baixados == []
    rotina.rodar(con, HOJE + timedelta(days=1), rede=site.rede())
    assert len(site.baixados) == 10                                  # dfp, itr, fca, ipe e fii de 2025 e 2026


def test_ano_que_falhou_na_primeira_carga_e_buscado_de_novo(con, leitores, monkeypatch):
    papel_no_mercado(con)
    site = CVM(_todos())
    normal = site.baixar
    site.baixar = lambda url: quebra() if "dfp_cia_aberta_2022" in url else normal(url)
    r = rotina.rodar(con, HOJE, rede=site.rede())
    assert "2022" in r["erros"][rotina.BALANCOS] and "dfp_cia_aberta_2023" in site.baixados
    site.baixados.clear()
    site.baixar = normal
    assert rotina.BALANCOS not in rotina.rodar(con, HOJE, rede=site.rede())["erros"]
    assert site.baixados == ["dfp_cia_aberta_2022"]


def test_janeiro_sem_o_arquivo_do_ano_novo_nao_e_falha(con, leitores):
    papel_no_mercado(con, dia="2027-01-05")
    r = rotina.rodar(con, date(2027, 1, 5), rede=CVM(_todos()).rede())
    assert not [e for e in r["erros"] if "CVM" in e]


@pytest.mark.parametrize("sumiu", ["fca_cia_aberta_2025", "fca_cia_aberta_2026"])
def test_arquivo_que_ja_deveria_existir_conta_como_falha(con, leitores, sumiu):
    papel_no_mercado(con)
    marcas = _todos()
    del marcas[sumiu]
    r = rotina.rodar(con, HOJE, rede=CVM(marcas).rede())
    assert sumiu in r["erros"][rotina.CADASTRO]


def test_marca_do_arquivo(monkeypatch):
    class R:
        def __init__(self, status, **cabecalhos):
            self.status_code, self.headers = status, cabecalhos

        def raise_for_status(self):
            if self.status_code >= 400:
                raise rotina.requests.HTTPError(str(self.status_code))
    respostas = []
    monkeypatch.setattr(rotina.requests, "head", lambda *a, **k: respostas.pop(0))
    monkeypatch.setattr(rotina.time, "sleep", lambda s: None)
    respostas[:] = [R(200, ETag='"a"'), R(404), R(405), R(200), R(500), R(200, **{"Last-Modified": "ontem"})]
    assert [rotina._marca("u") for _ in range(5)] == ['"a"', None, "", "", "ontem"]
    respostas[:] = [R(500)] * 3
    with pytest.raises(rotina.rede.ErroDownload):
        rotina._marca("u")


# ---------- dividendos ----------

def _yahoo(pedidos, falham=()):
    def buscar(ticker, desde):
        pedidos.append(ticker)
        if ticker in falham:
            raise ConnectionError("sem resposta")
        return {"precos": [("2026-12-23", 10.0)], "dividendos": [("2026-05-10", 1.0)], "desdobramentos": []}
    return buscar


def _so_yahoo(buscar):
    return rotina.Rede(quebra, quebra, buscar)


def test_yahoo_fora_vira_falha_da_fonte(con):
    for n in range(12):
        papel_no_mercado(con, f"AA{chr(65 + n)}A3")
    r = rotina.rodar(con, HOJE, rede=_so_yahoo(quebra))
    assert rotina.DIVIDENDOS in r["erros"] and mercado.fontes(con)[rotina.DIVIDENDOS]["falhas_seguidas"] == 1


def test_um_papel_sem_resposta_nao_e_falha_da_fonte(con):
    papel_no_mercado(con)
    r = rotina.rodar(con, HOJE, da_carteira={"BDRX34"}, rede=_so_yahoo(_yahoo([], {"BDRX34"})))
    assert rotina.DIVIDENDOS not in r["erros"]


def test_dividendos_busca_primeiro_quem_esta_ha_mais_tempo_sem(con):
    for t in ("AAAA3", "BBBB3", "CCCC3", "DDDD3"):
        papel_no_mercado(con, t)
    hoje = date.today().isoformat()
    con.executemany("INSERT INTO lp_dividendos_busca VALUES (?, ?)",
                    [("AAAA3", hoje), ("BBBB3", "2026-02-02"), ("CCCC3", "2026-01-01")])
    con.commit()
    pedidos = []
    rotina.rodar(con, date.today(), rede=_so_yahoo(_yahoo(pedidos)))
    assert pedidos == ["CCCC3", "BBBB3", "DDDD3"]                    # quem já veio hoje não se repete


# ---------- selos ----------

def test_selo_traz_o_contrato_inteiro(con):
    papel_no_mercado(con)
    empresa(con)
    rotina.rodar(con, HOJE, {"A": lambda: "x"})
    s = rotina.selo_atual(con, "AAAA3")
    assert set(s) == {"ticker", "nome", "tipo", "setor", "data", "nivel", "nota", "itens", "alertas", "indicadores"}
    assert (s["nome"], s["tipo"], s["setor"], s["data"]) == ("Inventada S.A.", "financeira", "Bancos", "2026-12-23")
    assert s["nivel"] == "sem_dados" and s["nota"] is None and s["alertas"] == []
    assert s["itens"][0]["situacao"] == "sem_dado" and s["indicadores"]["pregao"] == "2026-12-23"
    assert rotina.selo_atual(con, "ZZZZ3") is None


def test_rodar_duas_vezes_no_dia_nao_duplica(con):
    papel_no_mercado(con)
    for _ in range(2):
        rotina.rodar(con, HOJE, {"A": lambda: "x"})
    assert con.execute("SELECT COUNT(*) FROM lp_selos").fetchone()[0] == 1 and len(rotina.selos_do_dia(con)) == 1


def test_papel_que_quebra_nao_impede_os_outros(con, monkeypatch, caplog):
    papel_no_mercado(con, "AAAA3")
    papel_no_mercado(con, "BBBB3")
    certo = selo.avaliar
    monkeypatch.setattr(selo, "avaliar", lambda ind, lim: 1 / 0 if ind.ticker == "AAAA3" else certo(ind, lim))
    r = rotina.rodar(con, HOJE, {"A": lambda: "x"})
    assert r["selos"] == 1 and rotina.SELOS not in r["erros"] and "AAAA3" in caplog.text
    assert [s["ticker"] for s in rotina.selos_do_dia(con)] == ["BBBB3"]


def test_todos_os_papeis_quebrados_ou_nenhum_papel_e_falha(con, monkeypatch):
    assert rotina.SELOS in rotina.rodar(con, HOJE, {"A": lambda: "x"})["erros"]
    papel_no_mercado(con)
    monkeypatch.setattr(selo, "avaliar", lambda *a: 1 / 0)
    assert rotina.SELOS in rotina.rodar(con, HOJE, {"A": lambda: "x"})["erros"]


def test_configuracao_errada_nao_derruba_a_rotina(con, monkeypatch):
    papel_no_mercado(con)

    def ruim(*a):
        raise config.ErroConfiguracao("faltam os campos")
    monkeypatch.setattr(selo, "carregar_limites", ruim)
    assert "faltam os campos" in rotina.rodar(con, HOJE, {"A": lambda: "x"})["erros"][rotina.SELOS]


def test_papel_que_saiu_da_lista_some_depois_de_10_dias_menos_o_da_carteira(con):
    gravar_selo(con, "AAAA3", "2026-12-23", "quase")
    gravar_selo(con, "BBBB3", "2026-12-13", "quase")
    gravar_selo(con, "CCCC3", "2026-12-12", "quase")
    assert [s["ticker"] for s in rotina.selos_do_dia(con)] == ["AAAA3", "BBBB3"]
    assert [s["ticker"] for s in rotina.selos_do_dia(con, {"CCCC3"})] == ["AAAA3", "BBBB3", "CCCC3"]


def test_selos_de_um_mes_atras(con):
    for dia, nivel in (("2026-11-10", "aprovada"), ("2026-11-23", "quase"), ("2026-11-24", "fora"),
                       ("2026-12-23", "atencao")):
        gravar_selo(con, "AAAA3", dia, nivel)
    gravar_selo(con, "BBBB3", "2026-12-20", "quase")
    antes = rotina.selos_de(con, 30, HOJE)
    assert [(s["ticker"], s["data"], s["nivel"]) for s in antes] == [("AAAA3", "2026-11-23", "quase")]


# ---------- avisos ----------

def test_fonte_3_dias_fora_avisa_uma_vez(con):
    dias = [HOJE + timedelta(days=n) for n in range(6)]
    textos = []
    mercado.fonte_ok(con, "CVM", "2026-09-30")
    for dia in dias[:4]:
        mercado.fonte_falhou(con, "CVM", "caiu", dia)
        textos.append(avisar(con, dia))
    assert [len(t) for t in textos] == [0, 0, 1, 0]
    assert "CVM" in textos[2][0] and "3 dias" in textos[2][0] and "30/09/2026" in textos[2][0]
    mercado.fonte_ok(con, "CVM", "2026-09-30")
    assert avisar(con, dias[4]) == []
    for n in range(5, 8):                                            # voltou e caiu de novo: avisa de novo
        mercado.fonte_falhou(con, "CVM", "caiu", HOJE + timedelta(days=n))
    assert len(avisar(con, HOJE + timedelta(days=7))) == 1


def test_selo_caiu_so_avisa_no_terceiro_pregao(con):
    serie(con, "AAAA3", "aprovada", "quase", "quase", fim=HOJE)
    assert avisar(con) == []
    amanha = HOJE + timedelta(days=1)
    gravar_selo(con, "AAAA3", amanha.isoformat(), "quase", itens=[
        {"chave": "divida", "nome": "Dívida", "valor": "4 vezes", "limite": "no máximo 3", "situacao": "reprovou"}])
    [texto] = avisar(con, amanha)
    assert "AAAA3" in texto and "Aprovada para Quase lá" in texto and "Dívida" in texto
    gravar_selo(con, "AAAA3", (HOJE + timedelta(days=2)).isoformat(), "quase")
    assert avisar(con, HOJE + timedelta(days=2)) == []


def test_feriado_nao_conta_como_pregao(con):
    gravar_selo(con, "AAAA3", "2026-12-21", "aprovada")
    gravar_selo(con, "AAAA3", "2026-12-22", "quase")
    gravar_selo(con, "AAAA3", "2026-12-23", "quase")
    gravar_selo(con, "AAAA3", "2026-12-24", "quase", pregao="2026-12-23")
    assert avisar(con, date(2026, 12, 24)) == []


def test_selo_que_voltou_nao_avisa(con):
    serie(con, "AAAA3", "aprovada", "quase", "quase", "aprovada", "quase", "quase")
    assert avisar(con) == []


def test_ficar_sem_dados_nao_e_queda(con):
    serie(con, "AAAA3", "aprovada", "sem_dados", "sem_dados", "sem_dados")
    assert avisar(con) == []


def test_selo_vai_e_volta_nao_enche_o_telegram(con):
    serie(con, "AAAA3", "aprovada", "quase", "quase", "quase")
    assert len(avisar(con)) == 1
    fim = HOJE + timedelta(days=4)
    serie(con, "AAAA3", "aprovada", "quase", "quase", "quase", fim=fim)
    assert avisar(con, fim) == []
    fim = HOJE + timedelta(days=8)
    serie(con, "AAAA3", "quase", "fora", "fora", "fora", fim=fim)    # caiu mais: isso é novo
    assert len(avisar(con, fim)) == 1


def test_alerta_novo_avisa_uma_vez(con):
    serie(con, "AAAA3", "quase", "quase", fim=HOJE - timedelta(days=1))
    gravar_selo(con, "AAAA3", HOJE.isoformat(), "atencao", ["Prejuízo nos últimos 12 meses"])
    [texto] = avisar(con)
    assert "AAAA3" in texto and "Prejuízo nos últimos 12 meses" in texto
    amanha = HOJE + timedelta(days=1)
    gravar_selo(con, "AAAA3", amanha.isoformat(), "atencao", ["Prejuízo nos últimos 12 meses"])
    assert avisar(con, amanha) == []


REPROVOU = [{"chave": "roe", "nome": "Rentabilidade (ROE)", "valor": "5%", "limite": "mínimo 12%", "situacao": "reprovou"}]


@pytest.mark.parametrize("itens, dito_ha, avisos", [
    ((), 2, 0),                     # só o alerta, que ele já leu
    (REPROVOU, 2, 1),               # há outro motivo
    ((), 31, 1),                    # o alerta foi dito há mais de 30 dias
    ((), None, 1)])                 # o alerta não foi dito
def test_selo_que_caiu_so_pelo_alerta_ja_avisado_nao_repete(con, itens, dito_ha, avisos):
    alerta = "Empresa em recuperação judicial"
    serie(con, "AAAA3", "aprovada", "aprovada", fim=HOJE - timedelta(days=3))
    for n in range(3):
        gravar_selo(con, "AAAA3", (HOJE - timedelta(days=n)).isoformat(), "atencao", [alerta], itens=itens)
    p = pessoal_db.conectar()
    avisos_mes.criar_tabelas(p)
    with p:                         # o próprio alerta não sai de novo hoje
        p.execute("INSERT INTO lp_avisos VALUES ('outro', '2026-12-01')")
        if dito_ha:
            p.execute("INSERT INTO lp_avisos VALUES (?, ?)", (f"alerta:AAAA3:{alerta}", (HOJE - timedelta(days=dito_ha)).isoformat()))
    p.close()
    assert "".join(avisar(con)).count("o selo caiu de Aprovada para Atenção") == avisos
    if not avisos:                  # e não volta nas noites seguintes, enquanto nada mais mudar
        amanha = HOJE + timedelta(days=1)
        gravar_selo(con, "AAAA3", amanha.isoformat(), "atencao", [alerta])
        assert avisar(con, amanha) == []


def test_alerta_da_lista_avisa_e_de_fora_nao(con):
    for t in ("AAAA3", "BBBB3", "CCCC3"):
        gravar_selo(con, t, "2026-12-22", "quase")
        gravar_selo(con, t, "2026-12-23", "atencao", ["Patrimônio líquido negativo"])
    [texto] = avisar(con, carteira=["AAAA3"], lista=["BBBB3"])
    assert "AAAA3" in texto and "BBBB3" in texto and "CCCC3" not in texto


def test_alerta_que_apareceu_quando_os_dados_chegaram_nao_e_novo(con):
    gravar_selo(con, "AAAA3", "2026-12-22", "sem_dados")
    gravar_selo(con, "AAAA3", "2026-12-23", "atencao", ["Patrimônio líquido negativo"])
    assert avisar(con) == []


def test_fato_so_da_carteira(con):
    empresa(con, "AAAA3")
    empresa(con, "AAAA4")
    empresa(con, "BBBB3", "33.333.333/0001-33")
    ja_rodou(con)
    fato(con, "p1", assunto="Aquisição de uma fábrica")
    fato(con, "p2", cnpj="33.333.333/0001-33", assunto="Outra empresa")
    [texto] = avisar(con, carteira=["AAAA3", "AAAA4"], lista=["BBBB3"])
    assert texto.count("Aquisição de uma fábrica") == 1 and "22/12" in texto and "Outra empresa" not in texto
    assert avisar(con, HOJE + timedelta(days=1), ["AAAA3", "BBBB3"]) == []       # comprou depois: já é velho


def test_no_maximo_um_aviso_por_dia_juntando_tudo(con):
    empresa(con)
    ja_rodou(con)
    fato(con, "p1")
    gravar_selo(con, "AAAA3", "2026-12-22", "quase")
    gravar_selo(con, "AAAA3", "2026-12-23", "atencao", ["Patrimônio líquido negativo"])
    for d in (21, 22, 23):
        mercado.fonte_falhou(con, "CVM", "caiu", date(2026, 12, d))
    [texto] = avisar(con)
    assert all(t in texto for t in ("Assunto inventado", "Patrimônio líquido negativo", "CVM"))
    fato(con, "p2", assunto="Chegou depois")
    assert avisar(con) == []
    assert "Chegou depois" in avisar(con, HOJE + timedelta(days=1))[0]


def test_aviso_curto_diz_quantos_ficaram_de_fora(con):
    tickers = [f"AA{chr(65 + n)}A3" for n in range(20)]
    for t in tickers:
        gravar_selo(con, t, "2026-12-22", "quase")
        gravar_selo(con, t, "2026-12-23", "atencao", ["Patrimônio líquido negativo"])
    [texto] = avisar(con, carteira=tickers)
    assert len(texto.splitlines()) <= 10 and "mais 13" in texto and "AATA3" in texto and len(texto) < 4000
    assert avisar(con, HOJE + timedelta(days=1), tickers) == []


def test_primeira_rodada_nao_dispara_avisos_antigos(con):
    empresa(con)
    fato(con, "p1")
    mercado.fonte_ok(con, rotina.FATOS, "2026-12-22")
    gravar_selo(con, "AAAA3", "2026-12-23", "fora", ["Patrimônio líquido negativo"])
    assert avisar(con) == []
    amanha = HOJE + timedelta(days=1)
    gravar_selo(con, "AAAA3", amanha.isoformat(), "fora", ["Patrimônio líquido negativo"])
    assert avisar(con, amanha) == []
    fato(con, "p2", amanha.isoformat())
    assert len(avisar(con, HOJE + timedelta(days=2))) == 1


def test_telegram_fora_tenta_de_novo_no_dia_seguinte(con):
    empresa(con)
    ja_rodou(con)
    fato(con, "p1")
    fora = Telegram(funciona=False)
    avisar(con, telegram=fora)
    assert len(fora.textos) == 1
    assert len(avisar(con, HOJE + timedelta(days=1))) == 1


def test_montar_so_monta(con):
    empresa(con)
    ja_rodou(con)
    assert montar(con) is None
    fato(con, "p1")
    assert montar(con) and montar(con) == montar(con)


def test_nenhum_texto_manda_vender(con):
    empresa(con)
    ja_rodou(con)
    serie(con, "AAAA3", "aprovada", "fora", "fora", "fora")
    fato(con, "p1")
    for d in (21, 22, 23):
        mercado.fonte_falhou(con, "CVM", "caiu", date(2026, 12, d))
    [texto] = avisar(con)
    assert "venda" not in texto.lower() and "vender" not in texto.lower()


# ---------- programa ----------

@pytest.fixture
def programa(con, tmp_path, monkeypatch):
    monkeypatch.setattr(mercado, "CAMINHO_PADRAO", tmp_path / "longo_prazo.db")
    monkeypatch.setattr(rotina, "configurar_logs", lambda nome: None)
    monkeypatch.setattr(rotina, "carregar_env", lambda: None)
    monkeypatch.setattr(rotina, "REDE", sem_rede())
    p = pessoal_db.conectar()
    banco.criar_tabelas(p)
    yield p
    p.close()


def test_papeis_do_brendon(programa):
    banco.registrar_operacao(programa, "2026-03-02", "AAAA3", "compra", 10, 1000)
    banco.registrar_operacao(programa, "2026-03-02", "CDB X", "compra", 1, 1000)
    banco.registrar_operacao(programa, "2026-03-02", "BBBB3", "compra", 10, 1000)
    banco.registrar_operacao(programa, "2026-03-03", "BBBB3", "venda", 10, 1000)
    assert rotina.papeis_da_carteira(programa) == {"AAAA3"}
    assert rotina.papeis_da_lista(programa) == set()


def test_programa_avalia_a_carteira_e_avisa(con, programa, monkeypatch):
    banco.registrar_operacao(programa, "2026-03-02", "BDRX34", "compra", 10, 1000)
    papel_no_mercado(con)
    telegram = Telegram()
    monkeypatch.setattr(rotina.avisos, "enviar", telegram)
    hoje = datetime.now(rotina.FUSO).date()
    for n in (2, 1):
        mercado.fonte_falhou(con, rotina.BALANCOS, "caiu", hoje - timedelta(days=n))
    assert rotina.main() == 0
    assert rotina.selo_atual(con, "BDRX34")["nivel"] == "sem_dados"
    assert len(telegram.textos) == 1 and rotina.BALANCOS in telegram.textos[0]


@pytest.mark.parametrize("quantos", [3, 0])
def test_programa_pede_os_resumos_por_ultimo(con, programa, monkeypatch, quantos):
    papel_no_mercado(con)
    ordem = []
    monkeypatch.setattr(rotina, "papeis_da_carteira", lambda p: {"AAAA3"})
    monkeypatch.setattr(rotina, "papeis_da_lista", lambda p: {"BBBB3"})
    monkeypatch.setattr(avisos_mes, "enviar_do_dia", lambda *a: ordem.append("avisos"))
    monkeypatch.setattr(rotina.ia, "resumir_fatos", lambda con, hoje, quais: ordem.append(quais) or quantos)
    assert rotina.main() == 0 and ordem == ["avisos", {"AAAA3", "BBBB3"}] and rotina.selo_atual(con, "AAAA3")


def test_lista_do_mes(programa):
    assert rotina.papeis_da_lista(programa) == set()                 # nenhuma das tabelas existe ainda
    programa.execute("CREATE TABLE lp_relatorios (mes TEXT PRIMARY KEY, dados TEXT, criado_em TEXT)")
    assert rotina.papeis_da_lista(programa) == set()
    programa.executemany("INSERT INTO lp_relatorios VALUES (?, ?, '')", [
        ("2026-10", json.dumps({"papeis": ["EEEE3"]})), ("2026-11", json.dumps({"papeis": ["FFFF3", "BBBB3"]}))])
    assert rotina.papeis_da_lista(programa) == {"BBBB3", "FFFF3"}    # vale até sair o próximo
    programa.execute("CREATE TABLE lp_decisoes (mes TEXT, ticker TEXT, decisao TEXT, criado_em TEXT, PRIMARY KEY (mes, ticker))")
    programa.executemany("INSERT INTO lp_decisoes VALUES (?, ?, ?, '')", [
        ("2026-11", "AAAA3", "comprar"), ("2026-11", "GGGG3", "acompanhar"), ("2026-11", "HHHH3", "nao_quero"), ("2026-11", "BBBB3", "nao_quero"),
        ("2026-11", "CCCC3", "outra coisa"), ("2026-10", "DDDD3", "comprar"), ("2026-10", "FFFF3", "nao_quero")])
    assert rotina.papeis_da_lista(programa) == {"AAAA3", "FFFF3", "GGGG3"}      # vale só a decisão do mês do relatório


def test_programa_sem_ler_a_lista_ainda_usa_a_carteira(con, programa, monkeypatch):
    banco.registrar_operacao(programa, "2026-03-02", "BDRX34", "compra", 10, 1000)
    papel_no_mercado(con)
    vistos = []
    monkeypatch.setattr(rotina, "papeis_da_lista", quebra)
    monkeypatch.setattr(avisos_mes, "enviar_do_dia", lambda con, p, hoje, c, l, enviar: vistos.append((c, l)))
    assert rotina.main() == 1 and vistos == [({"BDRX34"}, set())] and rotina.selo_atual(con, "BDRX34")


def test_programa_sem_ler_a_carteira_ainda_avisa_da_lista(con, programa, monkeypatch):
    papel_no_mercado(con)
    vistos = []
    monkeypatch.setattr(rotina, "papeis_da_carteira", quebra)
    monkeypatch.setattr(rotina, "papeis_da_lista", lambda p: {"AAAA3"})
    monkeypatch.setattr(avisos_mes, "enviar_do_dia", lambda con, p, hoje, c, l, enviar: vistos.append((c, l)))
    assert rotina.main() == 1 and vistos == [(None, {"AAAA3"})]


def test_programa_sem_ler_a_carteira_ainda_faz_os_selos(con, programa, monkeypatch):
    papel_no_mercado(con)
    monkeypatch.setattr(rotina, "papeis_da_carteira", quebra)
    assert rotina.main() == 1 and rotina.selo_atual(con, "AAAA3")


# ---------- guardar os selos por 120 dias ----------

def _dias(con, ticker="AAAA3"):
    return [r[0] for r in con.execute("SELECT data FROM lp_selos WHERE ticker = ? ORDER BY data", (ticker,))]


def _ha(dias):
    return (HOJE - timedelta(days=dias)).isoformat()


def test_120_dias_ficam_e_de_121_so_o_primeiro_do_mes(con, caplog):
    assert _ha(120) == "2026-08-25"
    for dia in ("2026-07-02", "2026-07-03", "2026-07-31", "2026-08-03", "2026-08-14", _ha(121), _ha(120), _ha(0)):
        gravar_selo(con, "AAAA3", dia, "quase")
    gravar_selo(con, "BBBB3", "2026-08-14", "quase")                 # o primeiro do mês é o de cada papel
    gravar_selo(con, "BBBB3", _ha(0), "quase")
    with caplog.at_level("INFO"):
        assert rotina.limpar_selos(con, HOJE) == 4
    assert _dias(con) == ["2026-07-02", "2026-08-03", _ha(120), _ha(0)]
    assert _dias(con, "BBBB3") == ["2026-08-14", _ha(0)] and "4" in caplog.text
    assert rotina.limpar_selos(con, HOJE) == 0


def test_o_selo_mais_novo_do_papel_nunca_e_apagado(con):
    for dia in ("2025-03-03", "2025-03-04", "2025-03-05"):
        gravar_selo(con, "AAAA3", dia, "quase")
    rotina.limpar_selos(con, HOJE)
    assert _dias(con) == ["2025-03-03", "2025-03-05"]


def test_a_rotina_limpa_e_se_a_limpeza_falha_os_selos_ficam(con, monkeypatch):
    papel_no_mercado(con)
    for dia in ("2025-03-03", "2025-03-04", "2025-04-01"):
        gravar_selo(con, "AAAA3", dia, "quase")
    with monkeypatch.context() as m:
        m.setattr(rotina, "limpar_selos", quebra)
        assert rotina.rodar(con, HOJE, {"A": lambda: "x"})["selos"] == 1 and len(_dias(con)) == 4
    rotina.rodar(con, HOJE, {"A": lambda: "x"})
    assert _dias(con) == ["2025-03-03", "2025-04-01", "2026-12-23"]


# ---------- períodos do yaml ----------

PADRAO = {"dias_fora_da_lista": 10, "dias_sem_repetir": 30, "dias_guardar_selos": 120, "dias_fonte_fora": 3,
          "dias_fato_novo": 15, "dias_selo_novo": 10, "pregoes_sem_preco": 3}


def _periodos(tmp_path, **troca):
    linhas = PADRAO | troca
    (tmp_path / "longo_prazo.yaml").write_text(
        "rotina:\n" + "".join(f"  {c}: {v}\n" for c, v in linhas.items() if v is not None), encoding="utf-8")
    return mercado.carregar_periodos(tmp_path)


def test_periodos_do_arquivo():
    assert mercado.carregar_periodos() == PADRAO


@pytest.mark.parametrize("campo, valor", [("dias_fonte_fora", None), ("dias_fonte_fora", 0), ("dias_sem_repetir", "x"),
                                          ("dias_fora_da_lista", 1.5), ("dias_fora_da_lista", "true"),
                                          ("dias_guardar_selos", 59)])
def test_periodo_errado_diz_qual(tmp_path, campo, valor):
    with pytest.raises(config.ErroConfiguracao, match=campo):
        _periodos(tmp_path, **{campo: valor})


def test_sem_a_secao_rotina_diz_o_que_falta(tmp_path):
    (tmp_path / "longo_prazo.yaml").write_text("roe_min: 0.1\n", encoding="utf-8")
    with pytest.raises(config.ErroConfiguracao, match="rotina"):
        mercado.carregar_periodos(tmp_path)


def test_os_periodos_do_yaml_valem_na_lista_e_nos_avisos(con, monkeypatch):
    monkeypatch.setattr(mercado, "carregar_periodos", lambda: PADRAO | {"dias_fora_da_lista": 2, "dias_fonte_fora": 1})
    gravar_selo(con, "AAAA3", "2026-12-23", "quase")
    gravar_selo(con, "BBBB3", "2026-12-20", "quase")
    assert [s["ticker"] for s in rotina.selos_do_dia(con)] == ["AAAA3"]
    mercado.fonte_falhou(con, "CVM", "caiu", HOJE)
    assert "há 1 dia." in avisar(con)[0]


# ---------- leitura nova dos mesmos arquivos ----------

def test_regra_de_leitura_nova_le_tudo_de_novo_uma_vez(con, leitores, monkeypatch):
    papel_no_mercado(con)
    site = CVM(_todos())
    rotina.rodar(con, HOJE, rede=site.rede())
    monkeypatch.setattr(rotina, "VERSAO_LEITURA", rotina.VERSAO_LEITURA + 1)
    site.baixados.clear()
    rotina.rodar(con, HOJE, rede=site.rede())
    assert sorted(site.baixados) == sorted(_todos())                 # também os anos velhos
    site.baixados.clear()
    rotina.rodar(con, HOJE, rede=site.rede())
    assert site.baixados == []


# ---------- revisão ----------

def test_queda_diz_o_melhor_nivel_dos_3_pregoes_e_a_queda_maior_avisa_depois(con):
    def dia(n):
        return HOJE + timedelta(days=n)
    itens = {n: [{"chave": n, "nome": f"Item de {n}", "valor": "1", "limite": "2", "situacao": "reprovou"}]
             for n in ("quase", "fora")}
    for n, nivel in ((-3, "aprovada"), (-2, "quase"), (-1, "quase"), (0, "fora")):
        gravar_selo(con, "AAAA3", dia(n).isoformat(), nivel, itens=itens.get(nivel, ()))
    [texto] = avisar(con)
    assert "Aprovada para Quase lá e ficou assim ou pior por 3" in texto and "Item de quase" in texto and "ora" not in texto.split("Motivo")[1]
    gravar_selo(con, "AAAA3", dia(1).isoformat(), "fora", itens=itens["fora"])
    assert avisar(con, dia(1)) == []
    gravar_selo(con, "AAAA3", dia(2).isoformat(), "fora", itens=itens["fora"])
    [texto] = avisar(con, dia(2))                                    # terceiro pregão seguido em Fora
    assert "Quase lá para Fora" in texto and "Item de fora" in texto


def _preco_na_pasta(pasta, dia, ticker):
    linha = {"data": pd.Timestamp(dia), "ticker": ticker, "nome": ticker, "especi": "ON", "isin": "BRAAAAACNOR1",
             "fechamento": 11.0, "volume": 5e6}
    cotahist.acrescentar(pd.DataFrame([linha]).reindex(columns=cotahist.COLUNAS), pasta)


def test_preco_das_acoes_parado_e_falha_mesmo_com_fii_em_dia(con, tmp_path):
    _preco_na_pasta(tmp_path / "acoes", "2026-12-17", "AAAA3")       # quinta; depois: 18, 21, 22 e 23
    _preco_na_pasta(tmp_path / "fiis", "2026-12-23", "FFFF11")
    assert rotina.PRECOS not in rotina.rodar(con, date(2026, 12, 22), rede=sem_rede())["erros"]
    erro = rotina.rodar(con, HOJE, rede=sem_rede())["erros"][rotina.PRECOS]
    assert "17/12" in erro and mercado.fontes(con)[rotina.PRECOS]["dados_ate"] == "2026-12-17"
    assert con.execute("SELECT data FROM lp_mercado WHERE ticker = 'FFFF11'").fetchone()[0] == "2026-12-23"


def test_feriado_nao_faz_o_preco_parecer_parado(con, tmp_path):
    _preco_na_pasta(tmp_path / "acoes", "2026-12-22", "AAAA3")       # depois: 23, 28 e 29 (24 e 25 sem pregão)
    assert rotina.PRECOS not in rotina.rodar(con, date(2026, 12, 29), rede=sem_rede())["erros"]
    assert rotina.PRECOS in rotina.rodar(con, date(2026, 12, 30), rede=sem_rede())["erros"]


def test_primeira_noite_pela_metade_nao_anuncia_fatos_velhos_depois(con):
    empresa(con)
    fato(con, "p1")
    mercado.fonte_falhou(con, rotina.FATOS, "2025: caiu", HOJE)      # um dos anos não veio
    assert avisar(con) == []
    fato(con, "p2")
    amanha = HOJE + timedelta(days=1)
    mercado.fonte_ok(con, rotina.FATOS, "2026-12-22")
    assert avisar(con, amanha) == []
    fato(con, "p3", amanha.isoformat(), assunto="Este é novo")
    assert "Este é novo" in avisar(con, HOJE + timedelta(days=2))[0]


def test_dfp_que_falha_na_conferencia_nao_impede_o_itr(con, leitores):
    papel_no_mercado(con)
    site = CVM(_todos())
    internet = site.rede()
    marca = lambda url: quebra() if "dfp_cia_aberta_2026" in url else internet.marca(url)
    r = rotina.rodar(con, HOJE, rede=rotina.Rede(marca, site.baixar, quebra))
    assert "dfp_cia_aberta_2026" in r["erros"][rotina.BALANCOS] and "itr_cia_aberta_2026" in site.baixados


def _papeis_novos(con, quantos, letra):
    tickers = [f"{letra}A{chr(65 + n)}A3" for n in range(quantos)]
    for t in tickers:
        papel_no_mercado(con, t)
    return tickers


def test_papel_que_nunca_respondeu_nao_derruba_a_fonte(con):
    mortos = _papeis_novos(con, 12, "A")
    papel_no_mercado(con, "ZZZZ3")
    con.execute("INSERT INTO lp_dividendos_busca VALUES ('ZZZZ3', '2026-01-01')")
    con.commit()
    pedidos = []
    r = rotina.rodar(con, HOJE, rede=_so_yahoo(_yahoo(pedidos, mortos)))
    assert rotina.DIVIDENDOS not in r["erros"] and len(pedidos) == 13


def test_dez_que_ja_responderam_falhando_e_fonte_fora(con):
    conhecidos = _papeis_novos(con, 12, "A")
    con.executemany("INSERT INTO lp_dividendos_busca VALUES (?, ?)",
                    [(t, f"2026-01-{n + 1:02d}") for n, t in enumerate(conhecidos)])
    con.commit()
    pedidos = []
    r = rotina.rodar(con, HOJE, rede=_so_yahoo(_yahoo(pedidos, conhecidos[1:])))
    assert "11" in r["erros"][rotina.DIVIDENDOS] and len(pedidos) == 11


def test_dez_falhas_logo_no_comeco_e_fonte_fora(con):
    pedidos = []
    _papeis_novos(con, 12, "A")
    r = rotina.rodar(con, HOJE, rede=_so_yahoo(_yahoo(pedidos, [f"AA{chr(65 + n)}A3" for n in range(12)])))
    assert rotina.DIVIDENDOS in r["erros"] and len(pedidos) == 10


def test_avisos_ficam_no_banco_pessoal(con):
    empresa(con)
    ja_rodou(con)
    fato(con, "p1")
    avisar(con)
    assert not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'lp_avisos'").fetchone()
    p = pessoal_db.conectar()
    assert p.execute("SELECT 1 FROM lp_avisos WHERE chave = 'fato:p1'").fetchone()
    p.close()


def test_sem_saber_a_carteira_avisa_da_lista_e_nao_da_os_fatos_como_vistos(con):
    empresa(con)
    ja_rodou(con)
    fato(con, "p1")
    gravar_selo(con, "BBBB3", "2026-12-22", "quase")
    gravar_selo(con, "BBBB3", "2026-12-23", "atencao", ["Patrimônio líquido negativo"])
    [texto] = avisar(con, carteira=None, lista=["BBBB3"])
    assert "BBBB3" in texto and "Assunto inventado" not in texto
    assert "Assunto inventado" in avisar(con, HOJE + timedelta(days=1))[0]
