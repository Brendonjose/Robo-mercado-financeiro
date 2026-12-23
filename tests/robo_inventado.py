"""Banco do robô com dados INVENTADOS, para os testes e as imagens das telas."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from cerebro.modelos.backtest import Resultado
from cerebro.modelos.diario import Carteira
from comum import estado as est

POSICOES = [
    {"ativo": "ALFA3", "qtd": 7, "preco_medio": 24.31, "preco_atual": 25.02, "stop": 22.9, "alvo": 26.8},
    {"ativo": "BETA4", "qtd": 5, "preco_medio": 33.4, "preco_atual": 32.95, "stop": 31.6, "alvo": 36.1},
]
MOTIVOS = ("alvo", "stop", "prazo")


def semear(caminho: Path, ligado: bool = True, operacoes: int = 9, sem_stop: bool = False) -> est.EstadoRobo:
    """Robô com decisões, posições, compras previstas, operações encerradas e acontecimentos."""
    e = est.EstadoRobo(caminho)
    dias = pd.bdate_range("2026-12-08", "2026-12-21")
    capital = [750, 750, 752.4, 749.1, 755.9, 761.2, 758.3, 763.85, 766.4, 768.12]
    ops = pd.DataFrame([{
        "ativo": f"{'GDEZKL'[i % 6]}AMA3", "entrada": dias[i % 5], "saida": dias[i % 5 + 3], "qtd": 4 + i,
        "preco_entrada": 20.0, "valor_entrada": 100.0, "valor_saida": 100.0, "dias": 3, "motivo": MOTIVOS[i % 3],
        "resultado": [8.4, -9.75, 1.2][i % 3], "retorno_pct": [6.1, -5.2, .8][i % 3]} for i in range(operacoes)])
    candidatos = pd.DataFrame([
        {"ativo": "ZETA3", "qtd": 4, "preco_ref": 42.1, "stop_ref": 39.6, "alvo_ref": 46.0, "prob": .47},
        {"ativo": "TETA3", "qtd": 5, "preco_ref": 33.72, "stop_ref": 31.9, "alvo_ref": 36.4, "prob": .44}])
    c = Carteira(caminho)
    c.gravar("2026-12-21", candidatos[["ativo", "prob"]].assign(regua=.4), "logistica_2026T4_20261209", ligado)
    c.salvar_foto(Resultado(patrimonio=pd.Series(capital, index=dias), operacoes=ops, impostos=pd.DataFrame()),
                  candidatos, {"max_dias": 10, "stop_atr": 1.5, "alvo_atr": 2.5})
    if ligado:
        e.retomar("liberado pelo comando /retomar no Telegram")
    else:
        e.parar("parado pelo site")
    e.registrar_contato("executor", True, "Rico-DEMO")
    e.salvar_carteira_real(752.72, 415.11, [{**p, "stop": None if sem_stop and i else p["stop"]}
                                           for i, p in enumerate(POSICOES)])
    with e._conectar() as con:
        con.execute("INSERT OR REPLACE INTO carteira_real_hist VALUES ('2026-12-21', 750, 415.11)")
    e.registrar_evento("EXECUTOR", "executor: 🤖 Executor (conta DEMO)\nConta: Rico-DEMO\nCapital do robô: R$ 752,72\n"
                                   "\n✅ Compras:\n• ALFA3: 7 a ~R$ 24,31, stop R$ 22,90, alvo R$ 26,80")
    e.registrar_evento("ERRO", "executor: ⚠️ venda de <b>XIS</b> (prazo): mercado fechado")
    e.salvar_relatorio("semanal", "📅 Semana de 14/12 a 20/12/2026\n\n• Patrimônio: R$ 758,30 → R$ 763,85\n⚠️ 14/12 BETA4: comprada no simulado")
    e.salvar_relatorio("ir", "🧾 IR de 11/2026\nNenhuma venda no mês: nada a declarar nem a pagar.")
    return e


def parar_relogio(monkeypatch, quando: str = "2026-12-22 10:05:12") -> None:
    """O dia e a hora do robô, tanto para gravar quanto para a tela."""
    from datetime import datetime

    from cerebro.web import demo
    monkeypatch.setattr(est, "agora", lambda: quando)
    monkeypatch.setattr(demo, "agora", lambda: datetime.fromisoformat(quando).replace(tzinfo=est.FUSO))


