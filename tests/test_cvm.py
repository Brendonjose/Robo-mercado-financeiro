"""Dados da CVM: balanços, cadastro, FIIs e fatos. ZIPs pequenos inventados, sem internet."""

import io
import zipfile
from datetime import date

import pytest

from cerebro.coleta import cvm
from cerebro.longo_prazo import mercado

CNPJ = "11.111.111/0001-11"
COLUNAS_CONTA = ("CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;GRUPO_DFP;MOEDA;ESCALA_MOEDA;ORDEM_EXERC;"
                 "DT_INI_EXERC;DT_FIM_EXERC;CD_CONTA;DS_CONTA;VL_CONTA;ST_CONTA_FIXA")
COLUNAS_CAPITAL = "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;QT_ACAO_TOTAL_CAP_INTEGR;QT_ACAO_TOTAL_TESOURO"
PERIODO = "Lucro/Prejuízo Consolidado do Período"
PL = "Patrimônio Líquido Consolidado"


@pytest.fixture
def con(tmp_path):
    c = mercado.conectar(tmp_path / "longo_prazo.db")
    yield c
    c.close()


def _zip(arquivos: dict[str, list[str]]) -> bytes:
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as z:
        for nome, linhas in arquivos.items():
            z.writestr(nome, "\r\n".join(linhas).encode("latin-1"))
    return saida.getvalue()


def conta(codigo, nome, valor, *, ini="2025-01-01", fim="2025-12-31", refer=None, versao=1,
          ordem="ÚLTIMO", escala="UNIDADE", cnpj=CNPJ):
    return ";".join([cnpj, refer or fim, str(versao), "INVENTADA S.A.", "1", "DF", "REAL", escala, ordem,
                     ini, fim, codigo, nome, str(valor), "S"])


def capital(total, tesouraria=0, refer="2025-12-31", versao=1):
    return f"{CNPJ};{refer};{versao};INVENTADA S.A.;{total};{tesouraria}"


def balanco(tipo="dfp", ano=2025, capitais=(), **partes) -> dict[str, bytes]:
    """ZIP de um documento. Partes: dre_con, bpp_con, bpa_con, dva_con e as mesmas com _ind."""
    arquivos = {f"{tipo}_cia_aberta_composicao_capital_{ano}.csv": [COLUNAS_CAPITAL, *capitais]}
    for d in ("DRE", "BPP", "BPA", "DVA"):
        for g in ("con", "ind"):
            arquivos[f"{tipo}_cia_aberta_{d}_{g}_{ano}.csv"] = [
                COLUNAS_CONTA, *partes.get(f"{d.lower()}_{g}", [])]
    return {f"{tipo}_cia_aberta_{ano}.zip": _zip(arquivos)}


def baixador(*pacotes):
    """Finge a internet: o que não foi publicado devolve None, como no 404."""
    tudo = {nome: conteudo for p in pacotes for nome, conteudo in p.items()}
    return lambda url: tudo.get(url.rsplit("/", 1)[1])


def linha(con, fim="2025-12-31", meses=12):
    return con.execute("SELECT * FROM lp_balancos WHERE cnpj=? AND fim=? AND meses=?",
                       (CNPJ, fim, meses)).fetchone()


def acoes(con, fim="2025-12-31"):
    return con.execute("SELECT quantidade FROM lp_acoes WHERE cnpj=? AND fim=?", (CNPJ, fim)).fetchone()[0]


# ---------- balanços ----------

@pytest.mark.parametrize("codigo", ["2.03", "2.07", "2.08"])
def test_patrimonio_achado_em_203_207_e_208(con, codigo):
    pacote = balanco(dre_con=[conta("3.11", PERIODO, 10)],
                     bpp_con=[conta("2.02", "Passivo Não Circulante", 7), conta(codigo, PL, 500)])
    assert cvm.atualizar_balancos(con, [2025], baixador(pacote)) == 1
    assert linha(con)["patrimonio"] == 500


def test_patrimonio_do_controlador_direto_ou_por_diferenca(con):
    direto = [conta("2.07", PL, 500), conta("2.07.01", "Patrimônio Líquido Atribuído ao Controlador", 480),
              conta("2.07.02", "Patrimônio Líquido Atribuído aos Não Controladores", 20)]
    cvm.atualizar_balancos(con, [2025], baixador(balanco(dre_con=[conta("3.11", PERIODO, 1)], bpp_con=direto)))
    assert linha(con)["patrimonio"] == 480
    diferenca = [conta("2.03", PL, 500), conta("2.03.09", "Participação dos Acionistas Não Controladores", 30)]
    cvm.atualizar_balancos(con, [2025], baixador(balanco(dre_con=[conta("3.11", PERIODO, 1)], bpp_con=diferenca)))
    assert linha(con)["patrimonio"] == 470


@pytest.mark.parametrize("codigo", ["3.09", "3.11", "3.13"])
def test_lucro_do_controlador_quando_existe(con, codigo):
    contas = [conta(codigo, PERIODO, 100), conta(codigo + ".01", "Atribuído a Sócios da Empresa Controladora", 90),
              conta(codigo + ".02", "Atribuído a Sócios Não Controladores", 10)]
    cvm.atualizar_balancos(con, [2025], baixador(balanco(dre_con=contas)))
    assert linha(con)["lucro"] == 90


def test_lucro_do_controlador_zerado_usa_o_total(con):
    contas = [conta("3.11", PERIODO, 100), conta("3.11.01", "Atribuído a Sócios da Empresa Controladora", 0)]
    cvm.atualizar_balancos(con, [2025], baixador(balanco(dre_con=contas)))
    assert linha(con)["lucro"] == 100


def test_individual_quando_nao_ha_consolidado(con):
    pacote = balanco(dre_ind=[conta("3.11", "Lucro/Prejuízo do Período", 40)],
                     bpp_ind=[conta("2.03", "Patrimônio Líquido", 300)])
    cvm.atualizar_balancos(con, [2025], baixador(pacote))
    assert (linha(con)["lucro"], linha(con)["patrimonio"]) == (40, 300)


def test_consolidado_vale_mais_que_o_individual(con):
    pacote = balanco(dre_con=[conta("3.11", PERIODO, 100)], dre_ind=[conta("3.11", "Lucro/Prejuízo do Período", 40)])
    cvm.atualizar_balancos(con, [2025], baixador(pacote))
    assert linha(con)["lucro"] == 100


def test_consolidado_todo_zerado_usa_o_individual(con):
    pacote = balanco(dre_con=[conta("3.11", PERIODO, 0)], bpp_con=[conta("2.03", PL, 0)],
                     dre_ind=[conta("3.11", "Lucro/Prejuízo do Período", 40)],
                     bpp_ind=[conta("2.03", "Patrimônio Líquido", 300)])
    cvm.atualizar_balancos(con, [2025], baixador(pacote))
    assert (linha(con)["lucro"], linha(con)["patrimonio"]) == (40, 300)


def test_ebit_depreciacao_divida_caixa_e_receita(con):
    pacote = balanco(
        dre_con=[conta("3.01", "Receita de Venda de Bens e/ou Serviços", 1000),
                 conta("3.05", "Resultado Antes do Resultado Financeiro e dos Tributos", 200),
                 conta("3.11", PERIODO, 100)],
        bpp_con=[conta("2.01.04", "Empréstimos e Financiamentos", 30),
                 conta("2.02.01", "Empréstimos e Financiamentos", 70)],
        bpa_con=[conta("1.01.01", "Caixa e Equivalentes de Caixa", 15), conta("1.01.02", "Aplicações Financeiras", 5)],
        dva_con=[conta("7.04.01", "Depreciação, Amortização e Exaustão", -25)])
    cvm.atualizar_balancos(con, [2025], baixador(pacote))
    r = linha(con)
    assert (r["receita"], r["ebit"], r["divida_bruta"], r["caixa"], r["depreciacao"]) == (1000, 200, 100, 20, -25)


def test_banco_nao_ganha_ebit_nem_divida_de_contas_com_outro_sentido(con):
    pacote = balanco(
        dre_con=[conta("3.05", "Resultado antes dos Tributos sobre o Lucro", 200), conta("3.11", PERIODO, 100)],
        bpp_con=[conta("2.02.01", "Depósitos", 900), conta("2.07", PL, 500)])
    cvm.atualizar_balancos(con, [2025], baixador(pacote))
    assert linha(con)["ebit"] is None and linha(con)["divida_bruta"] is None and linha(con)["caixa"] is None


def test_versao_maior_substitui_e_menor_nao(con):
    def pacote(versao, lucro, total):
        return balanco(dre_con=[conta("3.11", PERIODO, lucro, versao=versao)], capitais=[capital(total, versao=versao)])
    cvm.atualizar_balancos(con, [2025], baixador(pacote(1, 100, 1000)))
    cvm.atualizar_balancos(con, [2025], baixador(pacote(2, 80, 2000)))
    assert (linha(con)["lucro"], linha(con)["versao"], acoes(con)) == (80, 2, 2000)
    assert cvm.atualizar_balancos(con, [2025], baixador(pacote(1, 100, 1000))) == 0
    assert (linha(con)["lucro"], linha(con)["versao"], acoes(con)) == (80, 2, 2000)


def test_duas_versoes_no_mesmo_arquivo_vale_a_maior_em_qualquer_ordem(con):
    contas = [conta("3.11", PERIODO, 80, versao=10), conta("3.11", PERIODO, 100, versao=9)]
    cvm.atualizar_balancos(con, [2025], baixador(balanco(dre_con=contas)))
    assert linha(con)["lucro"] == 80


def _itr_2026(versao=1):
    atual = dict(refer="2026-09-30", versao=versao)
    anterior = dict(atual, ordem="PENÚLTIMO")
    return balanco("itr", 2026, dre_con=[
        conta("3.11", PERIODO, 90, ini="2026-01-01", fim="2026-09-30", **atual),
        conta("3.11", PERIODO, 35, ini="2026-07-01", fim="2026-09-30", **atual),
        conta("3.11", PERIODO, 70, ini="2025-01-01", fim="2025-09-30", **anterior)],
        bpp_con=[conta("2.03", PL, 500, ini="", fim="2026-09-30", **atual),
                 conta("2.03", PL, 450, ini="", fim="2025-12-31", **anterior)])


def test_trimestre_e_acumulado_ficam_em_linhas_separadas(con):
    assert cvm.atualizar_balancos(con, [2026], baixador(_itr_2026())) == 3
    assert linha(con, "2026-09-30", 9)["lucro"] == 90 and linha(con, "2026-09-30", 3)["lucro"] == 35
    assert linha(con, "2026-09-30", 9)["patrimonio"] == 500
    assert linha(con, "2025-09-30", 9)["lucro"] == 70
    assert linha(con) is None      # só o patrimônio de dezembro não vira "ano fechado"


def test_acumulado_do_ano_anterior_nao_apaga_o_ja_gravado(con):
    itr_2025 = balanco("itr", 2025, dre_con=[conta("3.11", PERIODO, 77, fim="2025-09-30")],
                       bpp_con=[conta("2.03", PL, 400, ini="", fim="2025-09-30")])
    cvm.atualizar_balancos(con, [2025], baixador(itr_2025))
    cvm.atualizar_balancos(con, [2026], baixador(_itr_2026(versao=5)))
    assert (linha(con, "2025-09-30", 9)["lucro"], linha(con, "2025-09-30", 9)["patrimonio"]) == (77, 400)


def test_dado_do_proprio_ano_substitui_o_que_veio_como_ano_anterior(con):
    cvm.atualizar_balancos(con, [2026], baixador(_itr_2026(versao=5)))
    itr_2025 = balanco("itr", 2025, dre_con=[conta("3.11", PERIODO, 77, fim="2025-09-30")])
    cvm.atualizar_balancos(con, [2025], baixador(itr_2025))
    assert linha(con, "2025-09-30", 9)["lucro"] == 77


def test_escala_mil(con):
    cvm.atualizar_balancos(con, [2025], baixador(balanco(dre_con=[conta("3.11", PERIODO, "12.5000", escala="MIL")])))
    assert linha(con)["lucro"] == 12_500


def test_acoes_descontam_tesouraria(con):
    cvm.atualizar_balancos(con, [2025], baixador(balanco(dre_con=[conta("3.11", PERIODO, 100)],
                                                         capitais=[capital(1000, 100)])))
    assert acoes(con) == 900


@pytest.mark.parametrize("lucro, lpa", [(5_000_000, "4.9"), (-5_000_000, "-4.9"), (3_000_000, "4.9")])
def test_acoes_em_milhares_corrigidas_pelo_lucro_por_acao(con, lucro, lpa):
    contas = [conta("3.11", PERIODO, lucro / 1000, escala="MIL"), conta("3.99.01", "Lucro Básico por Ação", 0),
              conta("3.99.01.01", "ON", lpa, escala="MIL")]
    cvm.atualizar_balancos(con, [2025], baixador(balanco(dre_con=contas, capitais=[capital(1010, 10)])))
    assert acoes(con) == 1_000_000


def test_acoes_confirmadas_pelo_lucro_por_acao_nao_mudam(con):
    contas = [conta("3.11", PERIODO, 5_000_000), conta("3.99.01.01", "ON", "5.1")]
    cvm.atualizar_balancos(con, [2025], baixador(balanco(dre_con=contas, capitais=[capital(1_000_000)])))
    assert acoes(con) == 1_000_000


def test_acoes_duvidosas_sem_lucro_por_acao_ficam_sem_dado(con):
    """Parece milhar (R$ 12 mil de patrimônio por ação) e não há como confirmar: None, não um palpite."""
    pacote = balanco(dre_con=[conta("3.11", PERIODO, 100)], bpp_con=[conta("2.03", PL, 12_000_000)],
                     capitais=[capital(1000)])
    cvm.atualizar_balancos(con, [2025], baixador(pacote))
    assert acoes(con) is None


@pytest.mark.parametrize("informada, esperada", [(1010, 1_010_000), (1_020_000, 1_020_000), (5, None)])
def test_acoes_sem_lucro_por_acao_comparam_com_a_ultima_quantidade_conhecida(con, informada, esperada):
    antes = balanco(ano=2024, dre_con=[conta("3.11", PERIODO, 5_000_000, ini="2024-01-01", fim="2024-12-31"),
                                       conta("3.99.01.01", "ON", 5, ini="2024-01-01", fim="2024-12-31")],
                    capitais=[capital(1_000_000, refer="2024-12-31")])
    agora = balanco(dre_con=[conta("3.11", PERIODO, 100)], bpp_con=[conta("2.03", PL, 12_000_000)],
                    capitais=[capital(informada)])
    cvm.atualizar_balancos(con, [2024, 2025], baixador(antes, agora))
    assert acoes(con) == esperada


def _ano(ano, lucro, patrimonio, total, lpa=None, escala="UNIDADE", anterior=None):
    """DFP de um ano; `anterior` = (lucro, patrimônio) que o documento informa do ano de antes."""
    def contas(a, valores, ordem):
        datas = dict(ini=f"{a}-01-01", fim=f"{a}-12-31", refer=f"{ano}-12-31", ordem=ordem, escala=escala)
        extra = [conta("3.99.01.01", "ON", lpa, **datas)] if lpa and a == ano else []
        return [conta("3.11", PERIODO, valores[0], **datas), *extra], [conta("2.03", PL, valores[1], **datas)]
    dre, bpp = contas(ano, (lucro, patrimonio), "ÚLTIMO")
    if anterior:
        dre_a, bpp_a = contas(ano - 1, anterior, "PENÚLTIMO")
        dre, bpp = dre + dre_a, bpp + bpp_a
    return balanco(ano=ano, dre_con=dre, bpp_con=bpp, capitais=[capital(total, refer=f"{ano}-12-31")])


HISTORICO = _ano(2024, 5_000_000, 9_000_000, 1_000_000, lpa=5)


@pytest.mark.parametrize("informada, lpa, esperada", [
    (10_000_000, 5, 1_000_000),         # dez vezes a mais: lucro por ação e histórico concordam
    (10_000_000, "0.05", None),         # cada um aponta um número diferente
    (20_000_000, 5, None)])             # nem perto de uma potência de dez
def test_acoes_contraditas_pelo_lucro_por_acao(con, informada, lpa, esperada):
    agora = _ano(2025, 5_000_000, 9_000_000, informada, lpa=lpa)
    cvm.atualizar_balancos(con, [2024, 2025], baixador(HISTORICO, agora))
    assert acoes(con) == esperada


def test_acoes_contraditas_sem_historico_ficam_sem_dado(con):
    cvm.atualizar_balancos(con, [2025], baixador(_ano(2025, 5_000_000, 9_000_000, 10_000_000, lpa=5)))
    assert acoes(con) is None


def test_dinheiro_em_milhares_marcado_como_unidade_e_corrigido(con):
    errado = _ano(2025, 5_000, 9_500, 1_000_000, lpa=5, anterior=(4_000, 8_800))
    cvm.atualizar_balancos(con, [2024, 2025], baixador(HISTORICO, errado))
    assert (linha(con)["lucro"], linha(con)["patrimonio"], acoes(con)) == (5_000_000, 9_500_000, 1_000_000)


def test_dinheiro_em_escala_duvidosa_sem_confirmacao_fica_sem_dado(con, caplog):
    errado = _ano(2025, 5_000, 9_500, 1_000_000, lpa=5, anterior=(4_000, 8_800))
    cvm.atualizar_balancos(con, [2025], baixador(errado))
    assert linha(con)["versao"] == 1 and linha(con)["lucro"] is None and linha(con)["patrimonio"] is None
    assert linha(con, "2024-12-31") is None
    assert CNPJ in caplog.text


def test_lucro_por_acao_errado_nao_mexe_no_dinheiro_em_escala_mil(con):
    pacote = _ano(2025, 5_000, 9_000, 1_000_000, lpa=5000, escala="MIL")
    cvm.atualizar_balancos(con, [2024, 2025], baixador(HISTORICO, pacote))
    assert (linha(con)["lucro"], acoes(con)) == (5_000_000, 1_000_000)


def test_ano_anterior_todo_zerado_nao_e_gravado(con):
    cvm.atualizar_balancos(con, [2025], baixador(_ano(2025, 100, 900, 10, anterior=(0, 0))))
    assert linha(con)["lucro"] == 100 and linha(con, "2024-12-31") is None


def test_consolidado_so_com_o_ano_anterior_usa_o_individual(con):
    """Empresa que parou de consolidar: o ano atual vem zerado no consolidado."""
    velho = dict(ini="2024-01-01", fim="2024-12-31", refer="2025-12-31", ordem="PENÚLTIMO")
    pacote = balanco(dre_con=[conta("3.11", PERIODO, 0), conta("3.11", PERIODO, 70, **velho)],
                     dre_ind=[conta("3.11", "Lucro/Prejuízo do Período", 40)])
    cvm.atualizar_balancos(con, [2025], baixador(pacote))
    assert linha(con)["lucro"] == 40


def test_linha_com_colunas_a_mais_e_contada_no_registro(con, caplog):
    boa = conta("3.11", PERIODO, 100)
    assert cvm.atualizar_balancos(con, [2025], baixador(balanco(dre_con=[boa, boa + ";sobra", "curta"]))) == 1
    assert "2 linha(s)" in caplog.text


def test_versao_invalida_da_erro_claro(con):
    with pytest.raises(cvm.ErroCVM, match="versão"):
        cvm.atualizar_balancos(con, [2025], baixador(balanco(dre_con=[conta("3.11", PERIODO, 1, versao="x")])))


def test_zip_quebrado_nao_apaga_dados(con):
    bom = balanco(dre_con=[conta("3.11", PERIODO, 100)])
    cvm.atualizar_balancos(con, [2025], baixador(bom))
    nome, conteudo = next(iter(bom.items()))
    for ruim in (b"<html>fora do ar</html>", conteudo[:len(conteudo) // 2], b""):
        with pytest.raises(cvm.ErroCVM):
            cvm.atualizar_balancos(con, [2025], baixador({nome: ruim}))
    assert linha(con)["lucro"] == 100


def test_arquivo_com_colunas_trocadas_da_erro_claro(con):
    with pytest.raises(cvm.ErroCVM, match="valor_mobiliario|geral"):
        cvm.atualizar_cadastro(con, 2026, baixador({"fca_cia_aberta_2026.zip": _zip(
            {"fca_cia_aberta_geral_2026.csv": ["OUTRA;COISA", "1;2"]})}))


def test_ano_ainda_nao_publicado_nao_atrapalha_os_outros(con):
    pacote = balanco(dre_con=[conta("3.11", PERIODO, 100)])
    assert cvm.atualizar_balancos(con, [2025, 2027], baixador(pacote)) == 1
    with pytest.raises(cvm.ErroCVM):
        cvm.atualizar_balancos(con, [2027], baixador(pacote))


# ---------- cadastro ----------

@pytest.mark.parametrize("texto", ["1 ON / 2 PN", "1 ON E 2 PNA", "1 ON e 2PNs", "1 ABCD3 + 2 ABCD4",
                                   "2 ações preferenciais e 1 ação ordinária", "1 (uma) ação ordinária + 2 PN"])
def test_unit_1on_2pn_vira_3(texto):
    assert cvm.acoes_da_unit(texto) == 3


@pytest.mark.parametrize("texto", ["", "N/A", "1 PN + 3 Recibos de Subscrição", "ON e PN", "Class A Shares",
                                   "1 ON", "1 ON / 0 PN"])
def test_composicao_ilegivel_vira_none(texto):
    assert cvm.acoes_da_unit(texto) is None


def _fca(geral, valores=()):
    return baixador({"fca_cia_aberta_2026.zip": _zip({
        "fca_cia_aberta_geral_2026.csv":
            ["CNPJ_Companhia;Data_Referencia;Versao;Nome_Empresarial;Setor_Atividade;Situacao_Emissor", *geral],
        "fca_cia_aberta_valor_mobiliario_2026.csv":
            ["CNPJ_Companhia;Data_Referencia;Versao;Valor_Mobiliario;Codigo_Negociacao;Composicao_BDR_Unit;"
             "Data_Fim_Negociacao", *valores]})})


def test_recuperacao_judicial(con):
    n = cvm.atualizar_cadastro(con, 2026, _fca([
        "1;2026-01-01;1;ALFA;Alimentos;Em Recuperação Judicial ou Equivalente",
        "2;2026-01-01;1;BETA;Alimentos;Fase Operacional",
        "3;2026-01-01;1;GAMA;Alimentos;"]))
    r = dict(con.execute("SELECT nome, recuperacao_judicial FROM lp_empresas").fetchall())
    assert n == 3 and r == {"ALFA": 1, "BETA": 0, "GAMA": None}


@pytest.mark.parametrize("situacao, esperado", [
    ("Em Falência", 1), ("Em Liquidação Extrajudicial", 1), ("Em Liquidação Judicial", 1),
    ("Em Recuperação Extrajudicial", 1), ("Fase Pré-Operacional", 0), ("Paralisada", 0)])
def test_falencia_liquidacao_e_recuperacao_extrajudicial_tambem_marcam(con, situacao, esperado):
    cvm.atualizar_cadastro(con, 2026, _fca([f"1;2026-01-01;1;ALFA;Alimentos;{situacao}"]))
    assert con.execute("SELECT recuperacao_judicial FROM lp_empresas").fetchone()[0] == esperado


def test_unit_na_lista_de_excecoes_fica_sem_dado(con):
    cvm.atualizar_cadastro(con, 2026, _fca([], [
        "1;2026-01-01;1;Units;IGTI11;1 ON e 2 PN;", "1;2026-01-01;1;Ações Ordinárias;IGTI3;;"]))
    r = dict(con.execute("SELECT ticker, acoes_por_papel FROM lp_codigos").fetchall())
    assert r == {"IGTI11": None, "IGTI3": 1}


def test_tipo_pelo_setor_e_versao_maior_do_cadastro(con):
    cvm.atualizar_cadastro(con, 2026, _fca([
        "1;2026-01-01;2;BANCO NOVO;Bancos;Fase Operacional",
        "1;2026-01-01;1;BANCO VELHO;Alimentos;Fase Operacional",
        "2;2026-01-01;1;SEGURO;Seguradoras e Corretoras;Fase Operacional",
        "3;2026-01-01;1;HOLDING;Emp. Adm. Part. - Intermediação Financeira;Fase Operacional",
        "4;2026-01-01;1;LUZ;Energia Elétrica;Fase Operacional"]))
    r = dict(con.execute("SELECT nome, tipo FROM lp_empresas").fetchall())
    assert r == {"BANCO NOVO": "financeira", "SEGURO": "financeira", "HOLDING": "financeira", "LUZ": "comum"}


def test_codigos_de_negociacao(con):
    cvm.atualizar_cadastro(con, 2026, _fca(["1;2026-01-01;1;ALFA;Alimentos;Fase Operacional"], [
        "1;2026-01-01;1;Ações Ordinárias;abcd3;;", "1;2026-01-01;1;Ações Preferenciais;ABCD4;;2021-01-01",
        "1;2026-01-01;1;Units;ABCD11;1 ON / 2 PN;", "1;2026-01-01;1;Units;EFGH11;a definir;",
        "1;2026-01-01;1;Debêntures;ABCD5;;", "1;2026-01-01;1;Ações Ordinárias;713854;;",
        "9;2026-01-01;1;Ações Ordinárias;ABCD3;;2019-01-01"]))
    r = {t: (c, n) for t, c, n in con.execute("SELECT ticker, cnpj, acoes_por_papel FROM lp_codigos")}
    assert r == {"ABCD3": ("1", 1), "ABCD4": ("1", 1), "ABCD11": ("1", 3), "EFGH11": ("1", None)}


# ---------- FIIs ----------

def _fii(versao, vp, isin="BRABCDCTF001"):
    return baixador({"inf_mensal_fii_2026.zip": _zip({
        "inf_mensal_fii_geral_2026.csv":
            ["CNPJ_Fundo_Classe;Data_Referencia;Versao;Nome_Fundo_Classe;Codigo_ISIN;Segmento_Atuacao",
             f"5;2026-11-01;{versao};FUNDO INVENTADO;{isin};Logística"],
        "inf_mensal_fii_complemento_2026.csv":
            ["CNPJ_Fundo_Classe;Data_Referencia;Versao;Cotas_Emitidas;Valor_Patrimonial_Cotas",
             f"5;2026-11-01;{versao};1000;{vp}", "5;2026-11-01;0;1;1"]})})


def test_fii_grava_mes_e_empresa(con):
    assert cvm.atualizar_fiis(con, [2026], _fii(1, "98.5")) == 1
    assert tuple(con.execute("SELECT * FROM lp_fii_mes").fetchone()) == (
        "5", "2026-11", "BRABCDCTF001", 98.5, 1000, "Logística")
    assert tuple(con.execute("SELECT nome, setor, tipo FROM lp_empresas").fetchone()) == (
        "FUNDO INVENTADO", "Logística", "fii")


@pytest.mark.parametrize("vp", ["0", "-35.4"])
def test_fii_com_valor_patrimonial_zero_ou_negativo_vira_none(con, vp):
    cvm.atualizar_fiis(con, [2026], _fii(1, vp))
    assert con.execute("SELECT vp_cota FROM lp_fii_mes").fetchone()[0] is None


def test_fii_valor_vazio_e_isin_invalido_viram_none(con):
    cvm.atualizar_fiis(con, [2026], _fii(1, "", isin="0"))
    r = con.execute("SELECT isin, vp_cota FROM lp_fii_mes").fetchone()
    assert r["isin"] is None and r["vp_cota"] is None


# ---------- fatos ----------

def _ipe(*linhas):
    return baixador({"ipe_cia_aberta_2026.zip": _zip({"ipe_cia_aberta_2026.csv": [
        "CNPJ_Companhia;Categoria;Assunto;Data_Entrega;Protocolo_Entrega;Link_Download", *linhas]})})


FATO = '1;Fato Relevante;Compra da "Beta";2026-12-01;P1;https://exemplo/1'


def test_so_fato_relevante_entra(con):
    n = cvm.atualizar_fatos(con, 2026, _ipe(FATO, FATO, "1;Assembleia;Ata;2026-12-02;P2;https://exemplo/2"))
    r = con.execute("SELECT * FROM lp_fatos").fetchall()
    assert n == 1 and len(r) == 1
    assert (r[0]["protocolo"], r[0]["data"], r[0]["assunto"]) == ("P1", "2026-12-01", 'Compra da "Beta"')


def test_resumo_da_ia_sobrevive_a_nova_coleta(con):
    cvm.atualizar_fatos(con, 2026, _ipe(FATO))
    with con:
        con.execute("UPDATE lp_fatos SET resumo='Comprou a Beta.', peso='a favor'")
    cvm.atualizar_fatos(con, 2026, _ipe(FATO.replace("Compra", "Aquisição")))
    r = con.execute("SELECT assunto, resumo, peso FROM lp_fatos").fetchone()
    assert tuple(r) == ('Aquisição da "Beta"', "Comprou a Beta.", "a favor")


# ---------- estado das fontes ----------

def test_falhas_seguidas_contam_uma_por_dia(con):
    mercado.fonte_ok(con, "cvm", "2026-12-18")
    assert mercado.fonte_falhou(con, "cvm", "fora do ar", hoje=date(2026, 12, 21)) == 1
    assert mercado.fonte_falhou(con, "cvm", "fora do ar", hoje=date(2026, 12, 21)) == 1
    assert mercado.fonte_falhou(con, "cvm", "tempo esgotado", hoje=date(2026, 12, 22)) == 2
    r = mercado.fontes(con)["cvm"]
    assert (r["dados_ate"], r["falhas_seguidas"], r["erro"]) == ("2026-12-18", 2, "tempo esgotado")
    assert r["ultima_ok"]
    mercado.fonte_ok(con, "cvm", "2026-12-22")
    r = mercado.fontes(con)["cvm"]
    assert (r["falhas_seguidas"], r["erro"]) == (0, None)
    assert mercado.fonte_falhou(con, "nova", "nunca respondeu", hoje=date(2026, 12, 22)) == 1
