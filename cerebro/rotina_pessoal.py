"""Rotina diária do sistema pessoal: cotações, histórico de preços, desdobramentos e a foto do patrimônio.

A foto (tabela pat_diario, uma linha por dia, em centavos) é o que permite ver depois a evolução
do saldo e das dívidas. Sem internet, ela é gravada com os últimos preços guardados.

Rodar à mão:  python -m cerebro.rotina_pessoal
"""

from __future__ import annotations

import logging
from typing import Callable

from cerebro.financas import banco as fin
from cerebro.investimentos import banco, carteira, cotacoes, desdobramentos, historico
from comum import avisos, pessoal_db
from comum.config import carregar_env
from comum.logs import configurar_logs

log = logging.getLogger("rotina_pessoal")

# divida(con) -> {"parcelas": centavos, "cartoes": centavos, "total": centavos}
Divida = Callable[..., dict]


NOMES = {"contas": "saldo das contas", "parcelas": "parcelas das dívidas", "cartoes": "faturas dos cartões",
         "investido": "investimentos"}
# A partir daqui a soma do banco (financas.banco.soma) arredonda ou para no teto de 64 bits: não dá para confiar.
MAIOR = 2**53


def _partes(con, divida: Divida) -> dict[str, int | None]:
    """As quatro partes da foto, em centavos. None na que não deu para calcular ou não é confiável."""
    def contas() -> dict:
        # cartão não é saldo: o que se deve nele entra na dívida
        saldos = [c["saldo"] for c in fin.contas(con) if c["tipo"] in ("corrente", "carteira")]
        if any(abs(s) >= MAIOR for s in saldos):        # dois absurdos de sinais trocados não podem se anular
            raise ValueError("Uma conta tem um saldo grande demais.")
        return {"contas": sum(saldos)}

    partes: dict[str, int | None] = dict.fromkeys(NOMES)
    for calculo in (contas, lambda: divida(con),
                    lambda: {"investido": carteira.totais(carteira.calcular(con))["valor_atual"]}):
        try:
            resultado = calculo()
        except Exception:
            log.exception("Uma parte da foto não pôde ser calculada")
            continue
        for nome in partes.keys() & resultado.keys():
            if abs(resultado[nome]) < MAIOR:
                partes[nome] = resultado[nome]
            else:
                log.error("Valor grande demais para guardar em %s: %s centavos", NOMES[nome], resultado[nome])
    return partes


def foto(con, dia: str, divida: Divida | None = None) -> list[str]:
    """Grava (ou substitui) a foto do dia `dia` e devolve o que ficou faltando (chaves de NOMES).

    A parte que falta é anotada em pat_diario_faltou: nenhuma tela mostra o 0 dela como se fosse o valor. Se
    uma foto anterior do mesmo dia já tinha essa parte, o valor dela continua valendo.
    Se nada pôde ser calculado, nada é gravado e a foto que já existia no dia continua."""
    if divida is None:
        from cerebro.financas.apagar import divida_total as divida
    fin.criar_tabelas(con)
    banco.criar_tabelas(con)
    partes = _partes(con, divida)
    faltou = [nome for nome, valor in partes.items() if valor is None]
    if len(faltou) == len(partes):
        return faltou
    with con:
        antes = con.execute("SELECT * FROM pat_diario WHERE data = ?", (dia,)).fetchone()
        ja_faltava = {r["parte"] for r in con.execute("SELECT parte FROM pat_diario_faltou WHERE data = ?", (dia,))}
        guardadas = [nome for nome in faltou if antes and nome not in ja_faltava]
        partes |= {nome: antes[nome] for nome in guardadas}
        con.execute("INSERT OR REPLACE INTO pat_diario (data, contas, parcelas, cartoes, investido, "
                    "criado_em) VALUES (?, ?, ?, ?, ?, ?)",
                    (dia, *(partes[n] or 0 for n in ("contas", "parcelas", "cartoes", "investido")), banco.agora()))
        con.execute("DELETE FROM pat_diario_faltou WHERE data = ?", (dia,))
        con.executemany("INSERT INTO pat_diario_faltou VALUES (?, ?)",
                        [(dia, nome) for nome in faltou if nome not in guardadas])
    return faltou


def _avisar(dia: str, faltou: list[str]) -> None:
    nomes = " e ".join(filter(None, [", ".join(NOMES[f] for f in faltou[:-1]), NOMES[faltou[-1]]]))
    telas = [tela for tela, partes in (("Gastos", {"contas"}), ("A pagar", {"parcelas", "cartoes"}),
                                       ("Investimentos", {"investido"})) if partes & set(faltou)]
    avisos.enviar(f"⚠️ Foto do patrimônio de {dia[8:10]}/{dia[5:7]}: não consegui calcular {nomes}. "
                  f"O resto foi guardado. Procure um valor com zeros demais em {' e '.join(telas)} e corrija: "
                  "a foto de amanhã sai completa.")


def main(divida: Divida | None = None) -> int:
    """Devolve 0 se a foto do dia foi gravada inteira. Falha nos preços não impede a foto."""
    configurar_logs("rotina_pessoal.log")
    carregar_env()                      # o token do Telegram, para os avisos
    con = pessoal_db.conectar()
    try:
        banco.criar_tabelas(con)
        for nome, etapa in (("Cotações", cotacoes.atualizar_cotacoes),
                            ("Histórico de preços", historico.atualizar),
                            ("Desdobramentos", desdobramentos.lancar), ("Aviso dos desdobramentos", desdobramentos.avisar)):
            try:
                log.info("%s: %s", nome, etapa(con))
            except Exception:
                con.rollback()
                log.exception("%s: falhou", nome)
        dia = banco.agora()[:10]
        try:
            faltou = foto(con, dia, divida)
        except Exception:
            log.exception("A foto do patrimônio de %s não foi gravada", dia)
            avisos.enviar(f"⚠️ A foto do patrimônio de {dia[8:10]}/{dia[5:7]} não foi gravada. O erro está no registro do servidor.")
            return 1
        if faltou:
            log.error("Foto do patrimônio de %s incompleta: faltou %s", dia, ", ".join(faltou))
            _avisar(dia, faltou)
            return 1
        log.info("Foto do patrimônio de %s gravada", dia)
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(main())
