"""Dados inventados do robô de longo prazo para os testes do site: papéis, balanços, selos, fatos e preços."""

import json
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from cerebro.investimentos import banco as inv
from cerebro.longo_prazo import mercado, rotina, selo, universo
from cerebro.longo_prazo.indicadores import Indicadores

HOJE = date(2026, 12, 22)
CVM = "https://www.rad.cvm.gov.br/ENET/frmDownloadDocumento.aspx?Tela=ext&numProtocolo=1"
FONTES = {rotina.PRECOS: "2026-12-21", rotina.CADASTRO: "2026-12-22", rotina.BALANCOS: "2026-09-30",
          rotina.INFORMES: "2026-11-30", rotina.FATOS: "2026-12-18", rotina.DIVIDENDOS: "2026-12-22",
          rotina.SELOS: "2026-12-22"}

# ticker: (nome, setor, cnpj, indicadores)
PAPEIS = {
    "ALFA3": ("ALFA ENERGIA S.A.", "Energia Elétrica", "01", Indicadores(
        "ALFA3", "comum", preco=25.0, dy_12m=0.08, anos_com_dividendo=5, payout=0.6, roe=0.18, lucro_12m=2.1e9,
        lucros_anuais=(1e9, 1.2e9, 1.4e9, 1.7e9, 2e9), patrimonio=11e9, ebitda=4e9, divida_liquida=6e9,
        divida_ebitda=1.5, pl=7.5, pvp=1.2, bazin=33.33, graham=31.5, preco_justo=32.42, volume_medio=5e7,
        data_balanco="2026-09-30")),
    "BETA11": ("FII BETA LOGÍSTICA", "Logística", "02", Indicadores(
        "BETA11", "fii", preco=95.0, dy_12m=0.11, anos_com_dividendo=5, meses_pagos_12=12, rendimento_6m=5.2,
        rendimento_6m_anterior=5.0, pvp=0.92, volume_medio=3e6, data_balanco="2026-11-30")),
    "GAMA4": ("BCO GAMA S.A.", "Bancos", "03", Indicadores(
        "GAMA4", "financeira", preco=18.0, dy_12m=0.07, anos_com_dividendo=5, payout=0.5, roe=None, lucro_12m=9e8,
        lucros_anuais=(1e9, 1.1e9, 1e9, 9.5e8, 9e8), patrimonio=8e9, pl=9.0, bazin=20.0, graham=24.0, preco_justo=22.0,
        volume_medio=2e7, data_balanco="2026-09-30")),
    "DELT3": ("DELTA VAREJO S.A.", "Comércio (Atacado e Varejo)", "04", Indicadores(
        "DELT3", "comum", preco=4.0, dy_12m=0.0, anos_com_dividendo=1, lucro_12m=-3e8, patrimonio=5e8,
        lucros_anuais=(2e8, 1e8, -5e7, -2e8, -3e8), ebitda=1e8, divida_liquida=9e8, divida_ebitda=9.0, volume_medio=8e6,
        data_balanco="2026-09-30")),
}


def gravar_selo(con, ticker: str, dia: str, ind: Indicadores | None = None, data_preco: str = "2026-12-21",
                nivel: str | None = None) -> None:
    nome, setor, _, pronto = PAPEIS.get(ticker, (ticker, None, None, None))
    ind = ind or pronto
    s = selo.avaliar(ind, selo.carregar_limites())
    dados = asdict(ind) | {"data_preco": data_preco, "pregao": data_preco}
    con.execute(f"INSERT OR REPLACE INTO lp_selos ({rotina.COLUNAS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (dia, ticker, nome, ind.tipo, setor, nivel or s.nivel, s.nota,
                 json.dumps([asdict(i) for i in s.itens]), json.dumps(s.alertas), json.dumps(dados)))


def gravar_fontes(con, quando: str = "2026-12-22T22:20:00-03:00", **datas) -> None:
    for fonte, ate in FONTES.items():
        con.execute("INSERT OR REPLACE INTO lp_fontes (fonte, ultima_ok, dados_ate) VALUES (?, ?, ?)",
                    (fonte, quando, datas.get("ate", ate)))


def semear_mercado(con, pasta_precos: Path | None = None) -> None:
    universo.criar_tabelas(con)
    for ticker, (nome, setor, cnpj, ind) in PAPEIS.items():
        fii = ind.tipo == "fii"
        con.execute("INSERT INTO lp_mercado VALUES (?, ?, ?, ?, '2026-12-21', ?, ?)",
                    (ticker, "fii" if fii else "acao", nome, f"BR{ticker[:4]}ACNOR1", ind.preco, ind.volume_medio))
        con.execute("INSERT INTO lp_dividendos_busca VALUES (?, '2026-12-22')", (ticker,))
        if fii:
            con.execute("INSERT INTO lp_empresas VALUES (?, ?, ?, 'fii', NULL)", (cnpj, nome, setor))
            con.execute("INSERT INTO lp_fii_mes VALUES (?, '2026-11', ?, 103.2, 1000, ?)", (cnpj, f"BR{ticker[:4]}ACNOR1", setor))
            con.executemany("INSERT INTO lp_dividendos (ticker, data, valor) VALUES (?, ?, ?)",
                            [(ticker, f"{a}-{m:02d}-10", 0.8 + m / 100) for a in range(2023, 2027) for m in range(1, 13)
                             if (a, m) <= (2026, 12)])
            continue
        con.execute("INSERT INTO lp_empresas VALUES (?, ?, ?, ?, 0)", (cnpj, nome, setor, ind.tipo))
        con.execute("INSERT INTO lp_codigos VALUES (?, ?, 1)", (ticker, cnpj))
        for n, lucro in enumerate(ind.lucros_anuais):
            con.execute("INSERT INTO lp_balancos VALUES (?, ?, 12, 1, ?, ?, ?, ?, ?, ?, ?)",
                        (cnpj, f"{2021 + n}-12-31", lucro, ind.patrimonio * (0.7 + n / 15), lucro * 1.5, -lucro * 0.2 or None,
                         5e9, 1e9, abs(lucro) * 6))
        if ind.dy_12m:
            con.executemany("INSERT INTO lp_dividendos (ticker, data, valor) VALUES (?, ?, ?)",
                            [(ticker, f"{a}-{m}-15", 0.6 + (a - 2021) / 10) for a in range(2021, 2027) for m in ("05", "11")])
        gravar_selo(con, ticker, "2026-11-20", nivel="quase" if ticker == "ALFA3" else None)
    for ticker in PAPEIS:
        gravar_selo(con, ticker, "2026-12-22")
    con.executemany("INSERT INTO lp_fatos (protocolo, cnpj, data, assunto, link) VALUES (?, ?, ?, ?, ?)", [
        ("p1", "01", "2026-12-18", "Compra da usina <b>Serra</b>", CVM),
        ("p2", "01", "2026-12-02", "Aumento de capital", "https://exemplo.com/fato.pdf"),
        ("p3", "03", "2026-12-10", "Pagamento de juros sobre capital próprio", CVM)])
    gravar_fontes(con)
    con.commit()
    if pasta_precos:
        dias = pd.bdate_range("2026-01-02", "2026-12-21")
        pasta_precos.mkdir(parents=True, exist_ok=True)
        pd.concat([pd.DataFrame({"data": dias, "ticker": t, "fechamento": [ind.preco * (0.8 + 0.2 * i / len(dias))
                                                                         for i in range(1, len(dias) + 1)]})
                   for t, (_, _, _, ind) in PAPEIS.items()]).to_parquet(pasta_precos / "2026.parquet", index=False)


TEXTO_IA = {"empresa": "A Alfa gera e vende energia elétrica. O lucro cresceu nos últimos 5 anos.",
            "pontos_fortes": ["Paga dividendos há 5 anos", "Lucro em alta"], "riscos": ["Depende de chuva", "Setor com regras do governo"],
            "selo": "Passou em todas as regras: paga 8% ao ano e a dívida é baixa."}
CARTEIRA_IA = "A carteira está concentrada em energia, com 50,5% numa ação só. Os próximos aportes vão para outros setores."


def gravar_texto_ia(con, chave: str, texto: dict, dia: str = "2026-12-20", selo: str | None = None) -> None:
    con.execute("INSERT OR REPLACE INTO lp_ia_textos (chave, texto, dados_hash, criado_em, selo) VALUES (?, ?, 'x', ?, ?)",
                (chave, json.dumps(texto), f"{dia}T09:00:00-03:00", selo))
    con.commit()


def semear_ia(con) -> None:
    """Os textos que a IA teria escrito, e o gasto deles."""
    gravar_texto_ia(con, "empresa:ALFA3", TEXTO_IA, selo="aprovada")
    gravar_texto_ia(con, "carteira", {"texto": CARTEIRA_IA})
    con.execute("UPDATE lp_fatos SET resumo = 'A empresa comprou uma usina. A dívida deve subir.', peso = 'contra' WHERE protocolo = 'p1'")
    gravar_texto_ia(con, "fato:p1", {"resumo": "A empresa comprou uma usina. A dívida deve subir.", "peso": "contra"}, dia="2026-12-19")
    con.executemany("INSERT INTO lp_ia_uso (quando, mes, assunto, lidos, escritos, custo) VALUES (?, ?, 'carteira', 1, 1, ?)",
                    [("2026-12-20", "2026-12", 1.0), ("2026-12-21", "2026-12", 0.114), ("2026-11-20", "2026-11", 5.0)])
    con.commit()


def semear_carteira(con) -> None:
    """Dois anos de carteira inventada: ALFA3 pesa demais, BETA11 e uma renda fixa."""
    for ticker, tipo, qtd, preco, cotacao in (("ALFA3", "Ações", 200, 2000, 2500), ("BETA11", "FII", 20, 9000, 9500),
                                              ("Tesouro IPCA 2035", "Renda fixa", 1, 300000, 330000)):
        inv.registrar_operacao(con, "2025-06-02", ticker, "compra", qtd, preco, tipo=tipo)
        con.execute("INSERT INTO inv_cotacoes (ticker, data, preco, fonte) VALUES (?, ?, ?, 'yahoo')",
                    (ticker, HOJE.isoformat(), cotacao))
        if tipo != "Renda fixa":
            for n in range(0, 540, 30):
                dia = (date(2025, 6, 30) + timedelta(days=n)).isoformat()
                con.execute("INSERT INTO inv_precos_dia (ticker, data, fechamento) VALUES (?, ?, ?)",
                            (ticker, dia, (preco + (cotacao - preco) * n / 540) / 100))
    for mes in range(1, 13):
        dia = f"2026-{mes:02d}-05"
        con.execute("INSERT INTO inv_eventos_cota VALUES ('BETA11', ?, 'dividendo', 0.9)", (dia,))
        inv.registrar_provento(con, f"2026-{mes:02d}-14", "BETA11", "Rendimento", 1800)
    for dia, recebido in (("2026-05-15", "2026-05-20"), ("2026-11-15", "2026-11-20")):
        con.execute("INSERT INTO inv_eventos_cota VALUES ('ALFA3', ?, 'dividendo', 1.0)", (dia,))
        inv.registrar_provento(con, recebido, "ALFA3", "Dividendo", 20000)
    con.commit()


def parar_relogio(monkeypatch, quando: str = "2026-12-22T15:00") -> None:
    from cerebro.web import longo_prazo
    from comum.estado import FUSO
    monkeypatch.setattr(longo_prazo, "agora", lambda: datetime.fromisoformat(quando).replace(tzinfo=FUSO))
