"""Atualiza todos os dados de uma vez.

Uso (na pasta do projeto, com o ambiente virtual ativado):
    python -m cerebro.coleta.atualizar            # rotina diária
    python -m cerebro.coleta.atualizar --completo # renova Yahoo de todas as empresas
    python -m cerebro.coleta.atualizar --sem-aviso
    python -m cerebro.coleta.atualizar --sem-decisao  # só dados, sem a decisão do swing

Cada etapa roda separada: se uma falhar, as outras continuam, e no fim
vai um resumo para o Telegram (✅ tudo certo ou ⚠️ com o que falhou).
Aos sábados (ou com --completo) também vai o relatório de qualidade.
A lista separada da B3 (recuperação judicial etc.) tem só um minuto antes da decisão:
o que faltar é baixado depois dela.
Se os preços foram atualizados, roda em seguida a decisão diária do swing
(carteira simulada) e manda o resumo dela.
Por último guarda os preços dos FIIs, que só o robô de longo prazo usa.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
import traceback
from datetime import date, timedelta

from cerebro.coleta import bcb, cotahist, ibovespa, yahoo
from cerebro.dados import precos
from comum import avisos
from comum.calendario import tem_pregao
from comum.config import carregar_env
from comum.logs import configurar_logs

log = logging.getLogger("coleta.atualizar")
FIIS_ATRASO_MAX = 5     # pregões
LISTA_LIMITE_S = 60     # tempo da lista separada antes da decisão do dia


def executar(completo: bool = False) -> tuple[dict, dict]:
    """Roda as etapas. Devolve (resultados, erros)."""
    etapas = [
        ("B3 (preços)", cotahist.atualizar),
        ("B3 (lista separada)", lambda: cotahist.atualizar_especial(limite_s=LISTA_LIMITE_S)),
        ("Banco Central", bcb.atualizar),
        ("Composição do Ibovespa", ibovespa.atualizar),
        ("Índice Ibovespa", yahoo.atualizar_ibovespa),
        ("Preços ajustados", lambda: precos.processar(yahoo_modo="todos" if completo else "recentes")),
    ]
    resultados, erros = {}, {}
    for nome, funcao in etapas:
        inicio = time.time()
        log.info("Etapa: %s", nome)
        try:
            resultados[nome] = funcao()
            log.info("Etapa %s concluída em %.0f s", nome, time.time() - inicio)
        except Exception as e:
            erros[nome] = f"{type(e).__name__}: {e}"
            log.error("Etapa %s FALHOU: %s\n%s", nome, e, traceback.format_exc())
    return resultados, erros


def montar_resumo(resultados: dict, erros: dict) -> str:
    aj = resultados.get("Preços ajustados")
    erro_lista = (aj or {}).get("erro_lista")
    linhas = ["✅ Dados atualizados" if not (erros or erro_lista) else "⚠️ Atualização de dados com problemas"]
    b3 = resultados.get("B3 (preços)")
    if b3:
        novos = len(b3["dias_baixados"]) + sum(1 for _ in b3["anos_baixados"])
        linhas.append(f"• Último pregão: {b3['ultima_data']} ({novos} arquivo(s) novo(s))")
    if aj:
        st = aj["status"]
        linhas.append(f"• Ações no histórico: {aj['ativos']} ({st.get('ok', 0)} ok, {st.get('verificar', 0)} a verificar)")
    ibov = resultados.get("Composição do Ibovespa")
    if ibov:
        linhas.append(f"• Ibovespa: {ibov['acoes']} ações na carteira de {ibov['data']}")
    faltam = (resultados.get("B3 (lista separada)") or {}).get("faltam")
    if faltam:
        linhas.append(f"• Lista separada da B3 (recuperação judicial): faltam {faltam} pregão(ões), "
                      "que serão baixados depois da decisão")
    if erro_lista:
        linhas.append(f"⚠️ Erro na lista separada da B3 (não impede a decisão): {erro_lista[:200]}")
    for nome, erro in erros.items():
        linhas.append(f"❌ {nome}: {erro[:200]}")
    return "\n".join(linhas)


def main() -> int:
    parser = argparse.ArgumentParser(description="Atualiza os dados do robô")
    parser.add_argument("--completo", action="store_true", help="renova o Yahoo de todas as empresas")
    parser.add_argument("--sem-aviso", action="store_true", help="não manda resumo no Telegram")
    parser.add_argument("--sem-decisao", action="store_true", help="não roda a decisão diária do swing")
    args = parser.parse_args()

    carregar_env()
    configurar_logs("coleta.log")
    completo = args.completo or date.today().weekday() == 5   # sábado: renovação completa
    inicio = time.time()
    resultados, erros = executar(completo=completo)
    resumo = montar_resumo(resultados, erros) + f"\n⏱ {time.time() - inicio:.0f} s"
    print(resumo)
    if not args.sem_aviso:
        avisos.enviar(resumo)
        if completo and not erros:   # sábado: manda também o relatório de qualidade
            try:
                from cerebro.dados import relatorio_qualidade
                arquivo = relatorio_qualidade.gerar()
                avisos.enviar("📋 Relatório semanal de qualidade dos dados. Abra no navegador.", arquivo)
            except Exception as e:
                log.error("Falha ao gerar/enviar o relatório de qualidade: %s", e)
    if not args.sem_decisao and "Preços ajustados" in resultados and date.today().weekday() < 5:
        rodar_decisao(avisar=not args.sem_aviso)
    if (resultados.get("B3 (lista separada)") or {}).get("faltam") or "B3 (lista separada)" in erros:
        completar_lista()
    coletar_fiis()
    return 1 if erros else 0


def completar_lista() -> None:
    """O que faltou da lista separada, sem pressa. Se falhar, a próxima noite tenta de novo (e o resumo mostra)."""
    try:
        cotahist.atualizar_especial()
    except Exception as e:
        log.error("Lista separada não foi completada: %s", e)


def rodar_decisao(avisar: bool) -> None:
    """Decisão do swing depois dos dados. Uma falha aqui não estraga a coleta."""
    try:
        from cerebro.modelos import diario
        texto = diario.executar()
        print(texto)
        if avisar:
            avisos.enviar(texto)
    except Exception as e:
        log.error("Decisão do swing falhou: %s\n%s", e, traceback.format_exc())
        if avisar:
            avisos.enviar(f"⚠️ Decisão do swing falhou: {type(e).__name__}: {str(e)[:200]}")


def _conferir_fiis(r: dict) -> str:
    """Data dos preços dos FIIs. Erro se não veio nada ou se estão velhos."""
    if not r["ultima_data"]:
        raise RuntimeError("nenhum pregão guardado")
    faltou = [d for d in r["dias_sem_arquivo"] if tem_pregao(date.fromisoformat(d))]     # sem bolsa não há arquivo
    if faltou and not r["dias_baixados"]:
        raise RuntimeError(f"a B3 não tinha nenhum dos {len(faltou)} arquivo(s) pedidos")
    ultima = date.fromisoformat(r["ultima_data"])
    if sum(map(tem_pregao, cotahist.dias_uteis(ultima + timedelta(days=1), date.today()))) > FIIS_ATRASO_MAX:
        raise RuntimeError(f"preços parados em {r['ultima_data']}")
    return r["ultima_data"]


def coletar_fiis() -> None:
    """Preços dos FIIs, com os mesmos arquivos já baixados. Uma falha aqui não muda nada do robô trader."""
    fonte = "FIIs (preços)"
    try:
        from cerebro.longo_prazo import mercado
        con = mercado.conectar()
        try:
            mercado.fonte_ok(con, fonte, _conferir_fiis(cotahist.atualizar_fiis()))
        except Exception as e:
            log.error("Preços dos FIIs falharam: %s\n%s", e, traceback.format_exc())
            mercado.fonte_falhou(con, fonte, f"{type(e).__name__}: {str(e)[:200]}")
        finally:
            con.close()
    except Exception as e:
        log.error("Banco do robô de longo prazo falhou: %s\n%s", e, traceback.format_exc())


if __name__ == "__main__":
    sys.exit(main())
