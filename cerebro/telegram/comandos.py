"""Textos e regras dos comandos do Telegram (sem depender da conexão).

Separado do bot para poder ser testado automaticamente.
"""

from __future__ import annotations

import socket

from comum.config import Configuracao
from comum.estado import EstadoRobo

AJUDA = (
    "Comandos disponíveis:\n"
    "/status — situação do robô\n"
    "/parar — para as compras novas do robô (stops continuam na corretora)\n"
    "/retomar — o robô volta a comprar\n"
    "/resumo — resumo do dia\n"
    "/posicao — posições do robô na conta do MT5 (última foto enviada pelo executor)\n"
    "/semana — relatório da semana passada (simulado x MT5)\n"
    "/ir — imposto de renda do mês (apoio ao contador)\n"
    "\nFinanças:\n"
    "/gasto 50 mercado nubank — lança uma despesa\n"
    "/receita 3000 salario itau — lança uma receita\n"
    "/saldo — saldo das contas e do mês\n"
    "/dividas — contas do mês (parcelas, fixas e faturas) e total devido\n"
    "/pagar 3 — paga a próxima parcela da dívida nº 3\n"
    "/quitar consignado — quanto custa quitar essa dívida hoje e quanto você economiza (/quitar sozinho mostra todas)\n"
    "/desfazer 12 — apaga o lançamento nº 12\n"
    "\nInvestimentos:\n"
    "/compra BBAS3 10 25,50 xp — registra uma compra\n"
    "/venda BBAS3 5 30 xp — registra uma venda\n"
    "/provento BBAS3 12,34 dividendo — registra um provento\n"
    "/carteira — posições e resultado\n"
    "/proventos — proventos do mês e de 12 meses\n"
    "/desfazerinv 7 — apaga a operação nº 7 (para um provento, /desfazerinv p7)\n"
    "\nLongo prazo (só sugere, não compra nada):\n"
    "/objetivo — diz ou muda o que você procura neste mês\n"
    "/longoprazo — pedido, metas e quem passa hoje\n"
    "\n/ajuda — esta lista"
)


def em_partes(texto: str, limite: int = 4000) -> list[str]:
    """O Telegram não aceita mensagem maior que isso: divide entre um assunto e outro, sem cortar nada. Também não aceita
    mensagem vazia: parte só com espaço ou linha em branco fica de fora."""
    partes = []
    while len(texto) > limite:
        corte = max(texto.rfind("\n\n", 0, limite), 0) or max(texto.rfind("\n", 0, limite), 0) or limite
        partes.append(texto[:corte])
        texto = texto[corte:].lstrip("\n")
    return [p for p in (*partes, texto) if p.strip()]


def chat_autorizado(chat_id: int, chat_configurado: str) -> bool:
    """Só o chat do Brendon (TELEGRAM_CHAT_ID) pode dar comandos."""
    return bool(chat_configurado) and str(chat_id) == chat_configurado.strip()


def texto_chat_nao_configurado(chat_id: int) -> str:
    return (
        "Olá! Ainda não sei quem é o dono deste robô.\n\n"
        f"O seu número de chat é: {chat_id}\n\n"
        "Coloque esse número no arquivo .env, na linha TELEGRAM_CHAT_ID=, "
        "salve e reinicie o bot."
    )


def texto_inicio() -> str:
    return "🤖 Robô Trader B3 conectado.\n\n" + AJUDA


def texto_status(estado: EstadoRobo, cfg: Configuracao, ambiente: str) -> str:
    s = estado.status()
    situacao = "🟢 LIGADO" if s["ligado"] else "🔴 PARADO"
    r = cfg.risco
    perda_op = r.capital_inicial * r.risco_por_operacao_pct / 100
    perda_dia = r.capital_inicial * r.stop_diario_pct / 100
    operaveis = (["ações do Ibovespa"] if cfg.opera_acoes() else []) + cfg.futuros_operaveis()
    return (
        f"Situação: {situacao}\n"
        f"Motivo: {s['motivo']}\n"
        f"Desde: {s['atualizado_em']}\n"
        f"Ambiente: {ambiente}\n"
        f"Máquina: {socket.gethostname()}\n\n"
        f"Capital de referência: R$ {r.capital_inicial:,.2f}\n"
        f"Risco por operação: {r.risco_por_operacao_pct}% (R$ {perda_op:,.2f})\n"
        f"Stop diário: {r.stop_diario_pct}% (R$ {perda_dia:,.2f})\n"
        f"Opera: {', '.join(operaveis) or 'nada'}\n"
        f"Só monitora: {', '.join(cfg.futuros_monitorados()) or 'nada'}\n\n"
        "Fase 5: carteira simulada + executor na conta DEMO do MT5. Nenhuma ordem com dinheiro real."
    )


def executar_parar(estado: EstadoRobo) -> str:
    if not estado.ligado():
        return "O robô já estava PARADO. Nada mudou."
    estado.parar("parado pelo comando /parar no Telegram")
    return ("🛑 Robô PARADO.\nNenhuma compra nova será feita. "
            "O que já foi comprado continua com stop e alvo na corretora, e ainda é vendido no prazo.\n"
            "Use /retomar para liberar.")


def executar_retomar(estado: EstadoRobo) -> str:
    if estado.ligado():
        return "O robô já estava LIGADO. Nada mudou."
    estado.retomar("liberado pelo comando /retomar no Telegram")
    return "✅ Robô LIGADO. Use /parar a qualquer momento para parar."


def texto_resumo(estado: EstadoRobo) -> str:
    eventos = estado.ultimos_eventos(5)
    linhas = [f"• {e['data_hora']} — {e['tipo']}: {e['detalhe']}" for e in eventos]
    try:
        from cerebro.modelos.diario import Carteira
        from comum.estado import CAMINHO_PADRAO
        carteira = Carteira(getattr(estado, "_caminho", None) or CAMINHO_PADRAO)
        ultimo = carteira.ultimo_resumo()
    except Exception:
        ultimo = None
    return (
        (ultimo or "📊 Resumo\nCarteira simulada: nenhuma decisão ainda (a primeira sai após a coleta das 21h30).")
        + "\n\nÚltimos eventos:\n" + ("\n".join(linhas) if linhas else "• nenhum")
    )


def texto_semana(estado: EstadoRobo) -> str:
    """Gera na hora o relatório da semana passada."""
    from datetime import date

    from cerebro.painel import dados
    from cerebro.relatorios.semanal import texto_semana as gerar
    from comum.config import env
    caminho = getattr(estado, "_caminho", None)
    painel = dados.ler(caminho) if caminho else dados.ler()
    demo = env("CONTA_MT5", "demo") != "real"
    return gerar(painel, estado.negocios(demo=demo), estado.carteira_real_hist(), date.today(), demo=demo)


def texto_ir(estado: EstadoRobo) -> str:
    """IR do mês atual (parcial) e, se houver, do mês anterior."""
    import pandas as pd

    from cerebro.relatorios import ir
    from comum.config import env
    regras = ir.RegrasIR.do_arquivo()
    demo = env("CONTA_MT5", "demo") != "real"
    atual = pd.Timestamp.today().to_period("M")
    ap = ir.apurar(estado.negocios(demo=demo), regras, ate_mes=str(atual))
    return (ir.texto_mes(ap, str(atual - 1), regras, demo) + "\n\n— Mês atual (parcial) —\n"
            + ir.texto_mes(ap, str(atual), regras, demo))


def _rs(x) -> str:
    return f"R$ {float(x):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def texto_posicao(estado: EstadoRobo) -> str:
    """Carteira da conta do MT5, como o executor mandou na última execução (não é ao vivo)."""
    c = estado.carteira_real()
    if not c:
        return ("📂 Posições no MT5\nAinda não chegou nenhuma foto da carteira: ela é enviada pelo "
                "executor do computador a cada execução (dias úteis às 10h05).")
    linhas = [f"📂 Posições no MT5 (foto de {c['data_hora']})",
              f"Capital do robô: {_rs(c['capital'])} · caixa {_rs(c['caixa'])}"]
    posicoes = c.get("posicoes") or []
    if not posicoes:
        linhas.append("Nenhuma posição aberta.")
    for p in posicoes:
        qtd, pm, atual = p.get("qtd") or 0, p.get("preco_medio") or 0, p.get("preco_atual")
        res = (atual - pm) * qtd if atual else None
        txt = f"• {p.get('ativo')}: {qtd} a {_rs(pm)}"
        if atual:
            txt += f" · agora {_rs(atual)} ({'+' if res >= 0 else '−'}{_rs(abs(res))})"
        txt += f" · stop {_rs(p['stop']) if p.get('stop') else '⚠️ SEM STOP'}"
        if p.get("alvo"):
            txt += f" · alvo {_rs(p['alvo'])}"
        linhas.append(txt)
    linhas.append("\nOs preços são do momento da foto; ao vivo, só no MT5.")
    return "\n".join(linhas)
