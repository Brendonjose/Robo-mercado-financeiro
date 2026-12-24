"""Conversa do objetivo do mês no Telegram: botões, texto digitado e quem pode falar com o bot. Dados inventados."""

import asyncio
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace

import pytest

from cerebro.longo_prazo import ciclo, objetivo, textos
from cerebro.telegram import bot, cmd_longo_prazo as cmd
from comum.estado import FUSO, EstadoRobo
from tests.test_busca import selo
from tests.test_ciclo import JANEIRO, con, con_m, selos  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def janeiro(monkeypatch, con, con_m, selos):  # noqa: F811
    relogio = {"agora": datetime(2027, 1, 4, 10, tzinfo=FUSO)}
    monkeypatch.setattr(cmd, "_agora", lambda: relogio["agora"])
    monkeypatch.setattr(objetivo, "agora", lambda: relogio["agora"].isoformat())       # o pedido também é gravado em janeiro
    return relogio


def dado(resposta, trecho):
    """O dado do botão que tem `trecho` no nome."""
    achados = [d for linha in resposta.botoes for nome, d in linha if trecho.lower() in nome.lower()]
    assert achados, (trecho, resposta)
    assert len(achados[0].encode()) <= 64
    return achados[0]


def tocar(resposta, trecho):
    return cmd.responder_botao(dado(resposta, trecho))


def ate(passo):
    """Conversa nova, respondendo "tanto faz" até chegar em `passo`."""
    r = cmd.comecar()
    for p in cmd.PASSOS[:cmd.PASSOS.index(passo)]:
        r = tocar(r, "tanto faz")
    return r


def test_conversa_inteira_com_botoes(con):  # noqa: F811
    r = cmd.comecar()
    assert "setor" in r.texto.lower()
    r = tocar(r, "Qualquer um")
    r = tocar(r, "Ações")
    assert "por mês" in r.texto and "ano" in r.texto
    r = tocar(r, "8% ao ano")
    r = tocar(r, "10")
    assert "ROE" in r.texto and "ROI" in r.texto
    r = tocar(r, "15%")
    assert "R$ 500,00" in str(r.botoes)
    r = tocar(r, "R$ 500,00")
    assert objetivo.atual(con, "2027-01") is None       # só grava no Confirmar
    assert "8% ao ano (0,67% ao mês)" in r.texto and "Dentro da meta" in r.texto and "2 com selo Aprovada, de 3 que cabem no pedido" in r.texto
    r = tocar(r, "Confirmar")
    assert objetivo.atual(con, "2027-01") == replace(JANEIRO, tipo="acoes", dy_min=0.08, pl_max=10.0, roe_min=0.15)
    assert "20/01" in r.texto and "19h" in r.texto


def test_tanto_faz_em_tudo(con):  # noqa: F811
    objetivo.gravar(con, replace(JANEIRO, mes="2026-12", valor=70000))
    r = ate("fim")
    tocar(r, "Confirmar")
    assert objetivo.atual(con, "2027-01") == replace(JANEIRO, valor=70000)      # o valor repete o do último pedido


def test_tanto_faz_digitado():
    r = cmd.comecar()
    for escrito in ("tanto faz", "Pular", "qualquer um", "tanto faz", "pular", "TANTO FAZ"):
        assert dado(r, "tanto faz")
        r = cmd.responder_texto(escrito)
    assert "Confirmar" in str(r.botoes)


# ---------- setor ----------

def test_setor_digitado_mostra_os_nomes_achados_para_confirmar(con):  # noqa: F811
    r = cmd.comecar()
    r = cmd.responder_texto("bancos e energia")
    assert "Bancos" in r.texto and "Energia Elétrica" in r.texto and "setor" in r.texto.lower()
    r = tocar(r, "Todos")
    assert "dividendo" in r.texto.lower() and "ações" in r.texto       # setor de ações: não pergunta o tipo
    for _ in range(4):
        r = tocar(r, "tanto faz")
    tocar(r, "Confirmar")
    o = objetivo.atual(con, "2027-01")
    assert o.setor == "Bancos | Energia Elétrica" and o.tipo == "acoes"


def test_setor_digitado_um_so_dos_achados():
    cmd.comecar()
    r = cmd.responder_texto("bancos e energia")
    r = tocar(r, "Energia Elétrica")
    assert "Setor: Energia Elétrica" in r.texto


def test_setor_que_nao_existe_oferece_os_parecidos():
    cmd.comecar()
    r = cmd.responder_texto("bamcos")
    assert "Não achei" in r.texto
    assert "Setor: Bancos" in tocar(r, "Bancos").texto


def test_botao_de_todos_velho_nao_vale_para_outra_busca():
    cmd.comecar()
    velho = cmd.responder_texto("bancos e energia")
    cmd.responder_texto("bancos e comércio")
    assert "Setor:" not in tocar(velho, "Todos").texto


def test_setor_de_fii_pula_o_que_nao_vale_para_fii():
    cmd.comecar()
    r = tocar(cmd.responder_texto("fundos imobiliários"), "Sim")
    r = tocar(r, "tanto faz")
    assert "Quanto" in r.texto                          # sem P/L nem ROE


def test_o_que_falta_na_carteira(con):  # noqa: F811
    r = tocar(cmd.comecar(), "O que falta")
    for _ in range(5):
        r = tocar(r, "tanto faz")
    tocar(r, "Confirmar")
    assert objetivo.atual(con, "2027-01").o_que_falta is True


# ---------- números ----------

def test_dividendo_pergunta_mes_ou_ano_e_converte(con):  # noqa: F811
    ate("dividendo")
    r = cmd.responder_texto("0,8")
    assert "mês ou por ano" in r.texto and "9,6% ao ano" in str(r.botoes)
    r = tocar(r, "Por mês")
    assert "9,6% ao ano (0,8% ao mês)" in r.texto
    for _ in range(3):
        r = tocar(r, "tanto faz")
    tocar(r, "Confirmar")
    assert objetivo.atual(con, "2027-01").dy_min == 0.096


@pytest.mark.parametrize("escrito,ano", [("0,8% ao mês", "9,6%"), ("9% ao ano", "9%"), ("no mínimo 9 por ano", "9%"),
                                         ("9,6", "9,6%")])    # 9,6% por mês seria 115% ao ano: só pode ser por ano
def test_dividendo_com_o_periodo_escrito(escrito, ano):
    ate("dividendo")
    assert f"Dividendo mínimo: {ano} ao ano" in cmd.responder_texto(escrito).texto


def test_numero_com_virgula_e_porcento():
    ate("roe")
    assert "ROE mínimo: 12,5%" in cmd.responder_texto("12,5 %").texto
    ate("pl")
    assert "P/L máximo: 7,5" in cmd.responder_texto("7,5").texto
    ate("valor")
    assert "R$ 1.250,50" in cmd.responder_texto("R$ 1.250,50").texto


@pytest.mark.parametrize("passo,escritos", [
    ("dividendo", ["oi", "-5", "−5", "500", "6/12", "0", "8 bananas"]),
    ("pl", ["barato", "0", "-3", "10%", "99999"]),
    ("roe", ["alto", "150%", "0", "-1"]),
    ("dividendo", ["menos de 8"]), ("valor", ["muito", "-500", "99999999999999", "500%"]),
    ("tipo", ["bananas"]), ("fim", ["sim, claro"]),
])
def test_numero_sem_sentido_pergunta_de_novo(con, passo, escritos):  # noqa: F811
    ate(passo)
    for escrito in escritos:
        r = cmd.responder_texto(escrito)
        assert "Não entendi" in r.texto and r.botoes, escrito
        assert con.execute("SELECT passo FROM lp_conversa").fetchone()[0] == passo, escrito


@pytest.mark.parametrize("passo,escrito,entendido", [
    ("valor", "500 por mês", "R$ 500,00"), ("valor", "1 mil", "R$ 1.000,00"), ("valor", "1,5 mil reais", "R$ 1.500,00"),
    ("pl", "10x", "P/L máximo: 10."), ("pl", "até 10", "P/L máximo: 10."),
    ("dividendo", "pelo menos 8% ao ano", "Dividendo mínimo: 8% ao ano"),
    ("dividendo", "0,8 mensais", "Dividendo mínimo: 9,6% ao ano"),
    ("roe", "0,15%", "ROE mínimo: 0,15%"), ("roe", "pelo menos 12", "ROE mínimo: 12%")])
def test_jeitos_de_escrever(passo, escrito, entendido):
    ate(passo)
    assert entendido in cmd.responder_texto(escrito).texto


def test_roe_em_fracao_pergunta_se_e_por_cento():
    ate("roe")
    r = cmd.responder_texto("0,15")
    assert "15%?" in r.texto
    assert "ROE mínimo: 15%" in tocar(r, "Sim").texto


def test_tipo_digitado():
    for escrito, nome in (("ações", "ações"), ("FIIs", "fundos imobiliários"), ("os dois", "ações e fundos imobiliários")):
        ate("tipo")
        assert f"Tipo: {nome}" in cmd.responder_texto(escrito).texto


# ---------- metas ----------

def test_resposta_que_bate_de_frente_com_a_meta_e_dita_na_hora():
    ate("dividendo")
    r = cmd.responder_texto("20% ao ano")
    aviso = [linha for linha in r.texto.splitlines() if "armadilha" in linha]
    assert len(aviso) == 1
    assert "armadilha" not in tocar(r, "tanto faz").texto           # não repete a cada pergunta


def test_sem_nenhum_selo_a_conversa_funciona(selos):  # noqa: F811
    selos.clear()
    r = cmd.comecar()
    assert "ainda não" in cmd.responder_texto("bancos").texto.lower()
    r = ate("fim")
    assert "Fora da meta" not in r.texto and "Ainda sem dados do mercado" in r.texto
    assert dado(r, "Confirmar")
    assert "Ainda sem dados do mercado" in cmd.texto_resumo()


def test_pedido_impossivel_mostra_os_mais_proximos():
    ate("pl")
    r = cmd.responder_texto("2")
    r = tocar(r, "tanto faz")
    r = tocar(r, "tanto faz")
    assert "1 que cabe no pedido" in r.texto                              # o FII não tem P/L
    r = tocar(tocar(cmd.comecar(), "tanto faz"), "Ações")
    r = tocar(r, "tanto faz")
    r = cmd.responder_texto("2")
    r = tocar(tocar(r, "tanto faz"), "tanto faz")
    assert "Hoje nenhum ativo passa nesse pedido." in r.texto and "você pediu no máximo 2" in r.texto
    assert dado(r, "Afrouxar") and dado(r, "Manter") and dado(r, "Refazer") and "Confirmar" not in str(r.botoes)


def test_afrouxar_pergunta_so_o_que_nao_deixou_ninguem(con):  # noqa: F811
    r = tocar(tocar(cmd.comecar(), "tanto faz"), "Ações")
    tocar(r, "8% ao ano")
    r = tocar(tocar(cmd.responder_texto("2"), "15%"), "R$ 1.000,00")
    velho = r
    r = tocar(r, "Afrouxar")
    assert "P/L" in r.texto
    assert "antig" in tocar(velho, "Manter").texto                  # o resumo de antes não grava mais
    r = tocar(r, "Até 10")
    assert "2 com selo Aprovada, de 3 que cabem no pedido" in r.texto                              # direto para o resumo, sem repetir o resto
    tocar(r, "Confirmar")
    assert objetivo.atual(con, "2027-01") == replace(JANEIRO, tipo="acoes", dy_min=0.08, pl_max=10.0, roe_min=0.15,
                                                     valor=100000)


def test_afrouxar_o_setor_solta_o_tipo_que_veio_dele(selos):  # noqa: F811
    r = tocar(cmd.comecar(), "Bancos")
    for _ in range(4):
        r = tocar(r, "tanto faz")
    selos[:] = [s for s in selos if s["ticker"] != "BBAS3"]         # o único banco saiu da lista
    r = tocar(cmd.responder_texto("oi"), "Afrouxar")
    assert "setor" in r.texto.lower()
    assert "Que tipo" in tocar(r, "tanto faz").texto


def test_manter_guarda_o_pedido_impossivel(con):  # noqa: F811
    r = tocar(tocar(cmd.comecar(), "tanto faz"), "Ações")
    tocar(r, "tanto faz")
    r = tocar(tocar(cmd.responder_texto("2"), "tanto faz"), "tanto faz")
    tocar(r, "Manter")
    assert objetivo.atual(con, "2027-01").pl_max == 2


def test_resposta_sem_confirmar_e_usada_quando_o_robo_assume(con, con_m):  # noqa: F811
    ciclo.anotar(con, "2027-01", "pergunta", datetime(2027, 1, 4, 9, tzinfo=FUSO))
    objetivo.gravar(con, replace(JANEIRO, mes="2026-12", pl_max=5.0))
    tocar(tocar(cmd.comecar(), "tanto faz"), "Ações")
    cmd.responder_texto("9% ao ano")
    mandados = []
    ciclo.rodar(con, con_m, datetime(2027, 1, 7, 9, tzinfo=FUSO),
                lambda texto, arquivo=None, botoes=None: mandados.append(texto) or True)
    assert "Usei o que você respondeu, sem confirmação" in mandados[-1] and "9% ao ano" in mandados[-1]
    assert objetivo.atual(con, "2027-01") == replace(JANEIRO, tipo="acoes", dy_min=0.09)
    assert cmd.responder_texto("oi") is None


# ---------- botões velhos, repetidos e reinício ----------

def test_botao_velho_responde_sem_gravar(con, janeiro):  # noqa: F811
    velha = cmd.comecar()
    velho_fim = ate("fim")
    novo = cmd.comecar()                                            # /objetivo de novo
    for r in (velha, velho_fim):
        assert "antig" in cmd.responder_botao(r.botoes[0][0][1]).texto
    assert "tipo" in tocar(novo, "tanto faz").texto.lower()         # a conversa atual não andou sozinha
    janeiro["agora"] = datetime(2027, 2, 2, 10, tzinfo=FUSO)
    r = cmd.responder_botao(dado(velho_fim, "Confirmar"))
    assert "janeiro" in r.texto and "/objetivo" in r.texto
    assert objetivo.historico(con) == []


def test_toque_duplo_grava_uma_vez(con):  # noqa: F811
    r = cmd.comecar()
    segundo = tocar(r, "tanto faz")
    assert "já" in tocar(r, "tanto faz").texto
    assert "por mês" in tocar(segundo, "tanto faz").texto           # só avançou um passo
    fim = ate("fim")
    tocar(fim, "Confirmar")
    assert "já" in tocar(fim, "Confirmar").texto
    assert len(objetivo.historico(con)) == 1


def test_conversa_continua_apos_reinicio(con, con_m):  # noqa: F811
    """O timer manda a primeira pergunta em outro programa, e nada fica só na memória."""
    mandados = []
    ciclo.anotar(con, "", "ligado", datetime(2026, 12, 23, 22, tzinfo=FUSO))
    ciclo.rodar(con, con_m, datetime(2027, 1, 4, 9, tzinfo=FUSO),
                lambda texto, arquivo=None, botoes=None: mandados.append(cmd.Resposta(texto, botoes)) or True)
    r = tocar(mandados[0], "tanto faz")
    # o lembrete repete a pergunta em que ele parou, e os botões dele valem
    ciclo.rodar(con, con_m, datetime(2027, 1, 5, 9, tzinfo=FUSO),
                lambda texto, arquivo=None, botoes=None: mandados.append(cmd.Resposta(texto, botoes)) or True)
    assert "tipo" in mandados[1].texto.lower() and mandados[1].botoes == r.botoes
    assert "Tipo: ações" in tocar(mandados[1], "Só ações").texto


def test_refazer_volta_ao_comeco():
    r = tocar(ate("fim"), "Refazer")
    assert "setor" in r.texto.lower() and dado(r, "Qualquer um")


def test_texto_solto_fora_de_conversa_fica_sem_resposta(con):  # noqa: F811
    assert cmd.responder_texto("oi") is None
    tocar(ate("fim"), "Confirmar")
    assert cmd.responder_texto("oi") is None
    cmd.comecar()
    cmd.encerrar(con, "2027-01")                                    # o robô assumiu o pedido
    assert cmd.responder_texto("oi") is None


def test_objetivo_depois_do_relatorio_diz_que_ja_saiu(con, janeiro):  # noqa: F811
    janeiro["agora"] = datetime(2027, 1, 21, 10, tzinfo=FUSO)
    ciclo.anotar(con, "2027-01", "relatorio", datetime(2027, 1, 20, 19, tzinfo=FUSO))
    assert "já foi enviado" in tocar(ate("fim"), "Confirmar").texto


def test_resumo_depois_do_relatorio_so_fala_de_pedido_novo_se_houver(con, con_m, janeiro):  # noqa: F811
    objetivo.gravar(con, JANEIRO)
    ciclo.guardar_relatorio(con, ciclo.montar_relatorio(con, con_m, janeiro["agora"].date(), "2027-01"))
    ciclo.anotar(con, "2027-01", "relatorio", datetime(2027, 1, 20, 19, tzinfo=FUSO))
    janeiro["agora"] = datetime(2027, 1, 21, 10, tzinfo=FUSO)
    texto = cmd.texto_resumo()
    assert "O relatório de janeiro de 2027 já foi enviado." in texto and "pedido novo" not in texto
    objetivo.gravar(con, replace(JANEIRO, pl_max=9.0))
    assert "já foi enviado; o pedido novo fica guardado." in cmd.texto_resumo()


def test_resumo_longoprazo(con):  # noqa: F811
    texto = cmd.texto_resumo()
    assert "/objetivo" in texto and "0,8% ao mês" in texto and "TAEE11" in texto and len(texto) <= 4000
    assert "3 com selo Aprovada, de 4 que cabem no pedido" in texto
    assert texto.index("BBAS3") < texto.index("FUNA11") < texto.index("TAEE11")        # a mesma ordem do relatório


def test_longoprazo_sem_ninguem_no_pedido(con):  # noqa: F811
    objetivo.gravar(con, replace(JANEIRO, tipo="acoes", pl_max=2.0))
    texto = cmd.texto_resumo()
    assert "🏢 Hoje nenhum ativo passa nesse pedido." in texto and "de 0" not in texto


def test_ressalva_do_dividendo_na_conversa(selos):  # noqa: F811
    selos[:] = [selo("PLAN3", dy=0.1128, dy_12m_em_30_dias=0.0, maior_pagamento_12m=1.0)]
    assert "⚠️ Dividendo cai de 11,28% para 0%" in cmd.texto_resumo()
    ate("pl")
    r = tocar(tocar(cmd.responder_texto("2"), "tanto faz"), "tanto faz")
    assert "Hoje nenhum ativo passa nesse pedido." in r.texto and "⚠️ Dividendo cai de 11,28% para 0%" in r.texto


# ---------- no bot: só o chat autorizado ----------

class _Bot:
    def __init__(self):
        self.enviados = []

    async def send_message(self, chat_id, text, reply_markup=None):
        self.enviados.append((chat_id, text, reply_markup))


def _update(chat, dado_botao=None, texto=None):
    respondidos = []

    async def answer(*_):
        respondidos.append(1)
    query = SimpleNamespace(data=dado_botao, answer=answer) if dado_botao else None
    mensagem = SimpleNamespace(text=texto) if texto else None
    return SimpleNamespace(effective_chat=SimpleNamespace(id=chat), callback_query=query, message=mensagem), respondidos


@pytest.fixture
def tratadores(tmp_path, monkeypatch):
    e = EstadoRobo(tmp_path / "robo.db")
    monkeypatch.setattr(bot, "EstadoRobo", lambda: e)
    app = bot.criar_app("123:teste", "42")
    return {type(h).__name__: h.callback for hs in app.handlers.values() for h in hs if not hasattr(h, "commands")}


def _rodar(callback, update):
    b = _Bot()
    asyncio.run(callback(update, SimpleNamespace(bot=b)))
    return b.enviados


def test_botao_de_estranho_ignorado(tratadores, con):  # noqa: F811
    d = dado(cmd.comecar(), "tanto faz")
    update, respondidos = _update(999, d)
    assert _rodar(tratadores["CallbackQueryHandler"], update) == [] and respondidos == [1]
    assert con.execute("SELECT passo FROM lp_conversa").fetchone()[0] == "setor"
    assert _rodar(tratadores["MessageHandler"], _update(999, texto="tanto faz")[0]) == []
    assert con.execute("SELECT passo FROM lp_conversa").fetchone()[0] == "setor"


def test_botao_e_texto_do_dono(tratadores):
    update, respondidos = _update(42, dado(cmd.comecar(), "tanto faz"))
    (chat, texto, teclado), = _rodar(tratadores["CallbackQueryHandler"], update)
    assert chat == 42 and "tipo" in texto.lower() and teclado.inline_keyboard and respondidos == [1]
    assert _rodar(tratadores["MessageHandler"], _update(42, texto="ações")[0])
    update, respondidos = _update(42, "outra coisa")
    assert "antig" in _rodar(tratadores["CallbackQueryHandler"], update)[0][1] and respondidos == [1]


def test_erro_vira_resposta_simples(tratadores, monkeypatch):
    monkeypatch.setattr(cmd, "responder_botao", lambda d: 1 / 0)
    (_, texto, _), = _rodar(tratadores["CallbackQueryHandler"], _update(42, "lp|x")[0])
    assert "Não consegui" in texto


def test_botao_de_decisao(con, con_m):  # noqa: F811
    from datetime import date
    objetivo.gravar(con, JANEIRO)
    rel = ciclo.montar_relatorio(con, con_m, date(2027, 1, 20))
    ciclo.guardar_relatorio(con, rel)
    linhas = textos.botoes_decisao(rel)
    assert len(linhas) == len(rel["papeis"])
    r = cmd.responder_botao(linhas[0][0][1])
    assert "/compra" in r.texto and ciclo.decisoes(con, "2027-01") == {rel["papeis"][0]: "comprar"}
    cmd.responder_botao(linhas[0][1][1])
    assert list(ciclo.decisoes(con, "2027-01").values()) == ["nao_quero"]
    assert "antig" in cmd.responder_botao("lpd|2027-01|OUTR3|comprar").texto


def test_muitos_setores_cabem_na_mensagem(selos):  # noqa: F811
    selos.extend(selo(f"EMP{chr(65 + n)}3", setor=f"Energia tipo {n} com nome comprido") for n in range(20))
    cmd.comecar()
    r = cmd.responder_texto("energia")
    assert len(r.texto) < 4000 and len(r.botoes) <= 12 and dado(r, "Todos")


# ---------- dados parados e arquivos estragados ----------

def test_longoprazo_diz_espere_com_dados_parados(janeiro):
    assert "espere" not in cmd.texto_resumo()
    janeiro["agora"] = datetime(2027, 1, 28, 10, tzinfo=FUSO)
    assert "Este mês, espere: dados parados desde 19/01." in cmd.texto_resumo()


@pytest.mark.parametrize("acao", [cmd.comecar, cmd.texto_resumo])
@pytest.mark.parametrize("arquivo", ["config/longo_prazo.yaml", "data/longo_prazo.db"])
def test_arquivo_estragado_responde_qual_e(tmp_path, monkeypatch, acao, arquivo):
    from tests.test_vigia import estragar
    monkeypatch.undo()
    monkeypatch.setattr(cmd.pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    estragar(monkeypatch, tmp_path, arquivo)
    r = acao()
    assert isinstance(r, cmd.Resposta) and arquivo in r.texto and "guia 15" in r.texto and "Traceback" not in r.texto
