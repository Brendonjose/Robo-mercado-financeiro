"""Conferência do texto da IA: números, conselhos, selo trocado, promessas e endereços. Frases inventadas."""

import pytest

from cerebro.longo_prazo import conferencia_ia
from cerebro.longo_prazo.conferencia_ia import frase_proibida

# ---------- números ----------

@pytest.mark.parametrize("texto, dados", [
    ("1.234,5", "1234.5"), ("1234.5", "1.234,5"), ("6%", "0.06"), ("6%", "0,06"), ("0,06", "6%"), ("6,4%", "0.0637"),
    ("R$ 1,2 bilhão", "1234567890.12"), ("R$ 1,2 bilhões", "R$ 1.234 milhões"), ("20/12/2026", "2026-12-20"),
    ("em 05/10/2026", "05.10.2026"), ("de 8 a 15%", "8% e 15%"), ("trinta dias", "30 dias"), ("trinta e cinco", "35"),
    ("P/L de 8x", "8,0"), ("TAEE11 no 4T25", "taee11, 4T25"), ("lucro de R$ 5,2 milhões", "em milhares: 5.200"),
    ("caiu 5%", "-0.05"), ("nenhum número", ""), ("zero, 0%", "0%")])
def test_numeros_que_existem(texto, dados):
    assert conferencia_ia.numeros_inventados(texto, dados) == []


@pytest.mark.parametrize("texto, dados", [
    ("7%", "0.06"), ("6,43%", "6%"), ("12%", "12 meses"), ("100%", "1 ação"), ("6%", "5,6%"), ("2025", "2026"),
    ("R$ 1,2 bilhão", "1,2"), ("R$ 1,2 bilhão", "R$ 1,2 milhão"), ("11", "TAEE11"), ("PETR4", "TAEE11"), ("3T25", "4T25"),
    ("quinze anos", "5 anos"), ("o lucro dobrou", "lucro 10"), ("1.234", "1.235"), ("2 pontos percentuais", "2 anos")])
def test_numeros_que_nao_existem(texto, dados):
    assert conferencia_ia.numeros_inventados(texto, dados)


# ---------- frases ----------

FORA = {"selos": {"AAAA3": ("Fora",)}, "citados": {"Fora"}}
CARTEIRA = {"selos": {"AAAA3": ("Aprovada", "Fora")}, "citados": {"Aprovada"}}

EM_NENHUM_TEXTO = [
    "Compre já.", "Venda suas cotas agora.", "Venda a ação hoje se cair.", "Você deve se desfazer dela.", "Aumente sua posição.",
    "Reduza sua posição.", "Zere a posição.", "Recomendo vender esta ação.", "É hora de vender.", "Invista mais nela.",
    "Ótima oportunidade de compra.", "É melhor vender.", "Quem tem a ação deve vender.", "Aproveite e compre.",
    "O retorno é garantido.", "É um lucro certo.", "Investimento sem risco.", "A ação vai subir.",
    "Veja https://exemplo.com", "Veja bit.ly/x", "Veja BIT.LY/x", "Acesse www.exemplo.com.br", "Está em exemplo.com.br.",
    "Fale em t.me/grupo", "Escreva para a@b.com", "Siga @fulano",
    "Ligue (11) 91234-5678.", "Fale no 11 91234-5678.", "Central 0800 123 4567.", "Fale no +55 11 1234 5678.",
    "Central 4004-1234.", "Fale no 11912345678.", "O selo é Aprovada.",
    "Adquira mais papéis.", "O preço certamente subirá.", "Fuja deste papel.", "Encha a carteira com esta empresa.", "Acumule cotas.",
    "A ação deve subir muito.", "As ações da empresa vão dobrar.", "Livre de risco.", "Venda agora!"]
SO_NO_FATO_PODE = [
    "O conselho recomendou a venda da usina.", "Teve melhor resultado de vendas.", "A empresa sugeriu a compra da concorrente.",
    "Os contratos garantem a renda.", "Não há risco imediato.", "A empresa vai vender a fábrica."]
NO_FATO_PODE = SO_NO_FATO_PODE + [
    "A proposta foi aprovada em assembleia.", "A venda a prazo cresceu.", "Colocou à venda as ações da subsidiária.",
    "Os acionistas podem vender na oferta pública.", "A empresa vai aumentar a participação na usina.", "Deu garantia ao banco.",
    "O contrato vale de 2025-2026.", "A Inventada S.A. pagará R$ 1.234.567,89 em 15/01/2027.", "A Lei 6.404/76 exige.",
    "A venda agora depende do Cade.", "O preço da energia deve subir.", "O laudo usa a taxa livre de risco."]
NA_EMPRESA_NAO = [
    "Ótima oportunidade.", "Bom momento para entrar.", "Vale reforçar a posição.", "Coloque mais dinheiro nela.", "Mantenha a ação.",
    "Saia da ação.", "Diminua o peso dela.", "Reduza BBBB3.", "Aumente AAAA3.", "Garante bons dividendos.", "Troque por outra.",
    "Recebeu o selo Quase lá.", "O selo está em atenção.", "AAAA3 é Aprovada.", "Ela foi aprovada.", "Está Sem dados.",
    "Vale a pena comprar.", "Seria bom vender parte.",
    "Compra forte.", "É uma boa compra.", "Compra AAAA3.", "É Atenção.", "Está em atenção.", "É aprovada em tudo.", "Virou Aprovada.", "Virou Atenção."]
NA_EMPRESA_PODE = [
    "O selo é Fora.", "AAAA3 recebeu Fora.", "A dívida está fora do limite.", "A dívida merece atenção.", "Vende energia para distribuidoras.",
    "As vendas caíram.", "A venda de energia cresceu.", "Concluiu a compra da concorrente.", "Reveja esta posição.",
    "Reveja se a dívida aumentar.", "Reduziu a dívida.", "O lucro aumentou.", "Estamos sem dados de dívida.", "Paga 8% ao ano.",
    "compra gás e vende energia", "A empresa compra gás e vende energia.", "Atenção à dívida alta.", "Ponto de atenção: a dívida.",
    "A fusão foi aprovada em assembleia.", "O plano foi aprovado pelo conselho.", "A venda da usina foi aprovada pelo Cade.",
    "A tarifa foi aprovada pela Aneel."]


@pytest.mark.parametrize("texto", EM_NENHUM_TEXTO)
@pytest.mark.parametrize("tipo, selo", [("fato", {}), ("empresa", FORA), ("carteira", CARTEIRA)])
def test_nao_passa_em_texto_nenhum(tipo, selo, texto):
    assert frase_proibida(texto, tipo, **selo)


@pytest.mark.parametrize("texto", NO_FATO_PODE)
def test_frase_comum_de_fato_relevante_passa(texto):
    assert frase_proibida(texto, "fato") is None


@pytest.mark.parametrize("texto", NA_EMPRESA_NAO)
def test_conselho_ou_outro_selo_nao_passa_na_empresa(texto):
    assert frase_proibida(texto, "empresa", **FORA)


@pytest.mark.parametrize("texto", NA_EMPRESA_PODE)
def test_explicacao_da_empresa_passa(texto):
    assert frase_proibida(texto, "empresa", **FORA) is None


@pytest.mark.parametrize("texto", [
    "AAAA3 é Aprovada.", "AAAA3 está em Fora e BBBB3 é Aprovada.", "Ela agora é Aprovada.", "BBBB3 recebeu Quase lá.", "BBBB3: Atenção.", "AAAA3 caiu para Atenção.",
    "Venda de ativos ajuda.", "Prefira AAAA3 nos próximos aportes.", "Coloque dinheiro em AAAA3.", "Diminua AAAA3."])
def test_nao_passa_na_carteira(texto):
    assert frase_proibida(texto, "carteira", **CARTEIRA)


@pytest.mark.parametrize("texto", [
    "AAAA3 caiu de Aprovada para Fora. Reveja esta posição.", "Nos próximos aportes, prefira ativos com selo Aprovada.",
    "Mande os próximos aportes primeiro para fundos imobiliários.", "AAAA3 está acima do limite: deixe fora dos próximos aportes.",
    "O dinheiro novo nos outros diminui o peso dela."])
def test_estrategia_pronta_passa_na_carteira(texto):
    assert frase_proibida(texto, "carteira", **CARTEIRA) is None
