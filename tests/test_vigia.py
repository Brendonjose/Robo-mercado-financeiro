"""Vigia do longo prazo: rotina da noite que parou, limites e banco estragados. Dados inventados."""

import shutil
from datetime import date

import pytest

from cerebro.longo_prazo import ciclo, mercado, rotina, selo, vigia
from comum import config
from tests.conftest import DADOS
from tests.test_ciclo import con, con_m, quando, tel  # noqa: F401  (fixtures)


def limites_em(monkeypatch, pasta, trocar=lambda texto: texto):
    """Uma cópia do arquivo dos limites só deste teste."""
    pasta = pasta / "config_do_teste"
    pasta.mkdir(exist_ok=True)
    shutil.copy(DADOS / "longo_prazo.yaml", pasta)
    arquivo = pasta / "longo_prazo.yaml"
    arquivo.write_text(trocar(arquivo.read_text(encoding="utf-8")), encoding="utf-8")
    for modulo in (config, selo):
        monkeypatch.setattr(modulo, "PASTA_CONFIG", pasta)


def estragar(monkeypatch, pasta, arquivo):
    if arquivo.endswith(".yaml"):
        limites_em(monkeypatch, pasta, lambda t: t.replace("roe_min: 0.12", "roe_min: [0,12"))
    else:
        (pasta / "estragado.db").write_bytes(b"isto nao e um banco" * 500)
        monkeypatch.setattr(mercado, "CAMINHO_PADRAO", pasta / "estragado.db")


def passar(con, tel, *momentos):  # noqa: F811
    """O ciclo nestas horas; devolve quantos avisos saíram em cada uma."""
    saiu = []
    for m in momentos:
        antes = len(tel.textos)
        vigia.vigiar(con, quando(m), tel)
        saiu.append(len(tel.textos) - antes)
    return saiu


def test_rotina_que_nunca_termina_avisa_no_4o_dia_e_uma_vez_so(con, con_m, tel):  # noqa: F811
    assert passar(con, tel, "2027-01-04T09:00", "2027-01-05T09:00", "2027-01-06T20:00", "2027-01-07T09:00", "2027-01-07T10:00",
                  "2027-01-08T09:00") == [0, 0, 0, 1, 0, 0]
    assert "não termina há 3 dias úteis" in tel.textos[0] and "guia 15" in tel.textos[0]


def test_rotina_que_parou_avisa_e_de_novo_so_se_voltar_e_parar(con, con_m, tel):  # noqa: F811
    passar(con, tel, "2027-01-04T09:00")
    vigia.completou(con, date(2027, 1, 4))
    dias = [f"2027-01-{d:02d}T09:00" for d in (5, 6, 7, 8, 11)]
    assert passar(con, tel, *dias) == [0, 0, 0, 1, 0] and "desde 04/01/2027" in tel.textos[0]
    vigia.completou(con, date(2027, 1, 11))
    assert passar(con, tel, *(f"2027-01-{d:02d}T09:00" for d in (12, 13, 14, 15, 18))) == [0, 0, 0, 1, 0]


@pytest.mark.parametrize("ultima, passos", [
    ("2027-02-05", ("2027-02-05T09:00", "2027-02-10T09:00", "2027-02-10T20:00")),          # Carnaval
    ("2026-12-30", ("2026-12-30T09:00", "2027-01-04T09:00", "2027-01-04T20:00"))])          # fim de ano
def test_feriado_nao_conta(con, con_m, tel, ultima, passos):  # noqa: F811
    passar(con, tel, passos[0])
    vigia.completou(con, date.fromisoformat(ultima))
    assert passar(con, tel, *passos[1:]) == [0, 0]


def test_servidor_que_ficou_desligado_nao_leva_bronca(con, con_m, tel):  # noqa: F811
    passar(con, tel, "2027-01-15T09:00")
    vigia.completou(con, date(2027, 1, 15))
    assert passar(con, tel, "2027-01-26T11:00", "2027-01-27T09:00", "2027-01-28T09:00", "2027-01-29T09:00") == [0, 0, 0, 1]


def test_fora_do_horario_fica_quieto_e_o_que_o_telegram_recusa_e_tentado_de_novo(con, con_m, tel, tmp_path, monkeypatch):  # noqa: F811
    estragar(monkeypatch, tmp_path, "x.yaml")
    assert passar(con, tel, "2027-01-01T09:00", "2027-01-02T09:00", "2027-01-04T08:00") == [0, 0, 0]
    tel.fora = "tudo"
    assert passar(con, tel, "2027-01-04T09:00") == [0]
    tel.fora = None
    assert passar(con, tel, "2027-01-04T10:00", "2027-01-04T11:00") == [1, 0]


@pytest.mark.parametrize("arquivo", [vigia.LIMITES, vigia.BANCO])
def test_arquivo_estragado_avisa_uma_vez_e_nao_soma_o_da_rotina(con, con_m, tel, tmp_path, monkeypatch, arquivo):  # noqa: F811
    passar(con, tel, "2027-01-04T09:00")
    vigia.completou(con, date(2027, 1, 4))
    with pytest.MonkeyPatch.context() as mp:
        estragar(mp, tmp_path, arquivo)
        assert passar(con, tel, *(f"2027-01-{d:02d}T09:00" for d in (5, 6, 7, 8, 11, 12))) == [1, 0, 0, 0, 0, 0]
        assert arquivo in tel.textos[0] and "guia 15" in tel.textos[0] and str(tmp_path) not in tel.textos[0]
    # consertado: a rotina só roda à noite, então nada de "parada há dias" até lá; depois volta a valer
    assert passar(con, tel, "2027-01-13T09:00", "2027-01-14T09:00", "2027-01-15T09:00", "2027-01-18T09:00") == [0, 0, 0, 1]
    estragar(monkeypatch, tmp_path, arquivo)
    assert passar(con, tel, "2027-01-19T09:00") == [1]


def test_o_ciclo_vigia_e_nao_tenta_o_resto_com_os_limites_errados(con, con_m, tel, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ciclo, "configurar_logs", lambda *_: None)
    monkeypatch.setattr(ciclo, "carregar_env", lambda: None)
    monkeypatch.setattr(ciclo.avisos, "enviar", tel)
    monkeypatch.setattr(ciclo, "rodar", lambda *a: pytest.fail("não era para rodar"))
    monkeypatch.setattr(vigia, "tem_pregao", lambda dia: True)
    monkeypatch.setattr(vigia, "ABRE", 0)
    monkeypatch.setattr(vigia, "FECHA", 23)
    limites_em(monkeypatch, tmp_path, lambda t: t.replace("roe_min: 0.12", "roe_min: doze"))
    assert ciclo.main() == 1 and len(tel.textos) == 1 and "roe_min precisa ser um número" in tel.textos[0]


def test_defeito_no_vigia_nao_segura_o_ciclo(con, con_m, tel, monkeypatch):  # noqa: F811
    def quebra(*a):
        raise RuntimeError
    monkeypatch.setattr(ciclo, "configurar_logs", lambda *_: None)
    monkeypatch.setattr(ciclo, "carregar_env", lambda: None)
    monkeypatch.setattr(vigia, "vigiar", quebra)
    monkeypatch.setattr(ciclo, "rodar", lambda *a: 0)
    assert ciclo.main() == 0


def test_a_rotina_para_cedo_com_os_limites_errados(con, con_m, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rotina, "configurar_logs", lambda *_: None)
    monkeypatch.setattr(rotina, "carregar_env", lambda: None)
    monkeypatch.setattr(rotina, "rodar", lambda *a, **k: pytest.fail("não era para rodar"))
    estragar(monkeypatch, tmp_path, vigia.LIMITES)
    assert rotina.main() == 1


def test_banco_ocupado_nao_e_banco_estragado(con_m, monkeypatch):  # noqa: F811
    def ocupado(*a):
        raise mercado.sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(mercado, "conectar", ocupado)
    assert vigia.problema() is None


@pytest.mark.parametrize("dias, serve", [(6, True), (7, True), (5, False), ("sete", False), (7.5, False)])
def test_dias_dados_max_no_arquivo(tmp_path, monkeypatch, dias, serve):
    limites_em(monkeypatch, tmp_path, lambda t: t.replace("dias_dados_max: 7", f"dias_dados_max: {dias}"))
    assert (vigia.config_ruim() is None) is serve
