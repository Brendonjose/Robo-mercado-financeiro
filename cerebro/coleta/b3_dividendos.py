"""Lista oficial de dividendos e juros sobre capital próprio da B3 (página "Empresas listadas").

- Um pedido por empresa traz todas as classes de papel (ON, PN, UNT). Só os maiores bancos têm várias páginas.
- A lista é pedida pelo nome de pregão, que se descobre pelas 4 letras do código. Quando a empresa troca de nome,
  o antigo continua respondendo, mas sem os pagamentos novos: por isso o nome precisa ser conferido de vez em quando.
- Valores como foram anunciados, sem ajuste por desdobramento. A data é a do último dia COM direito.
- Devolução de capital (restituição, redução, amortização) vem na mesma lista e sai marcada: não é dividendo.
- Fundos imobiliários não estão nessa lista.
- Desdobramento, bonificação e grupamento vêm de outro pedido (`eventos_de_cotas`), que cobre também fundos e BDRs. Ele
  só guarda o evento mais recente de cada tipo: não achar um evento antigo ali não quer dizer que ele não existiu.
- Serviço sem documentação: qualquer coisa fora do esperado vira ErroB3, nunca "não pagou".
"""

from __future__ import annotations

import base64
import json
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from comum import rede

URL = "https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/"
POR_PAGINA = 120                # o máximo que o serviço aceita
PAUSA = 0.5                     # segundos entre um pedido e outro

Baixar = Callable[[str], "bytes | None"]


@dataclass(frozen=True)
class Anuncio:
    """Tudo o que uma classe de papel pagou com a mesma data-com."""
    parcelas: tuple[tuple[float, bool], ...]        # (valor, se é devolução de capital)
    tinha_preco: bool                               # False = o papel ainda não era negociado


Pagamentos = dict[tuple[str, str], Anuncio]         # (classe, data-com)
DEVOLUCAO = re.compile(r"\brest(ituicao)?\b.*\bcap|\breducao\b.*\bcap|\bamortiza")

ESPECIES = {"DESDOBRAMENTO": "desdobramento", "BONIFICACAO": "bonificacao", "GRUPAMENTO": "grupamento"}

NUMERO = re.compile(r"([0-9]+|[0-9]{1,3}(\.[0-9]{3})+)(,[0-9]+)?")


@dataclass(frozen=True)
class EventoCotas:
    """Mudança na quantidade de cotas de uma classe de papel."""
    classe: str                 # letras 7 a 11 do código ISIN: ACNOR = ON, ACNPR = PN
    data_com: str               # último dia na quantidade antiga
    fator: float | None         # 2 = uma cota virou duas. None em "outro" (cisão, resgate, ação de outra classe)
    especie: str                # desdobramento | bonificacao | grupamento | outro


class ErroB3(Exception):
    """A B3 respondeu algo diferente do esperado."""


def baixar(url: str) -> bytes | None:
    return rede.baixar(url, tentativas=2, timeout=30)


def _pedir(metodo: str, pedido: dict, baixar: Baixar, pausa: float) -> object:
    time.sleep(pausa)
    corpo = base64.b64encode(json.dumps(pedido).encode()).decode()
    try:
        return json.loads(baixar(f"{URL}{metodo}/{corpo}") or b"")
    except ValueError as e:
        raise ErroB3(f"{metodo}: a resposta não é a esperada") from e


def _da_empresa(raiz: str, baixar: Baixar, pausa: float) -> object:
    return _pedir("GetListedSupplementCompany", {"issuingCompany": raiz, "language": "pt-br"}, baixar, pausa)


def nome_de_pregao(raiz: str, baixar: Baixar = baixar, pausa: float = PAUSA) -> str:
    r = _da_empresa(raiz, baixar, pausa)
    try:
        return r[0]["tradingName"].strip()
    except (TypeError, LookupError, AttributeError) as e:
        raise ErroB3(f"{raiz}: sem nome de pregão") from e


def _linhas(nome: str, baixar: Baixar, pausa: float) -> list[dict]:
    """Todas as páginas. A ordem é por classe e só depois por data: parar antes perderia as PN."""
    linhas, pagina, paginas, total = [], 1, 1, 0
    while pagina <= paginas:
        r = _pedir("GetListedCashDividends", {
            "language": "pt-br", "pageNumber": pagina, "pageSize": POR_PAGINA,
            "tradingName": nome.replace("/", "").replace(".", "")}, baixar, pausa)
        try:
            linhas += r["results"]
            paginas, total = int(r["page"]["totalPages"]), int(r["page"]["totalRecords"])
        except (TypeError, LookupError, ValueError) as e:
            raise ErroB3(f"{nome}: a lista mudou de formato") from e
        pagina += 1
    if len(linhas) != total:
        raise ErroB3(f"{nome}: vieram {len(linhas)} de {total} pagamentos")
    return linhas


def _numero(texto: str) -> float:
    """Só no formato brasileiro. "1.234", sem vírgula, pode ser mil ou um: é erro."""
    if not NUMERO.fullmatch(texto) or ("." in texto and "," not in texto):
        raise ValueError(f"número em outro formato: {texto}")
    return float(texto.replace(".", "").replace(",", "."))


def _eh_devolucao(tipo: str) -> bool:
    return bool(DEVOLUCAO.search(unicodedata.normalize("NFKD", tipo).encode("ascii", "ignore").decode().lower()))


def _agrupar(linhas: list[dict], desde: str) -> Pagamentos:
    """Junta os pagamentos da mesma classe e data. Linhas iguais são parcelas do mesmo anúncio: todas contam."""
    pagos: Pagamentos = {}
    for linha in linhas:
        try:
            dia = datetime.strptime(linha["lastDatePriorEx"], "%d/%m/%Y").date().isoformat()
            if dia < desde:
                continue
            chave = (linha["typeStock"].strip(), dia)
            valor = _numero(linha["valueCash"]) / _numero(linha["ratio"])
            devolucao = _eh_devolucao(linha["corporateAction"])
            tinha_preco = _numero(linha["closingPricePriorExDate"] or "0") > 0
        except (TypeError, LookupError, ValueError, AttributeError, ZeroDivisionError) as e:
            raise ErroB3(f"pagamento ilegível: {linha}"[:300]) from e
        if valor > 0:
            antes = pagos.get(chave, Anuncio((), False))
            pagos[chave] = Anuncio((*antes.parcelas, (valor, devolucao)), antes.tinha_preco or tinha_preco)
    return pagos


def buscar(raiz: str, nome: str | None, desde: str, baixar: Baixar = baixar,
           pausa: float = PAUSA) -> tuple[str, Pagamentos]:
    """(nome de pregão, pagamentos com data-com a partir de `desde`) da empresa com essas 4 letras.

    Quem já sabe o nome economiza um pedido. Lista vazia pode ser troca de nome: aí ele é conferido."""
    linhas = _linhas(nome, baixar, pausa) if nome else []
    if not linhas:
        novo = nome_de_pregao(raiz, baixar, pausa)
        if novo != nome:
            nome, linhas = novo, _linhas(novo, baixar, pausa)
    return nome, _agrupar(linhas, desde)


def eventos_de_cotas(raiz: str, baixar: Baixar = baixar, pausa: float = PAUSA) -> list[EventoCotas]:
    """Desdobramentos, bonificações e grupamentos da empresa ou do fundo com essas 4 letras, sem linhas repetidas."""
    r = _da_empresa(raiz, baixar, pausa)
    try:
        return list(dict.fromkeys(_evento(linha) for linha in r[0]["stockDividends"] or []))
    except (TypeError, LookupError, ValueError, AttributeError) as e:
        raise ErroB3(f"{raiz}: a lista de eventos não é a esperada") from e


def _evento(linha: dict) -> EventoCotas:
    isin, recebido = linha["isinCode"].strip(), linha["assetIssued"].strip()
    dia = datetime.strptime(linha["lastDatePrior"], "%d/%m/%Y").date().isoformat()
    especie = ESPECIES.get(linha["label"].strip(), "outro")
    if especie == "outro" or recebido not in ("", isin):
        return EventoCotas(isin[6:11], dia, None, "outro")
    numero = _numero(linha["factor"])           # no grupamento é o próprio fator; nos outros, quantas cotas novas para cada 100
    return EventoCotas(isin[6:11], dia, numero if especie == "grupamento" else 1 + numero / 100, especie)
