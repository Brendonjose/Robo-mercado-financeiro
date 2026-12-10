"""Apuração mensal do imposto de renda das ações (relatório para o contador).

Regras (config/impostos.yaml; seção 13 do briefing):
- Custo de cada ação pelo PREÇO MÉDIO ponderado, com os custos da compra somados ao custo.
- Comprou e vendeu a mesma ação NO MESMO DIA = day trade (20%, sem isenção). Isso acontece com o
  robô quando o stop ou o alvo é atingido no próprio dia da compra.
- O resto é operação comum (swing): 15%, isento se as vendas comuns do mês somarem até R$ 20 mil.
- Prejuízo só abate lucro da MESMA modalidade, em meses seguintes, sem prazo.
- O IR retido na fonte ("dedo-duro": 0,005% das vendas comuns, só acima de R$ 1; 1% do lucro do
  day trade no dia) é descontado do imposto do mês.
- Regras conferidas em 10/12/2026: a MP 1303/2025 (alíquota única) caducou; nada mudou para 2026/2027.
- DARF abaixo de R$ 10 não é pago: soma no mês seguinte.

Isto é um APOIO ao contador, não substitui a apuração oficial.
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

from comum.config import RAIZ

log = logging.getLogger("ir")
PASTA_RELATORIOS = RAIZ / "data" / "relatorios"


@dataclass
class RegrasIR:
    ir_comum_pct: float = 15.0
    ir_daytrade_pct: float = 20.0
    isencao_vendas_mes: float = 20000.0
    irrf_comum_pct: float = 0.005
    irrf_daytrade_pct: float = 1.0
    darf_minimo: float = 10.0
    darf_codigo: str = "6015"
    custos_estimados_pct: float = 0.030

    @classmethod
    def do_arquivo(cls, caminho: Path = RAIZ / "config" / "impostos.yaml") -> "RegrasIR":
        with open(caminho, encoding="utf-8") as f:
            dados = yaml.safe_load(f) or {}
        conhecidos = {k: v for k, v in dados.items() if k in cls.__dataclass_fields__}
        return cls(**conhecidos)


@dataclass
class Apuracao:
    meses: pd.DataFrame                       # uma linha por mês
    vendas: pd.DataFrame                      # cada venda com o resultado apurado
    posicoes: dict[str, dict]                 # ações em carteira no fim: qtd e custo médio
    avisos: list[str] = field(default_factory=list)


def _custos(n: pd.DataFrame, regras: RegrasIR) -> pd.Series:
    """Custos informados pela corretora; se vierem zerados, estima emolumentos + liquidação."""
    informado = n["custos"].fillna(0.0).astype(float)
    estimado = n["qtd"] * n["preco"] * regras.custos_estimados_pct / 100
    return informado.where(informado > 0, estimado)


def feriados(ano: int) -> set:
    """Feriados nacionais (bancários) que caem em dia de semana: fixos + Carnaval, Sexta Santa e
    Corpus Christi (calculados a partir da Páscoa)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1
    pascoa = pd.Timestamp(ano, mes, dia)
    fixos = [(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25)]
    moveis = [pascoa - pd.Timedelta(days=48), pascoa - pd.Timedelta(days=47),
              pascoa - pd.Timedelta(days=2), pascoa + pd.Timedelta(days=60)]
    return {pd.Timestamp(ano, m_, d_).date() for m_, d_ in fixos} | {x.date() for x in moveis}


def vencimento_darf(mes: pd.Period) -> pd.Timestamp:
    """Último dia útil do mês seguinte (sem fim de semana nem feriado nacional)."""
    venc = (mes + 1).to_timestamp(how="end").normalize()
    while venc.weekday() >= 5 or venc.date() in feriados(venc.year):
        venc -= pd.Timedelta(days=1)
    return venc


def apurar(negocios: pd.DataFrame, regras: RegrasIR | None = None, ate_mes: str | None = None) -> Apuracao:
    """negocios: data_hora, ativo, lado (C/V), qtd, preco, custos (R$).
    ate_mes (AAAA-MM): estende a apuração até esse mês (para não sumir DARF pendente abaixo de R$ 10)."""
    regras = regras or RegrasIR()
    avisos: list[str] = []
    colunas_mes = ["mes", "vendas_comum", "lucro_comum", "isento", "prejuizo_comum_usado",
                   "base_comum", "ir_comum", "irrf_comum", "vendas_daytrade", "lucro_daytrade",
                   "prejuizo_dt_usado", "base_daytrade", "ir_daytrade", "irrf_daytrade",
                   "prejuizo_comum_acumulado", "prejuizo_dt_acumulado", "imposto_mes",
                   "darf_acumulado_anterior", "darf_a_pagar", "darf_vencimento"]
    if negocios is None or negocios.empty:
        return Apuracao(pd.DataFrame(columns=colunas_mes), pd.DataFrame(), {}, avisos)

    n = negocios.copy()
    n["data_hora"] = pd.to_datetime(n["data_hora"])
    n["dia"] = n["data_hora"].dt.date
    n["valor"] = n["qtd"] * n["preco"]
    n["custo"] = _custos(n, regras)
    if (negocios["custos"].fillna(0) <= 0).any():
        avisos.append(f"custos de B3 estimados em {regras.custos_estimados_pct:.3f}% onde a corretora "
                      "não informou (confira na nota de corretagem)")

    posicoes: dict[str, dict] = {}            # ativo -> qtd, custo_total
    vendas: list[dict] = []
    for (dia, ativo), g in n.sort_values("data_hora").groupby(["dia", "ativo"], sort=True):
        c, v = g[g["lado"] == "C"], g[g["lado"] == "V"]
        bq, sq = int(c["qtd"].sum()), int(v["qtd"].sum())
        bv, sv = float(c["valor"].sum()), float(v["valor"].sum())
        bc, sc = float(c["custo"].sum()), float(v["custo"].sum())
        dt = min(bq, sq)
        if dt:                                 # day trade: compra e venda no mesmo dia
            pc, pv = bv / bq, sv / sq
            custo_dt = bc * dt / bq + sc * dt / sq
            vendas.append({"dia": dia, "ativo": ativo, "modalidade": "day trade", "qtd": dt,
                           "valor_venda": dt * pv, "custo_medio": pc,
                           "resultado": dt * (pv - pc) - custo_dt})
        pos = posicoes.setdefault(ativo, {"qtd": 0, "custo_total": 0.0})
        if bq > dt:                            # sobra de compra: entra no preço médio
            resto = bq - dt
            pos["qtd"] += resto
            pos["custo_total"] += bv * resto / bq + bc * resto / bq
        if sq > dt:                            # sobra de venda: operação comum contra o preço médio
            resto = sq - dt
            if resto > pos["qtd"]:
                avisos.append(f"{dia} {ativo}: venda de {resto} sem compra registrada para tudo "
                              f"(só {pos['qtd']} em carteira): confira o histórico")
                sem_custo = resto - pos["qtd"]          # entra no total de vendas, resultado desconhecido
                vendas.append({"dia": dia, "ativo": ativo, "modalidade": "comum", "qtd": sem_custo,
                               "valor_venda": sem_custo * sv / sq, "custo_medio": float("nan"),
                               "resultado": 0.0})
                resto = pos["qtd"]
            if resto:
                medio = pos["custo_total"] / pos["qtd"]
                pv = sv / sq
                vendas.append({"dia": dia, "ativo": ativo, "modalidade": "comum", "qtd": resto,
                               "valor_venda": resto * pv, "custo_medio": medio,
                               "resultado": resto * pv - sc * resto / sq - resto * medio})
                pos["qtd"] -= resto
                pos["custo_total"] -= resto * medio
        if pos["qtd"] == 0:
            posicoes.pop(ativo, None)

    vd = pd.DataFrame(vendas)
    if vd.empty:
        return Apuracao(pd.DataFrame(columns=colunas_mes), vd, posicoes, avisos)
    vd["mes"] = pd.to_datetime(vd["dia"]).dt.to_period("M")

    # IRRF do day trade: 1% sobre o lucro líquido de cada dia (só dias positivos)
    dt_dia = vd[vd["modalidade"] == "day trade"].groupby("dia")["resultado"].sum()
    irrf_dt_mes = (dt_dia[dt_dia > 0] * regras.irrf_daytrade_pct / 100)
    irrf_dt_mes.index = pd.to_datetime(irrf_dt_mes.index).to_period("M")
    irrf_dt_mes = irrf_dt_mes.groupby(level=0).sum()

    # IRRF das operações comuns: 0,005% sobre as vendas do dia; não é retido se der até R$ 1
    com_dia = vd[vd["modalidade"] == "comum"].groupby("dia")["valor_venda"].sum() * regras.irrf_comum_pct / 100
    com_dia = com_dia[com_dia > 1.0]
    com_dia.index = pd.to_datetime(com_dia.index).to_period("M")
    irrf_c_mes = com_dia.groupby(level=0).sum()

    linhas = []
    prej_c = prej_dt = darf_pendente = irrf_sobra = 0.0
    inicio, fim = vd["mes"].min(), vd["mes"].max()
    if ate_mes:
        fim = max(fim, pd.Period(ate_mes, freq="M"))
    for mes in pd.period_range(inicio, fim, freq="M"):
        if mes.month == 1:
            irrf_sobra = 0.0                    # sobra do ano anterior vai para a declaração anual
        m = vd[vd["mes"] == mes]
        com, dtr = m[m["modalidade"] == "comum"], m[m["modalidade"] == "day trade"]
        vendas_c, lucro_c = float(com["valor_venda"].sum()), float(com["resultado"].sum())
        vendas_dt, lucro_dt = float(dtr["valor_venda"].sum()), float(dtr["resultado"].sum())

        isento = vendas_c <= regras.isencao_vendas_mes
        usado_c = base_c = 0.0
        if lucro_c < 0:
            prej_c += -lucro_c                 # prejuízo vale para compensar depois, mesmo em mês isento
        elif lucro_c > 0 and not isento:
            usado_c = min(prej_c, lucro_c)
            prej_c -= usado_c
            base_c = lucro_c - usado_c
        ir_c = base_c * regras.ir_comum_pct / 100
        irrf_c = float(irrf_c_mes.get(mes, 0.0))

        usado_dt = base_dt = 0.0
        if lucro_dt < 0:
            prej_dt += -lucro_dt
        elif lucro_dt > 0:
            usado_dt = min(prej_dt, lucro_dt)
            prej_dt -= usado_dt
            base_dt = lucro_dt - usado_dt
        ir_dt = base_dt * regras.ir_daytrade_pct / 100
        irrf_dt = float(irrf_dt_mes.get(mes, 0.0))

        # IRRF desconta do imposto; sobra de IRRF passa para os meses seguintes
        imposto = ir_c + ir_dt
        irrf_total = irrf_c + irrf_dt + irrf_sobra
        devido = max(0.0, imposto - irrf_total)
        irrf_sobra = max(0.0, irrf_total - imposto)

        anterior = darf_pendente
        total = devido + darf_pendente
        if total >= regras.darf_minimo:
            darf, darf_pendente = total, 0.0
        else:
            darf, darf_pendente = 0.0, total
        venc = vencimento_darf(mes)
        linhas.append({
            "mes": str(mes), "vendas_comum": vendas_c, "lucro_comum": lucro_c, "isento": isento,
            "prejuizo_comum_usado": usado_c, "base_comum": base_c, "ir_comum": ir_c, "irrf_comum": irrf_c,
            "vendas_daytrade": vendas_dt, "lucro_daytrade": lucro_dt, "prejuizo_dt_usado": usado_dt,
            "base_daytrade": base_dt, "ir_daytrade": ir_dt, "irrf_daytrade": irrf_dt,
            "prejuizo_comum_acumulado": prej_c, "prejuizo_dt_acumulado": prej_dt,
            "imposto_mes": devido, "darf_acumulado_anterior": anterior, "darf_a_pagar": darf,
            "darf_vencimento": venc.date().isoformat() if darf else ""})
    meses = pd.DataFrame(linhas, columns=colunas_mes)
    vd["mes"] = vd["mes"].astype(str)
    return Apuracao(meses.round(2), vd.round(2), posicoes, avisos)


def _rs(x: float) -> str:
    return f"R$ {x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def texto_mes(ap: Apuracao, mes: str, regras: RegrasIR | None = None, demo: bool = True) -> str:
    """Resumo do mês para o Telegram e para o contador."""
    regras = regras or RegrasIR()
    m = ap.meses[ap.meses["mes"] == mes]
    titulo = f"🧾 IR de {mes[5:]}/{mes[:4]}" + (" — conta DEMO (sem valor fiscal)" if demo else "")
    if m.empty:
        return f"{titulo}\nNenhuma venda no mês: nada a declarar nem a pagar."
    r = m.iloc[0]
    if not r.vendas_comum and not r.vendas_daytrade:
        if r.darf_a_pagar:
            return (f"{titulo}\nNenhuma venda no mês, mas há imposto pendente de meses anteriores.\n"
                    f"💸 DARF a pagar: {_rs(r.darf_a_pagar)} (código {regras.darf_codigo}, "
                    f"vence até {pd.Timestamp(r.darf_vencimento):%d/%m/%Y})")
        if r.darf_acumulado_anterior:
            return (f"{titulo}\nNenhuma venda no mês. Imposto pendente abaixo de R$ 10: "
                    f"{_rs(r.darf_acumulado_anterior)} (soma no próximo DARF).")
        return f"{titulo}\nNenhuma venda no mês: nada a declarar nem a pagar."
    linhas = [titulo, "",
              "Operações comuns (swing):",
              f"• Vendas: {_rs(r.vendas_comum)}"
              + (" → ISENTO (até R$ 20 mil)" if r.isento and r.lucro_comum > 0 else ""),
              f"• Resultado: {_rs(r.lucro_comum)}"]
    if r.prejuizo_comum_usado:
        linhas.append(f"• Prejuízo anterior abatido: {_rs(r.prejuizo_comum_usado)}")
    linhas.append(f"• Imposto (15%): {_rs(r.ir_comum)}")
    if r.vendas_daytrade:
        linhas += ["", "Day trade (stop ou alvo no mesmo dia da compra):",
                   f"• Resultado: {_rs(r.lucro_daytrade)}",
                   f"• Imposto (20%): {_rs(r.ir_daytrade)}"]
    linhas += ["",
               f"IR retido pela corretora (desconta): {_rs(r.irrf_comum + r.irrf_daytrade)}",
               f"Prejuízo para meses seguintes: comum {_rs(r.prejuizo_comum_acumulado)}"
               f" · day trade {_rs(r.prejuizo_dt_acumulado)}"]
    if r.darf_a_pagar:
        linhas.append(f"💸 DARF a pagar: {_rs(r.darf_a_pagar)} (código {regras.darf_codigo}, "
                      f"vence até {pd.Timestamp(r.darf_vencimento):%d/%m/%Y})")
    elif r.imposto_mes or r.darf_acumulado_anterior:
        linhas.append(f"DARF abaixo de R$ 10: {_rs(r.imposto_mes + r.darf_acumulado_anterior)} "
                      "passa para o mês seguinte")
    else:
        linhas.append("✅ Nenhum DARF a pagar.")
    for a in ap.avisos:
        linhas.append(f"⚠️ {a}")
    linhas.append("Apoio ao contador: confira com as notas de corretagem.")
    return "\n".join(linhas)


def salvar_csv(ap: Apuracao, pasta: Path = PASTA_RELATORIOS) -> list[Path]:
    pasta.mkdir(parents=True, exist_ok=True)
    arquivos = [pasta / "ir_meses.csv", pasta / "ir_vendas.csv"]
    ap.meses.to_csv(arquivos[0], index=False, sep=";", decimal=",", encoding="utf-8-sig")
    ap.vendas.to_csv(arquivos[1], index=False, sep=";", decimal=",", encoding="utf-8-sig")
    return arquivos


def main(argv: list[str] | None = None) -> int:
    from comum.avisos import enviar
    from comum.config import carregar_env, env
    from comum.estado import EstadoRobo
    from comum.logs import configurar_logs

    p = argparse.ArgumentParser(description="Relatório mensal de IR (apoio ao contador)")
    p.add_argument("--mes", help="AAAA-MM (padrão: mês anterior)")
    p.add_argument("--enviar", action="store_true", help="manda o resumo no Telegram")
    args = p.parse_args(argv)
    carregar_env()
    configurar_logs("relatorios.log")
    mes = args.mes or str(pd.Timestamp.today().to_period("M") - 1)
    regras = RegrasIR.do_arquivo()
    demo = env("CONTA_MT5", "demo") != "real"
    ap = apurar(EstadoRobo().negocios(demo=demo), regras, ate_mes=mes)
    salvar_csv(ap)
    texto = texto_mes(ap, mes, regras, demo=demo)
    EstadoRobo().salvar_relatorio("ir", texto)
    print(texto)
    log.info(texto)
    if args.enviar:
        enviar(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
