from cerebro.coleta import atualizar


def test_uma_etapa_falhando_nao_para_as_outras(monkeypatch):
    chamadas = []
    monkeypatch.setattr(atualizar.cotahist, "atualizar", lambda: chamadas.append("b3") or
                        {"dias_baixados": ["2026-12-04"], "anos_baixados": [], "ultima_data": "2026-12-04"})
    def falha():
        raise RuntimeError("BC fora do ar")
    monkeypatch.setattr(atualizar.bcb, "atualizar", falha)
    monkeypatch.setattr(atualizar.ibovespa, "atualizar", lambda: chamadas.append("ibov") or
                        {"acoes": 76, "data": "2026-12-07"})
    monkeypatch.setattr(atualizar.yahoo, "atualizar_ibovespa", lambda: chamadas.append("indice") or {})
    monkeypatch.setattr(atualizar.precos, "processar", lambda yahoo_modo: chamadas.append(yahoo_modo) or
                        {"ativos": 279, "status": {"ok": 200, "verificar": 79}})

    resultados, erros = atualizar.executar()
    assert chamadas == ["b3", "ibov", "indice", "recentes"]
    assert list(erros) == ["Banco Central"]

    texto = atualizar.montar_resumo(resultados, erros)
    assert texto.startswith("⚠️")
    assert "2026-12-04" in texto and "BC fora do ar" in texto and "76 ações" in texto


def test_resumo_sem_erros():
    texto = atualizar.montar_resumo({"B3 (preços)": {"dias_baixados": [], "anos_baixados": [],
                                                     "ultima_data": "2026-12-04"}}, {})
    assert texto.startswith("✅")
