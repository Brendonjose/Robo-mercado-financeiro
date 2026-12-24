import io
import zipfile
from datetime import date

import pandas as pd

from cerebro.coleta import cotahist as ch


def linha(data="20260102", ticker="PETR4", codbdi="02", tpmerc="010", especi="PN      N2",
          fechamento=3812, fatcot=1, volume=123456, quantidade=1000) -> bytes:
    """Monta uma linha no layout oficial (245 caracteres)."""
    c = [" "] * 245

    def pôr(campo, valor, num=False):
        i, f = ch.CAMPOS[campo]
        texto = str(valor).rjust(f - i, "0") if num else str(valor).ljust(f - i)
        c[i:f] = list(texto[: f - i])

    c[0:2] = list("01")
    pôr("data", data); pôr("codbdi", codbdi); pôr("ticker", ticker); pôr("tpmerc", tpmerc)
    pôr("nome", "EMPRESA"); pôr("especi", especi); pôr("isin", "BRPETRACNPR6")
    for p in ch.PRECOS:
        pôr(p, fechamento, num=True)
    pôr("negocios", 10, num=True); pôr("quantidade", quantidade, num=True)
    pôr("volume", volume, num=True); pôr("fatcot", fatcot, num=True)
    return "".join(c).encode("latin-1")


def zipar(*linhas) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("COTAHIST.TXT", b"00COTAHIST.2026\n" + b"\n".join(linhas) + b"\n99FIM\n")
    return buf.getvalue()


def test_le_campos_e_converte_precos():
    df = ch.ler_linhas([linha(fechamento=3812, volume=123456)])
    r = df.iloc[0]
    assert r["ticker"] == "PETR4"
    assert r["data"] == pd.Timestamp("2026-01-02")
    assert r["fechamento"] == 38.12           # 2 casas decimais
    assert r["volume"] == 1234.56


def test_fator_de_cotacao_divide_o_preco():
    # cotação por lote de 1000 ações: 3812 centavos / 1000
    df = ch.ler_linhas([linha(fechamento=3812, fatcot=1000)])
    assert abs(df.iloc[0]["fechamento"] - 0.03812) < 1e-12


def test_ignora_o_que_nao_e_acao_a_vista_lote_padrao():
    linhas = [
        linha(ticker="PETR4"),
        linha(ticker="PETR4F", codbdi="96"),       # fracionário
        linha(ticker="PETRA100", tpmerc="070"),    # opção
        linha(ticker="AAPL34", especi="DRN"),     # BDR
        linha(ticker="BOVA11", especi="CI"),      # ETF
        linha(ticker="TAEE11", especi="UNT     N2"),  # unit: é ação
        b"00COTAHIST.2026BOVESPA",                 # cabeçalho
    ]
    assert list(ch.ler_linhas(linhas)["ticker"]) == ["PETR4", "TAEE11"]


def test_tipos_de_acao():
    for ok in ["ON", "ON  EJ  NM", "PN      N2", "PNA", "PNB  EDJ", "UNT     N2"]:
        assert ch.eh_acao(ok), ok
    for nao in ["DRN", "DR3", "CI", "BDR", "ONTEM", "RCB"]:
        assert not ch.eh_acao(nao), nao


def test_ler_zip():
    df = ch.ler_zip(zipar(linha(ticker="VALE3"), linha(ticker="ITUB4")))
    assert sorted(df["ticker"]) == ["ITUB4", "VALE3"]


def test_acrescentar_sem_duplicar(tmp_path):
    d1 = ch.ler_linhas([linha(data="20261203", ticker="PETR4")])
    d2 = ch.ler_linhas([linha(data="20261203", ticker="PETR4"),
                        linha(data="20261204", ticker="PETR4")])
    ch.acrescentar(d1, tmp_path)
    ch.acrescentar(d2, tmp_path)
    df = ch.carregar(pasta=tmp_path)
    assert len(df) == 2
    assert ch.ultima_data(tmp_path) == date(2026, 12, 4)


def test_virada_de_ano_vai_para_o_arquivo_certo(tmp_path):
    df = ch.ler_linhas([linha(data="20261230"), linha(data="20270104")])
    ch.acrescentar(df, tmp_path)
    assert sorted(p.stem for p in tmp_path.glob("*.parquet")) == ["2026", "2027"]


def test_atualizar_baixa_so_o_que_falta(tmp_path, monkeypatch):
    baixados = []

    def falso_baixar_ano(ano, pasta):
        baixados.append(ano)
        ch.salvar_ano(ch.ler_linhas([linha(data=f"{ano}1201")]), ano, pasta)
        return 1

    def falso_baixar_dia(dia):
        if dia == date(2026, 12, 3):     # simula feriado / arquivo inexistente
            return None
        return ch.ler_linhas([linha(data=f"{dia:%Y%m%d}")])

    monkeypatch.setattr(ch, "baixar_ano", falso_baixar_ano)
    monkeypatch.setattr(ch, "baixar_dia", falso_baixar_dia)

    r = ch.atualizar(hoje=date(2026, 12, 4), ano_inicial=2025, pasta=tmp_path)
    assert baixados == [2025, 2026]
    assert r["dias_baixados"] == ["2026-12-02", "2026-12-04"]
    assert r["dias_sem_arquivo"] == ["2026-12-03"]

    # segunda vez no mesmo dia: nada novo
    baixados.clear()
    r = ch.atualizar(hoje=date(2026, 12, 4), ano_inicial=2025, pasta=tmp_path)
    assert baixados == [] and r["dias_baixados"] == []


def test_dias_uteis_pula_fim_de_semana():
    assert ch.dias_uteis(date(2026, 12, 4), date(2026, 12, 7)) == [date(2026, 12, 4), date(2026, 12, 7)]


# ---------- FIIs (só para o robô de longo prazo) ----------

MISTURA = [
    linha(ticker="PETR4"),
    linha(ticker="TAEE11", especi="UNT     N2"),
    linha(ticker="XPTO11", codbdi="12", especi="CI"),
    linha(ticker="ABCD11", codbdi="12", especi="CI  ER"),     # ex-rendimento: continua sendo a cota
    linha(ticker="XPTO12", codbdi="12", especi="DIR"),        # direito de subscrição
    linha(ticker="BOVA11", codbdi="14", especi="CI"),         # ETF
    linha(ticker="XPTO11", codbdi="12", especi="CI", tpmerc="020"),
]


def test_leitura_de_acoes_nao_mudou():
    assert list(ch.ler_linhas(MISTURA)["ticker"]) == ["PETR4", "TAEE11"]


def test_fii_ci_entra_e_dir_nao():
    df = ch.ler_linhas(MISTURA, fiis=True)
    assert list(df["ticker"]) == ["ABCD11", "XPTO11"]
    assert list(df.columns) == ch.COLUNAS


def _internet(monkeypatch, dias: dict[date, bytes]) -> list[str]:
    """Finge a B3. Devolve a lista dos endereços pedidos."""
    ch._zip_do_dia.cache_clear()
    pedidos = []

    def baixar(url, **_):
        pedidos.append(url)
        return next((z for d, z in dias.items() if f"D{d:%d%m%Y}." in url), None)

    monkeypatch.setattr(ch, "baixar", baixar)
    return pedidos


def test_mesmo_arquivo_serve_acoes_e_fiis_sem_baixar_de_novo(tmp_path, monkeypatch):
    dia = date(2026, 12, 4)
    pedidos = _internet(monkeypatch, {dia: zipar(
        linha(data="20261204"), linha(data="20261204", ticker="XPTO11", codbdi="12", especi="CI"))})
    acoes, fiis = tmp_path / "acoes", tmp_path / "fiis"
    for pasta, fii in ((acoes, False), (fiis, True)):
        ch.acrescentar(ch.ler_linhas([linha(data="20261203", codbdi="12" if fii else "02",
                                            especi="CI" if fii else "ON")], fiis=fii), pasta)
    ch.atualizar(hoje=dia, ano_inicial=2026, pasta=acoes)
    r = ch.atualizar_fiis(hoje=dia, pasta=fiis)
    assert len(pedidos) == 1
    assert r == {"dias_baixados": ["2026-12-04"], "dias_sem_arquivo": [], "ultima_data": "2026-12-04"}
    assert list(ch.carregar(pasta=acoes)["ticker"].unique()) == ["PETR4"]
    assert "XPTO11" in set(ch.carregar(pasta=fiis)["ticker"])


def test_primeira_carga_de_fiis_busca_so_os_ultimos_90_pregoes(tmp_path, monkeypatch):
    pedidos = _internet(monkeypatch, {})
    r = ch.atualizar_fiis(hoje=date(2026, 12, 4), pasta=tmp_path)
    assert 90 <= len(pedidos) <= 95                 # 90 pregões e folga para feriados
    assert r["dias_baixados"] == [] and len(r["dias_sem_arquivo"]) == len(pedidos) and r["ultima_data"] is None


# ---------- lista separada (recuperação judicial etc.) ----------

def test_lista_separada_fica_fora_dos_precos_do_robo(tmp_path, monkeypatch):
    dia = date(2026, 12, 4)
    linhas = [linha(data="20261204")] + [
        linha(data="20261204", ticker=f"AAA{chr(65 + i)}3", codbdi=c, especi="ON")
        for i, c in enumerate(["05", "06", "07", "08", "09", "11"])] + [
        linha(data="20261204", ticker="ZZZZ3F", codbdi="96", tpmerc="020", especi="ON")]
    assert list(ch.ler_linhas(linhas)["ticker"]) == ["PETR4"]
    pedidos = _internet(monkeypatch, {dia: zipar(*linhas)})
    r = ch.atualizar_especial(hoje=dia, pasta=tmp_path)
    assert r["ultima_data"] == "2026-12-04" and len(pedidos) <= 34          # 45 dias corridos
    assert list(ch.carregar(pasta=tmp_path)["ticker"]) == [f"AAA{x}3" for x in "ABCDEF"]
