"""Rotina diária do sistema pessoal: cotações, histórico de preços e a foto do patrimônio.

A foto (tabela pat_diario, uma linha por dia, em centavos) é o que permite ver depois a evolução
do saldo e das dívidas. Sem internet, ela é gravada com os últimos preços guardados.

Rodar à mão:  python -m cerebro.rotina_pessoal
"""

from __future__ import annotations

import logging
from typing import Callable

from cerebro.financas import banco as fin
from cerebro.investimentos import banco, carteira, cotacoes, historico
from comum import pessoal_db
from comum.logs import configurar_logs

log = logging.getLogger("rotina_pessoal")

# divida(con) -> {"parcelas": centavos, "cartoes": centavos, "total": centavos}
Divida = Callable[..., dict]


def foto(con, dia: str, divida: Divida | None = None) -> None:
    """Grava (ou substitui) a foto do dia `dia`."""
    if divida is None:
        from cerebro.financas.apagar import divida_total as divida
    fin.criar_tabelas(con)
    banco.criar_tabelas(con)
    # cartão não é saldo: o que se deve nele entra na dívida
    contas = sum(c["saldo"] for c in fin.contas(con) if c["tipo"] in ("corrente", "carteira"))
    devido = divida(con)
    investido = carteira.totais(carteira.calcular(con))["valor_atual"]
    with con:
        con.execute("INSERT OR REPLACE INTO pat_diario (data, contas, parcelas, cartoes, investido, "
                    "criado_em) VALUES (?, ?, ?, ?, ?, ?)",
                    (dia, contas, devido["parcelas"], devido["cartoes"], investido, banco.agora()))


def main(divida: Divida | None = None) -> int:
    """Devolve 0 se a foto do dia foi gravada. Falha nos preços não impede a foto."""
    configurar_logs("rotina_pessoal.log")
    con = pessoal_db.conectar()
    try:
        banco.criar_tabelas(con)
        for nome, etapa in (("Cotações", cotacoes.atualizar_cotacoes),
                            ("Histórico de preços", historico.atualizar)):
            try:
                log.info("%s: %s", nome, etapa(con))
            except Exception:
                con.rollback()
                log.exception("%s: falhou", nome)
        dia = banco.agora()[:10]
        try:
            foto(con, dia, divida)
        except Exception:
            log.exception("A foto do patrimônio de %s não foi gravada", dia)
            return 1
        log.info("Foto do patrimônio de %s gravada", dia)
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(main())
