"""Busca do mês: filtros, os mais próximos e as compras sugeridas. Dados inventados."""

from dataclasses import replace

import pytest

from cerebro.longo_prazo import busca
from cerebro.longo_prazo.objetivo import Objetivo
from cerebro.longo_prazo.selo import carregar_limites

LIMITES = carregar_limites()
QUALQUER = Objetivo("2026-12", None, "ambos", None, None, None, 50000)
CARTEIRA = 1_000_000        # centavos: R$ 10 mil
VAZIA = {"falta": [], "passou": [], "piorou": [], "por_ativo": {}, "por_setor": {}}


def selo(ticker, nivel="aprovada", nota=0.9, tipo="comum", setor="Alimentos", dy=0.08, pl=8.0, roe=0.2,
         preco=10.0, itens=(), **indicadores):
    if tipo == "fii":
        pl, roe = None, None
    return {"ticker": ticker, "nome": ticker, "tipo": tipo, "setor": setor, "data": "2026-12-18", "nivel": nivel,
            "nota": nota, "itens": list(itens), "alertas": [],
            "indicadores": {"dy_12m": dy, "pl": pl, "roe": roe, "preco": preco, **indicadores}}


def falta(*titulos):
    return {**VAZIA, "falta": [{"titulo": t, "texto": "", "numeros": {}} for t in titulos]}


def codigos(itens):
    return [i["ticker"] if isinstance(i, dict) else i.ticker for i in itens]


def sugerir(selos, o=QUALQUER, analise=VAZIA, patrimonio=CARTEIRA, limites=LIMITES):
    compras = busca.sugerir(o, busca.filtrar(o, selos, analise), analise, limites, patrimonio)
    # vale para todos os casos
    assert len(compras) <= 3 and sum(c.total for c in compras) <= o.valor
    for c in compras:
        assert type(c.cotas) is int and c.cotas >= 1 and type(c.total) is int
        assert c.total == c.cotas * round(c.preco * 100)
        assert c.motivo and "vend" not in c.motivo.lower()
    return compras


# ---------- filtrar ----------

def test_ordem_nivel_nota_dividendo():
    selos = [selo("SEMD3", "sem_dados", None), selo("FORA3", "fora", 0.2), selo("QUAS3", "quase", 0.95),
             selo("APRC3", nota=0.8), selo("APRB3", nota=0.9, dy=0.07), selo("APRA3", nota=0.9, dy=0.09),
             selo("APRD3", nota=0.9, dy=None), selo("ATEN3", "atencao", 0.5), selo("APRE3", nota=None)]
    assert codigos(busca.filtrar(QUALQUER, selos, VAZIA)) == [
        "APRA3", "APRB3", "APRD3", "APRC3", "APRE3", "QUAS3", "ATEN3", "FORA3", "SEMD3"]


def test_tipo_e_setor_sem_acento_nem_maiuscula():
    selos = [selo("ELET3", setor="Emp. Adm. Part. - Energia Elétrica"), selo("LUZZ3", setor="ENERGIA ELETRICA"),
             selo("BANC4", tipo="financeira", setor="Bancos"), selo("FUNA11", tipo="fii", setor=None),
             selo("NADA3", setor=None)]
    acha = lambda **m: set(codigos(busca.filtrar(replace(QUALQUER, **m), selos, VAZIA)))
    assert acha(setor="energia elétrica") == {"ELET3", "LUZZ3"}
    assert acha(setor="Emp. Adm. Part. - Energia Elétrica") == {"ELET3", "LUZZ3"}
    assert acha(setor="fundos imobiliarios") == acha(tipo="fiis") == {"FUNA11"}
    assert acha(tipo="acoes") == {"ELET3", "LUZZ3", "BANC4", "NADA3"}


def test_filtros_na_borda():
    pedido = replace(QUALQUER, dy_min=0.08, pl_max=8, roe_min=0.2)
    assert codigos(busca.filtrar(pedido, [selo("AAAA3")], VAZIA)) == ["AAAA3"]
    for ruim in ({"dy": 0.079}, {"pl": 8.1}, {"roe": 0.19}):
        assert busca.filtrar(pedido, [selo("AAAA3", **ruim)], VAZIA) == []


def test_pl_nao_filtra_fii():
    pedido = replace(QUALQUER, pl_max=2, roe_min=0.3)
    assert codigos(busca.filtrar(pedido, [selo("AAAA3"), selo("FUNA11", tipo="fii")], VAZIA)) == ["FUNA11"]


def test_sem_dado_nao_passa_em_filtro_pedido():
    selos = [selo("AAAA3", dy=None, pl=None, roe=None), selo("FUNA11", tipo="fii", dy=None)]
    assert len(busca.filtrar(QUALQUER, selos, VAZIA)) == 2
    assert busca.filtrar(replace(QUALQUER, dy_min=0.0), selos, VAZIA) == []
    assert codigos(busca.filtrar(replace(QUALQUER, pl_max=50), selos, VAZIA)) == ["FUNA11"]
    assert codigos(busca.filtrar(replace(QUALQUER, roe_min=0.0), selos, VAZIA)) == ["FUNA11"]


def test_o_que_falta_filtra_pelo_que_a_carteira_nao_tem():
    pedido = replace(QUALQUER, o_que_falta=True)
    selos = [selo("AAAA3"), selo("BANC4", tipo="financeira", setor="Bancos"), selo("FUNA11", tipo="fii")]
    acha = lambda o, *t: set(codigos(busca.filtrar(o, selos, falta(*t))))
    assert acha(pedido, "Nenhum fundo imobiliário") == {"FUNA11"}
    assert acha(pedido, "Setores que costumam pagar dividendos") == {"BANC4"}
    assert acha(pedido, "Nenhuma ação", "Setores que costumam pagar dividendos") == {"AAAA3", "BANC4"}
    # nada ausente, ou só ausente num tipo que não foi pedido: ninguém preenche
    assert acha(pedido, "Dividendos abaixo da meta") == set()
    assert acha(replace(pedido, tipo="acoes"), "Nenhum fundo imobiliário") == set()
    assert busca.mais_proximos(pedido, selos, analise=VAZIA) == []


def test_o_que_falta_sem_a_analise_e_erro():
    pedido = replace(QUALQUER, o_que_falta=True)
    for conta in (lambda: busca.filtrar(pedido, [selo("AAAA3")], None),
                  lambda: busca.mais_proximos(pedido, [selo("AAAA3")])):
        with pytest.raises(ValueError, match="análise da carteira"):
            conta()
    assert codigos(busca.filtrar(QUALQUER, [selo("AAAA3")], None)) == ["AAAA3"]


# ---------- mais próximos ----------

def test_pl_2_da_zero_e_mostra_5_proximos_com_o_que_faltou():
    pedido = replace(QUALQUER, tipo="acoes", pl_max=2)
    selos = [selo(f"AAA{c}3", pl=pl) for c, pl in zip("ABCDEF", (9, 4, 7, 5, 6, 8))]
    selos += [selo("PREJ3", pl=None, lucro_12m=-5.0), selo("FUNA11", tipo="fii")]
    assert busca.filtrar(pedido, selos, VAZIA) == []
    perto = busca.mais_proximos(pedido, selos)
    assert codigos(perto) == ["AAAB3", "AAAD3", "AAAE3", "AAAC3", "AAAF3"]
    assert perto[0]["faltou"] == ["P/L está em 4; você pediu no máximo 2"]
    assert "faltou" not in selos[1]
    prejuizo = busca.mais_proximos(pedido, selos, n=10)[-1]
    assert prejuizo["ticker"] == "PREJ3" and "prejuízo" in prejuizo["faltou"][0]


def test_proximos_primeiro_o_setor_pedido_e_depois_menos_itens_faltando():
    pedido = replace(QUALQUER, setor="Bancos", dy_min=0.10, roe_min=0.3)
    selos = [selo("OUTR3", dy=0.12, roe=0.4), selo("DOIS4", setor="Bancos", dy=0.099, roe=0.29),
             selo("UMSO4", setor="Bancos", dy=0.05, roe=0.4), selo("SEMD4", setor="Bancos", dy=None, roe=0.4)]
    perto = busca.mais_proximos(pedido, selos)
    assert codigos(perto) == ["UMSO4", "SEMD4", "DOIS4", "OUTR3"]
    assert perto[1]["faltou"] == ["Dividendo sem dado; você pediu no mínimo 10% ao ano"]
    assert perto[3]["faltou"] == ["O setor é Alimentos; você pediu Bancos"]


def test_proximos_nao_traz_quem_passa_e_explica_o_que_falta_na_carteira():
    pedido = replace(QUALQUER, o_que_falta=True)
    selos = [selo("AAAA3"), selo("FUNA11", tipo="fii")]
    perto = busca.mais_proximos(pedido, selos, analise=falta("Nenhum fundo imobiliário"))
    assert codigos(perto) == ["AAAA3"] and "o que falta" in perto[0]["faltou"][0]


def test_numero_quase_igual_ao_pedido_mostra_a_diferenca():
    pedido = replace(QUALQUER, dy_min=0.08, pl_max=10)
    faltou = busca.mais_proximos(pedido, [selo("AAAA3", dy=0.07998, pl=10.001)])[0]["faltou"]
    assert faltou == ["Dividendo está em 7,998%; você pediu no mínimo 8% ao ano",
                      "P/L está em 10,001; você pediu no máximo 10"]
    faltou = busca.mais_proximos(replace(QUALQUER, dy_min=0.08004), [selo("AAAA3", dy=0.08001)])[0]["faltou"]
    assert faltou == ["Dividendo está em 8,001%; você pediu no mínimo 8,004% ao ano"]


# ---------- sugerir ----------

def test_so_sugere_aprovada():
    selos = [selo(f"{n[:4].upper()}3", n) for n in ("quase", "atencao", "fora", "sem_dados")]
    assert sugerir(selos) == []
    assert codigos(sugerir([*selos, selo("AAAA3")])) == ["AAAA3"]


def test_nada_bom_da_lista_vazia():
    assert sugerir([]) == []


def test_no_maximo_3():
    compras = sugerir([selo(f"{c * 4}3", setor=c) for c in "ABCDE"])
    assert codigos(compras) == ["AAAA3", "BBBB3", "CCCC3"]
    assert sum(c.total for c in compras) == 50000 and min(c.total for c in compras) >= 10000


@pytest.mark.parametrize("valor,quantas", [(30000, 3), (29900, 2), (19900, 1), (5000, 1), (900, 0), (0, 0)])
def test_so_divide_quando_cada_parte_e_relevante(valor, quantas):
    selos = [selo(f"{c * 4}3", setor=c) for c in "ABCDE"]
    assert len(sugerir(selos, replace(QUALQUER, valor=valor))) == quantas


def test_total_nunca_passa_do_valor_do_mes():
    for precos in ((33.33, 47.11, 201.5), (499.99, 0.01, 1), (170, 170, 170), (166.67, 166.67, 166.67), (260, 250, 90)):
        compras = sugerir([selo(f"{c * 4}3", setor=c, preco=p) for c, p in zip("ABC", precos)])
        assert compras
    assert [c.cotas for c in sugerir([selo(f"{c * 4}3", setor=c, preco=166.67) for c in "ABC"])] == [1, 1]


def test_cota_mais_cara_que_o_valor_nao_e_sugerida():
    assert sugerir([selo("CARA3", preco=500.01)]) == []
    assert codigos(sugerir([selo("CARA3", preco=500.01), selo("BBBB3")])) == ["BBBB3"]
    assert sugerir([selo("CARA3", preco=500.0)])[0].cotas == 1


@pytest.mark.parametrize("preco", [None, 0, -1.0, 0.001, float("nan")])
def test_sem_preco_nunca_e_sugerida(preco):
    assert sugerir([selo("AAAA3", preco=preco)]) == []


def test_compra_que_estoura_15_ou_30_fica_de_fora():
    # R$ 10 mil: cada um só tem espaço para menos de uma cota
    analise = {**VAZIA, "por_ativo": {"AAAA3": 0.149, "BBBB3": 0.05, "DDDD3": 0.10},
               "por_setor": {"Alimentos": 0.149, "ENERGIA ELETRICA": 0.299, "Outro": 0.10}}
    selos = [selo("AAAA3", preco=50), selo("BBBB3", setor="Energia Elétrica", preco=50),
             selo("DDDD3", setor="Outro", preco=50)]
    assert codigos(sugerir(selos, analise=analise)) == ["DDDD3"]


def test_limite_conta_com_a_compra_e_a_borda_exata_ainda_pode():
    # 1.450 + 50 = 1.500 em 10.000: exatamente 15% depois da compra
    analise = {**VAZIA, "por_ativo": {"AAAA3": 1450 / 9950}, "por_setor": {"Alimentos": 1450 / 9950}}
    assert sugerir([selo("AAAA3", preco=50)], analise=analise, patrimonio=995_000)[0].cotas == 1
    assert sugerir([selo("AAAA3", preco=50.01)], analise=analise, patrimonio=995_000) == []


def test_duas_compras_do_mesmo_setor_somam_no_limite():
    analise = {**VAZIA, "por_setor": {"Alimentos": 0.28}}
    compras = sugerir([selo("AAAA3"), selo("BBBB3"), selo("CCCC3")], analise=analise)
    total = sum(c.total for c in compras)
    assert compras and (280_000 + total) / (CARTEIRA + total) <= 0.30


def test_limite_ja_estourado_so_bloqueia_aquele():
    analise = {**VAZIA, "por_ativo": {"AAAA3": 0.40, "BANC4": 0.05}, "por_setor": {"Alimentos": 0.05, "Bancos": 0.5}}
    selos = [selo("AAAA3"), selo("BANC4", tipo="financeira", setor="Bancos"), selo("CCCC3", setor="Papel")]
    assert codigos(sugerir(selos, analise=analise)) == ["CCCC3"]


def test_carteira_vazia_ou_pequena_usa_o_piso():
    assert sum(c.total for c in sugerir([selo("AAAA3")], patrimonio=0)) == 50000        # 15% de R$ 5.000 = 750
    analise = {**VAZIA, "por_ativo": {"AAAA3": 0.10}, "por_setor": {"Alimentos": 0.10}}
    assert sugerir([selo("AAAA3")], analise=analise, patrimonio=60_000)[0].total == 50_000


@pytest.mark.parametrize("titulo", ["AAAA3: 40% da carteira", "Setor Alimentos: 40% da carteira"])
def test_o_que_a_analise_diz_que_passou_nunca_e_sugerido_nem_com_o_piso(titulo):
    analise = {**VAZIA, "passou": [{"titulo": titulo, "texto": "", "numeros": {}}]}
    selos = [selo("AAAA3"), selo("AAAB3", setor="Papel")]
    assert codigos(sugerir(selos, analise=analise, patrimonio=60_000)) == ["AAAB3"]


def test_setor_desconhecido_nao_e_sugerido():
    assert sugerir([selo("AAAA3", setor=None)]) == []       # sem o setor não dá para conferir os 30%


def test_prefere_o_que_falta():
    selos = [selo("AAAA3", nota=1.0), selo("BBBB3", nota=1.0, setor="Papel"),
             selo("FUNA11", tipo="fii", nota=0.8), selo("BANC4", tipo="financeira", setor="Bancos", nota=0.85)]
    analise = falta("Nenhum fundo imobiliário", "Setores que costumam pagar dividendos")
    compras = sugerir(selos, analise=analise)
    assert codigos(compras) == ["BANC4", "FUNA11", "AAAA3"]     # o que já foi preenchido não puxa outro igual
    assert "fundos imobiliários" in compras[1].motivo and "costuma pagar dividendos" in compras[0].motivo


def test_prefere_quem_ajuda_na_meta_que_esta_baixa():
    lucro = {"chave": "lucro", "situacao": "passou"}
    selos = [selo("AAAA3", nota=1.0), selo("PAGA3", dy=0.11, setor="Papel"), selo("CRES3", itens=[lucro], setor="Aço")]
    assert codigos(sugerir(selos, analise=falta("Dividendos abaixo da meta")))[0] == "PAGA3"
    assert codigos(sugerir(selos, analise=falta("Crescimento abaixo da meta")))[0] == "CRES3"


def test_motivo_diz_o_que_nao_da_para_saber():
    lucro = {"chave": "lucro", "situacao": "passou"}
    banco = selo("BANC4", tipo="financeira", setor="Bancos", itens=[lucro])
    analise = falta("Setores que costumam pagar dividendos", "Crescimento abaixo da meta")
    motivo = sugerir([banco], analise=analise)[0].motivo
    assert "o lucro cresceu em 5 anos" in motivo and "sem setor" not in motivo
    analise["falta"][0]["numeros"] = {"quantidade": 0, "sem_setor": 2}
    analise["por_setor"] = {"Sem setor": 0.12}
    motivo = sugerir([banco], analise=analise)[0].motivo
    assert "Ações sem setor conhecido na carteira: 2; alguma pode ser de um desses" in motivo
    assert "12% da carteira está em ativos sem setor conhecido, que não entram na conta do limite de 30%" in motivo
    # quem não tem setor conhecido não é FII: na compra de FII o aviso não faz falta
    assert "sem setor" not in sugerir([selo("FUNA11", tipo="fii")], analise=analise)[0].motivo


def test_uma_compra_so_por_empresa():
    compras = sugerir([selo("AAAA3", nota=1.0), selo("AAAA4"), selo("AAAA11"), selo("BBBB3")])
    assert codigos(compras) == ["AAAA3", "BBBB3"]


# ---------- setor digitado ----------

NOMES = ("Bancos", "Intermediação Financeira", "Energia Elétrica", "Emp. Adm. Part. - Energia Elétrica",
         "Petróleo e Gás", "Saneamento, Serv. Água e Gás", "Seguradoras e Corretoras", "Seguridade", "Metalurgia e Siderurgia",
         "Telecomunicações", "Energia Solar", None)
OFICIAIS = [selo(f"{chr(65 + i) * 4}3", setor=n) for i, n in enumerate(NOMES)] + [selo("FUNA11", tipo="fii")]


@pytest.mark.parametrize("texto,nomes", [
    ("setor bancário", ["Bancos"]), ("Bancos", ["Bancos"]), ("empresas do setor de banco", ["Bancos"]),
    ("energia", ["Energia Elétrica", "Energia Solar"]), ("ENERGIA ELETRICA", ["Energia Elétrica"]),
    ("Emp. Adm. Part. - Energia Elétrica", ["Energia Elétrica"]),
    ("saneamento", ["Saneamento, Serv. Água e Gás"]), ("gás", ["Petróleo e Gás", "Saneamento, Serv. Água e Gás"]),
    ("seguro", ["Seguradoras e Corretoras", "Seguridade"]), ("seguradoras", ["Seguradoras e Corretoras", "Seguridade"]),
    ("Seguridade", ["Seguridade", "Seguradoras e Corretoras"]),         # o nome exato vem primeiro
    ("telecomunicação", ["Telecomunicações"]), ("telecom", ["Telecomunicações"]),
    ("fundos imobiliários", ["Fundos imobiliários"]), ("fundo imobiliario", ["Fundos imobiliários"]),
    ("FIIs", ["Fundos imobiliários"]),
    ("turismo", []), ("", []), ("setor de empresas", []), ("sem setor", []), ("e", []), ("ban", []),
])
def test_achar_setor(texto, nomes):
    assert busca.achar_setor(texto, OFICIAIS) == nomes


def test_achar_setor_so_devolve_o_que_existe_nos_selos():
    assert busca.achar_setor("bancos", [selo("AAAA3")]) == []
    assert busca.achar_setor("fundos imobiliários", [selo("AAAA3")]) == []


def test_pedido_com_varios_setores_aceita_qualquer_um():
    pedido = replace(QUALQUER, setor=busca.juntar_setores(busca.achar_setor("seguro", OFICIAIS)))
    assert codigos(busca.filtrar(pedido, OFICIAIS, VAZIA)) == ["GGGG3", "HHHH3"]
    assert busca.mais_proximos(pedido, OFICIAIS)[0]["faltou"] == [
        "O setor é Bancos; você pediu Seguradoras e Corretoras ou Seguridade"]
    assert busca.juntar_setores([]) is None


# nomes do cadastro da CVM (FCA 2026)
CVM = ("Agricultura (Açúcar, Álcool e Cana)", "Alimentos", "Bancos", "Comunicação e Informática",
       "Comércio (Atacado e Varejo)", "Emp. Adm. Part. - Const. Civil, Mat. Const. e Decoração",
       "Construção Civil, Mat. Constr. e Decoração", "Energia Elétrica", "Extração Mineral", "Farmacêutico e Higiene",
       "Hospedagem e Turismo", "Metalurgia e Siderurgia", "Papel e Celulose", "Petroquímicos e Borracha",
       "Petróleo e Gás", "Saneamento, Serv. Água e Gás", "Seguradoras e Corretoras", "Serviços Transporte e Logística",
       "Serviços médicos", "Telecomunicações")
SELOS_CVM = [selo(f"{chr(65 + i) * 4}3", setor=n) for i, n in enumerate(CVM)] + [selo("FUNA11", tipo="fii")]
CONSTRUCAO = ["Const. Civil, Mat. Const. e Decoração", "Construção Civil, Mat. Constr. e Decoração"]


@pytest.mark.parametrize("texto,nomes", [
    ("tecnologia", ["Comunicação e Informática"]), ("TI", ["Comunicação e Informática"]),
    ("tecnologia da informação", ["Comunicação e Informática"]),
    ("saúde", ["Farmacêutico e Higiene", "Serviços médicos"]), ("hospitais", ["Farmacêutico e Higiene", "Serviços médicos"]),
    ("mineração", ["Extração Mineral"]), ("mineradoras", ["Extração Mineral"]),
    ("construção", CONSTRUCAO), ("construtoras", CONSTRUCAO), ("construção civil", CONSTRUCAO),
    (CONSTRUCAO[0], CONSTRUCAO), (CONSTRUCAO[1], CONSTRUCAO[::-1]),
    ("petróleo", ["Petróleo e Gás"]), ("combustíveis", ["Petróleo e Gás"]),
    ("varejo", ["Comércio (Atacado e Varejo)"]), ("lojas", ["Comércio (Atacado e Varejo)"]),
    ("telecom", ["Telecomunicações"]), ("telefonia", ["Telecomunicações"]),
    ("agro", ["Agricultura (Açúcar, Álcool e Cana)"]), ("agronegócio", ["Agricultura (Açúcar, Álcool e Cana)"]),
    ("papel e celulose", ["Papel e Celulose"]), ("celulose", ["Papel e Celulose"]),
    ("transportes", ["Serviços Transporte e Logística"]), ("rodovias", ["Serviços Transporte e Logística"]),
    # dois setores numa frase, na ordem em que foram escritos
    ("energia e bancos", ["Energia Elétrica", "Bancos"]), ("setor de bancos E energia", ["Bancos", "Energia Elétrica"]),
    ("energia, saneamento", ["Energia Elétrica", "Saneamento, Serv. Água e Gás"]),
    ("bancos, seguros e fundos imobiliários", ["Bancos", "Seguradoras e Corretoras", "Fundos imobiliários"]),
    ("saúde e hospitais", ["Farmacêutico e Higiene", "Serviços médicos"]),
    ("energia e astronomia", ["Energia Elétrica"]), ("energia e", ["Energia Elétrica"]),
    # a frase inteira já é o nome de um setor: não divide
    ("petróleo e gás", ["Petróleo e Gás"]), ("água e gás", ["Saneamento, Serv. Água e Gás"]),
    ("saneamento, serv. água e gás", ["Saneamento, Serv. Água e Gás"]),
    ("astronomia", []), (", e", []),
])
def test_achar_setor_com_os_nomes_da_cvm(texto, nomes):
    assert busca.achar_setor(texto, SELOS_CVM) == nomes


# ---------- dividendo que está saindo da conta ----------

def test_dividendo_que_cai_do_minimo_em_30_dias_nao_e_sugerido():
    cai = selo("PLAN3", dy=0.1128, dy_12m_em_30_dias=0.0, maior_pagamento_12m=1.0)
    assert sugerir([cai]) == []
    assert codigos(sugerir([cai, selo("AAAA3", nota=0.8, dy_12m_em_30_dias=0.06)])) == ["AAAA3"]    # na borda pode
    assert sugerir([selo("BANC4", tipo="financeira", dy_12m_em_30_dias=0.0599)]) == []
    # selo guardado antes desta conta, ou sem dado: não trava
    assert sugerir([selo("AAAA3")]) and sugerir([selo("AAAA3", dy_12m_em_30_dias=None)])
    assert sugerir([selo("FUNA11", tipo="fii", dy_12m_em_30_dias=None)])


def test_ressalva_do_dividendo():
    ressalva = lambda **k: busca.ressalva_dividendo(selo("AAAA3", **k), LIMITES)
    assert ressalva(dy=0.1128, dy_12m_em_30_dias=0.0, maior_pagamento_12m=1.0) == (
        "Atenção: o dividendo de 12 meses cai de 11,28% para 0% em 30 dias, se não vier outro pagamento, "
        "porque pagamento antigo sai da conta.")
    assert "de 6% para 5,999%" in ressalva(dy=0.06, dy_12m_em_30_dias=0.05999, maior_pagamento_12m=0.3)
    unico = "Quase todo o dividendo do ano veio de um pagamento só."
    assert ressalva(dy=0.10, dy_12m_em_30_dias=0.10, maior_pagamento_12m=0.80) == unico
    assert ressalva(dy=0.03, dy_12m_em_30_dias=0.0, maior_pagamento_12m=1.0) == unico       # já estava abaixo do mínimo
    assert ressalva(dy=0.10, dy_12m_em_30_dias=0.08, maior_pagamento_12m=0.79) is None
    assert ressalva() is None and ressalva(dy=None) is None
    assert busca.ressalva_dividendo(selo("FUNA11", tipo="fii"), LIMITES) is None


def test_motivo_avisa_do_pagamento_unico():
    com = sugerir([selo("AAAA3", dy_12m_em_30_dias=0.08, maior_pagamento_12m=0.9)])[0].motivo
    assert com.endswith("Quase todo o dividendo do ano veio de um pagamento só.")
    assert "pagamento só" not in sugerir([selo("AAAA3", dy_12m_em_30_dias=0.08, maior_pagamento_12m=0.5)])[0].motivo


# ---------- lista e contagem ----------

def test_primeiros_alterna_acao_e_fii_e_completa_com_o_outro_grupo():
    acoes = [selo(f"{c * 4}3", nota=0.8) for c in "ABC"]
    fiis = [selo(f"FUN{c}11", tipo="fii", nota=1.0) for c in "ABCDEFGHIJKL"]
    passaram = busca.filtrar(QUALQUER, [*acoes, *fiis], VAZIA)
    assert codigos(passaram)[:3] == ["FUNA11", "FUNB11", "FUNC11"]          # filtrar não mudou
    assert codigos(busca.primeiros(QUALQUER, passaram)) == [
        "AAAA3", "FUNA11", "BBBB3", "FUNB11", "CCCC3", "FUNC11", "FUND11", "FUNE11", "FUNF11", "FUNG11"]
    assert codigos(busca.primeiros(QUALQUER, passaram, n=3)) == ["AAAA3", "FUNA11", "BBBB3"]
    assert codigos(busca.primeiros(QUALQUER, passaram[:2])) == ["FUNA11", "FUNB11"]
    assert codigos(busca.primeiros(QUALQUER, busca.filtrar(QUALQUER, [*acoes, fiis[0]], VAZIA))) == [
        "AAAA3", "FUNA11", "BBBB3", "CCCC3"]
    assert busca.primeiros(replace(QUALQUER, tipo="fiis"), passaram[:4]) == passaram[:4]
    assert busca.primeiros(QUALQUER, []) == []


def test_primeiros_so_alterna_dentro_do_mesmo_selo():
    selos = [selo("AAAA3"), selo("BBBB3", "quase", 0.7), selo("CCCC3", "quase", 0.6), selo("DDDD3", "atencao", 0.5),
             *(selo(f"FUN{c}11", tipo="fii") for c in "ABC"), selo("FUND11", "quase", 0.7, tipo="fii")]
    passaram = busca.filtrar(QUALQUER, selos, VAZIA)
    assert codigos(busca.primeiros(QUALQUER, passaram)) == [
        "AAAA3", "FUNA11", "FUNB11", "FUNC11", "BBBB3", "FUND11", "CCCC3", "DDDD3"]
    assert codigos(busca.primeiros(QUALQUER, passaram, n=4)) == ["AAAA3", "FUNA11", "FUNB11", "FUNC11"]


def test_contar():
    selos = [selo("AAAA3"), selo("BBBB3", "quase"), selo("FUNA11", tipo="fii")]
    assert busca.contar(selos) == {"total": 3, "aprovadas": 2}
    assert busca.contar([]) == {"total": 0, "aprovadas": 0}


def test_cai_do_minimo_tem_nome_publico():
    assert busca.cai_do_minimo(selo("PLAN3", dy=0.1128, dy_12m_em_30_dias=0.0), LIMITES)
    assert busca._cai_do_minimo is busca.cai_do_minimo          # o site ainda usa o nome antigo
