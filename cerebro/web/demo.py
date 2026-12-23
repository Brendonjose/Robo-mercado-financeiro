"""O que a página do robô calcula para mostrar: dias de pregão, andamento da fase 5 e sinal do executor.

Só leitura e só para a tela: nenhuma regra de compra, venda ou risco passa por aqui.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

from cerebro.relatorios.ir import feriados
from comum.estado import FUSO

INICIO, TOTAL = date(2026, 12, 21), 20      # fase 5: 20 pregões a partir das primeiras compras na conta demo
HORA_CONFERIDA = time(10, 30)               # o executor roda às 10h05; depois disto já devia ter dado sinal

MOTIVOS = {"alvo": "Chegou ao alvo", "stop": "Bateu no stop", "prazo": "Acabou o prazo"}
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2190-\u21FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]+ *")


def agora() -> datetime:
    return datetime.now(FUSO)


def tem_pregao(dia: date) -> bool:
    """Dia útil fora dos feriados nacionais; a B3 também não abre em 24 e 31 de dezembro."""
    return dia.weekday() < 5 and dia not in feriados(dia.year) and (dia.month, dia.day) not in ((12, 24), (12, 31))


def andamento(hoje: date, fotos: set[str]) -> dict:
    """Pregão `n` de `total` da fase 5 e em quantos deles o executor mandou a carteira (`fotos`, AAAA-MM-DD)."""
    dias, dia = [], INICIO
    while len(dias) < TOTAL:
        if tem_pregao(dia):
            dias.append(dia)
        dia += timedelta(days=1)
    ate_hoje = [d for d in dias if d <= hoje]
    return {"n": len(ate_hoje), "total": TOTAL, "fim": dias[-1].isoformat(), "terminou": hoje > dias[-1],
            "rodou": sum(d.isoformat() in fotos for d in ate_hoje)}


def sinal(contato: dict | None, momento: datetime) -> str:
    """'nunca', 'sem sinal' (faltou no último pregão em que devia ter rodado), 'sem mt5' ou 'ok'."""
    if not contato:
        return "nunca"
    dia = momento.date() if momento.time() >= HORA_CONFERIDA else momento.date() - timedelta(days=1)
    while not tem_pregao(dia):
        dia -= timedelta(days=1)
    if contato["data_hora"][:10] < dia.isoformat():
        return "sem sinal"
    return "ok" if contato["mt5_conectado"] else "sem mt5"


def texto_limpo(texto: str) -> str:
    """Texto pronto do robô (feito para o Telegram) sem os desenhos."""
    t = re.sub("\u26A0\uFE0F? *", "Atenção: ", texto or "").replace(" \u2192 ", " para ")
    return EMOJI.sub("", t).strip()


def acontecimento(evento: dict) -> dict:
    """Primeira linha como título e o resto como detalhe."""
    titulo, _, resto = texto_limpo(re.sub(r"^executor: *", "", evento["detalhe"] or "")).partition("\n")
    return {"data_hora": evento["data_hora"], "titulo": titulo[:1].upper() + titulo[1:], "resto": resto.strip()}
