"""O selo de cada papel como o robô o teria calculado num dia do passado.

Monta em memória o banco que o robô teria naquele dia, só com o que já era público, e chama as funções de verdade:
universo.papeis, indicadores.calcular e selo.avaliar. Nenhuma regra é reescrita aqui.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from cerebro.coleta import cvm
from cerebro.longo_prazo import dividendos, indicadores, mercado, selo, universo
from cerebro.longo_prazo.estudo import cofre
from cerebro.longo_prazo.estudo.base import ANO_SEM_BALANCO, UNITS, acoes_da_unit

ANOS_DE_BALANCO = 6             # como a rotina: do 6º ano antes até hoje (em 2026, desde 2020)
ANOS_DE_TRIMESTRE = 1           # trimestrais, só do ano passado e deste
DIAS_ATE_A_CVM_PUBLICAR = 7     # os arquivos abertos da CVM são refeitos uma vez por semana
PREGOES_LIDOS = 250


@dataclass(frozen=True)
class Opcoes:
    """Tratamentos alternativos. O padrão é o do teste principal."""
    data_da_primeira_versao: bool = False       # usa os números da última versão já na entrega da primeira (vaza futuro)
    valor_da_b3: bool = False                   # exploratório: na discordância dos dividendos, vale a lista da B3


class Historico:
    """Tudo o que o estudo leu, para tirar fotos de qualquer dia do período."""

    def __init__(self, banco: Path, precos: pd.DataFrame, ate: date, abrir_cofre: bool = False,
                 opcoes: Opcoes = Opcoes(), tipo: str = "acao"):
        self.ate = cofre.conferir(ate, abrir_cofre)
        self.abrir_cofre, self.opcoes, self.tipo = abrir_cofre, opcoes, tipo
        self.precos = precos[precos["data"] <= pd.Timestamp(ate)]
        self.pregoes = sorted(d.date() for d in self.precos["data"].unique())
        self.limites, self.limites_ind = selo.carregar_limites(), indicadores.carregar_limites()
        self.negociacao = universo._negociacao()
        con = sqlite3.connect(f"file:{banco}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        self.documentos, self.cadastro = defaultdict(list), defaultdict(list)
        for r in con.execute("SELECT * FROM documentos"):
            dia = r["recebido_v1"] if opcoes.data_da_primeira_versao else r["recebido"]
            doc = cvm.Documento(r["cnpj"], r["data"], r["tipo"], r["versao"], bool(r["em_unidades"]),
                                {(p[0], p[1], bool(p[2])): tuple(p[3:]) for p in json.loads(r["periodos"])},
                                json.loads(r["acoes_pelo_lucro"]), r["acoes_informadas"])
            self.documentos[r["cnpj"]].append((dia, doc))
        for r in con.execute("SELECT * FROM cadastro ORDER BY recebido"):
            self.cadastro[r["cnpj"]].append(r)
        self.anos_do_fre = defaultdict(list)
        for r in con.execute("SELECT * FROM anos_do_fre ORDER BY recebido"):
            self.anos_do_fre[r["cnpj"]].append(r)
        self.estreia = dict(con.execute("SELECT cnpj, data FROM estreia").fetchall())
        self.codigos = {r["ticker"]: r for r in con.execute("SELECT * FROM codigos")}
        self.ativos = dict(con.execute("SELECT ticker, ativo FROM ativos").fetchall())
        self.com_fonte = {r[0] for r in con.execute("SELECT ativo FROM fontes WHERE yahoo OR b3")}
        self.pagamentos, self.desdobramentos = defaultdict(list), defaultdict(list)
        for r in con.execute(
                f"SELECT ativo, data, {'valor_b3' if opcoes.valor_da_b3 else 'valor'} valor, capital FROM pagamentos ORDER BY data"):
            self.pagamentos[r["ativo"]].append((r["data"], r["valor"], r["capital"]))
        for r in con.execute("SELECT ativo, data, fator FROM desdobramentos ORDER BY data"):
            self.desdobramentos[r["ativo"]].append((r["data"], r["fator"]))
        self.informes = [tuple(r) for r in con.execute(
            "SELECT recebido, cnpj, mes, isin, vp_cota, cotas, segmento, nome FROM fii_mes ORDER BY recebido, mes")]
        con.close()

    # ---------- foto ----------

    def _precos_ate(self, dia: date) -> pd.DataFrame:
        pregoes = [d for d in self.pregoes if d <= dia][-PREGOES_LIDOS:]
        return self.precos[self.precos["data"].between(pd.Timestamp(pregoes[0]), pd.Timestamp(dia))]

    def _documentos_ate(self, cnpj: str, dia: date) -> list[cvm.Documento]:
        limite = (dia - timedelta(days=DIAS_ATE_A_CVM_PUBLICAR)).isoformat()
        return [d for recebido, d in self.documentos.get(cnpj, ()) if recebido <= limite
                and int(d.data[:4]) >= dia.year - (ANOS_DE_BALANCO if d.tipo == "dfp" else ANOS_DE_TRIMESTRE)]

    def banco_em(self, dia: date) -> sqlite3.Connection:
        """O banco do robô como estaria no fim daquele dia."""
        cofre.conferir(dia, self.abrir_cofre)
        con = mercado.conectar(":memory:")
        universo.criar_tabelas(con)
        linhas = universo._resumir(self._precos_ate(dia), self.negociacao)
        con.executemany("INSERT INTO lp_mercado (tipo, ticker, nome, isin, data, preco, volume_medio) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)", [(self.tipo, *linha) for linha in linhas])
        empresas = set()
        for ticker in (linha[0] for linha in linhas):
            empresas.add(self._por_papel(con, ticker, dia))
        for cnpj in sorted(empresas - {None}):
            self._por_empresa(con, cnpj, dia)
        limite = (dia - timedelta(days=DIAS_ATE_A_CVM_PUBLICAR)).isoformat()
        for recebido, cnpj, *informe, nome in self.informes:
            if recebido <= limite:
                con.execute("INSERT OR REPLACE INTO lp_fii_mes VALUES (?, ?, ?, ?, ?, ?)", (cnpj, *informe))
                con.execute("INSERT OR REPLACE INTO lp_empresas VALUES (?, ?, ?, 'fii', NULL)", (cnpj, nome, informe[-1]))
        return con

    def _por_papel(self, con: sqlite3.Connection, ticker: str, dia: date) -> str | None:
        codigo, ativo, hoje = self.codigos.get(ticker), self.ativos.get(ticker), dia.isoformat()
        cnpj = codigo["cnpj"] if codigo else None
        if cnpj:
            acoes = acoes_da_unit(ticker, hoje) if ticker in UNITS else codigo["acoes_por_papel"]
            con.execute("INSERT INTO lp_codigos VALUES (?, ?, ?)", (ticker, cnpj, acoes))
        if ativo not in self.com_fonte:
            return cnpj
        eventos = [(d, f) for d, f in self.desdobramentos[ativo] if d <= hoje]
        desde = dividendos.inicio(dia)
        pagos: dict[str, float] = {}
        for d, valor, _ in self.pagamentos[ativo]:
            if desde <= d <= hoje:
                pagos[d] = pagos.get(d, 0) + valor / dividendos._quantidade(dict(eventos), d)
        con.executemany("INSERT INTO lp_desdobramentos VALUES (?, ?, ?)",
                        [(ticker, d, f) for d, f in dict(eventos).items() if d >= desde])
        con.executemany("INSERT INTO lp_dividendos (ticker, data, valor) VALUES (?, ?, ?)",
                        [(ticker, d, v) for d, v in pagos.items()])
        con.execute("INSERT INTO lp_dividendos_busca VALUES (?, ?)", (ticker, hoje))
        return cnpj

    def _por_empresa(self, con: sqlite3.Connection, cnpj: str, dia: date) -> None:
        cadastro = self.cadastro.get(cnpj)
        if cadastro:
            ja = [r for r in cadastro if r["recebido"] <= dia.isoformat()]
            r = ja[-1] if ja else cadastro[0]           # setor de empresa recém-chegada: o do primeiro cadastro
            con.execute("INSERT INTO lp_empresas VALUES (?, ?, ?, ?, ?)",
                        (cnpj, r["nome"], r["setor"], r["tipo"], r["recuperacao"] if ja else None))
        balancos, acoes, _ = cvm.resolver(self._documentos_ate(cnpj, dia))
        con.executemany("INSERT INTO lp_balancos (cnpj, fim, meses, versao, lucro, patrimonio, ebit, depreciacao, "
                        "divida_bruta, caixa, receita) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", balancos)
        con.executemany("INSERT INTO lp_acoes VALUES (?, ?, ?)", acoes)
        self._anos_antigos(con, cnpj, dia)

    def _anos_antigos(self, con: sqlite3.Connection, cnpj: str, dia: date) -> None:
        """Anos até 2009: o que os balanços abertos não trazem vem do FRE já entregue.

        O robô sabe que a empresa já era aberta porque ela entregou balanço próprio (versão > 0). Desses anos não há
        balanço aberto de ninguém: quem prova é o papel já negociado na B3."""
        primeiro = dia.year - ANOS_DE_BALANCO
        for r in self.anos_do_fre.get(cnpj, ()):
            if r["recebido"] <= dia.isoformat() and int(r["fim"][:4]) >= primeiro:
                con.execute("INSERT INTO lp_balancos (cnpj, fim, meses, versao, lucro, patrimonio, receita) "
                            "VALUES (?, ?, 12, 0, ?, ?, ?) ON CONFLICT DO UPDATE SET lucro = excluded.lucro, "
                            "patrimonio = excluded.patrimonio, receita = excluded.receita WHERE lucro IS NULL",
                            (cnpj, r["fim"], r["lucro"], r["patrimonio"], r["receita"]))
        con.execute("UPDATE lp_balancos SET versao = 1 WHERE cnpj = ? AND versao = 0 AND substr(fim, 1, 4) <= ? "
                    "AND fim >= ?", (cnpj, str(ANO_SEM_BALANCO), self.estreia.get(cnpj, "9999")))

    def selos_em(self, dia: date) -> list[dict]:
        """O selo de cada papel negociado no último ano, no formato que a busca do mês lê. Só pode ser sugerido quem tem
        `liquido`; os outros servem para acompanhar a carteira. Na troca de código, vale o novo."""
        con = self.banco_em(dia)
        try:
            saida: dict[str, dict] = {}
            negociados = [r[0] for r in con.execute("SELECT ticker FROM lp_mercado ORDER BY data") if r[0] in self.ativos]
            for p in sorted(universo.papeis(con, negociados), key=lambda p: p.data_preco or ""):
                if p.ticker not in self.ativos:
                    continue
                ind = indicadores.calcular(con, p, dia, self.limites_ind)
                s = selo.avaliar(ind, self.limites)
                saida[self.ativos[p.ticker]] = {
                    "data": dia.isoformat(), "ticker": p.ticker, "ativo": self.ativos[p.ticker], "cnpj": p.cnpj,
                    "nome": p.nome, "tipo": p.tipo, "setor": p.setor, "liquido": p.liquido, "nivel": s.nivel,
                    "nota": s.nota, "alertas": list(s.alertas), "itens": [asdict(i) for i in s.itens],
                    "indicadores": asdict(ind) | {"data_preco": p.data_preco}}
            return list(saida.values())
        finally:
            con.close()
