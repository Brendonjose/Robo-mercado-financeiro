"""Executor diário (Fase 5): roda no computador com o MT5, logo depois da abertura do pregão.

Passo a passo:
1. Conecta no MT5. Conta REAL é recusada (nesta fase só demo; libera com AMBIENTE=real no .env).
2. Avisa o servidor que está vivo (heartbeat) e busca o plano do dia pela API.
   Sem servidor ou sem MT5 -> não abre posição nova e avisa (seção 4.2 do briefing).
3. Vende as posições do robô que completaram o prazo (10 pregões). Stops e alvos
   ficam na corretora e são executados por ela.
4. Para cada compra do plano: recalcula stop, alvo e quantidade com o preço de AGORA,
   passa pelas regras de risco (executor/risco/regras.py) e só então envia.
5. Manda um resumo (Telegram + painel).

O robô opera um "capital virtual" (config/risco.yaml: capital_inicial + o que ele já
ganhou ou perdeu), mesmo que a conta demo tenha muito mais dinheiro. Assim a demo
reproduz o teste real com R$ 750.

Uso (Windows):  python -m executor.diario            (o Agendador roda às 10h05)
                python -m executor.diario --simular  (mostra o que faria, sem enviar ordens)
"""

from __future__ import annotations

import argparse
import logging
import sys
import traceback
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np

from comum import avisos
from comum.config import RAIZ, Configuracao, carregar_config, carregar_env, env
from comum.logs import configurar_logs
from executor.cliente_api import CerebroAPI, ErroAPI
from executor.corretoras.base import Corretora, ErroCorretora
from executor.risco.regras import Contexto, Ordem, tamanho_posicao, validar

log = logging.getLogger("executor")
MAX_DIAS_PADRAO = 10
DIAS_UTEIS_PLANO_VALIDO = 2      # plano feito até 2 dias úteis antes (tolera 1 feriado no meio)
PASTA_MARCAS = RAIZ / "logs" / "executor_dias"


@dataclass
class Relatorio:
    linhas: list[str] = field(default_factory=list)
    compras: list[str] = field(default_factory=list)
    vendas: list[str] = field(default_factory=list)
    recusas: list[str] = field(default_factory=list)
    erros: list[str] = field(default_factory=list)

    def texto(self, simulando: bool) -> str:
        cab = "🤖 Executor (conta DEMO)" + (" — SIMULAÇÃO, nenhuma ordem enviada" if simulando else "")
        partes = [cab] + self.linhas
        for titulo, itens in (("✅ Compras", self.compras), ("💸 Vendas", self.vendas),
                              ("🚫 Recusadas pelo risco", self.recusas), ("⚠️ Erros", self.erros)):
            if itens:
                partes += ["", titulo + ":"] + [f"• {i}" for i in itens]
        if not (self.compras or self.vendas or self.recusas or self.erros):
            partes.append("Nada a fazer hoje.")
        return "\n".join(partes)


def pregoes_desde(aberta_em: datetime, pregoes: list[str], hoje: date) -> int:
    """Pregões completos entre a entrada e hoje (o dia da entrada e hoje não contam).
    Usa o calendário do servidor (dias que tiveram pregão de verdade); depois do último pregão
    conhecido, ou sem calendário, conta os dias úteis (seg a sex).
    Diferença do backtest: ele vende no FECHAMENTO do 10º pregão; aqui a venda sai na ABERTURA
    do pregão seguinte (uma noite a mais de risco, coberta pelo stop na corretora)."""
    entrada = aberta_em.date()
    conhecidos = sorted(date.fromisoformat(d) for d in pregoes)
    n = sum(1 for d in conhecidos if entrada < d < hoje)
    depois = max([entrada] + [d for d in conhecidos if d < hoje])
    return n + int(np.busday_count(depois + timedelta(days=1), hoje))


def plano_valido(plano: dict, hoje: date) -> str | None:
    """Motivo para NÃO comprar com este plano (velho ou incompleto), ou None se está ok."""
    if not plano.get("data_decisao"):
        return "plano sem data de decisão"
    feito = date.fromisoformat(plano["data_decisao"])
    if feito >= hoje:
        return f"plano com data {feito:%d/%m} não é de um pregão anterior"
    atraso = int(np.busday_count(feito, hoje))
    if atraso > DIAS_UTEIS_PLANO_VALIDO:
        return f"plano velho (decisão de {feito:%d/%m/%Y}): a decisão das últimas noites falhou?"
    return None


def _marca(hoje: date):
    return PASTA_MARCAS / f"{hoje.isoformat()}.feito"


def _rs(x: float) -> str:
    return f"R$ {x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def rodar(corretora: Corretora, api: CerebroAPI | None, cfg: Configuracao, hoje: date | None = None,
          simular: bool = False, permitir_real: bool = False) -> Relatorio:
    hoje = hoje or date.today()
    rel = Relatorio()
    risco = cfg.risco

    # 1) MT5
    try:
        corretora.conectar()
        conta = corretora.conta()
    except ErroCorretora as e:
        rel.erros.append(f"MT5: {e}")
        _heartbeat(api, False, str(e), rel)
        return rel
    try:
        if not conta.demo and not permitir_real:
            rel.erros.append(f"conta REAL ({conta.servidor}) bloqueada nesta fase: use a conta demo")
            _heartbeat(api, True, "conta real recusada", rel)
            return rel
        if not conta.pode_operar and not simular:
            rel.erros.append("o MT5 não está liberado para enviar ordens: ligue o botão 'Algo Trading'")
        rel.linhas.append(f"Conta: {conta.servidor}")

        # 2) servidor
        hb = _heartbeat(api, True, conta.servidor, rel)
        plano = None
        if hb is not None:
            try:
                plano = api.plano()
            except ErroAPI as e:
                rel.erros.append(f"plano do dia: {e}")
        conectado = plano is not None and conta.pode_operar

        # 3) posições e prazo (vender por prazo reduz risco: acontece mesmo sem o servidor)
        posicoes = corretora.posicoes()
        try:
            max_dias = int((plano or {}).get("regras", {}).get("max_dias") or MAX_DIAS_PADRAO)
        except (TypeError, ValueError):
            max_dias = MAX_DIAS_PADRAO
        for p in list(posicoes):
            if p.stop is None:
                rel.erros.append(f"{p.ativo} está SEM stop na corretora: confira no MT5")
            dias = pregoes_desde(p.aberta_em, (plano or {}).get("pregoes", []), hoje)
            if dias >= max_dias:
                if simular:
                    rel.vendas.append(f"{p.ativo}: venderia {p.qtd} (prazo de {max_dias} pregões)")
                    posicoes.remove(p)
                    continue
                try:
                    ex = corretora.zerar(p.ativo, "prazo")
                except Exception as e:
                    rel.erros.append(f"venda de {p.ativo} (prazo): {type(e).__name__}: {e}")
                    continue
                if ex.ok:
                    rel.vendas.append(f"{p.ativo}: {ex.qtd} a ~{_rs(ex.preco)} (prazo de {max_dias} pregões), "
                                      f"resultado ~{_rs((ex.preco - p.preco_medio) * ex.qtd)}")
                    posicoes.remove(p)
                else:
                    rel.erros.append(f"venda de {p.ativo} (prazo): {ex.mensagem}")

        # 4) capital virtual do robô e contexto de risco
        capital = risco.capital_inicial + corretora.resultado_realizado()
        flutuante = sum((p.preco_atual - p.preco_medio) * p.qtd for p in posicoes)
        investido = sum(p.preco_medio * p.qtd for p in posicoes)
        patrimonio = capital + flutuante
        ctx = Contexto(capital=patrimonio, caixa=min(capital - investido, conta.saldo),
                       posicoes={p.ativo: p.qtd for p in posicoes},
                       resultado_dia=corretora.resultado_realizado(hoje), ligado=bool(plano and plano["ligado"]),
                       conectado=conectado)
        rel.linhas.append(f"Capital do robô: {_rs(patrimonio)} · caixa {_rs(ctx.caixa)} · "
                          f"{len(posicoes)} posição(ões)")

        # 5) compras (uma vez por dia; nunca repete ação que já está na carteira)
        compras = (plano or {}).get("compras", [])
        if plano is not None and not plano.get("ligado"):
            rel.linhas.append("🔴 Robô PARADO: nenhuma compra (vendas por prazo continuam).")
        motivo_plano = plano_valido(plano, hoje) if plano is not None and compras else None
        if motivo_plano:
            rel.erros.append(f"compras canceladas: {motivo_plano}")
            compras = []
        if compras and not simular and not conta.pode_operar:
            # sem 'Algo Trading' nenhuma ordem passa: não tenta e NÃO marca o dia como feito,
            # para a próxima execução (depois de ligar o botão) ainda poder comprar
            rel.linhas.append(f"Compras do plano ({len(compras)}) adiadas até o 'Algo Trading' ser ligado.")
            compras = []
        if compras and not simular and _marca(hoje).exists():
            rel.linhas.append("As compras de hoje já foram feitas numa execução anterior: não repito.")
            compras = []
        erros_antes = len(rel.erros)
        for c in compras:
            try:
                _comprar_um(c, corretora, ctx, cfg, rel, simular)
            except Exception as e:                 # um ativo com problema não para os outros
                rel.erros.append(f"{c.get('ativo', '?')}: erro inesperado {type(e).__name__}: {e}")
        if compras and not simular:
            if len(rel.erros) == erros_antes:      # só marca o dia quando nenhuma compra falhou
                PASTA_MARCAS.mkdir(parents=True, exist_ok=True)
                _marca(hoje).write_text("ok", encoding="utf-8")
            else:
                rel.linhas.append("Houve falha em compra: o dia NÃO foi marcado como feito; "
                                  "rodar de novo tenta só o que faltou.")

        # 6) foto da carteira real para o painel
        if api is not None and plano is not None and not simular:
            try:
                atuais = corretora.posicoes()
                api.carteira(round(patrimonio, 2), round(ctx.caixa, 2),
                             [{"ativo": p.ativo, "qtd": p.qtd, "preco_medio": p.preco_medio,
                               "preco_atual": p.preco_atual, "stop": p.stop, "alvo": p.alvo} for p in atuais])
            except Exception as e:                 # relatório nunca derruba o executor
                rel.erros.append(f"envio da carteira ao painel: {type(e).__name__}: {e}")
            try:                                   # negócios: relatório semanal e de IR no servidor
                lista = [{**n, "conta": conta.servidor, "demo": conta.demo}
                         for n in corretora.negocios(hoje - timedelta(days=45))]
                r = api.negocios(lista)
                if r.get("recusados"):
                    rel.erros.append(f"servidor recusou {len(r['recusados'])} negócio(s): {r['recusados'][:3]}")
            except Exception as e:                 # relatório nunca derruba o executor
                rel.erros.append(f"envio dos negócios ao servidor: {type(e).__name__}: {e}")
        return rel
    finally:
        corretora.desconectar()


def _comprar_um(c: dict, corretora: Corretora, ctx: Contexto, cfg: Configuracao, rel: Relatorio,
                simular: bool) -> None:
    ativo = c["ativo"]
    if ativo in ctx.posicoes:
        rel.recusas.append(f"{ativo}: já está na carteira (o robô não aumenta posição)")
        return
    try:
        preco_ref, stop_ref, alvo_ref = float(c["preco_ref"]), float(c["stop_ref"]), float(c["alvo_ref"])
    except (KeyError, TypeError, ValueError):
        rel.erros.append(f"{ativo}: plano incompleto (preço, stop ou alvo vazio)")
        return
    ctx.ultimo_preco[ativo] = preco_ref
    try:
        _, ask = corretora.cotacao(ativo)
    except ErroCorretora as e:
        rel.erros.append(f"{ativo}: {e}")
        return
    stop = round(ask - (preco_ref - stop_ref), 2)          # mesma distância do plano, a partir do preço de agora
    alvo = round(ask + (alvo_ref - preco_ref), 2)
    qtd = tamanho_posicao(ctx.capital, ctx.caixa, ask, stop, cfg.risco)
    if qtd < 1:
        rel.recusas.append(f"{ativo}: o capital não dá para 1 ação com esse risco")
        return
    v = validar(Ordem(ativo=ativo, lado="compra", qtd=qtd, preco=ask, stop=stop), ctx, cfg)
    if not v:
        rel.recusas.append(f"{ativo}: " + "; ".join(v.motivos))
        return
    preco = ask
    if simular:
        rel.compras.append(f"{ativo}: compraria {qtd} a ~{_rs(ask)}, stop {_rs(stop)}, alvo {_rs(alvo)}")
    else:
        ex = corretora.comprar(ativo, qtd, stop, alvo, f"robo swing {float(c.get('prob') or 0):.2f}")
        if ex.alerta:
            rel.erros.append(f"🚨 {ex.alerta}")
        if not ex.ok:
            rel.erros.append(f"compra de {ativo}: {ex.mensagem}")
            return
        rel.compras.append(f"{ativo}: {ex.qtd} a ~{_rs(ex.preco)}, stop {_rs(stop)}, alvo {_rs(alvo)}"
                           + ("" if ex.mensagem == "ok" else f" ({ex.mensagem})"))
        qtd, preco = ex.qtd, ex.preco or ask
    ctx.posicoes[ativo] = ctx.posicoes.get(ativo, 0) + qtd
    ctx.caixa -= qtd * preco
    ctx.ordens_hoje += 1


def _heartbeat(api: CerebroAPI | None, mt5_ok: bool, detalhe: str, rel: Relatorio):
    if api is None:
        rel.erros.append("sem configuração da API (API_URL/API_TOKEN): não abre posição nova")
        return None
    try:
        return api.heartbeat(mt5_ok, detalhe)
    except ErroAPI as e:
        rel.erros.append(f"servidor: {e} — não abre posição nova")
        return None


def _saida_utf8() -> None:
    """Pela tarefa agendada, a saída vai para um arquivo e o Windows usa a codificação
    antiga (cp1252), que não tem emojis: o print quebrava ANTES do aviso no Telegram.
    Aqui a saída passa a aceitar qualquer caractere (o que não couber vira '?')."""
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _saida_utf8()
    p = argparse.ArgumentParser(description="Executor diário do swing (conta demo)")
    p.add_argument("--simular", action="store_true", help="mostra o que faria, sem enviar ordens")
    args = p.parse_args(argv)
    carregar_env()
    configurar_logs("executor.log")
    from executor.corretoras.mt5 import MT5
    try:
        api = CerebroAPI()
    except ErroAPI as e:
        api = None
        log.error(str(e))
    try:
        corretora = MT5()
    except ErroCorretora as e:
        print(f"❌ {e}")
        return 1
    try:
        rel = rodar(corretora, api, carregar_config(), simular=args.simular,
                    permitir_real=env("AMBIENTE") == "real")
        texto = rel.texto(args.simular)
    except Exception as e:                    # nada pode falhar em silêncio
        log.exception("executor falhou")
        rel = Relatorio(erros=[f"erro inesperado: {type(e).__name__}: {e}"])
        texto = (f"🚨 Executor PAROU com erro inesperado: {type(e).__name__}: {e}\n"
                 "Confira no MT5 se há posição sem stop.\n" + traceback.format_exc()[-600:])
    try:
        print(texto)
    except Exception:                         # a tela nunca impede o aviso no Telegram
        pass
    log.info(texto)
    enviado = False
    if api is not None:
        try:
            api.evento("ERRO" if rel.erros else "EXECUTOR", texto, avisar=True)
            enviado = True
        except ErroAPI:
            pass
    if not enviado:
        avisos.enviar(texto)                 # servidor fora: avisa direto pelo Telegram
    return 1 if rel.erros else 0


if __name__ == "__main__":
    sys.exit(main())
