"""Ciclo do mês: quando perguntar, lembrar, assumir e mandar o relatório; o relatório e as decisões. Dados inventados."""

import json
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest

from cerebro.investimentos import banco as inv, cotacoes
from cerebro.longo_prazo import ciclo, mercado, objetivo
from cerebro.longo_prazo.objetivo import Objetivo
from comum import avisos, pessoal_db
from comum.estado import FUSO
from tests.test_busca import selo

JANEIRO = Objetivo("2027-01", None, "ambos", None, None, None, 50000)


def item(situacao="reprovou", nome="Preço", valor="R$ 35,00", limite="abaixo de R$ 30,00"):
    return {"chave": "preco", "nome": nome, "valor": valor, "limite": limite, "situacao": situacao, "essencial": True,
            "porque": ""}


SELOS = [selo("TAEE11", setor="Energia Elétrica", preco=35.10, data_preco="2027-01-19"),
         selo("BBAS3", tipo="financeira", setor="Bancos", preco=25.0, dy=0.09),
         selo("FUNA11", tipo="fii", setor=None, preco=98.0, dy=0.11),
         selo("CARA3", "quase", 0.7, setor="Comércio", itens=[item()])]


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    c = pessoal_db.conectar()
    inv.criar_tabelas(c)
    ciclo.criar_tabelas(c)
    yield c
    c.close()


@pytest.fixture
def con_m(tmp_path, monkeypatch):
    monkeypatch.setattr(mercado, "CAMINHO_PADRAO", tmp_path / "m.db")
    c = mercado.conectar()
    yield c
    c.close()


@pytest.fixture
def selos(monkeypatch):
    lista = list(SELOS)
    monkeypatch.setattr(ciclo, "_rotina", lambda: SimpleNamespace(
        selos_do_dia=lambda con, da_carteira=frozenset(): list(lista), selos_de=lambda con, dias_atras: []))
    return lista


class Telegram:
    """Guarda o que foi mandado; `fora` = o Telegram não aceita (tudo, ou só 'pdf' ou 'texto')."""

    def __init__(self):
        self.textos, self.botoes, self.pdfs, self.fora = [], [], [], None

    def __call__(self, texto, arquivo=None, botoes=None):
        if self.fora in ("tudo", "pdf" if arquivo else "texto"):
            return False
        if arquivo:
            self.pdfs.append((arquivo.name, arquivo.read_bytes()))
        else:
            self.textos.append(texto)
            self.botoes.append(botoes)
        return True


@pytest.fixture
def tel():
    return Telegram()


def quando(texto):
    return datetime.fromisoformat(texto).replace(tzinfo=FUSO)


def faz(con, texto):
    m = quando(texto)
    return ciclo.o_que_fazer(m.date(), m.time(), con)


def ligar(con, texto="2026-12-23T22:00"):
    ciclo.anotar(con, "", "ligado", quando(texto))


def pedir(con, o, texto):
    """O pedido `o` guardado no momento `texto`."""
    objetivo.gravar(con, o)
    with con:
        con.execute("UPDATE lp_objetivos SET criado_em = ? WHERE id = (SELECT MAX(id) FROM lp_objetivos)",
                    (quando(texto).isoformat(),))


# ---------- calendário ----------

def test_primeiro_dia_util_janeiro_2027_e_dia_4():
    assert ciclo.primeiro_dia_util("2027-01") == date(2027, 1, 4)


def test_dia_20_domingo_vai_para_segunda():
    assert date(2027, 6, 20).weekday() == 6
    assert ciclo.dia_do_relatorio("2027-06") == date(2027, 6, 21)
    assert ciclo.dia_do_relatorio("2027-01") == date(2027, 1, 20)


# ---------- o que fazer ----------

def test_pergunta_no_primeiro_dia_util_das_9_as_20(con):
    ligar(con)
    assert faz(con, "2027-01-04T08:59") is None
    assert faz(con, "2027-01-04T09:00") == "perguntar"
    assert faz(con, "2027-01-04T20:00") == "perguntar"
    assert faz(con, "2027-01-04T21:00") is None
    assert faz(con, "2027-01-02T10:00") is None         # sábado


def test_quem_ja_pediu_nao_recebe_pergunta(con):
    ligar(con)
    objetivo.gravar(con, JANEIRO)
    assert faz(con, "2027-01-04T09:00") is None


def test_lembra_dois_dias_uteis_e_depois_assume(con, con_m, selos, tel):
    ligar(con)
    feitos = []
    for dia in range(4, 13):
        for hora in (9, 10, 19):
            m = quando(f"2027-01-{dia:02d}T{hora:02d}:00")
            acao = ciclo.o_que_fazer(m.date(), m.time(), con)
            if acao:
                feitos.append((dia, hora, acao))
            assert ciclo.rodar(con, con_m, m, tel) == 0
    assert feitos == [(4, 9, "perguntar"), (5, 9, "lembrar"), (6, 9, "lembrar"), (7, 9, "assumir")]
    assert objetivo.atual(con, "2027-01").origem == "padrao"
    assert "/objetivo" in tel.textos[-1] and "sem filtros" in tel.textos[-1]


def test_assumir_repete_o_pedido_do_mes_anterior(con, con_m, selos, tel):
    objetivo.gravar(con, replace(JANEIRO, mes="2026-12", dy_min=0.08, valor=70000))
    ciclo.anotar(con, "2027-01", "pergunta", quando("2027-01-04T09:00"))
    ciclo.rodar(con, con_m, quando("2027-01-07T09:00"), tel)
    o = objetivo.atual(con, "2027-01")
    assert (o.dy_min, o.valor, o.origem) == (0.08, 70000, "repetido")
    assert "8% ao ano" in tel.textos[-1] and "R$ 700,00" in tel.textos[-1]


def test_servidor_desligado_no_dia_pergunta_no_seguinte(con):
    ligar(con)
    assert faz(con, "2027-01-05T09:00") == "perguntar"
    ciclo.anotar(con, "2027-01", "pergunta", quando("2027-01-05T09:00"))
    assert faz(con, "2027-01-05T10:00") is None
    assert faz(con, "2027-01-06T09:00") == "lembrar"    # os dois dias contam da pergunta


def test_primeiro_mes_de_todos_nao_pergunta_atrasado_nem_manda_relatorio(con, con_m, selos, tel):
    m = quando("2026-12-23T20:00")
    while m.date() < date(2027, 1, 4):
        assert ciclo.rodar(con, con_m, m, tel) == 0
        m += timedelta(hours=1)
    assert tel.textos == tel.pdfs == [] and objetivo.historico(con) == []
    ciclo.rodar(con, con_m, quando("2027-01-04T09:00"), tel)
    assert len(tel.textos) == 1


def test_objetivo_feito_a_mao_no_primeiro_mes_vale(con):
    ligar(con)
    dezembro = replace(JANEIRO, mes="2026-12")
    pedir(con, dezembro, "2026-12-28T10:00")
    assert faz(con, "2026-12-28T18:00") is None
    assert faz(con, "2026-12-28T19:00") == "relatorio"


def test_objetivo_feito_depois_das_19h_sai_as_19h_do_dia_util_seguinte(con):
    ligar(con)
    pedir(con, replace(JANEIRO, mes="2026-12"), "2026-12-28T19:30")
    assert faz(con, "2026-12-28T20:00") is None and faz(con, "2026-12-29T09:00") is None
    assert faz(con, "2026-12-29T19:00") == "relatorio"


def test_relatorio_que_passa_para_o_mes_seguinte_e_do_mes_pedido(con, con_m, selos, tel):
    ligar(con)
    pedir(con, replace(JANEIRO, mes="2026-12"), "2026-12-30T21:00")     # dia 31 não é dia útil da bolsa
    ciclo.rodar(con, con_m, quando("2027-01-04T19:00"), tel)
    assert "dezembro" in tel.textos[0] and ciclo.ler_relatorio(con, "2026-12")
    assert "janeiro" in tel.textos[1]                                   # e a pergunta do mês novo


def test_primeiro_mes_com_pedido_antes_do_dia_20_manda_no_dia_20(con):
    ligar(con, "2027-02-10T10:00")
    pedir(con, replace(JANEIRO, mes="2027-02"), "2027-02-11T10:00")
    assert faz(con, "2027-02-19T19:00") is None
    assert faz(con, "2027-02-22T19:00") == "relatorio"                  # dia 20 é sábado


def test_mudar_o_pedido_depois_do_relatorio_nao_manda_outro(con):
    ligar(con)
    ciclo.anotar(con, "2027-01", "relatorio", quando("2027-01-20T19:00"))
    pedir(con, JANEIRO, "2027-01-21T10:00")
    assert faz(con, "2027-01-21T19:00") is None


# ---------- envio ----------

def test_nao_pergunta_nem_envia_duas_vezes(con, con_m, selos, tel):
    ligar(con)
    for _ in range(3):
        ciclo.rodar(con, con_m, quando("2027-01-04T09:00"), tel)
    assert len(tel.textos) == 1 and tel.botoes[0]
    objetivo.gravar(con, JANEIRO)
    for hora in (19, 19, 20):
        ciclo.rodar(con, con_m, quando(f"2027-01-20T{hora}:00"), tel)
    assert len(tel.textos) == 2 and len(tel.pdfs) == 1


def test_so_anota_depois_que_o_telegram_aceita(con, con_m, selos, tel):
    ligar(con)
    tel.fora = "tudo"
    assert ciclo.rodar(con, con_m, quando("2027-01-04T09:00"), tel) == 1
    tel.fora = None
    assert ciclo.rodar(con, con_m, quando("2027-01-04T10:00"), tel) == 0
    assert len(tel.textos) == 1


def test_relatorio_tenta_por_5_dias(con):
    ligar(con)
    objetivo.gravar(con, JANEIRO)
    assert faz(con, "2027-01-20T18:00") is None
    for dia in ("2027-01-20T19:00", "2027-01-21T09:00", "2027-01-25T20:00"):
        assert faz(con, dia) == "relatorio", dia
    assert faz(con, "2027-01-26T09:00") is None


def test_pdf_que_falha_nao_segura_o_texto(con, con_m, selos, tel, monkeypatch):
    objetivo.gravar(con, JANEIRO)
    ligar(con)
    tel.fora = "pdf"
    assert ciclo.rodar(con, con_m, quando("2027-01-20T19:00"), tel) == 0
    assert "PDF não" in tel.textos[0]
    # e se nem dá para montar o PDF
    from cerebro.relatorios import longo_prazo_pdf
    monkeypatch.setattr(longo_prazo_pdf, "gerar", lambda rel: 1 / 0)
    with con:
        con.execute("DELETE FROM lp_ciclo WHERE evento = 'relatorio'")
    tel.fora = None
    assert ciclo.rodar(con, con_m, quando("2027-01-20T20:00"), tel) == 0
    assert "PDF não" in tel.textos[1] and tel.pdfs == []


def test_texto_que_falha_nao_repete_o_pdf(con, con_m, selos, tel):
    objetivo.gravar(con, JANEIRO)
    ligar(con)
    tel.fora = "texto"
    assert ciclo.rodar(con, con_m, quando("2027-01-20T19:00"), tel) == 1
    guardado = ciclo.ler_relatorio(con, "2027-01")
    selos.clear()                                       # os dados mudaram: o texto ainda é o do PDF já enviado
    tel.fora = None
    assert ciclo.rodar(con, con_m, quando("2027-01-20T20:00"), tel) == 0
    assert len(tel.pdfs) == 1 and len(tel.textos) == 1 and "PDF não" not in tel.textos[0]
    assert ciclo.ler_relatorio(con, "2027-01") == guardado and "TAEE11" in tel.textos[0]


def test_erro_ao_montar_avisa_uma_vez_e_tenta_de_novo(con, con_m, tel, monkeypatch):
    objetivo.gravar(con, JANEIRO)
    ligar(con)
    monkeypatch.setattr(ciclo, "_rotina", lambda: 1 / 0)
    for hora in (19, 20):
        assert ciclo.rodar(con, con_m, quando(f"2027-01-20T{hora}:00"), tel) == 1
    assert len(tel.textos) == 1 and "Não consegui montar" in tel.textos[0]
    assert faz(con, "2027-01-21T09:00") == "relatorio"


# ---------- relatório ----------

def _relatorio(con, con_m, o=JANEIRO, hoje=date(2027, 1, 20)):
    objetivo.gravar(con, o)
    rel = ciclo.montar_relatorio(con, con_m, hoje)
    assert json.loads(json.dumps(rel)) == rel           # o que se guarda é igual ao que se mostra
    texto = ciclo.texto_telegram(rel)
    assert len(texto) <= 4000
    assert ciclo.AVISO_FIXO in texto
    assert "venda" not in texto.lower() and "vender" not in texto.lower()
    return rel, texto


def test_relatorio_completo(con, con_m, selos):
    rel, texto = _relatorio(con, con_m)
    assert [s["ticker"] for s in rel["lista"]] == ["FUNA11", "BBAS3", "TAEE11", "CARA3"]
    assert rel["papeis"] == ["FUNA11", "BBAS3", "TAEE11", "CARA3"]      # a rotina da noite acompanha estes
    assert 1 <= len(rel["compras"]) <= 3 and rel["espere"] is None
    taee = next(c for c in rel["compras"] if c["ticker"] == "TAEE11")
    assert taee["data_preco"] == "2027-01-19"
    assert next(c for c in rel["compras"] if c["ticker"] == "BBAS3")["data_preco"] == "2026-12-18"  # sem ela, a do selo
    assert "R$ 35,10" in texto and "19/01/2027" in texto and f"{taee['cotas']} " in texto
    assert "Preço: R$ 35,00 (abaixo de R$ 30,00)" in texto          # por que CARA3 não é verde
    assert "0,8% ao mês" in texto and "8% a 15%" in texto           # as metas
    assert "Nenhuma ação" in texto                                  # análise da carteira vazia
    assert "/compra" in texto and "não compra" in texto


def test_relatorio_mostra_dez_e_diz_quantas_mais(con, con_m, selos):
    selos.extend(selo(f"EMP{chr(65 + n)}3") for n in range(20))
    rel, texto = _relatorio(con, con_m)
    assert len(rel["lista"]) == 10 and rel["total"] == 24 and "e mais 14" in texto


def test_relatorio_com_fonte_fora_mostra_data(con, con_m, selos):
    mercado.fonte_ok(con_m, "Preços guardados", "2027-01-15")
    for dia in (18, 19):
        mercado.fonte_falhou(con_m, "Preços guardados", "sem rede", date(2027, 1, dia))
    mercado.fonte_falhou(con_m, "CVM (balanços)", "sem rede", date(2027, 1, 19))
    rel, texto = _relatorio(con, con_m)
    assert "Preços guardados: 15/01/2027 (fora do ar há 2 dias)" in texto
    assert "CVM (balanços): sem dados (fora do ar há 1 dia)" in texto
    assert rel["compras"]


def test_relatorio_mostra_o_que_nao_deu_para_medir(con, con_m, selos):
    inv.registrar_operacao(con, "2026-12-01", "XPTO3", "compra", 10, 1000)
    rel, texto = _relatorio(con, con_m)
    assert rel["analise"]["faltam"] and "XPTO3" in texto


def test_selos_da_carteira_e_comparacao_com_30_dias_atras(con, con_m, selos, monkeypatch):
    pedidos = []

    def selos_de(_, dias_atras):
        pedidos.append(dias_atras)
        return [selo("CARA3")]

    def selos_do_dia(_, da_carteira):
        pedidos.append(da_carteira)
        return SELOS
    monkeypatch.setattr(ciclo, "_rotina", lambda: SimpleNamespace(selos_do_dia=selos_do_dia, selos_de=selos_de))
    inv.registrar_operacao(con, "2026-12-01", "CDB BANCO BOM", "compra", 1, 1000, tipo="Renda fixa")
    inv.registrar_operacao(con, "2026-12-01", "CARA3", "compra", 10, 1000)
    cotacoes.definir_manual(con, "CARA3", 1000, "2027-01-19")
    rel, texto = _relatorio(con, con_m)
    assert pedidos == [{"CARA3"}, 30] and "CARA3: de Aprovada para Quase lá" in texto


def test_relatorio_espere(con, con_m, selos):
    selos[:] = [selo("CARA3", "quase", 0.7)]
    rel, texto = _relatorio(con, con_m)
    assert rel["compras"] == [] and "espere" in texto and "selo Aprovada" in rel["espere"]
    assert ciclo.botoes_decisao(rel) == []


@pytest.mark.parametrize("lista,valor,trecho", [
    ([selo("CARO3", preco=900.0)], 50000, "não paga nem 1 cota"),
    ([selo("NADA3", setor=None)], 50000, "limite"),
    ([selo("AAAA3")], 0, "R$ 0,00"),
    ([], 50000, "avaliação"),
])
def test_espere_diz_por_que(con, con_m, selos, lista, valor, trecho):
    selos[:] = lista
    rel, texto = _relatorio(con, con_m, replace(JANEIRO, valor=valor))
    assert rel["compras"] == [] and trecho in rel["espere"] and "espere" in texto


def test_ninguem_passa_mostra_os_5_mais_proximos_e_o_que_faltou(con, con_m, selos):
    selos.extend(selo(f"EMP{chr(65 + n)}3") for n in range(6))
    rel, texto = _relatorio(con, con_m, replace(JANEIRO, tipo="acoes", pl_max=2.0))
    assert rel["lista"] == [] and len(rel["proximos"]) == 5
    assert rel["papeis"] == [s["ticker"] for s in rel["proximos"]]
    assert "P/L está em 8; você pediu no máximo 2" in texto and "espere" in texto


def test_mes_sem_resposta_diz_de_onde_veio_o_pedido(con, con_m, selos):
    objetivo.gravar(con, replace(JANEIRO, mes="2026-12"))
    texto = ciclo.texto_telegram(ciclo.montar_relatorio(con, con_m, date(2027, 1, 20)))
    assert "repeti" in texto.lower()


def test_texto_da_ia_so_aparece_quando_existe_e_com_o_nome(con, con_m, selos):
    rel, texto = _relatorio(con, con_m)
    assert "IA" not in texto.split()
    com = {**rel, "textos_ia": {"TAEE11": "Transmite energia.", "carteira": "Carteira concentrada."}}
    texto = ciclo.texto_telegram(com)
    assert "Transmite energia." in texto and "Carteira concentrada." in texto and "escrito por IA" in texto


def test_mensagem_cabe_mesmo_no_pior_caso(con, con_m, selos):
    ruins = [item(nome=f"Item de nome comprido {n}", valor="valor muito comprido " * 5, limite="limite " * 10)
             for n in range(7)]
    selos.extend(selo(f"EMP{chr(65 + n)}3", itens=ruins) for n in range(20))
    rel, _ = _relatorio(con, con_m)
    longo = "palavra " * 400
    rel["analise"]["falta"] = [{"titulo": longo, "texto": longo, "numeros": {}}] * 5
    rel["analise"]["estrategia"] = rel["analise"]["faltam"] = [longo] * 9
    rel["compras"] = [{**c, "motivo": longo} for c in rel["compras"]]
    rel["textos_ia"] = {"carteira": longo, **{s["ticker"]: longo for s in rel["lista"]}}
    texto = ciclo.texto_telegram(rel)
    assert len(texto) <= 4000 and texto.endswith(ciclo.AVISO_FIXO)
    assert all(c["ticker"] in texto for c in rel["compras"])


def test_link_do_site_so_com_endereco(con, con_m, selos, monkeypatch):
    monkeypatch.delenv("PAINEL_DOMINIO", raising=False)
    rel, texto = _relatorio(con, con_m)
    assert "http" not in texto
    monkeypatch.setenv("PAINEL_DOMINIO", "exemplo.duckdns.org")
    assert "https://exemplo.duckdns.org/longo-prazo/relatorio/2027-01" in ciclo.texto_telegram(rel)


# ---------- decisões ----------

def test_comprar_nao_lanca_operacao(con, con_m, selos):
    rel, _ = _relatorio(con, con_m)
    ciclo.guardar_relatorio(con, rel)
    c = rel["compras"][0]
    texto = ciclo.decidir(con, "2027-01", c["ticker"], "comprar")
    preco = f"{c['preco']:.2f}".replace(".", ",")
    assert f"/compra {c['ticker']} {c['cotas']} {preco}" in texto and "não comprei nada" in texto
    assert con.execute("SELECT COUNT(*) FROM inv_operacoes").fetchone()[0] == 0
    assert ciclo.decisoes(con, "2027-01") == {c["ticker"]: "comprar"}


def test_decisao_repetida_trocada_e_de_relatorio_velho(con, con_m, selos):
    rel, _ = _relatorio(con, con_m)
    ciclo.guardar_relatorio(con, rel)
    t = rel["compras"][0]["ticker"]
    ciclo.decidir(con, "2027-01", t, "comprar")
    assert "já estava" in ciclo.decidir(con, "2027-01", t, "comprar")
    ciclo.decidir(con, "2027-01", t, "agora_nao")
    assert ciclo.decisoes(con, "2027-01") == {t: "agora_nao"}
    for ticker, decisao in (("OUTR3", "comprar"), (t, "vender")):
        with pytest.raises(ValueError):
            ciclo.decidir(con, "2027-01", ticker, decisao)
    ciclo.guardar_relatorio(con, {**rel, "mes": "2027-02"})
    assert "mais novo" in ciclo.decidir(con, "2027-01", t, "comprar")
    assert "não existe" in ciclo.decidir(con, "2026-11", t, "comprar")
    assert ciclo.decisoes(con, "2027-01") == {t: "agora_nao"} and ciclo.decisoes(con, "2027-02") == {}


# ---------- Telegram e agenda ----------

def test_aviso_com_botoes(monkeypatch):
    mandado = {}

    def post(url, data, timeout):
        mandado.update(data)
        return SimpleNamespace(raise_for_status=lambda: None)
    monkeypatch.setattr(avisos, "_credenciais", lambda: ("123:INVENTADO", "1"))
    monkeypatch.setattr(avisos.requests, "post", post)
    assert avisos.enviar("oi", botoes=[[("Sim", "a|1")]])
    assert json.loads(mandado["reply_markup"]) == {"inline_keyboard": [[{"text": "Sim", "callback_data": "a|1"}]]}
    mandado.clear()
    assert avisos.enviar("oi") and "reply_markup" not in mandado


def test_agenda_instalada_e_ativada():
    from pathlib import Path
    deploy = Path(__file__).parents[1] / "deploy"
    agenda = (deploy / "robo-ciclo-mes.timer").read_text(encoding="utf-8")
    assert "OnCalendar=Mon..Fri *-*-* 09..20:00:00" in agenda
    assert "-m cerebro.longo_prazo.ciclo" in (deploy / "robo-ciclo-mes.service").read_text(encoding="utf-8")
    atualizar = (deploy / "atualizar.sh").read_text(encoding="utf-8")
    assert "instalar robo-ciclo-mes.service" in atualizar and "instalar robo-ciclo-mes.timer" in atualizar
    assert "enable --now robo-ciclo-mes.timer" in atualizar


def test_hora_do_dia_e_time(con):
    ligar(con)
    assert ciclo.o_que_fazer(date(2027, 1, 4), time(9), con) == "perguntar"
