"""Janeiro de 2027 inteiro, hora a hora, com o programa de verdade e o mundo inventado de mes_inventado.py.

O roteiro: ninguém responde à pergunta do dia 4; no dia 8 o dono pede P/L 2, vê que ninguém passa e afrouxa; no dia 20
chega o relatório; ele decide, compra um papel e o resto do mês segue as decisões.
"""

import json
from types import SimpleNamespace as NS

import pytest

from cerebro.longo_prazo import ciclo, objetivo, rotina, textos
from cerebro.longo_prazo.selo import carregar_limites
from tests import mes_inventado
from tests.test_vigia import limites_em

LIGOU, FIM = "2026-12-28", "2027-02-01"
ESPERE = "🛒 Este mês, espere"


def simular(pasta, com_ia=False, preparar=lambda s: None, acoes=lambda s: {}, ligou=LIGOU, **resto):
    """O servidor depois de rodar até a pergunta de fevereiro."""
    with pytest.MonkeyPatch.context() as mp:
        s = mes_inventado.montar(mp, pasta, com_ia)
        preparar(s)
        s.rodar(ligou, FIM, acoes(s), **resto)
        s.relatorio = s.pessoal(lambda con: ciclo.ler_relatorio(con, "2027-01"))
        s.selos_guardados = s.mercado(lambda con: con.execute(
            "SELECT data, ticker, nivel, nota, itens, alertas FROM lp_selos ORDER BY data, ticker").fetchall())
        s.gasto_ia = s.mercado(lambda con: con.execute("SELECT COALESCE(SUM(custo), 0) FROM lp_ia_uso").fetchone()[0])
    return s


# ---------- o roteiro do mês ----------

def novidades(s):
    s.mundo.fatos += [("2027-01-12", "INDU3", "Troca de diretor"),
                      ("2027-01-13", "VARE3", "Fechamento de lojas"),       # não é da carteira
                      ("2027-01-14", "INDU3", "Venda de um terreno"),
                      ("2027-01-19", "BANC4", "Assunto de antes da compra"),
                      ("2027-01-26", "BANC4", "Assunto de depois da compra")]
    s.mundo.vezes["INDU3"] = ("2027-01-12", 1.4)                            # ficou cara: 12, 13 e 14 fora do limite
    s.mundo.recuperacao |= {"SANE3": "2027-01-22", "PAPE3": "2027-01-22"}


def roteiro(s, decisoes=(("BANC4", "comprar"), ("SANE3", "nao_quero"), ("PAPE3", "acompanhar"))):
    """O que o dono faz. `s.viu` guarda as respostas para os testes conferirem."""
    t, s.viu = s.telegram, NS(analises=[])

    def pedir():
        r = t.comando("/objetivo")
        s.viu.botao_velho = t.tocar(t.do_robo("Começou janeiro")[0], "tanto faz")
        for resposta in ("Qualquer um", "Só ações", "Tanto faz"):
            r = t.tocar(r, resposta)
        t.digitar("2")
        for resposta in ("Tanto faz", "R$ 500,00"):
            r = t.tocar(t.mensagens[-1], resposta)
        s.viu.ninguem = r
        s.viu.afrouxou = t.tocar(r, "Afrouxar")
        s.viu.resumo = t.tocar(s.viu.afrouxou, "Até 10")
        s.viu.guardado = t.tocar(s.viu.resumo, "Confirmar")
        s.viu.toque_duplo = t.tocar(s.viu.resumo, "Confirmar")
        s.viu.pedidos = s.pessoal(objetivo.historico)

    def decidir():
        relatorio = t.do_robo("📬 Relatório")[0]
        s.viu.respostas = [t.tocar(relatorio, f"|{ticker}|{decisao}") for ticker, decisao in decisoes]
        s.viu.decisoes = s.pessoal(lambda con: ciclo.decisoes(con, "2027-01"))

    def analisar():
        s.viu.analises.append(s.pessoal(lambda con: s.mercado(lambda con_m: ciclo.analisar_carteira(
            con, con_m, ciclo.ler_selos(con, con_m), carregar_limites(), s.relogio.agora.date()))))
        s.viu.resumo_longo_prazo = t.comando("/longoprazo")

    def comprar():
        analisar()
        s.viu.compra = t.comando("/compra BANC4 8 20,00")
        analisar()

    def botao_de_janeiro():
        s.viu.botao_de_janeiro = t.tocar(s.viu.resumo, "Confirmar")
    return {"2027-01-08T10:30": pedir, "2027-01-20T20:10": decidir, "2027-01-21T11:30": comprar,
            "2027-02-01T10:30": botao_de_janeiro}


@pytest.fixture(scope="module")
def mes(tmp_path_factory):
    return simular(tmp_path_factory.mktemp("com_ia"), True, novidades, roteiro)


@pytest.fixture(scope="module")
def mes_sem_ia(tmp_path_factory):
    return simular(tmp_path_factory.mktemp("sem_ia"), False, novidades, roteiro)


def horas(mensagens):
    return [f"{m.quando:%d/%m %Hh}" for m in mensagens]


# ---------- o mês normal ----------

def test_pergunta_lembra_duas_vezes_e_assume(mes):
    robo = mes.telegram.do_robo()
    assert [m.primeira_linha.split(".")[0] for m in robo[:4]] == [
        "🌱 Começou janeiro de 2027", *["⏰ Ainda não tenho o seu pedido de janeiro de 2027"] * 2,
        "📌 Sem pedido seu até agora: usei só as metas da carteira, sem filtros"]
    assert horas(robo[:4]) == ["04/01 09h", "05/01 09h", "06/01 09h", "07/01 09h"]


def test_pedido_impossivel_mostra_5_e_afrouxar_resolve(mes):
    v = mes.viu
    assert textos.NINGUEM_PASSA in v.ninguem.texto
    assert v.ninguem.texto.count("\n• ") == 5 and v.ninguem.texto.count("você pediu no máximo 2") == 5
    assert "P/L máximo" in v.afrouxou.texto                                 # só o que travava é perguntado de novo
    assert "Dentro da meta de longo prazo" in v.resumo.texto and "20/01, às 19h" in v.guardado.texto
    o = v.pedidos[0]
    assert (o.mes, o.tipo, o.pl_max, o.valor, o.origem) == ("2027-01", "acoes", 10, 50000, "brendon")
    assert [p.origem for p in v.pedidos] == ["brendon", "padrao"]           # o toque duplo não gravou de novo


def test_botao_velho_e_toque_duplo_so_explicam(mes):
    assert "conversa antiga. Nada mudou" in mes.viu.botao_velho.texto
    assert "já foi encerrado. Nada mudou" in mes.viu.toque_duplo.texto
    assert "é do pedido de janeiro de 2027. Nada mudou" in mes.viu.botao_de_janeiro.texto


def test_relatorio_no_dia_20_as_19h_com_o_pedido_do_dono(mes):
    pdf, texto = mes.telegram.do_robo("elatório")[-2:]
    assert horas([pdf, texto]) == ["20/01 19h"] * 2 and pdf.arquivo == "longo-prazo-2027-01.pdf"
    assert "P/L máximo: 10" in texto.texto and "atrasado" not in texto.texto and "fora do ar" not in texto.texto
    assert "não é recomendação de investimento" in texto.texto
    compras = mes.relatorio["compras"]
    assert 1 <= len(compras) <= 3 and sum(c["total"] for c in compras) <= 50000
    niveis = {s["ticker"]: s["nivel"] for s in mes.relatorio["lista"]}
    assert all(niveis[c["ticker"]] == "aprovada" for c in compras)
    assert len(texto.botoes) == 3 * len(mes.relatorio["papeis"])


def test_decisoes_ficam_gravadas_e_nao_compram_nada(mes):
    assert mes.viu.decisoes == {"BANC4": "comprar", "PAPE3": "acompanhar", "SANE3": "nao_quero"}
    assert "Eu não comprei nada" in mes.viu.respostas[0].texto and "/compra BANC4" in mes.viu.respostas[0].texto
    assert "BANC4" not in mes.viu.analises[0]["por_ativo"]


def test_compra_lancada_muda_a_analise_da_carteira(mes):
    antes, depois = mes.viu.analises
    assert "✅ Compra" in mes.viu.compra.texto
    assert depois["por_ativo"]["BANC4"] == pytest.approx(0.0157, abs=0.001) and "Bancos" in depois["por_setor"]
    faltava = "Setores que costumam pagar dividendos"
    assert faltava in [i["titulo"] for i in antes["falta"]] and faltava not in [i["titulo"] for i in depois["falta"]]


def test_avisos_da_noite_sao_so_estes(mes):
    """Um por dia, e só do que importa: carteira, e a lista já com as decisões do dono."""
    avisos = mes.telegram.avisos()
    assert list(avisos) == [12, 14, 22, 26]
    assert "Troca de diretor" in avisos[12]
    assert "o selo caiu de Aprovada para" in avisos[14] and "Venda de um terreno" in avisos[14]     # dois num só
    assert "PAPE3: alerta grave novo. Empresa em recuperação judicial" in avisos[22] and "SANE3" not in avisos[22]
    assert "Assunto de depois da compra" in avisos[26] and "PAPE3" not in avisos[26]     # o selo caiu só pelo alerta do dia 22
    tudo = "\n".join(avisos.values())
    assert "Fechamento de lojas" not in tudo and "Assunto de antes" not in tudo


def test_decisoes_trocadas_trocam_os_avisos(tmp_path):
    s = simular(tmp_path, False, novidades,
                lambda s: roteiro(s, (("SANE3", "acompanhar"), ("PAPE3", "nao_quero"))))
    aviso = s.telegram.avisos()[22]
    assert "SANE3: alerta grave novo" in aviso and "PAPE3" not in aviso


def test_fevereiro_comeca_com_a_pergunta(mes):
    ultima = mes.telegram.do_robo()[-1]
    assert ultima.texto.startswith("🌱 Começou fevereiro de 2027.") and horas([ultima]) == ["01/02 09h"] and ultima.botoes


def test_quantas_mensagens_por_dia(mes, record_property):
    """O mês inteiro cabe em poucas mensagens: dez dias com alguma, e no dia do relatório são duas (PDF e texto)."""
    por_dia = {dia: robo for dia, (robo, _) in mes.telegram.por_dia().items() if robo}
    record_property("mensagens_por_dia", json.dumps(por_dia))
    print("\nMensagens do robô por dia:", por_dia)
    assert por_dia == {"2027-01-04": 1, "2027-01-05": 1, "2027-01-06": 1, "2027-01-07": 1, "2027-01-12": 1,
                       "2027-01-14": 1, "2027-01-20": 2, "2027-01-22": 1, "2027-01-26": 1, "2027-02-01": 1}


# ---------- IA desligada ----------

def test_sem_ia_o_mes_e_o_mesmo_so_sem_os_textos_dela(mes, mes_sem_ia):
    def sem_textos(s):
        return [(m.quando, "\n".join(x for x in m.texto.split("\n") if "🤖 Texto escrito por IA" not in x), m.botoes)
                for m in s.telegram.mensagens]
    assert sem_textos(mes) == sem_textos(mes_sem_ia)
    assert [tuple(x) for x in mes.selos_guardados] == [tuple(x) for x in mes_sem_ia.selos_guardados]
    com, sem = dict(mes.relatorio), dict(mes_sem_ia.relatorio)
    assert set(com.pop("textos_ia")) >= {"carteira", "BANC4"} and com == sem
    assert mes.gasto_ia > 0 and mes_sem_ia.gasto_ia == 0


def test_pedidos_a_ia_nao_levam_a_carteira_em_reais(mes):
    carteira = [p for p in mes.mundo.pedidos_ia
                if "texto" in p["output_config"]["format"]["schema"]["properties"]]
    assert carteira and all("R$" not in p["messages"][0]["content"] and "ipca" not in p["messages"][0]["content"].lower()
                            for p in carteira)


# ---------- fontes fora do ar ----------

@pytest.mark.parametrize("fonte, nome, avisa_no_dia", [
    ("cvm", "CVM (balanços)", 13), ("yahoo", "Yahoo (dividendos)", 13), ("b3", "Preços guardados", 18),
    ("fatos", "CVM (fatos relevantes)", 13)])
def test_fonte_fora_do_ar_nao_para_o_mes(tmp_path, fonte, nome, avisa_no_dia):
    """Cai no dia 11 e volta no dia 25."""
    def cai_e_volta(s):
        return {"2027-01-11T08:00": lambda: s.mundo.fora.add(fonte), "2027-01-25T08:00": s.mundo.fora.clear}
    s = simular(tmp_path, preparar=lambda s: s.mundo.fatos.append(("2027-01-12", "INDU3", "Troca de diretor")),
                acoes=cai_e_volta)
    avisos = s.telegram.avisos()
    assert f"{nome}: sem atualizar há 3 dias. Uso os últimos dados que tenho" in avisos[avisa_no_dia]
    assert sum(f"{nome}: sem atualizar" in a for a in avisos.values()) == 1
    texto = s.telegram.do_robo("📬 Relatório")[0]
    assert horas([texto]) == ["20/01 19h"]
    if fonte == "b3":               # os selos continuam novos, mas o preço é do dia 8
        assert f"{ESPERE}: dados parados desde 08/01." in texto.texto and not s.relatorio["compras"]
    else:
        assert s.relatorio["compras"]
    assert f"{nome}: " in texto.texto and "(fora do ar há" in texto.texto.split("Dados até:")[1]
    # o fato publicado enquanto a CVM estava fora chega quando ela volta
    assert "Troca de diretor" in avisos[25 if fonte in ("cvm", "fatos") else 12]
    assert horas(s.telegram.do_robo()[-1:]) == ["01/02 09h"]


def test_nenhuma_fonte_desde_o_primeiro_dia(tmp_path):
    """Sem nenhum dado de fora, nenhuma ação é aprovada e nada é sugerido."""
    s = simular(tmp_path, preparar=lambda s: s.mundo.fora.update(("cvm", "yahoo", "b3", "fatos")))
    texto = s.telegram.do_robo("📬 Relatório")[0].texto
    assert ESPERE in texto and "🟢" not in texto and not s.relatorio["compras"]
    s.telegram.avisos()


# ---------- rotina da noite que morre ----------

@pytest.mark.parametrize("defeito", ["rotina", "limites"])
def test_rotina_morta_avisa_uma_vez_e_o_relatorio_manda_esperar(tmp_path, defeito):
    """Morre no dia 8 (sexta), antes de rodar, e volta no dia 25 (segunda)."""
    with pytest.MonkeyPatch.context() as mp:
        def quebra(s):
            s.pode_falhar = True

            def estraga():
                if defeito == "rotina":
                    mp.setattr(rotina, "rodar", lambda *a, **k: 1 / 0)
                else:
                    limites_em(mp, tmp_path, lambda t: t.replace("roe_min: 0.12", "roe_min: doze"))
            return {"2027-01-08T21:00": estraga, "2027-01-25T21:00": mp.undo}
        s = simular(tmp_path, acoes=quebra)
    (aviso,) = s.telegram.do_robo("⚠️")
    if defeito == "limites":                    # percebe na hora seguinte; sem os limites, o relatório espera o conserto
        assert horas([aviso]) == ["11/01 09h"] and "config/longo_prazo.yaml" in aviso.texto
        (texto,) = s.telegram.do_robo("📬 Relatório")
        assert horas([texto]) == ["26/01 09h"] and s.relatorio["compras"]
        return
    assert horas([aviso]) == ["13/01 09h"] and "não termina desde 07/01/2027" in aviso.texto        # noites de 8, 11 e 12
    (texto,) = s.telegram.do_robo("📬 Relatório")
    assert horas([texto]) == ["20/01 19h"] and f"{ESPERE}: dados parados desde 07/01." in texto.texto
    assert "/compra" not in texto.texto and not s.relatorio["compras"]


# ---------- mês ruim e servidor desligado ----------

def test_tudo_ruim_diz_espere(tmp_path):
    caros = {t: ("2026-01-01", 3) for t in (*mes_inventado.EMPRESAS, *mes_inventado.FUNDOS)}
    s = simular(tmp_path, preparar=lambda s: s.mundo.vezes.update(caros))
    texto = s.telegram.do_robo("📬 Relatório")[0].texto
    assert f"{ESPERE}. Nenhum dos que atendem ao pedido tem o selo Aprovada." in texto
    assert "🛒 Sugestão" not in texto and "/compra" not in texto and s.relatorio["compras"] == []


def test_servidor_desligado_do_dia_18_ao_26(tmp_path):
    def fatos(s):
        s.mundo.fatos += [("2027-01-19", "INDU3", "Primeiro fato"), ("2027-01-22", "INDU3", "Segundo fato")]
    s = simular(tmp_path, preparar=fatos, desligado=("2027-01-18T00:00", "2027-01-26T10:30"))
    assert not [m for m in s.telegram.mensagens if "2027-01-18" <= m.quando.date().isoformat() < "2027-01-26"]
    avisos, (texto,) = s.telegram.avisos(), s.telegram.do_robo("📬 Relatório")
    assert list(avisos) == [26] and "Primeiro fato" in avisos[26] and "Segundo fato" in avisos[26]
    assert horas([texto]) == ["26/01 11h"] and "atrasado: era para ter saído em 20/01" in texto.texto
    assert "25/01/2027" in texto.texto.split("Dados até:")[1] and s.relatorio["compras"]
    assert len(s.telegram.do_robo("📎")) == 1 and horas(s.telegram.do_robo()[-1:]) == ["01/02 09h"]
