"""Importação de extratos: OFX (Nubank, Itaú, Bradesco...) e CSV do Nubank.

Cada transação lida vira {data, valor (centavos, com sinal: negativo = saiu), descricao, fitid}.
Duplicados são evitados por uma chave única: FITID (identificador do banco) quando existe;
senão data + valor + descrição (+ quantas vezes a mesma combinação já apareceu no arquivo,
para não perder dois cafés iguais no mesmo dia).

O que já estava lançado ou a pagar é reconhecido em `conciliar`; aqui só se grava.

Não lemos nem guardamos número de conta, agência ou CPF que venham no arquivo.
"""

from __future__ import annotations

import csv
import io
import re
import sqlite3
from collections import Counter
from contextlib import closing
from decimal import Decimal, InvalidOperation

from cerebro.financas import banco
from comum.dinheiro import limitar


class ErroImportacao(ValueError):
    pass


def _texto(conteudo: bytes | str) -> str:
    if isinstance(conteudo, str):
        return conteudo
    for cod in ("utf-8-sig", "cp1252"):
        try:
            return conteudo.decode(cod)
        except UnicodeDecodeError:
            continue
    return conteudo.decode("latin-1")


def _valor(texto: str) -> int:
    """'-50.00', '-50,00', '1.234,56', '1234.5' -> centavos com sinal."""
    t = (texto or "").strip().replace("R$", "").replace(" ", "")
    if t.count(",") > 1 or 0 <= t.find(",") < t.rfind("."):          # 4,500.00 viraria 4,50
        raise ErroImportacao(f"valor ilegível: {texto!r}")
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        centavos = int((Decimal(t) * 100).quantize(Decimal("1")))
    except InvalidOperation:
        raise ErroImportacao(f"valor ilegível: {texto!r}") from None
    return limitar(centavos)


def _data(texto: str) -> str:
    t = (texto or "").strip()
    if re.match(r"^\d{8}", t):                                # 20261215120000[-3:BRT]
        return banco.validar_data(f"{t[0:4]}-{t[4:6]}-{t[6:8]}")
    if re.match(r"^\d{2}/\d{2}/\d{4}", t):
        return banco.validar_data(t[:10])
    return banco.validar_data(t[:10])


# ---------------------------------------------------------------- OFX
def ler_ofx(conteudo: bytes | str) -> list[dict]:
    """Lê OFX nas duas versões: SGML (1.x, tags sem fechamento) e XML (2.x)."""
    texto = _texto(conteudo)
    blocos = re.findall(r"<STMTTRN>(.*?)(?=</STMTTRN>|<STMTTRN>|</BANKTRANLIST>)", texto,
                        flags=re.S | re.I)
    if not blocos and "<OFX>" not in texto.upper():
        raise ErroImportacao("Não parece um arquivo OFX.")
    saida = []
    for b in blocos:
        campos = {}
        for tag, valor in re.findall(r"<([A-Z0-9.]+)>([^<\r\n]*)", b, flags=re.I):
            campos.setdefault(tag.upper(), valor.strip())
        if "TRNAMT" not in campos or "DTPOSTED" not in campos:
            continue
        descricao = campos.get("MEMO") or campos.get("NAME") or campos.get("PAYEE") or ""
        if campos.get("NAME") and campos.get("MEMO") and campos["NAME"] not in campos["MEMO"]:
            descricao = f"{campos['NAME']} {campos['MEMO']}"
        saida.append({"data": _data(campos["DTPOSTED"]), "valor": _valor(campos["TRNAMT"]),
                      "descricao": re.sub(r"\s+", " ", descricao).strip(),
                      "fitid": campos.get("FITID") or None})
    return saida


# ---------------------------------------------------------------- CSV do Nubank
def ler_csv_nubank(conteudo: bytes | str) -> list[dict]:
    """Dois formatos do Nubank:
    - cartão de crédito: date,title,amount  (amount positivo = compra -> vira saída)
    - conta: Data,Valor,Identificador,Descrição  (Valor já com sinal)
    """
    texto = _texto(conteudo).strip()
    amostra = texto.splitlines()[0] if texto else ""
    sep = ";" if amostra.count(";") > amostra.count(",") else ","
    leitor = csv.DictReader(io.StringIO(texto), delimiter=sep)
    cab = {banco.normalizar(c): c for c in (leitor.fieldnames or [])}
    saida = []
    if {"date", "title", "amount"} <= set(cab):
        for r in leitor:
            if not (r.get(cab["date"]) or "").strip():
                continue
            saida.append({"data": _data(r[cab["date"]]), "valor": -_valor(r[cab["amount"]]),
                          "descricao": (r[cab["title"]] or "").strip(), "fitid": None})
    elif {"data", "valor", "descricao"} <= set(cab):
        for r in leitor:
            if not (r.get(cab["data"]) or "").strip():
                continue
            ident = (r.get(cab.get("identificador", ""), "") or "").strip() if "identificador" in cab else ""
            saida.append({"data": _data(r[cab["data"]]), "valor": _valor(r[cab["valor"]]),
                          "descricao": (r[cab["descricao"]] or "").strip(), "fitid": ident or None})
    else:
        raise ErroImportacao("CSV não reconhecido. Esperado o extrato do Nubank "
                             "(date,title,amount ou Data,Valor,Identificador,Descrição).")
    return saida


def ler_arquivo(nome: str, conteudo: bytes) -> list[dict]:
    nome = (nome or "").lower()
    inicio = _texto(conteudo[:600]).upper()
    if nome.endswith((".ofx", ".qfx")) or "OFXHEADER" in inicio or "<OFX>" in inicio:
        return ler_ofx(conteudo)
    if nome.endswith(".csv") or "," in inicio or ";" in inicio:
        return ler_csv_nubank(conteudo)
    raise ErroImportacao("Formato não suportado. Envie .ofx ou .csv do Nubank.")


# ---------------------------------------------------------------- gravar
def chaves(conta_id: int, transacoes: list[dict]) -> list[str]:
    vistos: Counter = Counter()
    saida = []
    for t in transacoes:
        if t.get("fitid"):
            saida.append(f"{conta_id}|fitid|{t['fitid']}")
        else:
            base = f"{conta_id}|{t['data']}|{t['valor']}|{banco.normalizar(t['descricao'])}"
            vistos[base] += 1
            saida.append(f"{base}|{vistos[base]}")
    return saida


def _descrever(t: dict) -> str:
    return f"{t['data'][8:10]}/{t['data'][5:7]} {t['descricao'] or '(sem descrição)'}"


def importar(con, conta_id: int, transacoes: list[dict],
             confirmados: dict[int, tuple[str, str]] | None = None, saldo_no_banco: int | None = None) -> dict:
    """Grava as transações na conta, tudo ou nada.

    `confirmados`: {posição da linha: (ação, alvo)} dos pares de `conciliar.propor` que a pessoa aceitou.
    A linha confirmada se liga ao que já existe em vez de criar outra despesa.

    `saldo_no_banco`: quanto o banco mostra hoje. Depois de gravar, o saldo inicial muda para bater com ele.

    Devolve {'novos', 'duplicados', 'ignorados', 'ligados', 'pagamentos_ignorados'}. O último conta os
    pagamentos vistos no extrato do cartão sem a saída correspondente numa conta: não viram receita, e o
    saldo da conta de onde saiu o dinheiro só fica certo quando o extrato dela for importado.
    """
    from cerebro.financas import apagar, conciliar   # aqui dentro: conciliar também importa este módulo
    conta = banco.conta(con, conta_id)
    if not conta:
        raise ErroImportacao("Conta inexistente.")
    confirmados = confirmados or {}
    if any(i not in range(len(transacoes)) for i in confirmados):
        raise ErroImportacao("A conferência não corresponde a este arquivo. Envie o extrato de novo.")
    r = {"novos": 0, "duplicados": 0, "ignorados": 0, "ligados": 0, "pagamentos_ignorados": 0}
    with banco.transacao(con):
        # propõe de novo, já com o banco travado: só vale o par que ainda seria sugerido agora
        propostos = {p["i"]: p for p in conciliar.propor(con, conta_id, transacoes)} if confirmados else {}
        confirmadas, normais, creditos, transferencias, vistas = [], [], [], [], set()
        for i, (t, chave) in enumerate(zip(transacoes, chaves(conta_id, transacoes))):
            if t["valor"] == 0:
                r["ignorados"] += 1
            elif chave in vistas or conciliar.ja_vista(con, chave):
                r["duplicados"] += 1
            else:
                vistas.add(chave)
                destino = (confirmadas if i in confirmados
                           else creditos if conciliar.credito_de_pagamento(conta, t) else normais)
                destino.append((i, t, chave))
        # em ordem de data: a parcela mais antiga precisa ser paga antes da mais nova
        for i, t, chave in sorted(confirmadas, key=lambda x: x[1]["data"]):
            try:
                lid = conciliar.aplicar(con, conta, conciliar.conferir(propostos, i, confirmados[i]), chave)
            except ValueError as e:
                raise ErroImportacao(f"{_descrever(t)}: {e}") from None
            transferencias += [lid] if lid else []
            r["ligados"] += 1
        for _, t, chave in normais:
            banco.lancar(con, t["data"], t["descricao"] or "(sem descrição)", abs(t["valor"]),
                         "receita" if t["valor"] > 0 else "despesa", conta_id, origem="importacao",
                         chave_importacao=chave, commit=False)
            r["novos"] += 1
        ligados = conciliar.guardar_creditos(con, conta, creditos)
        r["ligados"] += ligados
        r["pagamentos_ignorados"] = len(creditos) - ligados
        # só depois das compras: a fatura precisa estar completa para saber se ficou quitada
        for lid in transferencias:
            apagar.registrar_transferencia(con, lid)
        if saldo_no_banco is not None and conta["tipo"] != "cartao":
            banco.acertar_saldo(con, conta_id, saldo_no_banco)
    return r


def saldo_depois(con, conta_id: int, transacoes: list[dict], confirmados: dict[int, tuple[str, str]]) -> int:
    """Saldo de hoje da conta se este extrato fosse gravado com essas respostas. Importa numa cópia em memória:
    é a mesma conta da gravação, e o banco de verdade não é tocado."""
    with closing(sqlite3.connect(":memory:")) as copia:
        copia.row_factory = con.row_factory
        con.backup(copia)
        importar(copia, conta_id, transacoes, confirmados)
        return banco.saldo_ate_hoje(copia, conta_id)
