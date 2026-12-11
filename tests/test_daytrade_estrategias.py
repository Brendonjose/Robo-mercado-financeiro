"""Estratégias do day trade: sinal certo, sem olhar o futuro e sem entrada depois do limite."""

import numpy as np
import pandas as pd
import pytest

from cerebro.daytrade import estrategias as est

FIM = 1010                       # pregão termina 16h55 (última barra começa 16h50)


def _dia(data, abert, maxi, mini, fech, volume=1000, fim=FIM, ativo="TEST3"):
    """Um pregão de barras de 5 min a partir de 10:00 (listas do mesmo tamanho ou valores únicos)."""
    n = len(fech)
    minutos = np.arange(600, 600 + 5 * n, 5)
    assert minutos[-1] <= fim
    d = pd.Timestamp(data)
    vol = np.broadcast_to(volume, n)
    return pd.DataFrame({"time": [d + pd.Timedelta(minutes=int(m)) for m in minutos],
                         "abertura": abert, "maxima": maxi, "minima": mini, "fechamento": fech,
                         "negocios": 10, "spread": 1, "volume": vol, "dia": d, "minuto": minutos,
                         "ativo": ativo, "fator_bruto": 1.0, "fim_pregao": fim})


def _dia_plano(data, preco=10.0, n=83, volume=1000, fim=FIM):
    """Dia parado: barras com amplitude de 2 centavos em torno de `preco`."""
    p = np.full(n, preco)
    return _dia(data, p, p + 0.01, p - 0.01, p, volume, fim)


def _juntar(*dias):
    return pd.concat(dias, ignore_index=True)


def _mexer_do_indice(b, i):
    """Muda TUDO da barra i em diante, exceto a abertura da própria barra i (preço da entrada)."""
    b = b.copy()
    rng = np.random.default_rng(1)
    n = len(b) - i
    ruido = rng.uniform(0.5, 1.5, n)
    for c in ["maxima", "minima", "fechamento"]:
        b.loc[i:, c] = b.loc[i:, c].to_numpy() * ruido
    b.loc[i + 1:, "abertura"] = b.loc[i + 1:, "abertura"].to_numpy() * ruido[1:]
    b.loc[i:, "volume"] = rng.integers(1, 10**6, n)
    return b


# ------------------------------------------------------------------- rompimento
def _dias_rompimento(rompe_em=8, n_hist=6):
    """n_hist dias planos (histórico de volume) e um dia com faixa 10,00–10,10 rompida para cima."""
    dias = [_dia_plano(d) for d in pd.bdate_range("2025-03-03", periods=n_hist)]
    n = 83
    ab = np.full(n, 10.05); mx = np.full(n, 10.08); mn = np.full(n, 10.02); fe = np.full(n, 10.05)
    mx[:6] = 10.10; mn[:6] = 10.00                       # faixa: 10,00 a 10,10 (1% de largura)
    fe[rompe_em] = 10.15; mx[rompe_em] = 10.16           # barra que fecha acima da faixa
    ab[rompe_em + 1:] = 10.15; fe[rompe_em + 1:] = 10.15
    mx[rompe_em + 1:] = 10.17; mn[rompe_em + 1:] = 10.13
    vol = np.full(n, 1000); vol[:6] = 3000               # faixa com 3x o volume normal
    dia = pd.bdate_range("2025-03-03", periods=n_hist + 1)[-1]
    dias.append(_dia(dia, ab, mx, mn, fe, vol))
    return _juntar(*dias)


def test_rompimento_compra_na_barra_seguinte_com_stop_e_alvo():
    b = _dias_rompimento()
    c = est.candidatos_rompimento(b)
    assert len(c) == 1
    r = c.iloc[0]
    i_sinal = len(b) - 83 + 8
    assert r.lado == 1 and r.i_entrada == i_sinal + 1 and r.estrategia == "rompimento"
    assert r.stop == pytest.approx(10.00)
    assert r.alvo == pytest.approx(10.15 + 2 * 0.15)
    assert r.pontuacao == pytest.approx(3.0)              # volume da faixa = 3x a média dos dias anteriores


def test_rompimento_stop_no_meio_e_filtro_de_largura():
    b = _dias_rompimento()
    assert est.candidatos_rompimento(b, stop_no_meio=True).iloc[0].stop == pytest.approx(10.05)
    assert est.candidatos_rompimento(b, largura_max_pct=0.5).empty


def test_rompimento_vendido_simetrico():
    b = _dias_rompimento()
    # espelha os preços em torno de 20: o rompimento vira para baixo
    v = b.copy()
    v["abertura"], v["fechamento"] = 20 - b["abertura"], 20 - b["fechamento"]
    v["maxima"], v["minima"] = 20 - b["minima"], 20 - b["maxima"]
    c = est.candidatos_rompimento(v)
    assert len(c) == 1 and c.iloc[0].lado == -1
    assert c.iloc[0].stop == pytest.approx(10.00)        # máxima da faixa espelhada
    assert c.iloc[0].alvo == pytest.approx(9.85 - 2 * 0.15)
    assert est.candidatos_rompimento(v, lados=(1,)).empty


def test_rompimento_sem_vazamento():
    b = _dias_rompimento()
    c = est.candidatos_rompimento(b)
    b2 = _mexer_do_indice(b, int(c.iloc[0].i_entrada))
    pd.testing.assert_frame_equal(est.candidatos_rompimento(b2).iloc[:1], c)


def test_rompimento_media_de_volume_nao_usa_o_proprio_dia():
    b = _dias_rompimento()
    b.loc[b.index[-83:][6:], "volume"] = 10**9           # volume enorme depois da faixa, no próprio dia
    assert est.candidatos_rompimento(b).iloc[0].pontuacao == pytest.approx(3.0)


def test_rompimento_respeita_limite_de_entrada():
    # rompe às 16h00 (minuto 960): entrada 16h05 > 16h50 − 60 = 15h50 → nenhuma entrada
    assert est.candidatos_rompimento(_dias_rompimento(rompe_em=72)).empty
    # rompe às 15h45: entrada exatamente às 15h50 → permitido
    c = est.candidatos_rompimento(_dias_rompimento(rompe_em=69))
    assert len(c) == 1


# ------------------------------------------------------------------- volta à média
def _dia_queda(queda_em=30, n=83, fim=FIM):
    """Dia oscilando em torno de 10 e, numa barra, uma queda forte (fecha bem abaixo da VWAP)."""
    rng = np.random.default_rng(0)
    fe = 10 + rng.uniform(-0.03, 0.03, n)
    fe[queda_em - 2:queda_em] = [9.99, 9.97]
    fe[queda_em] = 9.70
    fe[queda_em + 1:] = 9.72
    ab = np.r_[10.0, fe[:-1]]
    mx = np.maximum(ab, fe) + 0.01
    mn = np.minimum(ab, fe) - 0.01
    return _dia("2025-03-10", ab, mx, mn, fe, 1000, fim)


def test_volta_media_sinal_alvo_vwap_e_stop_atr():
    b = _dia_queda()
    c = est.candidatos_volta_media(b)
    assert len(c) == 1
    r = c.iloc[0]
    assert r.i_entrada == 31 and r.lado == 1
    ind = est._indicadores_intradia(b)
    assert r.alvo == pytest.approx(ind["vwap"][30])
    assert r.stop == pytest.approx(b.abertura[31] - 1.5 * ind["atr"][30])
    assert r.pontuacao > 2


def test_volta_media_fora_do_horario():
    assert est.candidatos_volta_media(_dia_queda(queda_em=6)).empty         # 10h30: antes das 11h
    assert est.candidatos_volta_media(_dia_queda(queda_em=75)).empty        # 16h15: depois das 15h30
    # pregão até 16h55: sinal às 15h25 passa de fim − 90 min (15h20)
    assert est.candidatos_volta_media(_dia_queda(queda_em=65)).empty
    assert len(est.candidatos_volta_media(_dia_queda(queda_em=64))) == 1   # 15h20: ainda vale


def test_volta_media_sem_vazamento():
    b = _dia_queda()
    c = est.candidatos_volta_media(b)
    b2 = _mexer_do_indice(b, int(c.iloc[0].i_entrada))
    pd.testing.assert_frame_equal(est.candidatos_volta_media(b2).iloc[:1], c)


# ------------------------------------------------------------------- gap
def _dias_gap(fech_ontem=10.0, abre=9.70, fecha_1a=9.78):
    ontem = _dia_plano("2025-03-06", preco=fech_ontem)
    n = 83
    p = np.full(n, 9.80)
    ab, mx, mn, fe = p.copy(), p + 0.02, p - 0.02, p.copy()
    ab[0], fe[0], mx[0], mn[0] = abre, fecha_1a, max(abre, fecha_1a) + 0.01, min(abre, fecha_1a) - 0.02
    ab[1] = fecha_1a
    return _juntar(ontem, _dia("2025-03-07", ab, mx, mn, fe))


def test_gap_compra_na_barra_das_10h05():
    b = _dias_gap()
    c = est.candidatos_gap(b)
    assert len(c) == 1
    r = c.iloc[0]
    assert r.i_entrada == 84 and b.minuto[84] == 605
    assert r.stop == pytest.approx(9.68 - 0.01)
    assert r.alvo == pytest.approx(9.70 + 0.5 * (10.0 - 9.70))
    assert r.pontuacao == pytest.approx(0.03)
    assert est.candidatos_gap(b, f=1.0).iloc[0].alvo == pytest.approx(10.0)


def test_gap_usa_fechamento_do_dia_anterior():
    b = _dias_gap()
    # a última barra de ontem fecha a 9,80: o gap fica em −1% e não passa do limite de 1,5%
    b.loc[82, "fechamento"] = 9.80
    assert est.candidatos_gap(b).empty
    # sem dia anterior não há gap
    assert est.candidatos_gap(b[b.dia == b.dia.max()].reset_index(drop=True)).empty


def test_gap_exige_primeira_barra_positiva_e_gap_suficiente():
    assert est.candidatos_gap(_dias_gap(fecha_1a=9.65)).empty          # primeira barra caiu
    assert est.candidatos_gap(_dias_gap(abre=9.90)).empty              # gap de −1%


def test_gap_sem_vazamento():
    b = _dias_gap()
    c = est.candidatos_gap(b)
    b2 = _mexer_do_indice(b, int(c.iloc[0].i_entrada))
    pd.testing.assert_frame_equal(est.candidatos_gap(b2), c)


def test_gap_respeita_limite_de_entrada():
    # pregão encurtado que termina às 11h00: 10h05 > 11h00 − 60 → nenhuma entrada
    b = _dias_gap()
    b["fim_pregao"] = 660
    assert est.candidatos_gap(b[b.minuto <= 660].reset_index(drop=True)).empty


# ------------------------------------------------------------------- gerar
def test_gerar_resolve_saidas_de_varios_ativos():
    a = _dias_gap()
    outro = _dias_gap().assign(ativo="OUTR3")
    t = est.gerar(_juntar(a, outro), "gap")
    assert sorted(t.ativo) == ["OUTR3", "TEST3"]
    assert {"preco_entrada", "preco_saida", "motivo"} <= set(t.columns)
    assert (t.preco_entrada == 9.78).all()
    # nenhuma entrada depois do limite
    assert (t.hora_entrada.dt.hour * 60 + t.hora_entrada.dt.minute <= FIM - 60).all()


def test_gap_com_leilao_prorrogado_so_com_primeira_ate():
    b = _dias_gap()
    b = b.drop(index=83).reset_index(drop=True)          # some a barra das 10:00 de hoje
    b.loc[83, ["abertura", "minima"]] = [9.70, 9.68]     # a das 10:05 vira a primeira (abre 9,70, fecha 9,80)
    assert est.candidatos_gap(b).empty                   # padrão: exige a barra das 10:00
    c = est.candidatos_gap(b, primeira_ate=615)
    assert len(c) == 1 and b.minuto[c.iloc[0].i_entrada] == 610
