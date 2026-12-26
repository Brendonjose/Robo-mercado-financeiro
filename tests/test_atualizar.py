from datetime import date

import pytest

from cerebro.coleta import atualizar


def test_uma_etapa_falhando_nao_para_as_outras(monkeypatch):
    chamadas = []
    monkeypatch.setattr(atualizar.cotahist, "atualizar", lambda: chamadas.append("b3") or
                        {"dias_baixados": ["2026-12-04"], "anos_baixados": [], "ultima_data": "2026-12-04"})
    monkeypatch.setattr(atualizar.cotahist, "atualizar_especial", lambda limite_s: chamadas.append("lista") or
                        {"dias_baixados": [], "faltam": 30})
    def falha():
        raise RuntimeError("BC fora do ar")
    monkeypatch.setattr(atualizar.bcb, "atualizar", falha)
    monkeypatch.setattr(atualizar.ibovespa, "atualizar", lambda: chamadas.append("ibov") or
                        {"acoes": 76, "data": "2026-12-07"})
    monkeypatch.setattr(atualizar.yahoo, "atualizar_ibovespa", lambda: chamadas.append("indice") or {})
    monkeypatch.setattr(atualizar.precos, "processar", lambda yahoo_modo: chamadas.append(yahoo_modo) or
                        {"ativos": 279, "status": {"ok": 200, "verificar": 79}})

    resultados, erros = atualizar.executar()
    assert chamadas == ["b3", "lista", "ibov", "indice", "recentes"]
    assert list(erros) == ["Banco Central"]

    texto = atualizar.montar_resumo(resultados, erros)
    assert texto.startswith("⚠️")
    assert "faltam 30" in texto
    assert "2026-12-04" in texto and "BC fora do ar" in texto and "76 ações" in texto


def test_resumo_sem_erros():
    texto = atualizar.montar_resumo({"B3 (preços)": {"dias_baixados": [], "anos_baixados": [],
                                                     "ultima_data": "2026-12-04"}}, {})
    assert texto.startswith("✅")


def _fiis(ultima, baixados=(), sem_arquivo=()):
    return {"ultima_data": ultima, "dias_baixados": list(baixados), "dias_sem_arquivo": list(sem_arquivo)}


def _rodar_main(monkeypatch, tmp_path, fiis, lista=None):
    """main() com a coleta do robô trader fingida; devolve (código de saída, avisos, fontes, ordem)."""
    from cerebro.longo_prazo import mercado
    avisos, ordem = [], []
    b3 = {"B3 (preços)": {"dias_baixados": [], "anos_baixados": [], "ultima_data": "2026-12-04"},
          "Preços ajustados": {"ativos": 1, "status": {}}, **({"B3 (lista separada)": lista} if lista else {})}
    monkeypatch.setattr("sys.argv", ["atualizar"])
    monkeypatch.setattr(atualizar, "configurar_logs", lambda *_: None)
    monkeypatch.setattr(atualizar, "carregar_env", lambda: None)
    monkeypatch.setattr(atualizar, "executar", lambda completo: ordem.append("robô") or (b3, {}))
    monkeypatch.setattr(atualizar, "rodar_decisao", lambda avisar: ordem.append("decisão"))
    monkeypatch.setattr(atualizar.avisos, "enviar", lambda texto, *_: avisos.append(texto))
    monkeypatch.setattr(mercado, "CAMINHO_PADRAO", tmp_path / "longo_prazo.db")
    monkeypatch.setattr(atualizar.cotahist, "atualizar_fiis", lambda: ordem.append("fiis") or fiis())

    monkeypatch.setattr(atualizar.cotahist, "atualizar_especial", lambda: ordem.append("resto da lista") or
                        {"dias_baixados": [], "faltam": 0})

    class Segunda(atualizar.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 7)
    monkeypatch.setattr(atualizar, "date", Segunda)
    codigo = atualizar.main()
    con = mercado.conectar()
    fontes = {n: dict(f) for n, f in mercado.fontes(con).items()}
    con.close()
    return codigo, avisos, fontes, ordem


def test_fiis_vem_depois_de_tudo_e_anotam_a_data(monkeypatch, tmp_path):
    codigo, _, fontes, ordem = _rodar_main(monkeypatch, tmp_path, lambda: _fiis("2026-12-07", ["2026-12-07"]))
    assert codigo == 0 and ordem == ["robô", "decisão", "fiis"]
    assert fontes["FIIs (preços)"]["dados_ate"] == "2026-12-07"


def test_falha_nos_fiis_nao_muda_a_coleta_do_robo(monkeypatch, tmp_path):
    def falha():
        raise RuntimeError("arquivo quebrado")
    codigo, avisos, fontes, ordem = _rodar_main(monkeypatch, tmp_path, falha)
    assert codigo == 0 and "decisão" in ordem
    assert len(avisos) == 1 and avisos[0].startswith("✅")
    assert fontes["FIIs (preços)"]["falhas_seguidas"] == 1


@pytest.mark.parametrize("resultado", [
    _fiis("2026-12-04", sem_arquivo=["2026-12-07"]),                            # nenhum arquivo achado
    _fiis(None),
    _fiis("2026-11-27"),                                                        # 6 pregões atrás
    _fiis("2026-11-27", ["2026-11-27"], ["2026-12-07"]),
])
def test_fiis_sem_dado_novo_contam_como_falha_da_fonte(monkeypatch, tmp_path, resultado):
    codigo, _, fontes, _ = _rodar_main(monkeypatch, tmp_path, lambda: resultado)
    fonte = fontes["FIIs (preços)"]
    assert codigo == 0 and fonte["falhas_seguidas"] == 1 and fonte["ultima_ok"] is None


@pytest.mark.parametrize("resultado", [
    _fiis("2026-12-04"),                                                        # nada a buscar (sábado)
    _fiis("2026-12-04", ["2026-12-04"], ["2026-12-07"]),
    _fiis("2026-11-30"),                                                        # 5 pregões atrás
])
def test_fiis_em_dia_nao_contam_como_falha(monkeypatch, tmp_path, resultado):
    fontes = _rodar_main(monkeypatch, tmp_path, lambda: resultado)[2]
    assert fontes["FIIs (preços)"]["falhas_seguidas"] == 0


def test_resto_da_lista_separada_so_depois_da_decisao(monkeypatch, tmp_path):
    ok = lambda: _fiis("2026-12-07", ["2026-12-07"])                                       # noqa: E731
    ordem = _rodar_main(monkeypatch, tmp_path, ok, {"dias_baixados": [], "faltam": 30})[3]
    assert ordem == ["robô", "decisão", "resto da lista", "fiis"]
    assert "resto da lista" not in _rodar_main(monkeypatch, tmp_path, ok, {"dias_baixados": [], "faltam": 0})[3]


def test_erro_na_lista_separada_aparece_no_resumo():
    texto = atualizar.montar_resumo({"Preços ajustados": {"ativos": 1, "status": {}, "erro_lista": "OSError: disco"}}, {})
    assert texto.startswith("⚠️") and "lista separada" in texto and "disco" in texto


def test_fiis_sem_arquivo_em_dia_sem_bolsa_nao_e_falha(monkeypatch):
    class Hoje(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 26)
    monkeypatch.setattr(atualizar, "date", Hoje)
    r = {"ultima_data": "2026-12-23", "dias_baixados": [], "dias_sem_arquivo": ["2026-12-24", "2026-12-25"]}
    assert atualizar._conferir_fiis(r) == "2026-12-23"
    with pytest.raises(RuntimeError, match="nenhum dos 1 "):        # 23/12 teve bolsa: aí a falta é falha
        atualizar._conferir_fiis({**r, "ultima_data": "2026-12-22", "dias_sem_arquivo": ["2026-12-23", "2026-12-24"]})
