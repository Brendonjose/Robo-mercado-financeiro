"""Ciclo do mês: quando perguntar, lembrar, assumir e mandar o relatório; o relatório e as decisões. Dados inventados."""

import json
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest

from cerebro.investimentos import banco as inv, cotacoes
from cerebro.longo_prazo import ciclo, mercado, objetivo, rotina, textos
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
    monkeypatch.setattr(rotina, "selos_do_dia", lambda con, da_carteira=(): list(lista))
    monkeypatch.setattr(rotina, "selos_de", lambda con, dias_atras, hoje=None: [])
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
    for evento in ("pdf", "relatorio"):
        ciclo.anotar(con, "2027-01", evento, quando("2027-01-20T19:00"))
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


def test_relatorio_atrasado_sai_ate_o_ultimo_dia_util_do_mes(con, con_m, selos, tel):
    ligar(con)
    objetivo.gravar(con, JANEIRO)
    assert faz(con, "2027-01-20T18:00") is None
    for dia in ("2027-01-20T19:00", "2027-01-21T09:00", "2027-01-29T20:00"):
        assert faz(con, dia) == "relatorio", dia
    ciclo.rodar(con, con_m, quando("2027-01-29T09:00"), tel)
    assert "atrasado" in tel.textos[0] and "20/01" in tel.textos[0]


def test_relatorio_no_dia_nao_diz_que_esta_atrasado(con, con_m, selos, tel):
    ligar(con)
    objetivo.gravar(con, JANEIRO)
    ciclo.rodar(con, con_m, quando("2027-01-20T20:00"), tel)
    assert "atrasado" not in tel.textos[0]


def test_mes_que_passou_sem_relatorio_e_dito_uma_vez(con, con_m, selos, tel):
    ligar(con)
    objetivo.gravar(con, JANEIRO)
    for hora in (9, 10):
        ciclo.rodar(con, con_m, quando(f"2027-02-01T{hora:02d}:00"), tel)
    assert len(tel.textos) == 2 and tel.pdfs == []
    assert "janeiro" in tel.textos[0] and "não foi enviado" in tel.textos[0] and "\n" not in tel.textos[0]
    assert "fevereiro" in tel.textos[1]


def test_relatorio_do_mes_passado_que_falha_nao_segura_a_pergunta(con, con_m, selos, tel, monkeypatch):
    ligar(con)
    pedir(con, replace(JANEIRO, mes="2026-12"), "2026-12-30T21:00")
    monkeypatch.setattr(ciclo, "montar_relatorio", lambda *_: 1 / 0)
    assert ciclo.rodar(con, con_m, quando("2027-01-04T19:00"), tel) == 1
    assert "Não consegui montar" in tel.textos[0] and "janeiro" in tel.textos[1]
    ciclo.rodar(con, con_m, quando("2027-01-05T09:00"), tel)
    assert len(tel.textos) == 3 and "Ainda não tenho" in tel.textos[2]


def test_acao_que_quebra_nao_segura_as_outras(con, con_m, selos, tel, monkeypatch):
    ligar(con)
    pedir(con, replace(JANEIRO, mes="2026-12"), "2026-12-30T21:00")
    monkeypatch.setitem(ciclo.ACOES, "relatorio", lambda *_: 1 / 0)
    assert ciclo.rodar(con, con_m, quando("2027-01-04T19:00"), tel) == 1
    assert len(tel.textos) == 1 and "janeiro" in tel.textos[0]


def test_assumir_nao_passa_por_cima_de_quem_confirmou_na_hora(con, con_m, selos, tel):
    ligar(con)
    ciclo.anotar(con, "2027-01", "pergunta", quando("2027-01-04T09:00"))
    dele = replace(JANEIRO, dy_min=0.09)

    def enviar(texto, arquivo=None, botoes=None):
        objetivo.gravar(con, dele)                      # ele confirma enquanto a mensagem sai
        return True
    ciclo.rodar(con, con_m, quando("2027-01-07T09:00"), enviar)
    assert objetivo.historico(con) == [dele]


def test_pdf_que_falha_nao_segura_o_texto(con, con_m, selos, tel, monkeypatch):
    objetivo.gravar(con, JANEIRO)
    ligar(con)
    tel.fora = "pdf"
    assert ciclo.rodar(con, con_m, quando("2027-01-20T19:00"), tel) == 1        # o PDF ficou para depois
    assert "PDF não" in tel.textos[0] and "Tento de novo em 20/01, às 20h." in tel.textos[0]
    # e se nem dá para montar o PDF
    from cerebro.relatorios import longo_prazo_pdf
    monkeypatch.setattr(longo_prazo_pdf, "gerar", lambda rel: 1 / 0)
    with con:
        con.execute("DELETE FROM lp_ciclo WHERE evento = 'relatorio'")
    tel.fora = None
    assert ciclo.rodar(con, con_m, quando("2027-01-20T20:00"), tel) == 1
    assert "PDF não" in tel.textos[1] and "Tento de novo em 21/01, às 9h." in tel.textos[1] and tel.pdfs == []


def test_pdf_que_falhou_vai_na_hora_seguinte_sem_repetir_o_texto(con, con_m, selos, tel):
    objetivo.gravar(con, JANEIRO)
    ligar(con)
    tel.fora = "pdf"
    ciclo.rodar(con, con_m, quando("2027-01-20T19:00"), tel)
    guardado = ciclo.ler_relatorio(con, "2027-01")
    selos.clear()
    tel.fora = None
    assert faz(con, "2027-01-20T20:00") == "pdf"
    for hora in (20, 20):
        assert ciclo.rodar(con, con_m, quando(f"2027-01-20T{hora}:00"), tel) == 0
    assert len(tel.pdfs) == 1 and len(tel.textos) == 1 and ciclo.ler_relatorio(con, "2027-01") == guardado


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
    monkeypatch.setattr(rotina, "selos_do_dia", lambda *_: 1 / 0)
    for hora in (19, 20):
        assert ciclo.rodar(con, con_m, quando(f"2027-01-20T{hora}:00"), tel) == 1
    assert len(tel.textos) == 1 and "Não consegui montar" in tel.textos[0]
    assert faz(con, "2027-01-21T09:00") == "relatorio"


# ---------- relatório ----------

def _relatorio(con, con_m, o=JANEIRO, hoje=date(2027, 1, 20)):
    objetivo.gravar(con, o)
    rel = ciclo.montar_relatorio(con, con_m, hoje)
    assert json.loads(json.dumps(rel)) == rel           # o que se guarda é igual ao que se mostra
    texto = textos.texto_telegram(rel)
    assert len(texto) <= 4000
    assert textos.AVISO_FIXO in texto
    assert "venda" not in texto.lower() and "vender" not in texto.lower()
    return rel, texto


def test_relatorio_completo(con, con_m, selos):
    rel, texto = _relatorio(con, con_m)
    assert [s["ticker"] for s in rel["lista"]] == ["BBAS3", "FUNA11", "TAEE11", "CARA3"]        # ação, FII, ação...
    assert rel["papeis"] == ["BBAS3", "FUNA11", "TAEE11", "CARA3"]      # a rotina da noite acompanha estes
    assert 1 <= len(rel["compras"]) <= 3 and rel["espere"] is None
    taee = next(c for c in rel["compras"] if c["ticker"] == "TAEE11")
    assert taee["data_preco"] == "2027-01-19"
    assert next(c for c in rel["compras"] if c["ticker"] == "BBAS3")["data_preco"] == "2027-01-19"  # sem ela, a do selo
    assert "R$ 35,10" in texto and "19/01/2027" in texto and f"{taee['cotas']} " in texto
    assert "Preço: R$ 35,00 (abaixo de R$ 30,00)" in texto          # por que CARA3 não é verde
    assert "0,8% ao mês" in texto and "8% a 15%" in texto           # as metas
    assert "Nenhuma ação" in texto                                  # análise da carteira vazia
    assert "/compra" in texto and "não compra nada" in texto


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

    def selos_de(_, dias_atras, hoje):
        pedidos.append((dias_atras, hoje))
        return [selo("CARA3")]

    def selos_do_dia(_, da_carteira):
        pedidos.append(da_carteira)
        return SELOS
    monkeypatch.setattr(rotina, "selos_do_dia", selos_do_dia)
    monkeypatch.setattr(rotina, "selos_de", selos_de)
    inv.registrar_operacao(con, "2026-12-01", "CDB BANCO BOM", "compra", 1, 1000, tipo="Renda fixa")
    inv.registrar_operacao(con, "2026-12-01", "CARA3", "compra", 10, 1000)
    cotacoes.definir_manual(con, "CARA3", 1000, "2027-01-19")
    rel, texto = _relatorio(con, con_m)
    assert pedidos == [{"CARA3"}, (30, date(2027, 1, 20))] and "CARA3: de Aprovada para Quase lá" in texto


def test_relatorio_espere(con, con_m, selos):
    selos[:] = [selo("CARA3", "quase", 0.7)]
    rel, texto = _relatorio(con, con_m)
    assert rel["compras"] == [] and "espere" in texto and "selo Aprovada" in rel["espere"]
    assert len(textos.botoes_decisao(rel)) == 1                      # dá para acompanhar mesmo sem comprar


@pytest.mark.parametrize("lista,valor,trecho", [
    ([selo("CARO3", preco=900.0)], 50000, "cota acima do valor do mês (R$ 500,00)"),
    ([selo("NADA3", setor=None)], 50000, "limite"),
    ([selo("AAAA3")], 0, "R$ 0,00"),
    ([], 50000, "sem dados do mercado"),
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
    texto = textos.texto_telegram(ciclo.montar_relatorio(con, con_m, date(2027, 1, 20)))
    assert "repeti" in texto.lower()


def test_texto_da_ia_so_aparece_quando_existe_e_com_o_nome(con, con_m, selos):
    rel, texto = _relatorio(con, con_m)
    assert "IA" not in texto.split()
    com = {**rel, "textos_ia": {"TAEE11": "Transmite energia.", "carteira": "Carteira concentrada."}}
    texto = textos.texto_telegram(com)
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
    rel["ressalvas"] = {t: CAI for t in rel["papeis"]}
    rel["textos_ia"] = {"carteira": longo, **{s["ticker"]: longo for s in rel["lista"]}}
    texto = textos.texto_telegram(rel, False, quando("2027-01-20T19:00"), quando("2027-01-21T09:00"))
    assert len(texto) <= 4000 and texto.endswith(textos.AVISO_FIXO)
    assert "Metas" in texto and texto.count("cai de 11,28% para 0%") >= 10
    assert all(c["ticker"] in texto for c in rel["compras"])


def test_link_do_site_so_com_endereco(con, con_m, selos, monkeypatch):
    monkeypatch.delenv("PAINEL_DOMINIO", raising=False)
    rel, texto = _relatorio(con, con_m)
    assert "http" not in texto
    monkeypatch.setenv("PAINEL_DOMINIO", "exemplo.duckdns.org")
    assert "https://exemplo.duckdns.org/longo-prazo/relatorio/2027-01" in textos.texto_telegram(rel)


CAI = ("Atenção: o dividendo de 12 meses cai de 11,28% para 0% em 30 dias, se não vier outro pagamento, "
       "porque pagamento antigo sai da conta.")
SAINDO = {"dy": 0.1128, "dy_12m_em_30_dias": 0.0, "maior_pagamento_12m": 1.0}


def test_contagem_de_aprovadas_na_mensagem_e_no_relatorio(con, con_m, selos):
    rel, texto = _relatorio(con, con_m)
    assert (rel["total"], rel["aprovadas"]) == (4, 3)
    assert "3 com selo Aprovada, de 4 que cabem no pedido" in texto
    assert textos.contagem(281, 61) == "61 com selo Aprovada, de 281 que cabem no pedido"
    assert textos.contagem(1, 0) == "Nenhum com selo Aprovada, de 1 que cabe no pedido"
    assert textos.contagem(1, None) == "1 cabe no pedido" and textos.contagem(9, None) == "9 cabem no pedido"


def test_relatorio_guardado_antes_das_chaves_novas_ainda_sai(con, con_m, selos):
    rel, _ = _relatorio(con, con_m)
    velho = {k: v for k, v in rel.items() if k not in ("aprovadas", "ressalvas")}
    assert "4 cabem no pedido" in textos.texto_telegram(velho)


def test_lista_alterna_acao_e_fii_e_a_sugerida_de_fora_mantem_os_botoes(con, con_m, selos):
    # os 5 FIIs e 5 primeiras ações enchem a lista; só a última ação cabe no valor do mês
    selos[:] = [selo(f"FII{chr(65 + n)}11", tipo="fii", setor=None, preco=900.0) for n in range(12)]
    selos += [selo(f"EMP{chr(65 + n)}3", preco=900.0) for n in range(12)]
    selos.append(selo("BARA3", nota=0.86, preco=10.0, maior_pagamento_12m=0.9))
    rel, texto = _relatorio(con, con_m)
    assert [s["tipo"] == "fii" for s in rel["lista"]] == [False, True] * 5
    assert [c["ticker"] for c in rel["compras"]] == ["BARA3"] and "BARA3" not in [s["ticker"] for s in rel["lista"]]
    assert rel["papeis"][-1] == "BARA3" and len(rel["papeis"]) == 11
    assert "BARA3: comprar" in str(textos.botoes_decisao(rel)) and "podem não ser as primeiras" in texto
    assert "No mesmo selo, a lista alterna ações e fundos imobiliários." in texto
    assert texto.count("pagamento só") == 1                         # a ressalva da compra sai uma vez


def test_por_que_difere_so_com_compra(con, con_m, selos):
    selos[:] = [selo("CARA3", "quase", 0.7)]
    assert "podem não ser as primeiras" not in _relatorio(con, con_m)[1]
    selos[:] = [selo("AAAA3")]
    texto = _relatorio(con, con_m, replace(JANEIRO, tipo="acoes"))[1]
    assert "podem não ser as primeiras" in texto and "alterna" not in texto         # só um tipo: nada a alternar


def test_ressalva_do_dividendo_ao_lado_de_quem_esta_na_lista(con, con_m, selos):
    selos.append(selo("PLAN3", **SAINDO))
    rel, texto = _relatorio(con, con_m)
    assert rel["ressalvas"] == {"PLAN3": CAI}
    linha = next(x for x in texto.splitlines() if "PLAN3" in x)
    assert linha.endswith("⚠️ Dividendo cai de 11,28% para 0% em 30 dias sem novo pagamento.")
    rel, texto = _relatorio(con, con_m, replace(JANEIRO, tipo="acoes", pl_max=2.0))     # e nos mais próximos
    assert rel["ressalvas"] == {"PLAN3": CAI} and "⚠️ Dividendo cai de 11,28%" in texto


@pytest.mark.parametrize("lista,tem,nao_tem", [
    ([selo("PLAN3", **SAINDO)], ["1 com o dividendo", "30 dias"], ["15%", "setor", "cota"]),
    ([selo("PLAN3", **SAINDO), selo("PLAN4", **SAINDO), selo("CARO3", preco=900.0), selo("NADA3", setor=None),
      selo("SEMP3", preco=None)],
     ["2 com o dividendo", "1 com a cota acima do valor do mês", "1 sem setor", "1 sem preço"], ["passari"]),
    ([selo("CARA3"), selo("PLAN3", **SAINDO)], ["1 com o dividendo", "1 que passaria do limite de 15%", "30% por setor"],
     ["cota", "sem setor"]),
])
def test_espere_nomeia_cada_causa(con, con_m, selos, lista, tem, nao_tem):
    inv.registrar_operacao(con, "2026-12-01", "CARA3", "compra", 1000, 10000)
    cotacoes.definir_manual(con, "CARA3", 10000, "2027-01-19")
    selos[:] = lista
    rel, texto = _relatorio(con, con_m)
    assert rel["compras"] == [] and rel["espere"] in texto
    assert all(t in rel["espere"] for t in tem), rel["espere"]
    assert not any(t in rel["espere"] for t in nao_tem), rel["espere"]


def test_ultima_tentativa_nao_promete_outra(con, con_m, selos, tel, monkeypatch):
    objetivo.gravar(con, JANEIRO)
    ligar(con)
    tel.fora = "pdf"
    ciclo.rodar(con, con_m, quando("2027-01-29T20:00"), tel)            # último dia útil, última hora
    assert "PDF não" in tel.textos[0] and "Tento de novo" not in tel.textos[0]
    with con:
        con.execute("DELETE FROM lp_ciclo WHERE evento = 'relatorio'")
    monkeypatch.setattr(ciclo, "montar_relatorio", lambda *_: 1 / 0)
    ciclo.rodar(con, con_m, quando("2027-01-29T20:00"), tel)
    assert "Não consegui montar" in tel.textos[1] and "Tento de novo" not in tel.textos[1]


def test_nao_saiu_diz_o_dia_certo_quando_o_prazo_cai_no_mes_seguinte(con, con_m, selos, tel):
    ligar(con)
    pedir(con, replace(JANEIRO, mes="2026-12"), "2026-12-30T21:00")     # sai em 04/01, tenta até 09/01
    ciclo.rodar(con, con_m, quando("2027-01-11T09:00"), tel)
    assert "dezembro" in tel.textos[0] and "até 09/01" in tel.textos[0] and "último dia útil" not in tel.textos[0]


# ---------- decisões ----------

def test_todo_papel_do_relatorio_tem_os_tres_botoes(con, con_m, selos):
    rel, texto = _relatorio(con, con_m)
    linhas = textos.botoes_decisao(rel)
    assert [linha[0][1].split("|")[2] for linha in linhas] == rel["papeis"]
    assert [nome for nome, _ in linhas[0]] == ["BBAS3: comprar", "não quero", "acompanhar"]
    assert [d.split("|")[3] for _, d in linhas[0]] == ["comprar", "nao_quero", "acompanhar"]
    rel, texto = _relatorio(con, con_m, replace(JANEIRO, tipo="acoes", pl_max=2.0))
    assert len(textos.botoes_decisao(rel)) == len(rel["proximos"]) == 3 and "Os botões só anotam" in texto


def test_comprar_o_que_nao_foi_sugerido(con, con_m, selos):
    rel, _ = _relatorio(con, con_m)
    ciclo.guardar_relatorio(con, rel)
    texto = ciclo.decidir(con, "2027-01", "CARA3", "comprar")
    assert "não está nas compras sugeridas" in texto and "/compra CARA3 quantidade preço" in texto
    assert "Acompanhar" in ciclo.decidir(con, "2027-01", "CARA3", "acompanhar")
    assert ciclo.decisoes(con, "2027-01") == {"CARA3": "acompanhar"}
    assert rotina.papeis_da_lista(con) == set(rel["papeis"])
    ciclo.decidir(con, "2027-01", "CARA3", "nao_quero")
    assert rotina.papeis_da_lista(con) == set(rel["papeis"]) - {"CARA3"}
    inv.registrar_operacao(con, "2026-12-01", "CARA3", "compra", 10, 1000)
    assert "CARA3" in rotina.papeis_da_carteira(con)                # se está na carteira, os avisos seguem por ela


def test_com_a_rotina_de_verdade(con, con_m):
    """Selos gravados no banco, lidos pela rotina: o relatório monta sem nenhuma imitação."""
    for dia, nivel in (("2026-12-18", "aprovada"), ("2027-01-19", "quase")):
        for s in SELOS:
            s = {**s, "data": dia, "nivel": nivel if s["ticker"] == "CARA3" else s["nivel"]}
            con_m.execute(f"INSERT INTO lp_selos ({rotina.COLUNAS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                          [json.dumps(s[c]) if c in ("itens", "alertas", "indicadores") else s[c]
                           for c in rotina.COLUNAS.split(", ")])
    inv.registrar_operacao(con, "2026-12-01", "CARA3", "compra", 10, 1000)
    rel, texto = _relatorio(con, con_m)
    assert rel["total"] == 4 and rel["compras"] and "CARA3: de Aprovada para Quase lá" in texto


def test_vou_comprar_nao_lanca_operacao(con, con_m, selos):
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
    ciclo.decidir(con, "2027-01", t, "nao_quero")
    assert ciclo.decisoes(con, "2027-01") == {t: "nao_quero"}
    for ticker, decisao in (("OUTR3", "comprar"), (t, "vender")):
        with pytest.raises(ValueError):
            ciclo.decidir(con, "2027-01", ticker, decisao)
    ciclo.guardar_relatorio(con, {**rel, "mes": "2027-02"})
    assert "mais novo" in ciclo.decidir(con, "2027-01", t, "comprar")
    assert "não existe" in ciclo.decidir(con, "2026-11", t, "comprar")
    assert ciclo.decisoes(con, "2027-01") == {t: "nao_quero"} and ciclo.decisoes(con, "2027-02") == {}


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


# ---------- dados parados ----------

def envelhecer(selos, dia, so=lambda s: True):
    """Selo e preço deste dia."""
    selos[:] = [{**s, "data": dia, "indicadores": {**s["indicadores"], "data_preco": dia}} if so(s) else s for s in selos]


@pytest.mark.parametrize("campo", ["selo", "preco"])
def test_dado_de_7_dias_ainda_serve_e_de_8_nao(con, con_m, selos, campo):
    pedir(con, JANEIRO, "2027-01-04T10:00")
    for dia, serve in (("2027-01-13", True), ("2027-01-12", False)):
        envelhecer(selos, "2027-01-20")
        for s in selos:
            if campo == "selo":
                s["data"] = dia
            else:
                s["indicadores"]["data_preco"] = dia
        rel = ciclo.montar_relatorio(con, con_m, date(2027, 1, 20))
        assert bool(rel["compras"]) is serve and rel["parado_desde"] == (None if serve else dia)


def test_dados_parados_dizem_espere_no_telegram_e_no_pdf(con, con_m, selos):
    from tests.test_longo_prazo_pdf import _texto as ler_pdf
    pedir(con, JANEIRO, "2027-01-04T10:00")
    envelhecer(selos, "2026-12-24")
    rel = ciclo.montar_relatorio(con, con_m, date(2027, 1, 20))
    texto = textos.texto_telegram(rel)
    assert "Este mês, espere: dados parados desde 24/12." in texto and "/compra" not in texto and "🛒 Sugestão" not in texto
    pdf, _ = ler_pdf(rel)
    assert "Este mês, espere: dados parados desde 24/12." in pdf and "Sugestão de compra" not in pdf


def test_so_o_preco_dos_fiis_parado_nao_sugere_fii(con, con_m, selos):
    envelhecer(selos, "2027-01-02", lambda s: s["tipo"] == "fii")
    pedir(con, JANEIRO, "2027-01-04T10:00")
    rel = ciclo.montar_relatorio(con, con_m, date(2027, 1, 20))
    assert rel["compras"] and "FUNA11" not in {c["ticker"] for c in rel["compras"]} and rel["parado_desde"] is None
    pedir(con, replace(JANEIRO, tipo="fiis"), "2027-01-04T11:00")
    rel = ciclo.montar_relatorio(con, con_m, date(2027, 1, 20))
    assert not rel["compras"] and "dados parados desde 02/01" in rel["espere"]


def test_nenhum_feriado_normal_para_a_sugestao():
    """Carnaval, Semana Santa e fim de ano até 2040, de manhã, antes da coleta do dia."""
    from comum.calendario import tem_pregao
    limites, dia, ultimo, maior = ciclo.carregar_limites(), date(2026, 1, 5), date(2026, 1, 2), 0
    while dia.year < 2040:
        maior = max(maior, (dia - ultimo).days)
        papel = {"data": ultimo.isoformat(), "indicadores": {"data_preco": ultimo.isoformat()}}
        assert ciclo.parados_desde([papel], dia, limites) is None, dia
        ultimo = dia if tem_pregao(dia) else ultimo
        dia += timedelta(days=1)
    assert maior == 5
