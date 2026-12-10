"""Relatório semanal: simulado x MT5."""

from datetime import date

import pandas as pd

from cerebro.painel.dados import Painel
from cerebro.relatorios.semanal import comparar_entradas, semana_anterior, texto_semana
from comum.estado import EstadoRobo


def test_semana_anterior():
    assert semana_anterior(date(2026, 12, 14)) == (date(2026, 12, 7), date(2026, 12, 13))
    assert semana_anterior(date(2026, 12, 16)) == (date(2026, 12, 7), date(2026, 12, 13))
    assert semana_anterior(date(2026, 12, 13)) == (date(2026, 12, 7), date(2026, 12, 13))   # domingo


def _ops():
    return pd.DataFrame([{"ativo": "ITUB4", "entrada": "2026-12-08", "saida": "2026-12-10", "qtd": 5,
                          "preco_entrada": 35.0, "resultado": 4.0},
                         {"ativo": "VALE3", "entrada": "2026-12-09", "saida": "2026-12-11", "qtd": 3,
                          "preco_entrada": 60.0, "resultado": -3.0}])


def _neg():
    return pd.DataFrame([
        {"data_hora": "2026-12-08T10:05:10", "ativo": "ITUB4", "lado": "C", "qtd": 5, "preco": 35.10,
         "resultado": None},
        {"data_hora": "2026-12-10T14:00:00", "ativo": "ITUB4", "lado": "V", "qtd": 5, "preco": 36.0,
         "resultado": 4.5},
        {"data_hora": "2026-12-11T10:05:00", "ativo": "BBAS3", "lado": "C", "qtd": 4, "preco": 25.0,
         "resultado": None}])


def test_comparar_entradas():
    linhas = comparar_entradas(_ops(), _neg(), date(2026, 12, 7), date(2026, 12, 13))
    texto = "\n".join(linhas)
    assert "ITUB4: simulado R$ 35,00 · MT5 R$ 35,10 (+0,29%)" in texto and "✅" in texto
    assert "VALE3: comprada no simulado, NÃO comprada no MT5" in texto
    assert "BBAS3: comprada no MT5, mas não no simulado" in texto


def test_texto_semana_completo():
    pat = pd.Series([750.0, 752.0, 751.0], index=pd.to_datetime(["2026-12-04", "2026-12-08", "2026-12-11"]))
    painel = Painel(patrimonio=pat, operacoes=_ops())
    hist = pd.DataFrame({"data": ["2026-12-07", "2026-12-11"], "capital": [750.0, 754.5], "caixa": [750.0, 650.0]})
    t = texto_semana(painel, _neg(), hist, date(2026, 12, 14))
    assert "Semana de 07/12 a 13/12/2026" in t
    assert "R$ 750,00 → R$ 751,00" in t
    assert "Operações encerradas: 2 (1 com lucro)" in t
    assert "MT5 — conta DEMO" in t and "Compras: 2 · vendas: 1" in t and "R$ 4,50" in t


def test_texto_semana_sem_dados_nao_quebra(tmp_path):
    e = EstadoRobo(tmp_path / "robo.db")
    t = texto_semana(Painel(), e.negocios(), e.carteira_real_hist(), date(2026, 12, 14))
    assert "ainda não mandou" in t and "Nenhuma compra na semana" in t


def test_estado_guarda_negocios_historico_e_relatorio(tmp_path):
    e = EstadoRobo(tmp_path / "robo.db")
    n = {"conta": "Rico-DEMO", "demo": True, "ticket": 1, "data_hora": "2026-12-08T10:05:10", "ativo": "ITUB4", "simbolo": "ITUB4F",
         "lado": "C", "qtd": 5, "preco": 35.1, "custos": 0.0, "posicao": 7, "resultado": None}
    e.salvar_negocios([n])
    e.salvar_negocios([{**n, "preco": 35.2}])              # reenvio do mesmo ticket atualiza
    df = e.negocios()
    assert len(df) == 1 and df.iloc[0]["preco"] == 35.2
    e.salvar_negocios([{**n, "conta": "Rico-PRD", "demo": False}])   # mesmo ticket noutra conta: não apaga
    assert len(e.negocios()) == 2 and len(e.negocios(demo=True)) == 1
    assert e.negocios(demo=False).iloc[0]["conta"] == "Rico-PRD"
    e.salvar_carteira_real(760.0, 500.0, [])
    e.salvar_carteira_real(761.0, 500.0, [])               # mesmo dia: fica a última foto
    h = e.carteira_real_hist()
    assert len(h) == 1 and h.iloc[0]["capital"] == 761.0
    e.salvar_relatorio("semanal", "texto")
    assert e.ultimo_relatorio("semanal")["texto"] == "texto" and e.ultimo_relatorio("ir") is None


def test_comandos_semana_e_ir_no_telegram(tmp_path):
    from cerebro.telegram import comandos
    e = EstadoRobo(tmp_path / "robo.db")
    assert "Semana de" in comandos.texto_semana(e)
    t = comandos.texto_ir(e)
    assert "IR de" in t and "Mês atual" in t
    assert "/semana" in comandos.AJUDA and "/ir" in comandos.AJUDA


def test_capital_quando_o_executor_comecou_na_semana():
    hist = pd.DataFrame({"data": ["2026-12-09", "2026-12-11", "2026-12-16"],
                         "capital": [750.0, 752.0, 760.0], "caixa": [750.0, 750.0, 750.0]})
    t = texto_semana(Painel(), _neg(), hist, date(2026, 12, 14))
    assert "R$ 750,00 → R$ 752,00" in t                    # não usa a foto de depois da semana
