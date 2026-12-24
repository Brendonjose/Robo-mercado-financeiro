"""Roda o estudo por etapas. Exemplo, da pasta do projeto:

    python -m cerebro.longo_prazo.estudo.rodar montar --baixado PASTA --publico PASTA_DATA
    python -m cerebro.longo_prazo.estudo.rodar congelar --baixado PASTA --publico PASTA_DATA --ate DIA --abrir-cofre
    python -m cerebro.longo_prazo.estudo.rodar medir  --baixado PASTA --publico PASTA_DATA

Sem --abrir-cofre, nada depois de 31/12/2022 é lido. O cofre só se abre uma vez, com o Brendon.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import pickle
import sqlite3
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd

from cerebro.longo_prazo.estudo import base, cofre, estatistica, mercado_total, prazo, simular
from cerebro.longo_prazo.estudo.momento import Historico, Opcoes
from cerebro.longo_prazo.selo import carregar_limites

INICIO = date(2012, 4, 1)       # primeiro mês com as 7 regras calculáveis (ver o protocolo)
PROCESSOS = 2                   # a máquina tem 4 núcleos e outros trabalhos


class DataAlemDosDados(ValueError):
    """Pediram um dia que alguma das fontes não tem: o que falta viraria rendimento zero sem ninguém notar."""


class Pastas:
    def __init__(self, baixado: Path, publico: Path, abrir_cofre: bool, ate: date):
        self.baixado, self.abrir_cofre, self.ate = baixado, abrir_cofre, cofre.conferir(ate, abrir_cofre)
        self.precos, self.trocas = publico / "precos" / "b3_bruto", publico / "precos" / "trocas_ticker.parquet"
        self.macro = publico / "macro"
        self.saida = baixado / ("cofre" if abrir_cofre else "aberto")
        self.saida.mkdir(exist_ok=True)


def _ler_indice(antigo: Path, novo: Path, coluna: str) -> pd.Series:
    df = pd.concat([pd.read_parquet(antigo), pd.read_parquet(novo)]).drop_duplicates("data", keep="last")
    return df.set_index("data")[coluna].sort_index()


def _cdi(p: Pastas) -> pd.Series:
    return _ler_indice(p.baixado / "cdi_antigo.parquet", p.macro / "cdi_diario.parquet", "valor")


def _ibovespa(p: Pastas) -> pd.Series:
    return _ler_indice(p.baixado / "ibov_antigo.parquet", p.macro / "ibovespa.parquet", "ibovespa")


def _conferir_fim(nome: str, serie: pd.Series, dias: list[date]) -> None:
    if dias[-1] > serie.index[-1].date():
        raise DataAlemDosDados(f"{nome} só vai até {serie.index[-1]:%d/%m/%Y}; pediram até {dias[-1]:%d/%m/%Y}")


def ler_cdi(p: Pastas, dias: list[date]) -> np.ndarray:
    cdi = _cdi(p) / 100
    _conferir_fim("O CDI", cdi, dias)
    return cdi.reindex(pd.DatetimeIndex(dias)).fillna(0).to_numpy()


def ler_ibovespa(p: Pastas, dias: list[date]) -> np.ndarray:
    """Retorno diário. O Ibovespa já conta os dividendos como reinvestidos."""
    i, alvo = _ibovespa(p), pd.DatetimeIndex(dias)
    _conferir_fim("O Ibovespa", i, dias)
    return i.reindex(i.index.union(alvo)).ffill().reindex(alvo).pct_change().fillna(0).to_numpy()


@dataclass(frozen=True)
class Parte:
    """Uma das três partes do estudo: ações (principal), selo parcial desde 2001 e FIIs."""
    nome: str
    banco: str
    tipo: str                   # de lp_mercado
    pedido: str                 # do objetivo do mês
    inicio: date

    def precos_do_robo(self, p: Pastas) -> pd.DataFrame:
        """Só o que o robô lê, para o selo."""
        if self.nome == "fiis":
            return base.ler_precos(p.baixado / "fii_bruto", p.ate)
        df = base.ler_precos(p.precos, p.ate)
        if self.nome == "parcial":
            velhos = base.ler_precos(p.baixado / "acoes_antigas", p.ate)
            velhos = velhos[(velhos["ticker"] != "ELPL4") | (velhos["data"] > "2006-12-31")]    # ver montar_parcial
            df = pd.concat([velhos[velhos["data"] >= "1998-03-16"], df], ignore_index=True)
        return df

    def precos_todos(self, p: Pastas) -> pd.DataFrame:
        """Também os de recuperação judicial, para o valor de quem já tinha o papel."""
        if self.nome == "fiis":
            return self.precos_do_robo(p)
        especial = base.ler_precos(p.baixado / "b3_especial", p.ate)
        return pd.concat([self.precos_do_robo(p), especial[especial["data"] >= "1998-03-16"]], ignore_index=True)


PARTES = {"principal": Parte("principal", "base.db", "acao", "acoes", INICIO),
          "parcial": Parte("parcial", "base_parcial.db", "acao", "acoes", date(2001, 1, 1)),
          "fiis": Parte("fiis", "base_fii.db", "fii", "fiis", date(2018, 1, 1))}


def ultimo_dia_comum(p: Pastas, parte: Parte) -> date:
    """O último dia que todas as fontes têm. As de balanço e dividendo não dizem até quando vão: vale o dia da coleta,
    anotado em coleta.json."""
    pastas = [p.baixado / "fii_bruto"] if parte.nome == "fiis" else [p.precos, p.baixado / "b3_especial"]
    fins = [pd.read_parquet(sorted(pasta.glob("*.parquet"))[-1], columns=["data"])["data"].max().date() for pasta in pastas]
    fins += [s.index[-1].date() for s in (_cdi(p), _ibovespa(p))]
    fins += [date.fromisoformat(d) for d in json.loads((p.baixado / "coleta.json").read_text(encoding="utf-8")).values()]
    return min(fins)


def conferir_datas(p: Pastas, parte: Parte) -> None:
    fim = ultimo_dia_comum(p, parte)
    if p.ate > fim:
        raise DataAlemDosDados(f"o último dia que todas as fontes têm é {fim:%d/%m/%Y}; use --ate até ele")


def marca_do_codigo() -> str:
    """Impressão digital de tudo o que muda um selo ou uma conta: programas do longo prazo, o que eles usam e os limites."""
    raiz = Path(__file__).resolve().parents[3]
    arquivos = [*(raiz / "cerebro").rglob("*.py"), *(raiz / "comum").rglob("*.py"), *(raiz / "config").glob("*.yaml")]
    marca = hashlib.sha256()
    for a in sorted(arquivos):
        marca.update(str(a.relative_to(raiz)).encode() + b"\0" + a.read_bytes())
    return marca.hexdigest()


def marca_do_arquivo(arquivo: Path) -> str:
    with arquivo.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


CONGELADO = Path(__file__).resolve().parents[3] / "docs" / "estudos" / "2026-12-selo-congelado.json"


class NaoCongelado(RuntimeError):
    """O cofre só mede o que foi congelado antes, e uma vez só."""


def _marcas(p: Pastas) -> dict[str, str]:
    """Do dia final, do código com a configuração, e de cada pasta ou arquivo de dados."""
    raiz = Path(__file__).resolve().parents[3]
    dados = [p.precos, p.trocas, p.macro, *sorted(x for x in p.baixado.glob("*.parquet")), p.baixado / "coleta.json",
             *(p.baixado / n for n in ("b3_especial", "fii_bruto", "acoes_antigas", "cvm", "b3div", "b3nome", "yahoo")),
             *sorted(p.saida.glob("*.db"))]
    marcas = {"ate": str(p.ate), "codigo e configuracao": marca_do_codigo()}
    marcas |= {f"config/{a.name}": marca_do_arquivo(a) for a in sorted((raiz / "config").glob("*.yaml"))}
    for d in dados:
        arquivos = sorted(d.iterdir()) if d.is_dir() else [d] if d.exists() else []
        junto = hashlib.sha256("".join(a.name + marca_do_arquivo(a) for a in arquivos).encode()).hexdigest()
        marcas[f"{d.parent.name}/{d.name}" if d.suffix == ".db" else d.name] = junto
    return marcas


def congelar(p: Pastas, papel: Path = CONGELADO) -> None:
    papel.write_text(json.dumps(_marcas(p), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def conferir_congelado(p: Pastas, parte: Parte, papel: Path = CONGELADO) -> None:
    if not papel.exists():
        raise NaoCongelado("nada foi congelado ainda")
    antes, agora = json.loads(papel.read_text(encoding="utf-8")), _marcas(p)
    if mudou := [k for k in {**antes, **agora} if antes.get(k) != agora.get(k)]:
        raise NaoCongelado(f"mudou depois de congelado: {', '.join(mudou)}")
    if (p.saida / f"resultado_{parte.nome}.pkl").exists():
        raise NaoCongelado("o cofre só se abre uma vez, e esta parte já foi medida")


def gravar(destino: Path, dados: bytes) -> None:
    """Escreve ao lado e só então troca o nome: um programa cortado no meio não deixa arquivo pela metade."""
    provisorio = destino.with_name(destino.name + ".provisorio")
    provisorio.write_bytes(dados)
    provisorio.replace(destino)


def _selos_de(dias: list[date], p: Pastas, parte: Parte, opcoes: Opcoes) -> list[list[dict]]:
    h = Historico(p.saida / parte.banco, parte.precos_do_robo(p), p.ate, p.abrir_cofre, opcoes, parte.tipo)
    return [h.selos_em(d) for d in dias]


def _calcular(dias: list[date], p: Pastas, parte: Parte, opcoes: Opcoes) -> list[list[dict]]:
    with ProcessPoolExecutor(PROCESSOS) as fila:
        feitas = list(fila.map(partial(_selos_de, p=p, parte=parte, opcoes=opcoes), [dias[i::PROCESSOS] for i in range(PROCESSOS)]))
    selos: list = [None] * len(dias)
    for i, feita in enumerate(feitas):
        selos[i::PROCESSOS] = feita
    return selos


def calcular_selos(p: Pastas, parte: Parte, tab: mercado_total.Tabelas, calendario: list[simular.Mes],
                   opcoes: Opcoes = Opcoes()) -> list:
    """Os selos de cada mês, de todos os papéis negociados no último ano. Ficam em disco, com a marca da base, do código,
    da configuração, das datas e das opções no nome: mudou qualquer uma, a conta é refeita."""
    dias = [tab.dias[m.dados] for m in calendario]
    tudo = "|".join([marca_do_arquivo(p.saida / parte.banco), marca_do_codigo(), str(p.ate), repr(opcoes), *map(str, dias)])
    arquivo = p.saida / f"selos_{parte.nome}_{hashlib.sha256(tudo.encode()).hexdigest()[:16]}.pkl"
    if arquivo.exists():
        return pickle.loads(arquivo.read_bytes())
    selos = _calcular(dias, p, parte, opcoes)
    gravar(arquivo, pickle.dumps(selos))
    return selos


# ---------- medir ----------
SORTEIOS = 1000
_mundo: dict = {}               # o que os processos do sorteio herdam prontos


def _um_sorteio(semente: int) -> tuple[float, float, float]:
    m = _mundo
    r = simular.simular(m["tab"], m["cdi"], m["calendario"], simular.Sorteio(m["tab"], m["selos"], m["limites"], semente,
                                                                              m["pedido"]),
                        perda_na_saida=m["perda"])
    return r.valor[-1], estatistica.ao_ano(r.retorno, r.dias), estatistica.pior_queda(r.retorno)


def sortear(tab, cdi, calendario, selos, limites, perda: float, quantos: int,
            pedido: str) -> np.ndarray:
    _mundo.update(tab=tab, cdi=cdi, calendario=calendario, selos=selos, limites=limites, perda=perda, pedido=pedido)
    with ProcessPoolExecutor(PROCESSOS) as fila:
        return np.array(list(fila.map(_um_sorteio, range(quantos), chunksize=10)))


def resumo(r: simular.Resultado) -> dict:
    return {"aportado": float(r.aportes.sum()), "final": float(r.valor[-1]),
            "ao_ano": estatistica.ao_ano(r.retorno, r.dias),
            "do_bolso": estatistica.ao_ano_do_bolso(r.aportes, r.valor[-1], r.dias),
            "pior_queda": estatistica.pior_queda(r.retorno), "parado_medio": float((r.parado / r.valor).mean())}


def metas(robo: simular.Robo, limites: dict) -> dict:
    """O que o robô viu a cada mês, frente às metas do Brendon."""
    alvo, m = limites["metas"], pd.DataFrame(robo.meses)
    dy, cresceu = m["dividendo_mes"].dropna().astype(float), m["crescimento_12m"].dropna().astype(float)
    return {"meses": len(m), "esperou": int((m["compras"].str.len() == 0).sum()),
            "sem_aprovada": int((m["aprovadas"] == 0).sum()), "aprovadas_mediana": float(m["aprovadas"].median()),
            "dividendo_mes_mediana": float(dy.median()), "meses_na_meta_dividendo": float((dy >= alvo["dividendo_mes"]).mean()),
            "crescimento_mediana": float(cresceu.median()), "abaixo_de_8": float((cresceu < alvo["crescimento_min"]).mean()),
            "entre_8_e_15": float(cresceu.between(alvo["crescimento_min"], alvo["crescimento_max"]).mean()),
            "acima_de_15": float((cresceu > alvo["crescimento_max"]).mean()),
            "papeis_comprados": len({t for lista in m["compras"] for t in lista})}


def sem_ligacao_como_aprovada(selos: list[list[dict]], sem_dado: set[str]) -> list[list[dict]]:
    """Tratamento pessimista: o papel que ESTE ESTUDO não conseguiu ligar aos dados entra como aprovado, no topo."""
    return [[s | {"nivel": "aprovada", "nota": 1.0, "setor": s["setor"] or "Desconhecido"}
             if s["ativo"] in sem_dado and s["nivel"] == "sem_dados" else s for s in lista] for lista in selos]


def medir_carteiras(tab, cdi, ibov, calendario, selos, limites, perda=0.0, sorteios=SORTEIOS, caixa_rende=True,
                    pedido="acoes") -> dict:
    robo = simular.Robo(tab, selos, limites, pedido)
    carteiras = {
        "selo": simular.simular(tab, cdi, calendario, robo, perda_na_saida=perda, caixa_rende=caixa_rende),
        "partes_iguais": simular.simular(tab, cdi, calendario, simular.PartesIguais(tab, selos), perda_na_saida=perda),
        "ibovespa": simular.aplicar(tab, calendario, ibov, simular.CUSTO), "cdi": simular.aplicar(tab, calendario, cdi)}
    saida = {nome: resumo(r) for nome, r in carteiras.items()}
    saida["selo"] |= {"metas": metas(robo, limites)}
    selo = carteiras["selo"]
    saida["diferenca"] = {n: estatistica.diferenca_ao_ano(selo.retorno, r.retorno, r.dias)
                          for n, r in carteiras.items() if n != "selo"}
    if sorteios:
        s = sortear(tab, cdi, calendario, selos, limites, perda, sorteios, pedido)
        saida["sorteio"] = {"final_faixa": np.quantile(s[:, 0], [.05, .5, .95]).tolist(),
                            "ao_ano_faixa": np.quantile(s[:, 1], [.05, .5, .95]).tolist(),
                            "queda_mediana": float(np.median(s[:, 2])),
                            "posicao_final": estatistica.posicao(selo.valor[-1], s[:, 0]),
                            "posicao_ao_ano": estatistica.posicao(saida["selo"]["ao_ano"], s[:, 1])}
    saida["_series"] = {n: (r.dias, r.retorno, r.valor) for n, r in carteiras.items()} | {"meses": robo.meses}
    return saida


def so_dividendos(selos: list[list[dict]]) -> list[list[dict]]:
    """O selo parcial: passa quem cumpre as duas regras de dividendo, sem o alerta de dividendo alto demais.
    Sem cadastro de setor antes de 2010, cada empresa conta como o próprio setor."""
    def nivel(s: dict) -> str:
        passou = {i["chave"] for i in s["itens"] if i["situacao"] == "passou"}
        return "aprovada" if {"dividendos", "constancia"} <= passou and not s["alertas"] else "fora"
    return [[s | {"nivel": nivel(s), "nota": 1.0, "setor": s["ticker"][:4]} for s in lista] for lista in selos]


def _sem_ligacao(banco: Path) -> set[str]:
    con = sqlite3.connect(f"file:{banco}?mode=ro", uri=True)
    achados = {r[0] for r in con.execute(
        "SELECT ativo FROM fontes WHERE NOT yahoo AND NOT b3 UNION SELECT ativo FROM ativos JOIN codigos "
        "USING (ticker) WHERE cnpj IS NULL")}
    con.close()
    return achados


def medir(p: Pastas, parte: Parte, sorteios: int) -> dict:
    """Todos os tratamentos do protocolo (seção 8) e os testes por prazo."""
    banco = p.saida / parte.banco
    tab = mercado_total.montar(banco, parte.precos_todos(p), p.ate, p.abrir_cofre)
    cdi, ibov, limites = ler_cdi(p, tab.dias), ler_ibovespa(p, tab.dias), carregar_limites()
    calendario = simular.meses(tab, max(parte.inicio, cofre.INICIO_DO_COFRE) if p.abrir_cofre else parte.inicio, p.ate)
    selos = calcular_selos(p, parte, tab, calendario)
    if parte.nome == "parcial":
        selos = so_dividendos(selos)
    painel = prazo.painel(tab, prazo.rendimento_total(tab, cdi), calendario, selos)
    painel.to_parquet(p.saida / f"painel_{parte.nome}.parquet")
    saida = {"prazos": {n: prazo.por_nivel(painel, n).to_dict("records") for n in prazo.PRAZOS}}
    saida["dividendos"] = prazo.dividendos_depois(painel, limites["dy_min_fii" if parte.tipo == "fii" else "dy_min_comum"])
    if parte.nome == "fiis":        # só FII, a carteira pararia no limite de 30% por setor: não há carteira a medir
        return saida
    contas = partial(medir_carteiras, tab, cdi, ibov, limites=limites, pedido=parte.pedido)
    saida["principal"] = contas(calendario, selos, sorteios=sorteios)
    saida["pessimista_saida"] = contas(calendario, selos, perda=PERDA_NA_SAIDA, sorteios=sorteios)
    saida["caixa_zero"] = contas(calendario, selos, caixa_rende=False, sorteios=0)
    if parte.nome == "principal":
        piores = sem_ligacao_como_aprovada(selos, _sem_ligacao(banco))
        saida["pessimista_total"] = contas(calendario, piores, perda=PERDA_NA_SAIDA, sorteios=sorteios)
        primeira = calcular_selos(p, parte, tab, calendario, Opcoes(data_da_primeira_versao=True))
        saida["primeira_versao"] = contas(calendario, primeira, sorteios=sorteios)
        saida["valor_da_b3"] = _com_valor_da_b3(p, parte, cdi, ibov, limites, calendario, sorteios)
        if not p.abrir_cofre:
            k = next(i for i, m in enumerate(calendario) if m.mes == SO_BALANCO)
            saida["so_balanco"] = contas(calendario[k:], selos[k:], sorteios=sorteios)
    return saida


def _com_valor_da_b3(p: Pastas, parte: Parte, cdi, ibov, limites, calendario, sorteios: int) -> dict:
    """Exploratório (emenda de 24/12/2026): na discordância, vale o dividendo da lista da B3, no selo e no dinheiro."""
    tab = mercado_total.montar(p.saida / parte.banco, parte.precos_todos(p), p.ate, p.abrir_cofre, valor_da_b3=True)
    selos = calcular_selos(p, parte, tab, calendario, Opcoes(valor_da_b3=True))
    return medir_carteiras(tab, cdi, ibov, calendario, selos, limites, sorteios=sorteios, pedido=parte.pedido)


PERDA_NA_SAIDA = 0.30
SO_BALANCO = "2014-04"


# ---------- programa ----------

def main(argumentos: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    a = argparse.ArgumentParser(description="Teste histórico do selo de longo prazo")
    a.add_argument("etapa", choices=("montar", "congelar", "medir"))
    a.add_argument("--parte", choices=tuple(PARTES), default="principal")
    a.add_argument("--baixado", type=Path, required=True)
    a.add_argument("--publico", type=Path, required=True)
    a.add_argument("--ate", type=date.fromisoformat, default=cofre.ABERTO_ATE)
    a.add_argument("--sorteios", type=int, default=SORTEIOS)
    a.add_argument("--abrir-cofre", action="store_true", help="só uma vez, com o Brendon, depois da revisão")
    a = a.parse_args(argumentos)
    p, parte = Pastas(a.baixado, a.publico, a.abrir_cofre, a.ate), PARTES[a.parte]
    conferir_datas(p, parte)
    if a.etapa == "montar":
        destino = p.saida / parte.banco
        if parte.nome == "principal":
            base.montar(destino, p.baixado, p.precos, p.trocas, p.ate, p.abrir_cofre)
        elif parte.nome == "parcial":
            base.montar_parcial(destino, p.baixado, p.precos, p.ate, p.abrir_cofre)
        else:
            base.montar_fiis(destino, p.baixado, p.ate, p.abrir_cofre)
        return 0
    if a.etapa == "congelar":
        congelar(p)
        return 0
    if p.abrir_cofre:
        conferir_congelado(p, parte)
    r = medir(p, parte, a.sorteios)
    gravar(p.saida / f"resultado_{parte.nome}.pkl", pickle.dumps(r))
    sem_series = {k: {c: v for c, v in x.items() if c != "_series"} if isinstance(x, dict) else x for k, x in r.items()}
    print(json.dumps(sem_series, indent=1, ensure_ascii=False, default=float))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
