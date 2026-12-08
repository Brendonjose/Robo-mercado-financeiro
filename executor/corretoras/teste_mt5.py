"""Teste do MetaTrader 5: conexão, ativos e quanto histórico intradiário a corretora entrega.

Só LÊ dados: não envia nenhuma ordem. Nunca mostra login nem senha.

Uso (no Windows, com o MT5 aberto e logado na conta demo):
    python -m executor.corretoras.teste_mt5

O resumo também é salvo em logs/teste_mt5.txt (pode me mandar, não tem segredos).
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone

from comum.config import RAIZ, carregar_env, env

ACOES = ["PETR4", "VALE3", "ITUB4", "BBAS3", "WEGE3"]
FUTUROS = ["WIN$N", "WIN$", "WDO$N", "WDO$"]          # nomes do contínuo variam entre corretoras
TEMPOS = ["M1", "M5", "M15", "H1", "D1"]
MAX_BARRAS = 1_000_000
MODOS_CONTA = {0: "DEMO", 1: "TORNEIO", 2: "REAL"}


def conectar(mt5) -> tuple[bool, str]:
    """Conecta no terminal aberto. Usa login do .env só se estiver preenchido."""
    caminho = env("MT5_CAMINHO") or None
    login = env("MT5_LOGIN")
    args = {"path": caminho} if caminho else {}
    if login:
        args.update(login=int(login), password=env("MT5_SENHA"), server=env("MT5_SERVIDOR"))
    ok = mt5.initialize(**args)
    return (True, "") if ok else (False, f"falhou: {mt5.last_error()}")


def _data(ts) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%d/%m/%Y")


def historico(mt5, simbolo: str) -> dict[str, str]:
    """Para cada tempo gráfico: quantas barras e a data da mais antiga."""
    out = {}
    for nome in TEMPOS:
        barras = mt5.copy_rates_from_pos(simbolo, getattr(mt5, f"TIMEFRAME_{nome}"), 0, MAX_BARRAS)
        if barras is None or len(barras) == 0:
            out[nome] = "sem dados"
        else:
            out[nome] = f"{len(barras):>8} barras desde {_data(barras[0]['time'])}"
    return out


def rodar(mt5) -> list[str]:
    linhas = [f"Teste do MT5 — {datetime.now():%d/%m/%Y %H:%M}", ""]
    ok, erro = conectar(mt5)
    if not ok:
        return linhas + [f"❌ Não conectou ao MT5 ({erro}).",
                         "Confira se o MetaTrader 5 está aberto e logado na conta demo."]
    try:
        conta, term = mt5.account_info(), mt5.terminal_info()
        modo = MODOS_CONTA.get(getattr(conta, "trade_mode", -1), "desconhecido")
        linhas += ["✅ Conectado.",
                   f"Servidor: {conta.server} | Tipo de conta: {modo} | Moeda: {conta.currency}",
                   f"Terminal conectado à corretora: {'sim' if term.connected else 'NÃO'} | "
                   f"Máx. barras no gráfico (configuração): {term.maxbars}", ""]
        if modo == "REAL":
            linhas += ["⚠️ Esta é uma conta REAL. Para os testes, use a conta demo.", ""]
        linhas.append("Ativos:")
        achados = []
        for s in ACOES + FUTUROS:
            if mt5.symbol_select(s, True):
                achados.append(s)
                linhas.append(f"  ✅ {s}")
            else:
                linhas.append(f"  ❌ {s} (não encontrado)")
        linhas += ["", "Histórico disponível:"]
        for s in [a for a in achados if a in ACOES][:2] + [a for a in achados if a in FUTUROS][:1]:
            linhas.append(f"  {s}:")
            for tempo, texto in historico(mt5, s).items():
                linhas.append(f"    {tempo:>3}: {texto}")
        if term.maxbars < MAX_BARRAS:
            linhas += ["", f"Dica: o terminal limita a {term.maxbars} barras. Em Ferramentas > Opções > Gráficos,",
                       "mude 'Máx. barras no gráfico' para 'Ilimitado', reinicie o MT5 e rode de novo."]
    finally:
        mt5.shutdown()
    return linhas


def main() -> int:
    carregar_env()
    try:
        import MetaTrader5 as mt5
    except ImportError:
        print("A biblioteca MetaTrader5 não está instalada (ela só existe no Windows).\n"
              "Rode: pip install -r requirements.txt")
        return 1
    linhas = rodar(mt5)
    texto = "\n".join(linhas)
    print(texto)
    destino = RAIZ / "logs" / "teste_mt5.txt"
    destino.parent.mkdir(exist_ok=True)
    destino.write_text(texto, encoding="utf-8")
    print(f"\nResumo salvo em {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
