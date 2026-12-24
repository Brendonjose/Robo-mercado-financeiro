"""Cotação atual dos ativos da carteira (cache na tabela inv_cotacoes).

Fonte: Yahoo Finance (via yfinance, código com .SA). Não oficial, mas serve para acompanhar
a carteira de longo prazo. Se a busca falhar, a última cotação fica guardada e a falha é
anotada (a página mostra a data da cotação para você saber se está velha).

Renda fixa não tem cotação na bolsa: o valor é informado à mão (definir_manual).

O site busca sozinho, em segundo plano, pelo `atualizador`: uma busca por vez e no máximo uma por minuto. Uma vez por dia
de pregão ele também confere os desdobramentos (de hora em hora, se um preço deu um salto sem explicação).

Rodar à mão:  python -m cerebro.investimentos.cotacoes
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, time as hora
from typing import Callable

from cerebro.investimentos import banco, carteira
from comum import pessoal_db
from comum.calendario import tem_pregao

log = logging.getLogger("investimentos.cotacoes")

# busca(tickers) -> {ticker: (data ISO, preço em reais)}; quem faltar no dicionário falhou
Busca = Callable[[list[str]], dict[str, tuple[str, float]]]

ABRE, FECHA = hora(10, 0), hora(18, 30)     # Brasília, já com os 15 minutos de atraso do Yahoo depois do fechamento
CONFERIR_SALTO = 3600                       # segundos entre as conferências de um salto de preço
INTERVALO = 60                              # segundos entre o começo de uma busca e o da seguinte


def bolsa_aberta(momento: datetime) -> bool:
    """Dia de pregão, das 10:00 às 18:30 de Brasília. `momento` precisa ter fuso."""
    m = momento.astimezone(banco.FUSO)
    return tem_pregao(m.date()) and ABRE <= m.time().replace(second=0, microsecond=0) <= FECHA


def buscar_yahoo(tickers: list[str]) -> dict[str, tuple[str, float]]:
    import yfinance as yf
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    saida: dict[str, tuple[str, float]] = {}
    for t in tickers:
        try:
            h = yf.Ticker(f"{t}.SA").history(period="10d", auto_adjust=False)
            h = h.dropna(subset=["Close"])
            if h.empty:
                continue
            saida[t] = (h.index[-1].strftime("%Y-%m-%d"), float(h["Close"].iloc[-1]))
        except Exception as e:      # yfinance levanta vários tipos de erro
            log.warning("Cotação %s falhou: %s", t, e)
    return saida


def atualizar_cotacoes(con=None, buscar: Busca | None = None) -> dict:
    """Atualiza a cotação de todos os ativos com posição aberta (menos renda fixa).

    Devolve {"ok": [tickers], "falhou": [tickers]}."""
    fechar = con is None
    con = con or pessoal_db.conectar()
    try:
        banco.criar_tabelas(con)
        tickers = [p.ticker for p in carteira.calcular(con) if p.tipo != "Renda fixa"]
        achados = (buscar or buscar_yahoo)(tickers) if tickers else {}
        agora = banco.agora()
        # o Yahoo às vezes volta com o pregão anterior: o preço dele que já temos, mais novo, fica
        guardada = {r["ticker"]: r["data"] or "" for r in con.execute("SELECT ticker, data FROM inv_cotacoes WHERE fonte = 'yahoo'")}
        ok, falhou = [], []
        for t in tickers:
            velho = t in achados and achados[t][0] < guardada.get(t, "")
            if t in achados and achados[t][1] > 0 and not velho:
                data, preco = achados[t]
                con.execute("INSERT INTO inv_cotacoes (ticker, data, preco, fonte, tentativa_em, erro, preco_em) "
                            "VALUES (?, ?, ?, 'yahoo', ?, NULL, ?) ON CONFLICT(ticker) DO UPDATE SET "
                            "data = excluded.data, preco = excluded.preco, fonte = excluded.fonte, "
                            "tentativa_em = excluded.tentativa_em, erro = NULL, preco_em = excluded.preco_em",
                            (t, data, round(preco * 100), agora, agora))
                ok.append(t)
            else:
                con.execute("INSERT INTO inv_cotacoes (ticker, tentativa_em, erro) VALUES (?, ?, ?) "
                            "ON CONFLICT(ticker) DO UPDATE SET tentativa_em = excluded.tentativa_em, "
                            "erro = excluded.erro", (t, agora, "veio um preço mais antigo que o guardado" if velho else "sem cotação na última busca"))
                falhou.append(t)
        con.commit()
        return {"ok": ok, "falhou": falhou}
    finally:
        if fechar:
            con.close()


class Atualizador:
    """Busca os preços numa linha à parte, com conexão própria. Uma busca por vez e no máximo uma por `INTERVALO`,
    somando todos os pedidos do site (que roda num processo só). Falha vai para o registro e não chega a quem pediu."""

    _segundos, _dormir = staticmethod(time.monotonic), staticmethod(time.sleep)

    def __init__(self):
        self._trava = threading.Lock()
        self._inicio: float | None = None       # quando a última busca começou
        self._pronta = threading.Event()        # ligada = nenhuma busca em andamento
        self._pronta.set()
        self._marcada = False                   # pediram uma busca nova, que espera a vez
        self._conferindo = False                # desdobramentos: uma conferência por vez
        self._conferido: tuple[str, float] = ("", 0)    # dia e hora da última
        self._rever = False                     # as operações mudaram: confere de novo já
        self.resultado: dict | None = None      # {"ok", "falhou"} da última busca; None = não deu para buscar

    @property
    def buscando(self) -> bool:
        return self._marcada or not self._pronta.is_set()

    def pedir(self) -> tuple[threading.Event, str]:
        """Começa uma busca se já deu o minuto. Devolve o evento que liga quando não há busca para esperar e o que
        aconteceu: "nova", "andamento" (outra já corre ou está marcada) ou "recente" (ainda não deu o minuto)."""
        with self._trava:
            if self._pronta.is_set() and self._falta() <= 0:
                self._comecar()
                return self._pronta, "nova"
            return self._pronta, "andamento" if self.buscando else "recente"

    def garantir(self) -> None:
        """Uma busca que comece daqui em diante, com a bolsa aberta ou não, e os desdobramentos conferidos de novo: a
        carteira mudou. Não espera."""
        with self._trava:
            self._rever = True
            if self._marcada:
                return
            self._marcada = True
        threading.Thread(target=self._na_vez, args=(pessoal_db.CAMINHO_PADRAO,), daemon=True).start()

    def esperar(self, segundos: float) -> bool:
        """Espera acabar tudo o que foi pedido. False se não deu tempo."""
        limite = time.monotonic() + segundos
        while self.buscando and time.monotonic() < limite:
            time.sleep(.01)
        return not self.buscando

    def _falta(self) -> float:
        return 0 if self._inicio is None else self._inicio + INTERVALO - self._segundos()

    def _comecar(self, caminho=None) -> None:       # só com a trava
        self._inicio, self._pronta = self._segundos(), threading.Event()
        # o caminho do banco é lido agora: a linha pode rodar depois que ele mudou (acontece nos testes)
        threading.Thread(target=self._buscar, args=(self._pronta, caminho or pessoal_db.CAMINHO_PADRAO), daemon=True).start()

    def _na_vez(self, caminho) -> None:
        while True:
            self._pronta.wait()
            with self._trava:
                falta = self._falta()
                if self._pronta.is_set() and falta <= 0:
                    self._comecar(caminho)
                    self._marcada = False
                    return
            if falta > 0:
                self._dormir(falta)

    def _buscar(self, pronta: threading.Event, caminho) -> None:
        resultado = None
        try:
            con = pessoal_db.conectar(caminho)
            try:
                resultado = atualizar_cotacoes(con)
            finally:
                con.close()
        except Exception:
            log.exception("A busca automática dos preços falhou")
        finally:
            self.resultado = resultado
            pronta.set()                # os preços já podem ser lidos: o resto não atrasa ninguém
        try:
            self._conferir_desdobramentos(caminho)
        except Exception:
            log.exception("A conferência dos desdobramentos falhou")

    def _conferir_desdobramentos(self, caminho) -> None:
        from cerebro.investimentos import desdobramentos
        with self._trava:
            if self._conferindo:
                return
            self._conferindo = True
        try:
            con = pessoal_db.conectar(caminho)
            try:
                while self._hora_de_conferir(lambda: desdobramentos.saltos(con)):
                    self._eventos(con)
            finally:
                con.close()
        finally:
            with self._trava:
                self._conferindo = False

    def _hora_de_conferir(self, saltos: Callable[[], list]) -> bool:
        agora = datetime.fromisoformat(banco.agora())
        dia, quando = self._conferido
        if not self._rever and not (bolsa_aberta(agora) and (
                dia != agora.date().isoformat() or (self._segundos() - quando >= CONFERIR_SALTO and saltos()))):
            return False
        with self._trava:
            self._rever, self._conferido = False, (agora.date().isoformat(), self._segundos())
        return True

    def _eventos(self, con) -> None:
        from cerebro.investimentos import desdobramentos
        desdobramentos.conferir_agora(con)


atualizador = Atualizador()


def definir_manual(con, ticker: str, preco: int, data: str | None = None) -> None:
    """Valor por unidade informado à mão (renda fixa/Tesouro ou correção)."""
    banco.criar_tabelas(con)
    if preco <= 0:
        raise banco.ErroCampo("valor", "o valor precisa ser maior que zero")
    banco.conferir_valor(preco, "valor", "o valor")
    data = data or banco.agora()[:10]
    con.execute("INSERT INTO inv_cotacoes (ticker, data, preco, fonte, tentativa_em, erro) "
                "VALUES (?, ?, ?, 'manual', ?, NULL) ON CONFLICT(ticker) DO UPDATE SET data = excluded.data, "
                "preco = excluded.preco, fonte = 'manual', tentativa_em = excluded.tentativa_em, erro = NULL, "
                "preco_em = NULL",
                (ticker, data, preco, banco.agora()))
    con.commit()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    r = atualizar_cotacoes()
    print(f"Cotações atualizadas: {len(r['ok'])}. Sem cotação: {len(r['falhou'])} {' '.join(r['falhou'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
