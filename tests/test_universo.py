"""Papéis do robô de longo prazo: preço, volume, ligação com a CVM e dividendos. Sem internet."""

from datetime import date, timedelta

import pandas as pd
import pytest

from cerebro.coleta import cotahist
from cerebro.longo_prazo import mercado, universo

INICIO = date(2026, 1, 5)
EMPRESA, FUNDO, OUTRO = "11.111.111/0001-11", "22.222.222/0001-22", "33.333.333/0001-33"


@pytest.fixture
def con(tmp_path):
    c = mercado.conectar(tmp_path / "longo_prazo.db")
    yield c
    c.close()


def negocios(ticker, volumes, preco=10.0, isin="BRXXXXACNOR1"):
    """Um pregão por volume, em dias seguidos; None = não negociou naquele dia."""
    return [{"data": pd.Timestamp(INICIO + timedelta(days=n)), "ticker": ticker, "nome": f"NOME {ticker}",
             "especi": "ON", "isin": isin, "fechamento": preco + n, "volume": float(v)}
            for n, v in enumerate(volumes) if v is not None]


def precos(con, tmp_path, acoes=(), fiis=()):
    for pasta, linhas in ((tmp_path / "acoes", acoes), (tmp_path / "fiis", fiis)):
        if linhas:
            cotahist.acrescentar(pd.DataFrame(linhas).reindex(columns=cotahist.COLUNAS), pasta)
    return universo.atualizar_precos(con, tmp_path / "acoes", tmp_path / "fiis")


def empresa(con, cnpj=EMPRESA, nome="Inventada S.A.", setor="Bancos", tipo="comum"):
    con.execute("INSERT INTO lp_empresas VALUES (?, ?, ?, ?, 0)", (cnpj, nome, setor, tipo))


def fundo(con, cnpj, isin, vp=10.0, mes="2026-02"):
    con.execute("INSERT OR REPLACE INTO lp_empresas VALUES (?, ?, 'Logística', 'fii', NULL)", (cnpj, f"Fundo {cnpj[:2]}"))
    con.execute("INSERT INTO lp_fii_mes VALUES (?, ?, ?, ?, 1000, 'Logística')", (cnpj, mes, isin, vp))


def achar(con, ticker, da_carteira=()):
    return {p.ticker: p for p in universo.papeis(con, da_carteira)}.get(ticker)


# ---------- preço e volume ----------

def test_volume_medio_de_60_pregoes_conta_dia_sem_negocio_como_zero(con, tmp_path):
    todo_dia = [9e9] * 5 + [2e6] * 60                    # os 5 primeiros ficam fora da janela
    dia_sim_dia_nao = [None] * 5 + [None, 3e6] * 30
    assert precos(con, tmp_path, negocios("AAAA3", todo_dia) + negocios("BBBB3", dia_sim_dia_nao)) == 2
    a, b = achar(con, "AAAA3"), achar(con, "BBBB3")
    assert a.volume_medio == 2e6 and b.volume_medio == 1.5e6
    assert a.preco == 74.0 and a.data_preco == "2026-03-10"


def test_menos_de_60_pregoes_usa_o_que_existe_e_menos_de_20_fica_sem_volume(con, tmp_path):
    precos(con, tmp_path, negocios("AAAA3", [2e6] * 20), negocios("XPTO11", [2e6] * 19))
    assert achar(con, "AAAA3").volume_medio == 2e6
    fii = achar(con, "XPTO11", ["XPTO11"])
    assert fii.volume_medio is None and fii.liquido is False and fii.preco == 28.0
    assert achar(con, "XPTO11") is None


def test_media_atravessa_a_virada_do_ano(con, tmp_path):
    linhas = negocios("AAAA3", [2e6] * 30)
    for n, r in enumerate(linhas):
        r["data"] = pd.Timestamp(date(2025, 12, 17) + timedelta(days=n))
    precos(con, tmp_path, linhas)
    assert achar(con, "AAAA3").volume_medio == 2e6


def test_papel_que_sumiu_da_bolsa_sai_da_tabela(con, tmp_path):
    precos(con, tmp_path, negocios("AAAA3", [2e6] * 30))
    con.execute("INSERT INTO lp_mercado (ticker, tipo, data, preco, volume_medio) "
                "VALUES ('VELH3', 'acao', '2026-02-03', 1, 9e9)")
    precos(con, tmp_path)
    assert achar(con, "VELH3") is None


def test_sem_arquivo_de_fii_mantem_o_que_ja_havia(con, tmp_path):
    precos(con, tmp_path, negocios("AAAA3", [2e6] * 30), negocios("XPTO11", [2e6] * 30))
    universo.atualizar_precos(con, tmp_path / "acoes", tmp_path / "vazia")
    assert achar(con, "XPTO11") is not None


# ---------- quem entra ----------

def test_papel_abaixo_de_1_milhao_fica_fora(con, tmp_path):
    precos(con, tmp_path, negocios("AAAA3", [1e6] * 60) + negocios("BBBB3", [999_999] * 60))
    assert [p.ticker for p in universo.papeis(con)] == ["AAAA3"]


def test_papel_da_carteira_entra_mesmo_sem_liquidez(con, tmp_path):
    empresa(con)
    con.execute("INSERT INTO lp_codigos VALUES ('BBBB3', ?, 1)", (EMPRESA,))
    precos(con, tmp_path, negocios("BBBB3", [1000] * 60))
    p = achar(con, "BBBB3", ["bbbb3"])
    assert p.liquido is False and p.preco == 69.0 and p.cnpj == EMPRESA


def test_codigo_que_parou_de_negociar_nao_e_liquido(con, tmp_path):
    """Troca de código: a média de 60 pregões ainda é alta, mas o papel não existe mais."""
    precos(con, tmp_path, negocios("AAAA3", [2e6] * 60) + negocios("VELH3", [9e6] * 50 + [None] * 10))
    assert achar(con, "VELH3") is None
    assert achar(con, "VELH3", ["VELH3"]).liquido is False


def test_bdr_da_carteira_aparece_sem_cnpj(con, tmp_path):
    precos(con, tmp_path, negocios("AAAA3", [2e6] * 60))
    p = achar(con, "AURA33", ["AURA33"])
    assert (p.cnpj, p.nome, p.setor, p.preco, p.acoes_por_papel, p.liquido) == (None, "AURA33", None, None, None, False)


def test_setor_sem_o_prefixo_de_holding_e_unit_ilegivel_continua_none(con, tmp_path):
    empresa(con, setor="Emp. Adm. Part. - Energia Elétrica", tipo="comum")
    con.execute("INSERT INTO lp_codigos VALUES ('AAAA11', ?, NULL)", (EMPRESA,))
    precos(con, tmp_path, negocios("AAAA11", [2e6] * 60))
    p = achar(con, "AAAA11")
    assert (p.setor, p.nome, p.tipo, p.acoes_por_papel) == ("Energia Elétrica", "Inventada S.A.", "comum", None)


# ---------- ligação do FII com a CVM ----------

def test_fii_ligado_por_isin_e_pela_raiz_do_codigo(con, tmp_path):
    fundo(con, FUNDO, "BRXPTOCTF001")
    fundo(con, OUTRO, "BRABCDCTF009")
    precos(con, tmp_path, fiis=negocios("XPTO11", [2e6] * 60, isin="BRXPTOCTF001")
           + negocios("ABCD11", [2e6] * 60, isin="BRABCDCTF017")
           + negocios("ABCD12", [2e6] * 60, isin="BRABCDR01OR1")      # recibo: não é a cota do fundo
           + negocios("NADA11", [2e6] * 60, isin="BRNADACTF001"))
    x = achar(con, "XPTO11")
    assert (x.cnpj, x.nome, x.tipo, x.setor, x.acoes_por_papel) == (FUNDO, "Fundo 22", "fii", "Logística", 1)
    assert achar(con, "ABCD11").cnpj == OUTRO
    assert achar(con, "ABCD12").cnpj is None
    n = achar(con, "NADA11")
    assert (n.cnpj, n.tipo, n.nome) == (None, "fii", "NOME NADA11")


def test_vale_o_isin_do_informe_mais_novo(con, tmp_path):
    fundo(con, FUNDO, "BRXPTOCTF001", mes="2026-01")
    fundo(con, FUNDO, "BRNOVOCTF001", mes="2026-02")
    fundo(con, OUTRO, "BRXPTOCTF001")
    precos(con, tmp_path, fiis=negocios("XPTO11", [2e6] * 60, isin="BRXPTOCTF001"))
    assert achar(con, "XPTO11").cnpj == OUTRO


@pytest.mark.parametrize("isin, vp_outro", [
    ("BRXPTOCTF001", 60),           # ISIN repetido, as duas cotas plausíveis
    ("BRXPTOCTF017", 60),           # só a raiz bate: nunca desempata
    ("BRXPTOCTF017", 22_548),
])
def test_raiz_ambigua_fica_sem_ligacao(con, tmp_path, isin, vp_outro):
    fundo(con, FUNDO, "BRXPTOCTF001", vp=80)
    fundo(con, OUTRO, "BRXPTOCTF001", vp=vp_outro)
    precos(con, tmp_path, fiis=negocios("XPTO11", [2e6] * 60, isin=isin))
    assert achar(con, "XPTO11").cnpj is None


def test_isin_repetido_por_engano_e_resolvido_pelo_valor_da_cota(con, tmp_path):
    """Caso real: outro fundo informa o ISIN do XPML11, com cota de R$ 22 mil."""
    fundo(con, FUNDO, "BRXPTOCTF001", vp=80)
    fundo(con, OUTRO, "BRXPTOCTF001", vp=22_548)
    precos(con, tmp_path, fiis=negocios("XPTO11", [2e6] * 60, isin="BRXPTOCTF001"))
    assert achar(con, "XPTO11").cnpj == FUNDO


def test_isin_repetido_sem_cota_de_um_dos_fundos_fica_sem_ligacao(con, tmp_path):
    fundo(con, FUNDO, "BRXPTOCTF001", vp=80)
    fundo(con, OUTRO, "BRXPTOCTF001", vp=None)
    precos(con, tmp_path, fiis=negocios("XPTO11", [2e6] * 60, isin="BRXPTOCTF001"))
    assert achar(con, "XPTO11").cnpj is None


def test_fundo_unico_com_cota_longe_do_preco_liga_e_avisa_no_log(con, tmp_path, caplog):
    fundo(con, FUNDO, "BRXPTOCTF001", vp=22_548)
    precos(con, tmp_path, fiis=negocios("XPTO11", [2e6] * 60, isin="BRXPTOCTF001"))
    assert achar(con, "XPTO11").cnpj == FUNDO
    assert "XPTO11" in caplog.text


@pytest.mark.parametrize("campo", ["pregoes_media", "pregoes_min"])
def test_quantidade_de_pregoes_precisa_ser_inteira(monkeypatch, campo):
    limites = {"volume_min_dia": 1e6, "pregoes_media": 60, "pregoes_min": 20, "dias_parado_max": 7}
    monkeypatch.setattr(universo.config, "_ler_yaml", lambda *_: {"negociacao": {**limites, campo: 20.5}})
    with pytest.raises(universo.config.ErroConfiguracao, match=campo):
        universo._negociacao()


# ---------- dividendos ----------

def resposta(*dividendos):
    return {"precos": [("2026-12-01", 10.0)], "dividendos": list(dividendos), "desdobramentos": []}


def dividendos(con, ticker):
    return [tuple(r) for r in con.execute("SELECT data, valor FROM lp_dividendos WHERE ticker=? ORDER BY data", (ticker,))]


def respondeu(con):
    return {r[0] for r in con.execute("SELECT ticker FROM lp_dividendos_busca")}


def test_falha_num_ticker_nao_para_os_outros(con):
    def buscar(ticker, desde):
        if ticker == "RUIM3":
            raise RuntimeError("fora do ar")
        return {**resposta(), "precos": []} if ticker == "NADA3" else resposta(("2026-05-04", 0.5))
    r = universo.atualizar_dividendos(con, ["RUIM3", "NADA3", "BOMM3"], buscar, pausa=0)
    assert r == {"ok": 1, "falhou": ["RUIM3", "NADA3"], "fonte_fora": False}
    assert dividendos(con, "BOMM3") == [("2026-05-04", 0.5)]
    assert respondeu(con) == {"BOMM3"}


def test_sem_dividendo_e_diferente_de_sem_resposta(con):
    universo.atualizar_dividendos(con, ["ZERO3"], lambda t, d: resposta(), pausa=0)
    assert dividendos(con, "ZERO3") == [] and respondeu(con) == {"ZERO3"}


def test_dividendo_corrigido_substitui_o_antigo(con):
    antes, depois = (("2026-05-04", 0.5), ("2026-06-01", 9.0)), (("2026-05-04", 0.25), ("2026-06-02", 0.3))
    for r in (antes, depois):
        universo.atualizar_dividendos(con, ["AAAA3"], lambda t, d: resposta(*r), pausa=0)
    assert dividendos(con, "AAAA3") == list(depois)


def test_falha_depois_de_ter_dados_mantem_os_antigos(con):
    universo.atualizar_dividendos(con, ["AAAA3"], lambda t, d: resposta(("2026-05-04", 0.5)), pausa=0)
    universo.atualizar_dividendos(con, ["AAAA3"], lambda t, d: {**resposta(), "precos": []}, pausa=0)
    assert dividendos(con, "AAAA3") == [("2026-05-04", 0.5)]


def desdobramentos(con, ticker):
    return [tuple(r) for r in con.execute("SELECT data, fator FROM lp_desdobramentos WHERE ticker=? ORDER BY data", (ticker,))]


def test_desdobramentos_trocam_junto_com_os_dividendos(con):
    respostas = [{**resposta(), "desdobramentos": [("2026-05-04", 2.0), ("2026-06-01", 0.1)]},
                 {**resposta(), "desdobramentos": [("2026-05-04", 4.0)]}]
    for r in respostas:
        universo.atualizar_dividendos(con, ["AAAA3"], lambda t, d: r, pausa=0)
        assert desdobramentos(con, "AAAA3") == r["desdobramentos"]
    universo.atualizar_dividendos(con, ["AAAA3"], lambda t, d: {**resposta(), "precos": []}, pausa=0)
    assert desdobramentos(con, "AAAA3") == [("2026-05-04", 4.0)]        # falhou: fica o que havia


def test_desdobramento_ilegivel_nao_troca_nem_os_dividendos(con):
    universo.atualizar_dividendos(con, ["AAAA3"], lambda t, d: resposta(("2026-05-04", 0.5)), pausa=0)
    ruim = {**resposta(("2026-05-04", 0.25)), "desdobramentos": [("2026-06-01", None)]}
    assert universo.atualizar_dividendos(con, ["AAAA3"], lambda t, d: ruim, pausa=0)["falhou"] == ["AAAA3"]
    assert dividendos(con, "AAAA3") == [("2026-05-04", 0.5)]


def test_busca_cobre_5_anos_fechados_e_espera_entre_os_papeis(con, monkeypatch):
    pausas, desde = [], []
    monkeypatch.setattr(universo.time, "sleep", pausas.append)
    universo.atualizar_dividendos(con, ["AAAA3", "BBBB3"], lambda t, d: desde.append(d) or resposta(), pausa=0.3)
    assert pausas == [0.3] and desde == [f"{date.today().year - 5}-01-01"] * 2


def test_dez_falhas_seguidas_param_a_busca_e_mantem_os_dados(con):
    codigos, pedidos = [f"AAA{n:02d}3" for n in range(15)], []
    universo.atualizar_dividendos(con, codigos, lambda t, d: resposta(("2026-05-04", 0.5)), pausa=0)

    def fora_do_ar(ticker, desde):
        pedidos.append(ticker)
        if ticker == codigos[2]:            # uma resposta no meio zera a contagem
            return resposta(("2026-05-04", 0.5))
        raise RuntimeError("fora do ar")
    r = universo.atualizar_dividendos(con, codigos, fora_do_ar, pausa=0)
    assert pedidos == codigos[:13]
    assert r["fonte_fora"] is True and r["ok"] == 1
    assert r["falhou"] == [c for c in codigos if c != codigos[2]]       # inclui os que nem tentou
    assert all(dividendos(con, c) == [("2026-05-04", 0.5)] for c in codigos)
