"""Estudo de swing de tendência: confere ETFs e futuros no MT5 e baixa o histórico diário (D1).

Só LÊ dados: não envia nenhuma ordem. Nunca mostra login nem senha.

O que faz:
1. Relatório de verificação: para cada ETF (e a versão fracionária, com "F" no fim) e cada
   futuro contínuo, diz se existe na corretora, se pode ser negociado, o lote mínimo, o
   preço e, nos futuros, o contrato vigente e a margem para 1 contrato (só um CÁLCULO
   feito pelo MT5, nenhuma ordem é enviada).
2. Baixa o histórico diário (desde 2008, ou o máximo que a corretora tiver) de cada ETF e
   futuro encontrado e grava em data/diario_mt5/<NOME>.parquet.

Uso (no Windows, com o MT5 aberto e logado na conta demo):
    python -m executor.corretoras.tendencia_mt5
    python -m executor.corretoras.tendencia_mt5 --sem-historico        # só a verificação
    python -m executor.corretoras.tendencia_mt5 --ativos BOVA11 WIN     # só alguns

O resumo também é salvo em logs/tendencia_mt5.txt (pode me mandar, não tem segredos).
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

PASTA = RAIZ / "data" / "diario_mt5"
LOG = RAIZ / "logs" / "tendencia_mt5.txt"

ETFS = ["BOVA11", "BOVV11", "IVVB11", "GOLD11", "HASH11", "DOLX11", "DOLA11", "LFTS11", "SPXI11"]

# Futuros contínuos: o nome varia entre corretoras, então tentamos na ordem.
FUTUROS: dict[str, tuple[str, ...]] = {
    base: (f"{base}$N", f"{base}$", f"{base}@N", f"{base}@")
    for base in ["WIN", "WDO", "BIT", "ETR", "WSP", "BGI", "CCM", "SJC", "ICF", "MBR"]
}

# Modo de negociação do ativo (SYMBOL_TRADE_MODE_* do MT5)
MODOS_ATIVO = {0: "desabilitado", 1: "só compra", 2: "só venda", 3: "só fechar", 4: "completo"}

INICIO = datetime(2008, 1, 1, tzinfo=timezone.utc)
BLOCO = 5_000                   # barras por pedido no plano B (copy_rates_from_pos)
MAX_BLOCOS = 20
COLUNAS = ["data", "abertura", "maxima", "minima", "fechamento", "volume", "simbolo"]


# ---------------------------------------------------------------- utilidades

def modo_texto(modo) -> str:
    return MODOS_ATIVO.get(modo, f"desconhecido ({modo})")


def _num(valor, casas: int = 2) -> str:
    try:
        return f"{float(valor):,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "?"


def preco_atual(mt5, simbolo: str, info=None) -> float | None:
    """Último preço conhecido: tick (last, ask, bid) e, se não houver, os dados do ativo."""
    fontes = []
    tick = mt5.symbol_info_tick(simbolo)
    if tick is not None:
        fontes.append(tick)
    if info is None:
        info = mt5.symbol_info(simbolo)
    if info is not None:
        fontes.append(info)
    for f in fontes:
        for campo in ("last", "ask", "bid", "session_close"):
            v = getattr(f, campo, 0) or 0
            if v > 0:
                return float(v)
    return None


def selecionar(mt5, simbolo: str):
    """Coloca o ativo na lista do MT5 e devolve as informações dele (ou None se não existe)."""
    if not mt5.symbol_select(simbolo, True):
        return None
    return mt5.symbol_info(simbolo)


# ---------------------------------------------------------------- ETFs

def verificar_etf(mt5, simbolo: str) -> tuple[list[str], bool]:
    """Uma linha de texto sobre o ETF e se ele existe."""
    info = selecionar(mt5, simbolo)
    if info is None:
        return [f"  ❌ {simbolo:<8} não encontrado"], False
    preco = preco_atual(mt5, simbolo, info)
    return [f"  ✅ {simbolo:<8} negociação: {modo_texto(info.trade_mode)} | "
            f"lote mín. {info.volume_min:g} | passo {info.volume_step:g} | "
            f"último preço: {'R$ ' + _num(preco) if preco else 'sem preço'}"], True


# ---------------------------------------------------------------- futuros

def escolher_continuo(mt5, base: str) -> tuple[str | None, object]:
    """Primeiro nome de contínuo que a corretora reconhece."""
    for s in FUTUROS.get(base, (base,)):
        info = selecionar(mt5, s)
        if info is not None:
            return s, info
    return None, None


def contrato_vigente(mt5, base: str, info_continuo=None) -> str | None:
    """Descobre o contrato de verdade negociado agora (ex.: WINZ26).

    1º tenta o campo 'basis' do contínuo; 2º procura os contratos da família
    (symbols_get) e pega o de vencimento mais próximo que ainda não venceu."""
    basis = getattr(info_continuo, "basis", "") or ""
    if basis.upper().startswith(base) and "$" not in basis and "@" not in basis:
        if mt5.symbol_select(basis, True):
            return basis
    try:
        lista = mt5.symbols_get(group=f"{base}*") or []
    except Exception:
        lista = []
    agora = time.time()
    candidatos = [s for s in lista
                  if "$" not in s.name and "@" not in s.name
                  and (getattr(s, "expiration_time", 0) or 0) > agora]
    # contrato simples tem o nome base + letra do mês + 2 dígitos do ano (WINZ26)
    simples = [s for s in candidatos if len(s.name) == len(base) + 3]
    escolha = simples or candidatos
    if not escolha:
        return None
    return min(escolha, key=lambda s: s.expiration_time).name


def margem_1_contrato(mt5, simbolo: str) -> float | None:
    """Margem para comprar 1 contrato. É só uma conta do MT5: NÃO envia ordem."""
    preco = preco_atual(mt5, simbolo)
    if not preco:
        return None
    try:
        m = mt5.order_calc_margin(mt5.ORDER_TYPE_BUY, simbolo, 1.0, preco)
    except Exception:
        return None
    return float(m) if m is not None else None


def verificar_futuro(mt5, base: str) -> tuple[list[str], str | None]:
    """Linhas de texto sobre o futuro e o símbolo contínuo usado (ou None)."""
    cont, info = escolher_continuo(mt5, base)
    if cont is None:
        nomes = ", ".join(FUTUROS.get(base, (base,)))
        return [f"  ❌ {base:<4} não encontrado (tentei {nomes})"], None
    preco = preco_atual(mt5, cont, info)
    linhas = [f"  ✅ {base:<4} contínuo: {cont} | negociação: {modo_texto(info.trade_mode)} | "
              f"lote mín. {info.volume_min:g} | tamanho do contrato {info.trade_contract_size:g} | "
              f"tick {info.trade_tick_size:g} vale R$ {_num(info.trade_tick_value)} | "
              f"último preço: {_num(preco) if preco else 'sem preço'}"]
    vig = contrato_vigente(mt5, base, info)
    if vig is None:
        linhas.append("       contrato vigente: não encontrado")
        return linhas, cont
    info_v = selecionar(mt5, vig)
    modo_v = modo_texto(info_v.trade_mode) if info_v is not None else "?"
    margem = margem_1_contrato(mt5, vig)
    linhas.append(f"       contrato vigente: {vig} | negociação: {modo_v} | margem para 1 contrato: "
                  + (f"R$ {_num(margem)}" if margem is not None else "não informada"))
    return linhas, cont


# ---------------------------------------------------------------- conta

def linha_conta(mt5) -> tuple[str, bool]:
    """Servidor, se é demo e moeda. Nunca mostra o número da conta nem a senha."""
    conta = mt5.account_info()
    if conta is None:
        return "Conta: não informada pelo MT5", False
    demo = getattr(conta, "trade_mode", -1) == getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", 0)
    return (f"Servidor: {conta.server} | Conta demo: {'sim' if demo else 'NÃO'} | "
            f"Moeda: {conta.currency}"), demo


# ---------------------------------------------------------------- histórico diário

def para_tabela(barras, simbolo: str) -> pd.DataFrame:
    """Converte o retorno do MT5 na nossa tabela diária."""
    if barras is None or len(barras) == 0:
        return pd.DataFrame(columns=COLUNAS)
    b = pd.DataFrame(barras)
    real = b["real_volume"] if "real_volume" in b else 0
    df = pd.DataFrame({
        "data": pd.to_datetime(b["time"], unit="s").dt.normalize(),
        "abertura": b["open"].astype(float),
        "maxima": b["high"].astype(float),
        "minima": b["low"].astype(float),
        "fechamento": b["close"].astype(float),
        "volume": pd.Series(real, index=b.index).where(lambda v: v > 0, b["tick_volume"]).astype(float),
    })
    df["simbolo"] = simbolo
    return df


def mesclar(antigo: pd.DataFrame, novo: pd.DataFrame) -> pd.DataFrame:
    """Junta o que já existe com o novo. Dia repetido: fica o novo."""
    partes = [d for d in (antigo, novo) if len(d)]
    if not partes:
        return pd.DataFrame(columns=COLUNAS)
    df = pd.concat(partes, ignore_index=True)
    return df.drop_duplicates("data", keep="last").sort_values("data").reset_index(drop=True)


def baixar_d1(mt5, simbolo: str) -> pd.DataFrame:
    """Barras diárias desde 2008. Se o pedido por datas falhar, pede em blocos."""
    agora = datetime.now(timezone.utc) + timedelta(days=1)
    novo = para_tabela(mt5.copy_rates_range(simbolo, mt5.TIMEFRAME_D1, INICIO, agora), simbolo)
    if len(novo):
        return novo
    partes, pos = [], 0
    for _ in range(MAX_BLOCOS):
        barras = mt5.copy_rates_from_pos(simbolo, mt5.TIMEFRAME_D1, pos, BLOCO)
        if barras is None or len(barras) == 0:
            break
        partes.append(para_tabela(barras, simbolo))
        if len(barras) < BLOCO:
            break
        pos += BLOCO
    df = pd.DataFrame(columns=COLUNAS)
    for p in partes:
        df = mesclar(p, df)          # os blocos vêm do mais novo para o mais velho
    return df


def gravar_historico(mt5, nome: str, simbolo: str, pasta: Path = PASTA) -> dict:
    arquivo = pasta / f"{nome}.parquet"
    antigo = pd.read_parquet(arquivo) if arquivo.exists() else pd.DataFrame(columns=COLUNAS)
    df = mesclar(antigo, baixar_d1(mt5, simbolo))
    if len(df):
        pasta.mkdir(parents=True, exist_ok=True)
        df.to_parquet(arquivo, index=False)
    return {"nome": nome, "simbolo": simbolo, "linhas": len(df),
            "desde": df["data"].min() if len(df) else None,
            "ate": df["data"].max() if len(df) else None}


# ---------------------------------------------------------------- execução

def rodar(mt5, ativos: list[str] | None = None, pasta: Path = PASTA, baixar: bool = True,
          mostrar=print) -> list[str]:
    linhas = [f"Estudo de tendência — verificação do MT5 — {datetime.now():%d/%m/%Y %H:%M}",
              "(só leitura: nenhuma ordem foi enviada)", ""]
    ok, erro = conectar(mt5)
    if not ok:
        return linhas + [f"❌ Não conectou ao MT5 ({erro}).",
                         "Confira se o MetaTrader 5 está aberto e logado na conta demo."]
    filtro = {a.upper() for a in ativos} if ativos else None
    etfs = [e for e in ETFS if filtro is None or e in filtro or e + "F" in filtro]
    futuros = [f for f in FUTUROS if filtro is None or f in filtro]
    para_baixar: list[tuple[str, str]] = []
    try:
        texto_conta, demo = linha_conta(mt5)
        linhas += [texto_conta]
        if not demo:
            linhas.append("⚠️ Esta não é uma conta demo. O script só lê dados, mas prefira a demo.")
        linhas += ["", "ETFs (o 'F' no fim é o fracionário):"]
        for e in etfs:
            for s in (e, e + "F"):
                texto, existe = verificar_etf(mt5, s)
                linhas += texto
                if existe and s == e:
                    para_baixar.append((e, e))
        linhas += ["", "Futuros (contínuo e contrato vigente):"]
        for f in futuros:
            texto, cont = verificar_futuro(mt5, f)
            linhas += texto
            if cont:
                para_baixar.append((f, cont))
        if baixar:
            linhas += ["", "Histórico diário (D1) gravado:"]
            for i, (nome, simbolo) in enumerate(para_baixar, 1):
                try:
                    r = gravar_historico(mt5, nome, simbolo, pasta)
                    if r["linhas"]:
                        linhas.append(f"  {nome:<8} ({simbolo}): {r['linhas']:>5} dias, de "
                                      f"{r['desde']:%d/%m/%Y} a {r['ate']:%d/%m/%Y}")
                    else:
                        linhas.append(f"  {nome:<8} ({simbolo}): sem dados")
                except Exception as e:      # um ativo com problema não para os outros
                    linhas.append(f"  {nome:<8} ({simbolo}): erro ({e})")
                mostrar(f"  {i}/{len(para_baixar)} {nome}")
            linhas.append(f"Arquivos em: {pasta}")
    finally:
        mt5.shutdown()
    return linhas


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--sem-historico", action="store_true", help="só a verificação, sem baixar")
    p.add_argument("--ativos", nargs="*", help="só estes ativos (ex.: BOVA11 WIN)")
    args = p.parse_args(argv)
    carregar_env()
    try:
        import MetaTrader5 as mt5
    except ImportError:
        print("A biblioteca MetaTrader5 não está instalada (ela só existe no Windows).\n"
              "Rode: pip install -r requirements.txt")
        return 1
    print("Conferindo ETFs e futuros no MT5 (só leitura, nenhuma ordem)...")
    texto = "\n".join(rodar(mt5, args.ativos, baixar=not args.sem_historico))
    print("\n" + texto)
    LOG.parent.mkdir(exist_ok=True)
    LOG.write_text(texto, encoding="utf-8")
    print(f"\nResumo salvo em {LOG}")
    if not args.sem_historico:
        print(f"Histórico diário salvo em {PASTA}")
        print("\nAgora compacte a pasta num zip com este comando (no PowerShell):\n"
              "    Compress-Archive -Path data\\diario_mt5\\* -DestinationPath diario_mt5.zip -Force\n"
              "e me mande no chat o arquivo diario_mt5.zip e também o logs\\tendencia_mt5.txt.")
    else:
        print("Me mande no chat o arquivo logs\\tendencia_mt5.txt.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
