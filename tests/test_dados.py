import numpy as np
import pandas as pd

from cerebro.dados import ajuste, encadeamento, universo


def serie(ticker, inicio, dias, preco, volume=1e6):
    datas = pd.bdate_range(inicio, periods=dias)
    precos = np.full(dias, preco, dtype=float) if np.isscalar(preco) else np.asarray(preco, float)
    return pd.DataFrame({"data": datas, "ticker": ticker, "isin": "BR" + ticker,
                         "abertura": precos, "maxima": precos, "minima": precos, "media": precos,
                         "fechamento": precos, "volume": volume})


# ---------- encadeamento ----------

def test_troca_de_ticker_detectada_e_encadeada():
    df = pd.concat([serie("BVMF3", "2018-01-01", 10, 20.0),
                    serie("B3SA3", "2018-01-15", 10, 20.3),     # começa no pregão seguinte
                    serie("PETR4", "2018-01-01", 20, 30.0)])
    tr = encadeamento.encontrar_trocas(df)
    assert list(zip(tr["antigo"], tr["novo"])) == [("BVMF3", "B3SA3")]
    assert set(encadeamento.adicionar_ativo(df, tr)["ativo"]) == {"B3SA3", "PETR4"}


def test_nao_liga_classes_diferentes_nem_preco_distante():
    df = pd.concat([serie("AAAA3", "2018-01-01", 10, 20.0),
                    serie("BBBB4", "2018-01-15", 10, 20.0),     # classe diferente
                    serie("CCCC3", "2018-01-15", 10, 35.0),     # preço muito diferente
                    serie("ZZZZ3", "2018-01-01", 20, 1.0)])
    assert encadeamento.encontrar_trocas(df).empty


def test_fusao_so_um_antigo_herda():
    df = pd.concat([serie("IGTA3", "2021-01-01", 10, 20.0),
                    serie("JPSA3", "2021-01-01", 10, 21.5),
                    serie("IGTI3", "2021-01-15", 10, 21.0),
                    serie("ZZZZ3", "2021-01-01", 20, 1.0)])
    tr = encadeamento.encontrar_trocas(df)
    assert list(tr["antigo"]) == ["JPSA3"]         # 21.5 -> 21.0 é o mais próximo


def test_cadeia_de_varias_trocas():
    tr = pd.DataFrame({"antigo": ["VVAR3", "VIIA3"], "novo": ["VIIA3", "BHIA3"],
                       "data": pd.to_datetime(["2021-08-16", "2023-09-20"]), "variacao_preco": [0, 0]})
    assert encadeamento.mapa_atual(tr) == {"VVAR3": "BHIA3", "VIIA3": "BHIA3"}


# ---------- universo ----------

def test_universo_usa_so_o_mes_anterior():
    df = pd.concat([serie("GRANDE3", "2020-01-01", 23, 10.0, volume=1e9),
                    serie("PEQUENO3", "2020-01-01", 23, 10.0, volume=1e3)])
    # em fevereiro, PEQUENO3 explode de volume: só pode afetar o universo de MARÇO
    fev = serie("PEQUENO3", "2020-02-03", 20, 10.0, volume=1e12)
    df = pd.concat([df, fev, serie("GRANDE3", "2020-02-03", 20, 10.0, volume=1e9)])
    u = universo.calcular(df, n=1)
    assert u[u["mes"] == "2020-02-01"]["ticker"].tolist() == ["GRANDE3"]
    assert u[u["mes"] == "2020-03-01"]["ticker"].tolist() == ["PEQUENO3"]


def test_universo_exige_presenca_minima():
    df = pd.concat([serie("RARO3", "2020-01-01", 5, 10.0, volume=1e12),   # negociou 5 dias só
                    serie("FREQ3", "2020-01-01", 23, 10.0, volume=1e3)])
    u = universo.calcular(df, n=5)
    assert u["ticker"].tolist() == ["FREQ3"]


# ---------- ajuste ----------

def yahoo_de(bruto, desdobramentos=None, ajustado=None):
    y = pd.DataFrame({"data": bruto["data"], "fechamento_yahoo": bruto["fechamento"],
                      "desdobramento": 0.0})
    y["fechamento_ajustado_yahoo"] = y["fechamento_yahoo"] if ajustado is None else ajustado
    for data, razao in (desdobramentos or []):
        y.loc[y["data"] == pd.Timestamp(data), "desdobramento"] = razao
    return y


def test_desdobramento_confirmado_deixa_serie_continua():
    precos = [40.0] * 10 + [20.0] * 10              # desdobramento 2:1 no 11º pregão
    b = serie("XPTO3", "2024-01-01", 20, precos)
    data_evento = b["data"].iloc[10]
    f, d = ajuste.calcular_fatores(b, yahoo_de(b, [(data_evento, 2.0)]))
    a = ajuste.aplicar(b, f)
    assert d["desdobramentos_confirmados"] == 1 and d["status"] == "ok"
    assert np.allclose(a["fechamento"], 20.0)       # passado dividido por 2
    assert np.allclose(a["fechamento_bruto"].iloc[:10], 40.0)   # bruto preservado


def test_desdobramento_com_data_do_yahoo_um_dia_errada():
    precos = [40.0] * 10 + [20.0] * 10
    b = serie("XPTO3", "2024-01-01", 20, precos)
    f, d = ajuste.calcular_fatores(b, yahoo_de(b, [(b["data"].iloc[11], 2.0)]))  # Yahoo 1 dia atrasado
    assert np.allclose(ajuste.aplicar(b, f)["fechamento"], 20.0)


def test_evento_sem_salto_na_b3_nao_e_aplicado():
    b = serie("XPTO3", "2024-01-01", 20, 40.0)      # preço não mudou: evento falso
    f, d = ajuste.calcular_fatores(b, yahoo_de(b, [(b["data"].iloc[10], 2.0)]))
    assert d["desdobramentos_nao_confirmados"] == 1
    assert np.allclose(f["fator"], 1.0)


def test_dividendo_ajusta_o_passado():
    b = serie("XPTO3", "2024-01-01", 20, [10.0] * 10 + [9.0] * 10)   # pagou R$ 1 de dividendo
    ajustado = np.array([9.0] * 10 + [9.0] * 10)    # Yahoo: passado ajustado para 9
    f, d = ajuste.calcular_fatores(b, yahoo_de(b, ajustado=ajustado))
    assert np.allclose(ajuste.aplicar(b, f)["fechamento"], 9.0)


def test_salto_sem_explicacao_vira_suspeito():
    b = serie("XPTO3", "2024-01-01", 20, [10.0] * 10 + [4.0] * 10)
    f, d = ajuste.calcular_fatores(b, None)
    assert d["status"] == "suspeito" and len(d["saltos_suspeitos"]) == 1


def test_sem_yahoo_detecta_desdobramento_pela_quantidade():
    b = serie("VELHA3", "2010-01-01", 30, [50.0] * 15 + [10.0] * 15)   # 5:1
    b["quantidade"] = [1000] * 15 + [5000] * 15                        # quantidade x5
    f, d = ajuste.calcular_fatores(b, None)
    assert d["fonte_eventos"] == "b3_sem_yahoo" and d["desdobramentos_confirmados"] == 1
    assert np.allclose(ajuste.aplicar(b, f)["fechamento"], 10.0)
    assert d["status"] == "ok"


def test_sem_yahoo_queda_real_nao_vira_desdobramento():
    b = serie("CRASH3", "2010-01-01", 30, [50.0] * 15 + [25.0] * 15)   # caiu 50%...
    b["quantidade"] = [1000] * 30                                      # ...mas quantidade igual
    f, d = ajuste.calcular_fatores(b, None)
    assert d["desdobramentos_confirmados"] == 0 and d["status"] == "suspeito"


# ---------- lista separada (recuperação judicial etc.) ----------

def test_lista_separada_junta_os_dois_pedacos_do_papel(monkeypatch):
    from cerebro.dados import precos
    monkeypatch.setattr(precos.yahoo, "carregar_acao", lambda a: None)
    antes, depois = serie("AAAA3", "2020-01-01", 5, 10.0), serie("AAAA3", "2020-01-08", 5, 4.0)
    sem_troca = pd.DataFrame({"antigo": [], "novo": []})
    bruto = encadeamento.adicionar_ativo(pd.concat([antes, serie("BBBB3", "2020-01-01", 10, 9.0)]), sem_troca)
    r = precos.montar_lista_separada(bruto, pd.concat([depois, serie("CCCC3", "2020-01-08", 5, 1.0)]),
                                     sem_troca, ["AAAA3", "BBBB3"])
    assert set(r["ativo"]) == {"AAAA3"} and r["especial"].tolist() == [False] * 5 + [True] * 5
    assert r["fechamento"].tolist() == [10.0] * 5 + [4.0] * 5
    from cerebro.coleta import cotahist
    vazio = precos.montar_lista_separada(bruto, precos.limpar(pd.DataFrame(columns=cotahist.COLUNAS))[0],
                                         sem_troca, ["AAAA3"])
    assert vazio.empty and list(vazio.columns) == precos.COLUNAS_LISTA


def test_erro_na_lista_separada_nao_derruba_os_precos(tmp_path, monkeypatch):
    from cerebro.dados import precos
    bruto = serie("AAAA3", "2020-01-01", 60, 10.0).assign(negocios=1, quantidade=100)
    monkeypatch.setattr(precos, "PASTA", tmp_path)
    for nome in ("ARQ_AJUSTADOS", "ARQ_DIAGNOSTICO", "ARQ_TROCAS", "ARQ_LISTA"):
        monkeypatch.setattr(precos, nome, tmp_path / f"{nome}.parquet")
    monkeypatch.setattr(precos.universo, "ARQUIVO", tmp_path / "universo.parquet")
    monkeypatch.setattr(precos.yahoo, "carregar_acao", lambda a: None)
    from cerebro.coleta import cotahist

    def carregar(pasta=None):
        if pasta is None:
            return bruto
        raise OSError("arquivo da lista quebrado")
    monkeypatch.setattr(cotahist, "carregar", carregar)
    r = precos.processar(yahoo_modo="nenhum")
    assert r["ativos"] == 1 and "arquivo da lista quebrado" in r["erro_lista"]
    assert len(precos.carregar_ajustados()) == 60 and (tmp_path / "ARQ_DIAGNOSTICO.parquet").exists()
