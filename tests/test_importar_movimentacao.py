"""Um envio só: Movimentação, Negociação ou a planilha, sem repetir nada e sem número errado calado."""

import itertools

import openpyxl
import pytest

from cerebro.investimentos import banco, carteira, importar
from cerebro.investimentos.importar_b3 import dia_do_negocio
from tests.movimentacao_inventada import (LIQ, compra, dividendo, emprestimo, estragar_dimensao, linha, movimentacao, negociacao,
                                          planilha, saida)
from tests.test_web import _texto, con, site  # noqa: F401  (fixtures)


@pytest.fixture
def mov(con, tmp_path):  # noqa: F811
    n = itertools.count()
    return lambda *linhas: importar.importar_arquivo(con, movimentacao(tmp_path / f"m{next(n)}.xlsx", *linhas))


def _ops(con):  # noqa: F811
    return [(o["data"], o["ticker"], o["operacao"], o["quantidade"], o["preco"]) for o in reversed(banco.operacoes(con))]


def _provs(con):  # noqa: F811
    return [(p["data"], p["ticker"], p["tipo"], p["valor"]) for p in reversed(banco.proventos(con))]


def _cotas(con, papel="ABCD3"):  # noqa: F811
    return next((p.quantidade for p in carteira.calcular(con) if p.ticker == papel), 0)


def _duvidas(r):
    return " ".join(f"{d['titulo']} {d['texto']} {d['fazer']}" for d in r["duvidas"])


# ---------------------------------------------------------------- o que entra
def test_dia_do_negocio():
    assert dia_do_negocio("2026-02-18") == "2026-02-12"         # Carnaval no meio
    assert dia_do_negocio("2026-03-12") == "2026-03-10"
    assert dia_do_negocio("2026-03-09") == "2026-03-05"         # fim de semana no meio


def test_compras_vendas_e_dividendos_de_uma_vez(con, mov):  # noqa: F811
    r = mov(saida("20/03/2026", "ABCD3", 4, 25), dividendo("16/03/2026", "ABCD3", 8.5, "Juros Sobre Capital Próprio"),
            dividendo("13/03/2026", "WXYZ11", 5, "Rendimento"), compra("18/02/2026", "ABCD3", 10, 20.5))
    assert _ops(con) == [("2026-02-12", "ABCD3", "compra", 10, 2050), ("2026-03-18", "ABCD3", "venda", 4, 2500)]
    assert _provs(con) == [("2026-03-13", "WXYZ11", "Rendimento", 500), ("2026-03-16", "ABCD3", "JCP", 850)]
    assert (len(r["operacoes"]), len(r["proventos"]), r["duvidas"], r["erro"]) == (2, 2, [], "")
    assert con.execute("SELECT COUNT(*) FROM fin_lancamentos").fetchone()[0] == 0      # saldo das contas intacto


def test_nao_viram_operacao_nem_dividendo(con, mov):  # noqa: F811
    r = mov(linha("Debito", "10/03/2026", "Transferência", "ABCD3", 10), linha("Credito", "10/03/2026", "Transferência", "ABCD3", 10),
            *(linha(es, "10/03/2026", f"{nome} - Transferido", "ABCD3", 10, 1) for es in ("Debito", "Credito")
              for nome in ("Juros Sobre Capital Próprio", "Dividendo", "Rendimento")),
            *(linha("Credito", "11/03/2026", nome, "ABCD3", 1, 2) for nome in
              ("Bonificação em Ativos", "Fração em Ativos", "Leilão de Fração", "Atualização", "Direito de Subscrição", "Incorporação")))
    assert _ops(con) == [] and _provs(con) == []
    motivos = " ".join(f["motivo"] for f in r["fora"])
    for palavra in ("custódia", "mudaram de lugar", "Bonificação", "direitos", "Incorporação"):
        assert palavra in motivos, palavra
    assert sum(f["qtd"] for f in r["fora"]) == 14


def test_codigo_desconhecido_com_preco_e_duvida(con, mov):  # noqa: F811
    r = mov(compra("12/03/2026", "ABCD12", 5, 1.5), linha("Credito", "12/03/2026", LIQ, "B3SA3", 5, 12))
    assert [o[1] for o in _ops(con)] == ["B3SA3"] and "ABCD12" in _duvidas(r)


def test_venda_sem_a_compra_avisa(con, mov):  # noqa: F811
    r = mov(saida("20/03/2026", "ABCD3", 4, 25))
    assert len(_ops(con)) == 1 and "falta uma compra" in _duvidas(r)


# ---------------------------------------------------------------- empréstimo
def test_emprestimo_que_vai_e_volta_duas_vezes(con, mov):  # noqa: F811
    r = mov(compra("05/01/2026", "ABCD3", 3, 20), emprestimo("02/02/2026", "ABCD3", 3), saida("02/02/2026", "ABCD3", 3),
            compra("16/03/2026", "ABCD3", 3, 21), saida("17/03/2026", "ABCD3", 3), emprestimo("17/03/2026", "ABCD3", 3),
            compra("20/04/2026", "ABCD3", 3, 22))
    assert _cotas(con) == 3 and len(_ops(con)) == 1 and r["duvidas"] == []
    texto = " ".join(i for f in r["fora"] for i in f["itens"])
    assert texto.count("emprestad") >= 2 and "16/03/2026" in texto and "20/04/2026" in texto


def test_renovacao_no_mesmo_dia(con, mov):  # noqa: F811
    r = mov(emprestimo("02/02/2026", "ABCD3", 3), saida("02/02/2026", "ABCD3", 3), saida("16/03/2026", "ABCD3", 3),
            compra("16/03/2026", "ABCD3", 3, 21), emprestimo("16/03/2026", "ABCD3", 3), compra("20/04/2026", "ABCD3", 3, 22))
    assert _ops(con) == [] and r["duvidas"] == []


def test_saida_sem_preco_e_sem_emprestimo_e_duvida(con, mov):  # noqa: F811
    r = mov(saida("02/02/2026", "ABCD3", 3), compra("16/03/2026", "ABCD3", 3, 21), emprestimo("16/03/2026", "WXYZ3", 3))
    assert _ops(con) == [] and len(r["duvidas"]) == 2           # a saída e a entrada que pode ser a volta
    banco.registrar_operacao(con, "2026-01-05", "ABCD3", "compra", 3, 2000)
    banco.registrar_operacao(con, "2026-01-29", "ABCD3", "venda", 3, 2100)     # a pessoa respondeu: foi venda
    r = mov(saida("02/02/2026", "ABCD3", 3))
    assert r["duvidas"] == [] and len(_ops(con)) == 2


def test_devolucao_de_emprestimo_de_antes_do_arquivo(con, mov):  # noqa: F811
    """O arquivo começa com a volta, e em seguida as ações são emprestadas de novo."""
    r = mov(compra("16/03/2026", "ABCD3", 3, 21), saida("17/03/2026", "ABCD3", 3), emprestimo("17/03/2026", "ABCD3", 3),
            compra("20/04/2026", "ABCD3", 3, 22))
    assert _ops(con) == [] and len(r["duvidas"]) == 1 and "12/03/2026" in _duvidas(r)
    banco.registrar_operacao(con, "2026-03-12", "ABCD3", "compra", 3, 2100)    # era compra: lançou, e a dúvida acaba
    r = mov(compra("16/03/2026", "ABCD3", 3, 21), saida("17/03/2026", "ABCD3", 3), emprestimo("17/03/2026", "ABCD3", 3))
    assert r["duvidas"] == [] and _cotas(con) == 3


def test_emprestimo_e_volta_em_arquivos_separados(con, mov):  # noqa: F811
    ida, volta = [emprestimo("02/02/2026", "ABCD3", 3), saida("02/02/2026", "ABCD3", 3)], compra("16/04/2026", "ABCD3", 3, 21)
    assert mov(*ida)["duvidas"] == []
    r = mov(volta)                                              # nenhum sinal de empréstimo neste arquivo
    assert _ops(con) == [] and "emprestad" in _duvidas(r)
    assert mov(*ida, volta)["duvidas"] == [] and _ops(con) == []


def test_volta_enviada_antes_da_ida_e_mostrada(con, mov):  # noqa: F811
    ida, volta = [emprestimo("02/02/2026", "ABCD3", 3), saida("02/02/2026", "ABCD3", 3)], compra("16/04/2026", "ABCD3", 3, 21)
    mov(volta)
    assert _cotas(con) == 3                                     # sozinha, é igual a uma compra
    assert "devolução" in _duvidas(mov(*ida))
    assert "devolução" in _duvidas(mov(*ida, volta))


def test_compra_durante_o_emprestimo(con, mov):  # noqa: F811
    r = mov(emprestimo("02/02/2026", "ABCD3", 3), saida("02/02/2026", "ABCD3", 3), compra("16/03/2026", "ABCD3", 10, 21),
            compra("17/04/2026", "ABCD3", 2, 21))
    assert _cotas(con) == 10                                    # 10 não cabem no empréstimo de 3
    assert len(r["duvidas"]) == 1 and "2" in r["duvidas"][0]["texto"]       # 2 podem ser uma devolução em partes


# ---------------------------------------------------------------- nada em dobro: compras e vendas
def _fontes(pasta):
    return {"mov": movimentacao(pasta / "m.xlsx", compra("12/03/2026", "ABCD3", 15, 20.33), saida("20/03/2026", "ABCD3", 5, 25),
                                dividendo("16/03/2026", "ABCD3", 8.5, "Juros Sobre Capital Próprio", 15),
                                dividendo("16/03/2026", "WXYZ11", 8.5, "Rendimento")),
            "neg": negociacao(pasta / "n.xlsx", ("10/03/2026", "Compra", "ABCD3F", 10, 20), ("10/03/2026", "Compra", "ABCD3F", 5, 21),
                              ("18/03/2026", "Venda", "ABCD3F", 5, 25)),
            "plan": planilha(pasta / "p.xlsx", [("Compra", "11/03/2026", "ABCD3", 15, 20.34), ("Venda", "18/03/2026", "ABCD3", 5, 25)],
                             [(None, "16/03/2026", "Rendimento", "-", 8.5), (None, "16/03/2026", "Juros Sobre Capital Próprio", "-", 10)])}


@pytest.mark.parametrize("ordem", list(itertools.permutations(["mov", "neg", "plan"])))
def test_qualquer_ordem_e_repeticao(con, tmp_path, ordem):  # noqa: F811
    fontes = _fontes(tmp_path)
    for nome in ordem + ordem:
        r = importar.importar_arquivo(con, fontes[nome])
        assert r["duvidas"] == [], (nome, r["duvidas"])
    assert _cotas(con) == 10
    provs = _provs(con)
    assert len(provs) == 2 and {p[1] for p in provs} == {"ABCD3", "WXYZ11"}


def test_lancamento_a_mao_nao_repete(con, mov):  # noqa: F811
    banco.registrar_operacao(con, "2026-03-10", "ABCD3", "compra", 10, 2001)
    banco.registrar_provento(con, "2026-03-16", "ABCD3", "Dividendo", 851, origem="telegram")
    r = mov(compra("12/03/2026", "ABCD3", 10, 20), dividendo("16/03/2026", "ABCD3", 8.5))
    assert (len(_ops(con)), len(_provs(con))) == (1, 1) and (r["operacoes_ja"], r["proventos_ja"]) == (1, 1)


def test_quantidade_diferente_no_dia_e_duvida(con, mov):  # noqa: F811
    banco.registrar_operacao(con, "2026-03-10", "ABCD3", "compra", 10, 2000)
    arquivo = compra("12/03/2026", "ABCD3", 15, 21)
    r = mov(arquivo)
    assert _cotas(con) == 10 and len(r["duvidas"]) == 1
    t = _duvidas(r)
    assert "15" in t and "10" in t and "5 a R$ 23,00" in t      # (15 x 21 - 10 x 20) / 5
    banco.registrar_operacao(con, "2026-03-10", "ABCD3", "compra", 5, 2300)    # fez o que a página pediu
    assert mov(arquivo)["duvidas"] == [] and _cotas(con) == 15


def test_mesma_quantidade_com_preco_longe_e_duvida(con, mov):  # noqa: F811
    banco.registrar_operacao(con, "2026-03-10", "ABCD3", "compra", 10, 2000)
    r = mov(compra("12/03/2026", "ABCD3", 10, 22))
    assert len(_ops(con)) == 1 and "R$ 20,00" in _duvidas(r) and "R$ 22,00" in _duvidas(r)


def test_compras_iguais_em_dias_seguidos_entram_as_duas(con, mov):  # noqa: F811
    banco.registrar_operacao(con, "2026-03-10", "ABCD3", "compra", 10, 2000)
    r = mov(compra("12/03/2026", "ABCD3", 10, 20), compra("13/03/2026", "ABCD3", 10, 20))
    assert _cotas(con) == 20 and r["duvidas"] == [] and len(r["operacoes"]) == 1


def test_dia_vizinho_fora_do_arquivo_e_duvida(con, mov):  # noqa: F811
    """O arquivo começa no dia seguinte ao da compra do site: pode ser a mesma ou outra."""
    banco.registrar_operacao(con, "2026-03-10", "ABCD3", "compra", 10, 2000)
    r = mov(compra("13/03/2026", "ABCD3", 10, 20))
    assert _cotas(con) == 10 and "10/03/2026" in _duvidas(r) and "11/03/2026" in _duvidas(r)
    banco.registrar_operacao(con, "2026-03-11", "ABCD3", "compra", 10, 2000)
    assert mov(compra("13/03/2026", "ABCD3", 10, 20))["duvidas"] == []


def test_dia_vizinho_dentro_do_arquivo_ja_existe_e_aparece(con, mov):  # noqa: F811
    banco.registrar_operacao(con, "2026-03-10", "ABCD3", "compra", 10, 2000)
    r = mov(compra("05/03/2026", "WXYZ3", 1, 9), compra("13/03/2026", "ABCD3", 10, 20))
    assert _cotas(con) == 10 and r["duvidas"] == [] and len(r["outro_dia"]) == 1


def test_datas_todas_um_dia_atras(con, mov):  # noqa: F811
    """No site 10 e 11; no arquivo 11 e 12. Casar só o dia igual deixaria uma compra a mais."""
    for dia in ("2026-03-10", "2026-03-11"):
        banco.registrar_operacao(con, dia, "ABCD3", "compra", 10, 2000)
    r = mov(compra("05/03/2026", "WXYZ3", 1, 9), compra("13/03/2026", "ABCD3", 10, 20), compra("16/03/2026", "ABCD3", 10, 20))
    assert _cotas(con) == 20 and len(r["duvidas"]) == 1


def test_lancada_a_mao_com_a_data_da_liquidacao_e_duvida(con, mov):  # noqa: F811
    banco.registrar_operacao(con, "2026-03-12", "ABCD3", "compra", 10, 2000)
    r = mov(compra("12/03/2026", "ABCD3", 10, 20), compra("20/03/2026", "WXYZ3", 1, 9))
    assert _cotas(con) == 10 and "12/03/2026" in _duvidas(r)


def test_linha_nova_no_mesmo_dia_da_mesma_fonte(con, tmp_path):  # noqa: F811
    um = ("Compra", "10/03/2026", "ABCD3", 10, 20)
    importar.importar_arquivo(con, planilha(tmp_path / "a.xlsx", [um]))
    r = importar.importar_arquivo(con, planilha(tmp_path / "b.xlsx", [um, um]))
    assert _cotas(con) == 20 and r["duvidas"] == [] and len(r["operacoes"]) == 1


# ---------------------------------------------------------------- nada em dobro: dividendos
def test_dividendo_sem_papel_ganha_o_papel(con, mov):  # noqa: F811
    banco.registrar_provento(con, "2026-03-16", None, "Dividendo", 850, chave="x")
    arquivo = [dividendo("16/03/2026", "ABCD3", 8.5), dividendo("16/03/2026", "WXYZ3", 8.51)]
    mov(*arquivo)
    assert sorted(_provs(con)) == [("2026-03-16", "ABCD3", "Dividendo", 850), ("2026-03-16", "WXYZ3", "Dividendo", 851)]
    assert mov(*arquivo)["proventos_ja"] == 2


@pytest.mark.parametrize("dia, bruto, liquido", [("16/06/2025", 1000, 8.5), ("16/03/2026", 1000, 8.25)])
def test_jcp_bruto_no_site_e_liquido_na_b3(con, mov, dia, bruto, liquido):  # noqa: F811
    iso = f"{dia[6:]}-{dia[3:5]}-{dia[:2]}"
    banco.registrar_provento(con, iso, "ABCD3", "JCP", bruto)
    mov(dividendo(dia, "ABCD3", liquido, "Juros Sobre Capital Próprio"))
    assert len(_provs(con)) == 1
    mov(dividendo(dia, "ABCD3", 4, "Juros Sobre Capital Próprio"))
    assert len(_provs(con)) == 2


def test_dividendos_iguais_de_papeis_diferentes_entram(con, mov):  # noqa: F811
    mov(dividendo("16/03/2026", "ABCD3", 8.5))
    mov(dividendo("16/03/2026", "WXYZ3", 8.5), dividendo("16/03/2026", "WXYZ3", 8.5))
    assert len(_provs(con)) == 3


def test_dividendo_parecido_em_outro_dia_e_mostrado(con, mov):  # noqa: F811
    """O /provento do Telegram grava com a data em que foi digitado."""
    banco.registrar_provento(con, "2026-03-18", "ABCD3", "Dividendo", 850, origem="telegram")
    r = mov(dividendo("16/03/2026", "ABCD3", 8.5))
    assert len(_provs(con)) == 2 and "18/03/2026" in _duvidas(r)


# ---------------------------------------------------------------- a página
def _enviar(site, caminho, destino="/investimentos/importar"):  # noqa: F811
    with open(caminho, "rb") as f:
        return site.post(destino, files={"arquivo": (caminho.name, f)}, follow_redirects=False)


def test_envio_unico_mostra_o_resultado(site, con, tmp_path):  # noqa: F811
    banco.registrar_operacao(con, "2026-03-10", "WXYZ3", "compra", 10, 2000)
    r = _enviar(site, movimentacao(tmp_path / "m.xlsx", compra("12/03/2026", "ABCD3", 10, 20.5), compra("12/03/2026", "WXYZ3", 15, 21),
                                   dividendo("16/03/2026", "ABCD3", 8.5), linha("Credito", "10/03/2026", "Transferência", "ABCD3", 10)))
    assert r.status_code == 303 and len(r.headers["location"]) < 120
    t = _texto(site.get(r.headers["location"]).text)
    for parte in ("Movimentação da B3", "ABCD3", "10/03/2026", "R$ 20,50", "WXYZ3", "15", "R$ 8,50", "custódia"):
        assert parte in t, parte
    assert "não está mais guardado" in _texto(site.get("/investimentos/importar/resultado?envio=" + "0" * 32).text)


def test_um_lugar_so(site, con):  # noqa: F811
    html = site.get("/investimentos").text
    assert html.count('type="file"') == 1 and 'id="importar"' in html and 'action="/investimentos/importar"' in html
    div = site.get("/dividendos").text
    assert 'type="file"' not in div and 'id="importar-b3"' in div and 'href="/investimentos#importar"' in div
    for antigo in ("", "/b3", "/planilha"):
        r = site.get("/investimentos/importar" + antigo, follow_redirects=False)
        assert (r.status_code, r.headers["location"]) == (303, "/investimentos#importar")


def test_enderecos_antigos_de_envio_descobrem_o_arquivo(site, con, tmp_path):  # noqa: F811
    _enviar(site, movimentacao(tmp_path / "m.xlsx", compra("12/03/2026", "ABCD3", 10, 20.5)), "/investimentos/importar/planilha")
    _enviar(site, planilha(tmp_path / "p.xlsx", [("Compra", "05/01/2026", "WXYZ3", 1, 9)]), "/investimentos/importar/b3")
    assert {o[1] for o in _ops(con)} == {"ABCD3", "WXYZ3"}


def test_arquivo_nao_reconhecido_diz_o_que_achou(site, con, tmp_path):  # noqa: F811
    wb = openpyxl.Workbook()
    wb.active.title = "Posição"
    wb.active.append(["Produto", "Conta", "Quantidade disponível"])
    wb.save(tmp_path / "posicao.xlsx")
    r = _enviar(site, estragar_dimensao(tmp_path / "posicao.xlsx"))
    t = _texto(site.get(r.headers["location"]).text)
    for parte in ("Posição", "Quantidade disponível", "Controle de Patrimônio", "Movimentação", "Negociação"):
        assert parte in t, parte
    (tmp_path / "extrato.pdf").write_bytes(b"%PDF-1.4")
    t = _texto(site.get(_enviar(site, tmp_path / "extrato.pdf").headers["location"]).text)
    assert "extrato.pdf" in t and "Excel" in t and "Movimentação" in t


def test_dividas_da_planilha_com_dimensao_errada(tmp_path):
    from cerebro.financas import dividas_planilha
    wb = openpyxl.Workbook()
    wb.active.title = dividas_planilha.ABA
    wb.active.append(["Data", "Valor Parcelas", "Qnt. Parcelas", "Descrição", "Vencimento", "Banco", "Parcelas Pagas", "Primeira Parcela"])
    wb.active.append(["01/01/2026", 100, 10, "Sofá", 10, "Banco X", 2, "10/02/2026"])
    wb.save(tmp_path / "d.xlsx")
    assert len(dividas_planilha.ler(estragar_dimensao(tmp_path / "d.xlsx"))) == 1
