"""Baixa e guarda o histórico intradiário do MT5 (barras de 1, 5 e 15 minutos).

Só LÊ dados: não envia nenhuma ordem. Nunca mostra login nem senha.

Na primeira vez baixa tudo o que a corretora entrega (M1 ~1 ano, M5 e M15 ~4-5 anos).
Depois, cada execução baixa só o que é novo e junta ao que já existe. Como a
corretora apaga o histórico de 1 minuto mais velho que ~1 ano, rodar pelo menos
1 vez por semana garante que nada se perde.

Uso (no Windows, com o MT5 aberto e logado):
    python -m executor.corretoras.historico_mt5
    python -m executor.corretoras.historico_mt5 --ativos PETR4 VALE3   # só alguns

Arquivos: data/intradiario/<tempo>/<ativo>.parquet. O horário das barras é o do
servidor da corretora.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from comum.config import RAIZ, carregar_env
from executor.corretoras.teste_mt5 import conectar

PASTA = RAIZ / "data" / "intradiario"
TEMPOS = ["M1", "M5", "M15"]
FUTUROS = [("WIN$N", "WIN$"), ("WDO$N", "WDO$")]      # contínuo: o nome varia entre corretoras
MAX_BARRAS = 2_000_000
INICIO_MAIS_ANTIGO = datetime(2015, 1, 1, tzinfo=timezone.utc)
COLUNAS = ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]


def para_tabela(barras) -> pd.DataFrame:
    """Converte o retorno do MT5 numa tabela com a coluna 'time' em data e hora."""
    if barras is None or len(barras) == 0:
        return pd.DataFrame(columns=COLUNAS)
    df = pd.DataFrame(barras)[COLUNAS]
    df["time"] = pd.to_datetime(df["time"], unit="s")
    return df


def mesclar(antigo: pd.DataFrame, novo: pd.DataFrame) -> pd.DataFrame:
    """Junta o que já existe com o novo. Barra repetida: fica a mais recente (a do fim
    do pregão substitui a que foi gravada ainda incompleta)."""
    partes = [d for d in (antigo, novo) if len(d)]
    if not partes:
        return pd.DataFrame(columns=COLUNAS)
    df = pd.concat(partes, ignore_index=True)
    return (df.drop_duplicates("time", keep="last").sort_values("time")
              .reset_index(drop=True))


def atualizar_ativo(mt5, simbolo: str, tempo: str, pasta: Path = PASTA) -> dict:
    """Baixa um ativo em um tempo gráfico e grava. Devolve um resumo."""
    arquivo = pasta / tempo / f"{simbolo.replace('$', '_')}.parquet"
    antigo = pd.read_parquet(arquivo) if arquivo.exists() else pd.DataFrame(columns=COLUNAS)
    tf = getattr(mt5, f"TIMEFRAME_{tempo}")
    agora = datetime.now(timezone.utc) + timedelta(days=1)
    if len(antigo):
        desde = antigo["time"].max().to_pydatetime().replace(tzinfo=timezone.utc) - timedelta(days=1)
        novo = para_tabela(mt5.copy_rates_range(simbolo, tf, desde, agora))
    else:
        novo = para_tabela(mt5.copy_rates_from_pos(simbolo, tf, 0, MAX_BARRAS))
        if len(novo) == 0:
            novo = para_tabela(mt5.copy_rates_range(simbolo, tf, INICIO_MAIS_ANTIGO, agora))
    df = mesclar(antigo, novo)
    if len(df):
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(arquivo, index=False)
    return {"ativo": simbolo, "tempo": tempo, "novas": len(df) - len(antigo), "total": len(df),
            "desde": df["time"].min() if len(df) else None,
            "ate": df["time"].max() if len(df) else None}


def lista_acoes() -> list[str]:
    """Ações do Ibovespa de hoje (lista oficial da B3)."""
    from cerebro.coleta.ibovespa import baixar_composicao
    return baixar_composicao()["ticker"].tolist()


def escolher_futuros(mt5) -> list[str]:
    escolhidos = []
    for opcoes in FUTUROS:
        for s in opcoes:
            if mt5.symbol_select(s, True):
                escolhidos.append(s)
                break
    return escolhidos


def tamanho_mb(pasta: Path) -> float:
    return sum(a.stat().st_size for a in pasta.rglob("*.parquet")) / 1e6 if pasta.exists() else 0.0


def rodar(mt5, ativos: list[str], pasta: Path = PASTA, mostrar=print) -> list[str]:
    linhas = [f"Histórico intradiário do MT5 — {datetime.now():%d/%m/%Y %H:%M}", ""]
    ok, erro = conectar(mt5)
    if not ok:
        return linhas + [f"❌ Não conectou ao MT5 ({erro}).",
                         "Confira se o MetaTrader 5 está aberto e logado."]
    resumo, faltando = [], []
    try:
        simbolos = list(ativos) + escolher_futuros(mt5)
        for i, s in enumerate(simbolos, 1):
            if not mt5.symbol_select(s, True):
                faltando.append(s)
                continue
            for tempo in TEMPOS:
                try:
                    resumo.append(atualizar_ativo(mt5, s, tempo, pasta))
                except Exception as e:      # um ativo com problema não para os outros
                    faltando.append(f"{s} {tempo} ({e})")
            mostrar(f"  {i}/{len(simbolos)} {s}")
            time.sleep(0.05)
    finally:
        mt5.shutdown()
    tab = pd.DataFrame(resumo)
    linhas.append(f"Ativos gravados: {tab['ativo'].nunique() if len(tab) else 0}")
    for tempo in TEMPOS:
        t = tab[tab["tempo"] == tempo] if len(tab) else tab
        if len(t):
            linhas.append(f"  {tempo:>3}: {int(t['novas'].sum()):>10,} barras novas | "
                          f"{int(t['total'].sum()):>11,} no total | "
                          f"de {pd.to_datetime(t['desde']).min():%d/%m/%Y} a "
                          f"{pd.to_datetime(t['ate']).max():%d/%m/%Y}".replace(",", "."))
    linhas.append(f"Espaço usado: {tamanho_mb(pasta):.0f} MB em {pasta}")
    if faltando:
        linhas += ["", f"⚠️ Não encontrados ou com erro ({len(faltando)}): " + ", ".join(faltando[:15])]
    return linhas


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--ativos", nargs="*", help="só estes ativos (padrão: Ibovespa de hoje)")
    args = p.parse_args(argv)
    carregar_env()
    try:
        import MetaTrader5 as mt5
    except ImportError:
        print("A biblioteca MetaTrader5 não está instalada (ela só existe no Windows).\n"
              "Rode: pip install -r requirements.txt")
        return 1
    ativos = args.ativos or lista_acoes()
    print(f"Baixando {len(ativos)} ações + mini-índice e mini-dólar. Na primeira vez leva uns minutos.")
    texto = "\n".join(rodar(mt5, ativos))
    print("\n" + texto)
    destino = RAIZ / "logs" / "historico_mt5.txt"
    destino.parent.mkdir(exist_ok=True)
    destino.write_text(texto, encoding="utf-8")
    print(f"\nResumo salvo em {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
