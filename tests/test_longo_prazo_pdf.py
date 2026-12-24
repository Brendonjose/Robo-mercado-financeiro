"""PDF do mês: abre, tem acentos, funciona com lista vazia e com texto comprido. Dados inventados."""

import io
from dataclasses import replace
from datetime import date

import pytest
from pypdf import PdfReader

from cerebro.longo_prazo import ciclo, mercado, objetivo, textos
from cerebro.longo_prazo.selo import carregar_limites
from cerebro.relatorios import longo_prazo_pdf
from tests.test_busca import selo
from tests.test_ciclo import CAI, JANEIRO, SAINDO, con, con_m, item, selos  # noqa: F401  (fixtures)


def _texto(rel):
    paginas = PdfReader(io.BytesIO(longo_prazo_pdf.gerar(rel))).pages
    return " ".join(" ".join(p.extract_text().split()) for p in paginas), len(paginas)


@pytest.fixture
def rel(con, con_m, selos):  # noqa: F811
    mercado.fonte_ok(con_m, "CVM (balanços)", "2026-09-30")
    objetivo.gravar(con, JANEIRO)
    return ciclo.montar_relatorio(con, con_m, date(2027, 1, 20))


def test_pdf_abre_com_acento_e_com_lista_vazia(con, con_m, selos, rel):  # noqa: F811
    texto, _ = _texto(rel)
    for trecho in ("janeiro de 2027", "Sugestão", "TAEE11", "R$ 35,10", "19/01/2027", "Preço: R$ 35,00", "Quase lá",
                   "Dividendos", "CVM (balanços)", "30/09/2026", textos.AVISO_FIXO):
        assert trecho in texto, trecho
    assert "IA" not in texto.split()
    selos.clear()
    texto, _ = _texto(ciclo.montar_relatorio(con, con_m, date(2027, 1, 20)))
    assert "espere" in texto and textos.AVISO_FIXO in texto


def test_pdf_mostra_os_mais_proximos(con, con_m, rel):  # noqa: F811
    objetivo.gravar(con, replace(JANEIRO, tipo="acoes", pl_max=2.0))
    texto, _ = _texto(ciclo.montar_relatorio(con, con_m, date(2027, 1, 20)))
    assert "mais próximos" in texto and "você pediu no máximo 2" in texto


def test_pdf_mostra_contagem_ressalva_e_por_que_a_sugestao_difere(con, con_m, selos, rel):  # noqa: F811
    selos.append(selo("PLAN3", **SAINDO))
    rel = ciclo.montar_relatorio(con, con_m, date(2027, 1, 20))
    texto, _ = _texto(rel)
    assert "4 com selo Aprovada, de 5 que cabem no pedido" in texto
    assert CAI in texto and textos.por_que_difere(rel["objetivo"]) in texto and "alterna ações" in texto
    velho = {k: v for k, v in rel.items() if k not in ("aprovadas", "ressalvas")}
    assert "5 cabem no pedido" in _texto(velho)[0]


def test_pdf_mostra_inteiro_o_motivo_de_esperar(rel):
    rel["compras"], rel["espere"] = [], ciclo.frase_das_causas({c: 12 for c in ciclo.CAUSAS}, 5000000, carregar_limites())
    assert rel["espere"] in _texto(rel)[0]


def test_pdf_com_texto_da_ia_marcado(rel):
    rel["textos_ia"] = {"TAEE11": "Transmite energia.", "carteira": "Carteira concentrada."}
    texto, _ = _texto(rel)
    assert "Transmite energia." in texto and "Carteira concentrada." in texto and "escrito por IA" in texto


def test_pdf_com_tudo_comprido(con, con_m, selos, rel):  # noqa: F811
    selos.extend({**selo(f"EMP{chr(65 + n)}3", itens=[item(nome=f"Item {k}") for k in range(7)]),
                  "nome": "Companhia de nome bem comprido " * 4} for n in range(20))
    cheio = ciclo.montar_relatorio(con, con_m, date(2027, 1, 20))
    cheio["analise"]["estrategia"] = ["Frase comprida da estratégia. " * 20] * 6
    texto, paginas = _texto(cheio)
    assert "e mais 14" in texto and 2 <= paginas <= 8 and textos.AVISO_FIXO in texto
