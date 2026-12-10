"""Relatório semanal: carteira simulada (o que o modelo previu) x conta do MT5 (o que foi executado).

Roda na segunda de manhã (depois do executor das 10h05, que manda ao servidor as vendas de sexta
feitas pelo stop ou pelo alvo) e fala da semana anterior, de segunda a domingo.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, timedelta

import pandas as pd

from cerebro.painel.dados import Painel

log = logging.getLogger("semanal")


def _rs(x: float) -> str:
    return f"R$ {x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def semana_anterior(hoje: date) -> tuple[date, date]:
    """Segunda e domingo da última semana completa (no domingo, a semana que termina hoje)."""
    seg = hoje - timedelta(days=6) if hoje.weekday() == 6 else hoje - timedelta(days=hoje.weekday() + 7)
    return seg, seg + timedelta(days=6)


def _valor_em(serie: pd.Series, dia: date) -> float | None:
    """Último valor da série até o dia (inclusive)."""
    s = serie[serie.index <= pd.Timestamp(dia)]
    return float(s.iloc[-1]) if len(s) else None


def _pct(x: float) -> str:
    return f"{x:+.2f}%".replace(".", ",")


def _variacao(inicio: float | None, fim: float | None) -> str:
    if inicio is None or fim is None:
        return "sem dados"
    pct = 100 * (fim / inicio - 1) if inicio else 0.0
    return f"{_rs(inicio)} → {_rs(fim)} ({'+' if fim >= inicio else ''}{_rs(fim - inicio)}, {_pct(pct)})"


def comparar_entradas(ops_sim: pd.DataFrame, negocios: pd.DataFrame, ini: date, fim: date) -> list[str]:
    """Compras da semana: o simulado e o executado batem? Diferença de preço de entrada."""
    sim = pd.DataFrame(columns=["ativo", "dia", "preco"])
    if not ops_sim.empty and "entrada" in ops_sim:
        s = ops_sim.copy()
        s["dia"] = pd.to_datetime(s["entrada"]).dt.date
        sim = s[(s["dia"] >= ini) & (s["dia"] <= fim)][["ativo", "dia", "preco_entrada"]]
        sim = sim.rename(columns={"preco_entrada": "preco"})
    real = pd.DataFrame(columns=["ativo", "dia", "preco"])
    if not negocios.empty:
        n = negocios[negocios["lado"] == "C"].copy()
        n["dia"] = pd.to_datetime(n["data_hora"]).dt.date
        n = n[(n["dia"] >= ini) & (n["dia"] <= fim)]
        if len(n):
            n["valor"] = n["qtd"] * n["preco"]
            g = n.groupby(["ativo", "dia"]).agg(valor=("valor", "sum"), qtd=("qtd", "sum")).reset_index()
            g["preco"] = g["valor"] / g["qtd"]
            real = g[["ativo", "dia", "preco"]]
    if sim.empty and real.empty:
        return ["Nenhuma compra na semana (nem no simulado, nem no MT5)."]
    linhas = []
    juntos = sim.merge(real, on=["ativo", "dia"], how="outer", suffixes=("_sim", "_real"), indicator=True)
    for _, r in juntos.sort_values(["dia", "ativo"]).iterrows():
        d = f"{pd.Timestamp(r['dia']):%d/%m}"
        if r["_merge"] == "both":
            dif = 100 * (r["preco_real"] / r["preco_sim"] - 1)
            sinal = "✅" if abs(dif) <= 0.5 else "⚠️"
            linhas.append(f"{sinal} {d} {r['ativo']}: simulado {_rs(r['preco_sim'])} · MT5 "
                          f"{_rs(r['preco_real'])} ({_pct(dif)})")
        elif r["_merge"] == "left_only":
            linhas.append(f"⚠️ {d} {r['ativo']}: comprada no simulado, NÃO comprada no MT5 "
                          "(recusa de risco, computador desligado ou robô parado?)")
        else:
            linhas.append(f"⚠️ {d} {r['ativo']}: comprada no MT5, mas não no simulado")
    return linhas


def texto_semana(painel: Painel, negocios: pd.DataFrame, hist_real: pd.DataFrame, hoje: date,
                 demo: bool = True) -> str:
    ini, fim = semana_anterior(hoje)
    conta = "conta DEMO" if demo else "conta REAL"
    linhas = [f"📅 Semana de {ini:%d/%m} a {fim:%d/%m/%Y}", ""]

    # carteira simulada
    pat = painel.patrimonio
    linhas.append("🧪 Carteira simulada (o que o modelo previu):")
    linhas.append(f"• Patrimônio: {_variacao(_valor_em(pat, ini - timedelta(days=1)) if len(pat) else None, _valor_em(pat, fim) if len(pat) else None)}")
    ops = painel.operacoes
    if not ops.empty and "saida" in ops:
        saidas = pd.to_datetime(ops["saida"]).dt.date
        fech = ops[(saidas >= ini) & (saidas <= fim)]
        if len(fech):
            ganhos = int((fech["resultado"] > 0).sum())
            linhas.append(f"• Operações encerradas: {len(fech)} ({ganhos} com lucro) · resultado "
                          f"{_rs(float(fech['resultado'].sum()))}")
        else:
            linhas.append("• Nenhuma operação encerrada")
    else:
        linhas.append("• Nenhuma operação encerrada")

    # conta do MT5
    linhas += ["", f"🤖 MT5 — {conta} (o que foi executado):"]
    if hist_real.empty:
        linhas.append("• O executor ainda não mandou nenhuma foto da conta.")
    else:
        h = hist_real.set_index(pd.to_datetime(hist_real["data"]))["capital"]
        antes = _valor_em(h, ini - timedelta(days=1))
        if antes is None:                      # executor começou nesta semana: primeira foto da semana
            dentro = h[(h.index >= pd.Timestamp(ini)) & (h.index <= pd.Timestamp(fim))]
            antes = float(dentro.iloc[0]) if len(dentro) else None
        linhas.append(f"• Capital do robô: {_variacao(antes, _valor_em(h, fim))}")
        dias = pd.to_datetime(hist_real["data"]).dt.date
        rodou = int(((dias >= ini) & (dias <= fim)).sum())
        linhas.append(f"• Dias em que o executor rodou: {rodou}")
    if not negocios.empty:
        n = negocios.copy()
        n["dia"] = pd.to_datetime(n["data_hora"]).dt.date
        n = n[(n["dia"] >= ini) & (n["dia"] <= fim)]
        vendas = n[n["lado"] == "V"]
        linhas.append(f"• Compras: {int((n['lado'] == 'C').sum())} · vendas: {len(vendas)}"
                      + (f" · resultado das vendas {_rs(float(vendas['resultado'].fillna(0).sum()))}"
                         if len(vendas) else ""))
    else:
        linhas.append("• Nenhum negócio executado")

    linhas += ["", "🔍 Simulado x MT5 (compras):"]
    linhas += comparar_entradas(ops, negocios, ini, fim)
    return "\n".join(linhas)


def main(argv: list[str] | None = None) -> int:
    from cerebro.painel import dados
    from comum.avisos import enviar
    from comum.config import carregar_env, env
    from comum.estado import EstadoRobo
    from comum.logs import configurar_logs

    p = argparse.ArgumentParser(description="Relatório semanal (simulado x MT5)")
    p.add_argument("--enviar", action="store_true", help="manda no Telegram")
    p.add_argument("--hoje", help="AAAA-MM-DD (padrão: hoje); o relatório é da semana anterior")
    args = p.parse_args(argv)
    carregar_env()
    configurar_logs("relatorios.log")
    hoje = date.fromisoformat(args.hoje) if args.hoje else date.today()
    e = EstadoRobo()
    demo = env("CONTA_MT5", "demo") != "real"
    texto = texto_semana(dados.ler(), e.negocios(demo=demo), e.carteira_real_hist(), hoje, demo=demo)
    e.salvar_relatorio("semanal", texto)
    print(texto)
    log.info(texto)
    if args.enviar:
        enviar(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
