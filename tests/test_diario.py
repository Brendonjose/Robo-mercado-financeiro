"""Decisão diária do swing (carteira simulada) com dados inventados."""

import pandas as pd
import pytest

from cerebro.dados import variaveis as V
from cerebro.modelos import diario as D
from cerebro.modelos.backtest import Custos, Parametros
from comum.estado import EstadoRobo
from tests.test_variaveis import _ibov_variaveis, ibov_falso, precos_falsos


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    p = precos_falsos(n=700, ativos=tuple(f"A{i:02d}" for i in range(30)))
    v = V.calcular(p, ibov=_ibov_variaveis(ibov_falso(700)))
    monkeypatch.setattr(D, "parametros", lambda capital: Parametros(
        capital=capital, risco_pct=1.5, max_posicoes=4, max_valor_ordem_pct=25, stop_atr=2.0, alvo_atr=3.0,
        max_dias=10, custos=Custos()))
    estado = EstadoRobo(tmp_path / "r.db")
    return v, D.Carteira(tmp_path / "r.db"), estado, tmp_path / "models"


def test_treina_uma_vez_por_trimestre(ambiente):
    v, car, est, pasta = ambiente
    datas = sorted(v["data"].unique())
    d1 = D.decidir(v[v["data"] <= datas[-60]], car, est, pasta)
    d2 = D.decidir(v[v["data"] <= datas[-59]], car, est, pasta)
    assert d1.treinou
    if D.trimestre(pd.Timestamp(datas[-60]).date()) == D.trimestre(pd.Timestamp(datas[-59]).date()):
        assert not d2.treinou
    assert len(list(pasta.glob("logistica_*.json"))) >= 1
    assert d1.modelo["regua"] > 0 and d1.modelo["colunas"] == V.COLUNAS_MODELO


def test_robo_parado_nao_compra(ambiente):
    v, car, est, pasta = ambiente
    for d in sorted(v["data"].unique())[-40:]:
        dec = D.decidir(v[v["data"] <= d], car, est, pasta)
    assert not est.ligado()
    assert dec.carteira.operacoes.empty and dec.carteira.abertas.empty
    assert (car.sinais()["executavel"] == 0).all()
    assert "PARADO" in D.texto_resumo(dec)


def test_robo_ligado_opera_e_resume(ambiente):
    v, car, est, pasta = ambiente
    est.retomar("teste")
    for d in sorted(v["data"].unique())[-60:]:
        dec = D.decidir(v[v["data"] <= d], car, est, pasta)
    s = car.sinais()
    assert len(s) > 0 and (s["executavel"] == 1).all()
    assert len(dec.carteira.operacoes) + len(dec.carteira.abertas) > 0
    assert len(dec.carteira.abertas) <= 4
    texto = D.texto_resumo(dec)
    assert "SIMULADA" in texto and "Nenhuma ordem real" in texto
    for c in dec.candidatos.itertuples():
        assert c.qtd >= 1 and c.stop_ref < c.preco_ref < c.alvo_ref


def test_resumo_do_telegram_mostra_a_ultima_decisao(tmp_path):
    from cerebro.telegram import comandos
    est = EstadoRobo(tmp_path / "r.db")
    assert "nenhuma decisão ainda" in comandos.texto_resumo(est)
    car = D.Carteira(tmp_path / "r.db")
    car.gravar("2026-12-04", pd.DataFrame(columns=["ativo", "prob", "regua"]), "logistica_teste", False)
    car.salvar_resumo("2026-12-04", "📈 Swing — decisão de 04/12/2026")
    assert "decisão de 04/12/2026" in comandos.texto_resumo(est)


def _some_do_lote_padrao(v, ativo, dia):
    """O papel sai dos preços do robô no dia e passa a aparecer só na lista separada, em queda livre."""
    fora = (v["ativo"] == ativo) & (v["data"] >= dia)
    lista = v[v["ativo"] == ativo][["data", "ativo", "abertura", "maxima", "minima", "fechamento", "fator",
                                    "volume"]].assign(especial=lambda x: x["data"] >= dia)
    lista.loc[lista["especial"], ["abertura", "maxima", "minima", "fechamento"]] *= 0.3
    return v[~fora], lista


def test_papel_em_carteira_que_vai_para_a_lista_separada(ambiente):
    v, car, est, pasta = ambiente
    est.retomar("teste")
    dias = sorted(v["data"].unique())
    n, dec = -60, None
    while dec is None or dec.carteira.abertas.empty:           # até ter uma posição aberta
        dec, n = D.decidir(v[v["data"] <= dias[n]], car, est, pasta), n + 1
    ativo, dia = dec.carteira.abertas.iloc[0]["ativo"], dias[n]
    v2, lista = _some_do_lote_padrao(v, ativo, dia)
    v2 = v2[v2["data"] <= dia]

    sem = D.decidir(v2, car, est, pasta, lista=lista.iloc[:0])
    assert ativo in set(sem.carteira.abertas["ativo"]) and sem.sem_preco == [ativo]     # presa, mas avisada
    assert "não teve preço" in D.texto_resumo(sem)

    est.salvar_carteira_real(750, 500, [{"ativo": ativo, "qtd": 1}])                    # na conta ainda está
    com = D.decidir(v2, car, est, pasta, lista=lista)
    venda = com.carteira.operacoes[com.carteira.operacoes["ativo"] == ativo].iloc[-1]
    assert venda["motivo"] == "gap no stop" and venda["saida"] == dia and venda["resultado"] < 0
    assert com.na_lista == [ativo] and com.sem_preco == []
    assert "lista separada" in D.texto_resumo(com)
    assert ativo not in set(com.candidatos["ativo"])


def _ate_ter_posicao(v, car, est, pasta):
    est.retomar("teste")
    dias = sorted(v["data"].unique())
    n, dec = -60, None
    while dec is None or dec.carteira.abertas.empty:
        dec, n = D.decidir(v[v["data"] <= dias[n]], car, est, pasta), n + 1
    return dec.carteira.abertas.iloc[0]["ativo"], dias, n


def test_papel_que_sai_da_bolsa_avisa_uma_vez_e_libera_a_vaga(ambiente):
    v, car, est, pasta = ambiente
    ativo, dias, n = _ate_ter_posicao(v, car, est, pasta)
    v = v[~((v["ativo"] == ativo) & (v["data"] >= dias[n]))]
    est.salvar_carteira_real(750, 500, [{"ativo": ativo, "qtd": 1}])           # na conta real continua lá
    avisos, na_carteira, textos = [], [], []
    for k in range(12):
        d = D.decidir(v[v["data"] <= dias[n + k]], car, est, pasta)
        avisos.append(d.sem_preco)
        na_carteira.append(ativo in set(d.carteira.abertas["ativo"]) if len(d.carteira.abertas) else False)
        textos.append(D.texto_resumo(d))
    assert avisos == [[ativo]] + [[]] * 11
    assert na_carteira == [True] * 9 + [False] * 3                             # 10 pregões sem preço
    assert "está sem preço há vários pregões" in textos[9] and "está sem preço" not in textos[10]


def test_rodar_de_novo_no_mesmo_dia_ou_pular_uma_noite_nao_perde_o_aviso(ambiente):
    v, car, est, pasta = ambiente
    ativo, dias, n = _ate_ter_posicao(v, car, est, pasta)
    v = v[~((v["ativo"] == ativo) & (v["data"] >= dias[n]))]
    hoje = v[v["data"] <= dias[n + 1]]                                         # a noite n falhou
    assert D.decidir(hoje, car, est, pasta).sem_preco == [ativo]
    assert D.decidir(hoje, car, est, pasta).sem_preco == [ativo]               # repetiu no mesmo dia
    assert D.decidir(v[v["data"] <= dias[n + 2]], car, est, pasta).sem_preco == []


def test_codigo_antigo_na_conta_real_avisa_uma_vez(ambiente):
    v, car, est, pasta = ambiente
    dias = sorted(v["data"].unique())
    v = v.assign(ticker=v["ativo"].where((v["ativo"] != "A00") | (v["data"] >= dias[-2]), "VELHO3"))
    est.salvar_carteira_real(750, 500, [{"ativo": "VELHO3", "qtd": 1}])
    assert [D.decidir(v[v["data"] <= d], car, est, pasta).sem_preco for d in dias[-3:]] == [[], ["VELHO3"], []]


def test_erro_na_lista_separada_nao_impede_a_decisao(ambiente, monkeypatch):
    v, car, est, pasta = ambiente

    def quebrada():
        raise OSError("arquivo quebrado")
    monkeypatch.setattr(D.precos, "carregar_lista_separada", quebrada)
    d = D.decidir(v, car, est, pasta)
    assert "não consegui ler a lista separada" in D.texto_resumo(d)
    ruim = pd.DataFrame({"data": [v["data"].max()], "ativo": ["A00"], "especial": [True]})      # faltam colunas
    d = D.decidir(v, car, est, pasta, lista=ruim)
    assert "não consegui ler a lista separada" in D.texto_resumo(d)
