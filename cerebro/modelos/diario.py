"""Decisão diária do swing trade (carteira SIMULADA, sem enviar ordens).

Uso (depois da coleta do dia; a coleta diária já chama isto no fim):
    python -m cerebro.modelos.diario            # decide e manda o resumo no Telegram
    python -m cerebro.modelos.diario --sem-aviso

Passos:
1. Modelo: usa o salvo em models/; no primeiro pregão de cada trimestre treina
   um novo com todo o histórico (versão e data no nome). Mesmo procedimento
   validado no backtest walk-forward.
2. Sinais: ações do universo cuja probabilidade passa a régua (1% mais confiantes
   do treino). Ficam gravados no banco com a versão do modelo. Com o robô
   PARADO, os sinais são gravados mas não entram na carteira.
3. Carteira simulada: o mesmo motor do backtest, rodando desde o primeiro dia de
   decisão com os sinais gravados. Compra na abertura do dia seguinte.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from cerebro.dados import precos
from cerebro.dados import variaveis as V
from cerebro.modelos import estrategias as E
from cerebro.modelos import ml
from cerebro.modelos.backtest import Custos, Parametros, Resultado, simular
from comum import avisos
from comum.config import RAIZ, carregar_config, carregar_env
from comum.estado import CAMINHO_PADRAO, EstadoRobo, agora
from comum.logs import configurar_logs

log = logging.getLogger("modelos.diario")

PASTA_MODELOS = RAIZ / "models"
QUANTIL = 0.99
RETREINO_MESES = 3
FABRICA = ml.regressao_logistica


# ---------- modelo ----------

def trimestre(d: date) -> str:
    return f"{d.year}T{(d.month - 1) // RETREINO_MESES + 1}"


def modelo_atual(pasta: Path = PASTA_MODELOS) -> dict | None:
    metas = sorted(pasta.glob("logistica_*.json"))
    if not metas:
        return None
    meta = json.loads(metas[-1].read_text(encoding="utf-8"))
    meta["modelo"] = joblib.load(pasta / meta["arquivo"])
    return meta


def precisa_treinar(meta: dict | None, ultimo_pregao: date) -> bool:
    return meta is None or meta["trimestre"] != trimestre(ultimo_pregao)


def treinar(v: pd.DataFrame, rotulo: pd.Series, ultimo_pregao: date, pasta: Path = PASTA_MODELOS) -> dict:
    """Treina com todo o histórico disponível. O rótulo dos últimos pregões ainda
    não existe (o futuro não aconteceu), então eles ficam de fora sozinhos."""
    apto = v["no_universo"] & rotulo.notna()
    x, y = v.loc[apto, V.COLUNAS_MODELO], rotulo[apto].astype(int)
    modelo = FABRICA()
    modelo.fit(x, y)
    no_treino = modelo.predict_proba(x)[:, 1]
    versao = f"logistica_{trimestre(ultimo_pregao)}_{ultimo_pregao:%Y%m%d}"
    meta = {"versao": versao, "arquivo": f"{versao}.joblib", "trimestre": trimestre(ultimo_pregao),
            "treinado_em": agora(), "dados_ate": str(v.loc[apto, "data"].max().date()),
            "linhas_treino": int(apto.sum()), "taxa_base": float(y.mean()),
            "regua": float(np.quantile(no_treino, QUANTIL)), "quantil": QUANTIL,
            "colunas": V.COLUNAS_MODELO}
    pasta.mkdir(parents=True, exist_ok=True)
    joblib.dump(modelo, pasta / meta["arquivo"])
    (pasta / f"{versao}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("modelo novo %s: %s linhas, régua %.4f", versao, meta["linhas_treino"], meta["regua"])
    return {**meta, "modelo": modelo}


# ---------- banco (sinais gravados) ----------

class Carteira:
    def __init__(self, caminho: Path = CAMINHO_PADRAO):
        self.caminho = caminho
        caminho.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(caminho) as c:
            c.execute("""CREATE TABLE IF NOT EXISTS sinais (
                data TEXT NOT NULL, ativo TEXT NOT NULL, prob REAL NOT NULL, regua REAL NOT NULL,
                executavel INTEGER NOT NULL, modelo TEXT NOT NULL, PRIMARY KEY (data, ativo))""")
            c.execute("""CREATE TABLE IF NOT EXISTS decisoes (
                data TEXT PRIMARY KEY, gerado_em TEXT NOT NULL, modelo TEXT NOT NULL,
                sinais INTEGER NOT NULL, ligado INTEGER NOT NULL, resumo TEXT)""")

    def gravar(self, dia: str, sinais: pd.DataFrame, modelo: str, ligado: bool) -> None:
        with sqlite3.connect(self.caminho) as c:
            c.execute("DELETE FROM sinais WHERE data = ?", (dia,))
            c.executemany("INSERT INTO sinais VALUES (?, ?, ?, ?, ?, ?)",
                          [(dia, r.ativo, float(r.prob), float(r.regua), int(ligado), modelo)
                           for r in sinais.itertuples()])
            c.execute("INSERT OR REPLACE INTO decisoes VALUES (?, ?, ?, ?, ?, NULL)",
                      (dia, agora(), modelo, len(sinais), int(ligado)))

    def salvar_resumo(self, dia: str, texto: str) -> None:
        with sqlite3.connect(self.caminho) as c:
            c.execute("UPDATE decisoes SET resumo = ? WHERE data = ?", (texto, dia))

    def ultimo_resumo(self) -> str | None:
        with sqlite3.connect(self.caminho) as c:
            r = c.execute("SELECT resumo FROM decisoes WHERE resumo IS NOT NULL ORDER BY data DESC LIMIT 1").fetchone()
        return r[0] if r else None

    def salvar_foto(self, r: Resultado, candidatos: pd.DataFrame, regras: dict | None = None) -> None:
        """Guarda a carteira simulada de hoje (para o painel não precisar recalcular)."""
        def _txt(df: pd.DataFrame) -> pd.DataFrame:
            df = df.copy()
            for c in df.columns:
                if pd.api.types.is_datetime64_any_dtype(df[c]):
                    df[c] = df[c].dt.strftime("%Y-%m-%d")
            return df
        pat = pd.DataFrame({"data": r.patrimonio.index.strftime("%Y-%m-%d"), "valor": r.patrimonio.values})
        cols = ["ativo", "qtd", "preco_ref", "stop_ref", "alvo_ref", "prob"]
        cand = candidatos[cols] if len(candidatos) else pd.DataFrame(columns=cols)
        tabelas = {"patrimonio": pat, "operacoes": _txt(r.operacoes), "posicoes": _txt(r.abertas),
                   "candidatos": cand, "regras": pd.DataFrame([regras]) if regras else pd.DataFrame()}
        with sqlite3.connect(self.caminho) as c:
            for nome, df in tabelas.items():
                c.execute(f"DROP TABLE IF EXISTS {nome}")
                if len(df.columns):          # sem operação ainda: a tabela fica de fora (o painel entende)
                    df.to_sql(nome, c, index=False)

    def sinais(self) -> pd.DataFrame:
        with sqlite3.connect(self.caminho) as c:
            df = pd.read_sql("SELECT * FROM sinais", c)
        df["data"] = pd.to_datetime(df["data"])
        return df

    def decisao_anterior(self, dia: str) -> pd.Timestamp | None:
        with sqlite3.connect(self.caminho) as c:
            r = c.execute("SELECT MAX(data) FROM decisoes WHERE data < ?", (dia,)).fetchone()[0]
        return pd.Timestamp(r) if r else None

    def inicio(self) -> pd.Timestamp | None:
        with sqlite3.connect(self.caminho) as c:
            r = c.execute("SELECT MIN(data) FROM decisoes").fetchone()[0]
        return pd.Timestamp(r) if r else None


# ---------- decisão ----------

@dataclass
class Decisao:
    dia: pd.Timestamp
    modelo: dict
    treinou: bool
    ligado: bool
    candidatos: pd.DataFrame        # sinais de hoje com quantidade estimada (compra amanhã na abertura)
    carteira: Resultado
    capital: float
    na_lista: list[str] = field(default_factory=list)      # papéis em carteira na lista separada da B3
    sem_preco: list[str] = field(default_factory=list)     # papéis em carteira que ficaram sem preço agora
    erro_lista: bool = False                               # a lista separada não pôde ser lida


def conferir_carteira(em_carteira: set[str], v: pd.DataFrame, mercado: pd.DataFrame, dia: pd.Timestamp,
                      anterior: pd.Timestamp | None) -> tuple[list[str], list[str]]:
    """(papéis na lista separada hoje, papéis que ficaram sem preço) entre os que o robô tem.
    Sem preço só entra uma vez: na primeira decisão depois do último negócio do papel.
    A conta real pode estar com o código antigo da empresa: vale o último dia daquele código."""
    na_lista = set(mercado[(mercado["data"] == dia) & mercado["especial"].astype(bool)]["ativo"])
    ultimo: dict[str, pd.Timestamp] = {}
    for tabela, coluna in ((v, "ticker"), (v, "ativo"), (mercado, "ativo")):
        if coluna in tabela:
            for a, d in tabela[tabela[coluna].isin(em_carteira)].groupby(coluna)["data"].max().items():
                ultimo[a] = max(d, ultimo.get(a, d))
    sem = [a for a in em_carteira - na_lista if a not in ultimo or
           (ultimo[a] < dia and (anterior is None or ultimo[a] >= anterior))]
    return sorted(em_carteira & na_lista), sorted(sem)


def parametros(capital: float) -> Parametros:
    """Regras da carteira simulada: as mesmas do backtest aprovado, com o risco de config/risco.yaml."""
    r = carregar_config().risco
    cdi = pd.read_parquet(V.PASTA_MACRO / "cdi_diario.parquet").set_index("data")["valor"] / 100
    return Parametros(capital=capital, risco_pct=r.risco_por_operacao_pct, max_posicoes=r.max_posicoes_abertas,
                      max_valor_ordem_pct=r.max_valor_por_ordem_pct, stop_atr=ml.STOP_ATR, alvo_atr=ml.ALVO_ATR,
                      max_dias=ml.HORIZONTE, custos=Custos.do_arquivo(), rendimento_caixa=cdi)


def decidir(v: pd.DataFrame | None = None, carteira: Carteira | None = None,
            estado: EstadoRobo | None = None, pasta: Path = PASTA_MODELOS,
            lista: pd.DataFrame | None = None) -> Decisao:
    v = V.carregar_tudo() if v is None else v
    carteira = carteira or Carteira()
    estado = estado or EstadoRobo()
    dia = v["data"].max()

    meta, treinou = modelo_atual(pasta), False
    if precisa_treinar(meta, dia.date()):
        rotulo = V.rotular(v, ml.STOP_ATR, ml.ALVO_ATR, ml.HORIZONTE)
        meta, treinou = treinar(v, rotulo, dia.date(), pasta), True

    hoje = v[(v["data"] == dia) & v["no_universo"]].copy()
    hoje["prob"] = meta["modelo"].predict_proba(hoje[meta["colunas"]])[:, 1] if len(hoje) else []
    hoje["regua"] = meta["regua"]
    sinais = hoje[hoje["prob"] >= meta["regua"]].sort_values("prob", ascending=False)
    ligado = estado.ligado()
    carteira.gravar(str(dia.date()), sinais, meta["versao"], ligado)

    capital = carregar_config().risco.capital_inicial
    p = parametros(capital)
    inicio = carteira.inicio()
    hist = carteira.sinais()
    hist = hist[hist["executavel"] == 1]
    s = pd.DataFrame({"data": hist["data"], "ativo": hist["ativo"], "entrar": True, "sair": False,
                      "pontuacao": hist["prob"]})
    mercado, erro_lista = E.mercado(v[v["data"] >= inicio]), False
    try:                                   # um erro na lista separada nunca impede a decisão do dia
        mercado = E.com_lista_separada(mercado, precos.carregar_lista_separada() if lista is None else lista)
    except Exception:
        log.exception("lista separada da B3 ignorada nesta decisão")
        mercado, erro_lista = mercado.assign(especial=False), True
    r = simular(mercado, s, p)

    # quantidade estimada para amanhã (o preço de verdade é o da abertura)
    pat = float(r.patrimonio.iloc[-1])
    vagas = max(0, p.max_posicoes - len(r.abertas))
    ja = set(r.abertas["ativo"]) if len(r.abertas) else set()
    reais = {p["ativo"] for p in (estado.carteira_real() or {}).get("posicoes", [])}
    na_lista, sem_preco = conferir_carteira(ja | reais, v, mercado, dia, carteira.decisao_anterior(str(dia.date())))
    cand = sinais[~sinais["ativo"].isin(ja)].head(vagas).copy()
    if len(cand):
        bruto = cand["fechamento"] / cand["fator"]
        risco_acao = p.stop_atr * cand["atr"] / cand["fator"]
        qtd = np.floor(pat * p.risco_pct / 100 / risco_acao)
        cand["qtd"] = np.minimum(qtd, np.floor(pat * p.max_valor_ordem_pct / 100 / bruto)).astype(int)
        cand["preco_ref"] = bruto
        cand["stop_ref"] = bruto - risco_acao
        cand["alvo_ref"] = bruto + p.alvo_atr * cand["atr"] / cand["fator"]
        cand = cand[cand["qtd"] >= 1]
    return Decisao(dia=dia, modelo=meta, treinou=treinou, ligado=ligado, candidatos=cand, carteira=r, capital=capital,
                   na_lista=na_lista, sem_preco=sem_preco, erro_lista=erro_lista)


def _rs(x: float) -> str:
    return f"R$ {x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def texto_resumo(d: Decisao) -> str:
    r = d.carteira
    pat = float(r.patrimonio.iloc[-1])
    linhas = [f"📈 Swing — decisão de {d.dia:%d/%m/%Y} (carteira SIMULADA)"]
    if not d.ligado:
        linhas.append("🔴 Robô PARADO: os sinais foram registrados, mas não entram na carteira. Use /retomar para liberar.")
    for a in d.na_lista:
        linhas.append(f"🚨 {a} está em carteira e foi para a lista separada da B3 (recuperação judicial ou "
                      "situação parecida). O robô não compra mais. O stop continua registrado, mas o preço pode "
                      "pular por cima dele: confira no MT5 se quer vender já.")
    for a in d.sem_preco:
        linhas.append(f"⚠️ {a} está em carteira e não teve preço neste pregão (suspensa, mudou de código ou saiu "
                      "da bolsa?). Confira no MT5. Este aviso não se repete.")
    if d.erro_lista:
        linhas.append("⚠️ Hoje não consegui ler a lista separada da B3 (recuperação judicial). A decisão foi feita sem ela.")
    if d.treinou:
        linhas.append(f"🧠 Modelo novo do trimestre: {d.modelo['versao']}")
    variacao = f"{100 * (pat / d.capital - 1):+.1f}".replace(".", ",")
    linhas.append(f"💰 Patrimônio: {_rs(pat)} ({variacao}% desde {r.patrimonio.index[0]:%d/%m/%Y})")
    if len(r.abertas):
        linhas.append("\nPosições abertas:")
        for a in r.abertas.itertuples():
            linhas.append(f"• {a.ativo}: {a.qtd} ações, entrada {_rs(a.preco_entrada)}, stop {_rs(a.stop)}, "
                          f"agora {_rs(a.valor_atual)} ({a.dias} {'pregão' if a.dias == 1 else 'pregões'})")
    else:
        linhas.append("\nPosições abertas: nenhuma")
    hoje_fech = r.operacoes[r.operacoes["saida"] == d.dia] if len(r.operacoes) else r.operacoes
    for o in hoje_fech.itertuples():
        if o.motivo == "sem preço na bolsa":
            linhas.append(f"✔️ {o.ativo} está sem preço há vários pregões (saiu da bolsa ou foi suspensa): encerrada na simulação pelo último preço, {_rs(o.resultado)}")
        else:
            linhas.append(f"✔️ Vendeu {o.ativo} ({o.motivo}): {_rs(o.resultado)}")
    if len(d.candidatos):
        linhas.append("\nCompras previstas para amanhã (na abertura):")
        for c in d.candidatos.itertuples():
            linhas.append(f"• {c.ativo}: ~{c.qtd} ações a ~{_rs(c.preco_ref)}, stop ~{_rs(c.stop_ref)}, "
                          f"alvo ~{_rs(c.alvo_ref)} (confiança {100 * c.prob:.0f}%)")
    else:
        linhas.append("\nCompras previstas para amanhã: nenhuma (nenhuma ação passou a régua ou não há vaga)")
    if len(r.operacoes):
        op = r.operacoes
        linhas.append(f"\nDesde o início: {len(op)} operações, {100 * (op['resultado'] > 0).mean():.0f}% de acerto, "
                      f"resultado {_rs(op['resultado'].sum())}")
    linhas.append("Nenhuma ordem real foi enviada.")
    return "\n".join(linhas)


def executar() -> str:
    """Decide, guarda o resumo no banco (para o /resumo do Telegram) e devolve o texto."""
    carteira = Carteira()
    d = decidir(carteira=carteira)
    texto = texto_resumo(d)
    carteira.salvar_resumo(str(d.dia.date()), texto)
    carteira.salvar_foto(d.carteira, d.candidatos,
                         {"max_dias": ml.HORIZONTE, "stop_atr": ml.STOP_ATR, "alvo_atr": ml.ALVO_ATR})
    return texto


def main() -> int:
    parser = argparse.ArgumentParser(description="Decisão diária do swing (simulada)")
    parser.add_argument("--sem-aviso", action="store_true")
    args = parser.parse_args()
    carregar_env()
    configurar_logs("decisao.log")
    try:
        texto = executar()
    except Exception as e:
        log.exception("decisão diária falhou")
        if not args.sem_aviso:
            avisos.enviar(f"⚠️ Decisão do swing falhou: {type(e).__name__}: {str(e)[:200]}")
        return 1
    print(texto)
    if not args.sem_aviso:
        avisos.enviar(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
