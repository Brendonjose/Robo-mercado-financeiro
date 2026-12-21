"""Importação de extratos: OFX (Nubank, Itaú, Bradesco...) e CSV do Nubank.

Cada transação lida vira {data, valor (centavos, com sinal: negativo = saiu), descricao, fitid}.
Duplicados são evitados por uma chave única: FITID (identificador do banco) quando existe;
senão data + valor + descrição (+ quantas vezes a mesma combinação já apareceu no arquivo,
para não perder dois cafés iguais no mesmo dia).

Não lemos nem guardamos número de conta, agência ou CPF que venham no arquivo.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from decimal import Decimal, InvalidOperation

from cerebro.financas import banco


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
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return int((Decimal(t) * 100).quantize(Decimal("1")))
    except InvalidOperation:
        raise ErroImportacao(f"valor ilegível: {texto!r}") from None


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


def importar(con, conta_id: int, transacoes: list[dict]) -> dict:
    """Grava as transações na conta. Devolve {'novos', 'duplicados', 'ignorados'}."""
    if not banco.conta(con, conta_id):
        raise ErroImportacao("Conta inexistente.")
    novos = dup = ign = 0
    for t, chave in zip(transacoes, chaves(conta_id, transacoes)):
        if t["valor"] == 0:
            ign += 1
            continue
        if con.execute("SELECT 1 FROM fin_lancamentos WHERE chave_importacao = ?", (chave,)).fetchone():
            dup += 1
            continue
        tipo = "receita" if t["valor"] > 0 else "despesa"
        banco.lancar(con, t["data"], t["descricao"] or "(sem descrição)", abs(t["valor"]), tipo,
                     conta_id, origem="importacao", chave_importacao=chave, commit=False)
        novos += 1
    con.commit()
    return {"novos": novos, "duplicados": dup, "ignorados": ign}
