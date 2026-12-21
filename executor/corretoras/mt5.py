"""Adaptador do MetaTrader 5 (Rico). Só roda no Windows, com o MT5 aberto e logado.

Decisões (pesquisa da Fase 5, a confirmar na demo com teste_ordem_mt5.py):
- Ações da B3 têm execução "Exchange": o preenchimento que funciona é RETURN.
- Stop (SL) e alvo (TP) vão junto na ordem e ficam no SERVIDOR da corretora
  (continuam valendo com o computador desligado). Depois da compra o adaptador
  CONFERE se o stop ficou registrado; se não ficou, tenta registrar e, se ainda
  assim falhar, vende na hora ("toda ordem nasce com stop").
- Menos de 100 ações vão para o fracionário (PETR4F); acima disso a ordem é
  dividida em lote padrão (múltiplos de 100) + fracionário (o resto).
- Só mexe nas posições com o número mágico do robô (operações manuais ficam de fora).
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone

from comum.config import env

TENTATIVAS_CONFIRMACAO = 5         # vezes que confere se a ordem virou posição (x espera)
from executor.corretoras.base import Conta, Corretora, ErroCorretora, Execucao, Posicao

MAGICO = 20261209                   # "assinatura" das ordens do robô
OK = {10008, 10009, 10010}          # colocada, executada, executada em parte
FILLING_INVALIDO = 10030
NOMES_RETCODE = {10004: "preço refeito", 10006: "rejeitada", 10013: "pedido inválido",
                 10014: "volume inválido", 10015: "preço inválido", 10016: "stops inválidos",
                 10017: "negociação desligada", 10018: "mercado fechado", 10019: "saldo insuficiente",
                 10021: "sem cotação", 10027: "Algo Trading desligado no MT5", 10030: "preenchimento inválido",
                 10031: "sem conexão", 10044: "só é permitido fechar"}
MODOS_CONTA = {0: "DEMO", 1: "TORNEIO", 2: "REAL"}


def _hora(segundos: int) -> datetime:
    """O MT5 devolve a hora do SERVIDOR da corretora como se fosse UTC: converte sem aplicar fuso."""
    return datetime.fromtimestamp(int(segundos), timezone.utc).replace(tzinfo=None)


def dividir_lotes(qtd: int) -> list[tuple[str, int]]:
    """135 -> [("", 100), ("F", 35)]: sufixo do símbolo e quantidade."""
    padrao, resto = (qtd // 100) * 100, qtd % 100
    return [(s, q) for s, q in (("", padrao), ("F", resto)) if q > 0]


def base(simbolo: str) -> str:
    """PETR4F -> PETR4."""
    return simbolo[:-1] if simbolo.endswith("F") and simbolo[-2].isdigit() else simbolo


class MT5(Corretora):
    nome = "MT5"

    def __init__(self, mt5=None, espera_confirmacao: float = 2.0):
        if mt5 is None:
            try:
                import MetaTrader5 as mt5
            except ImportError as e:
                raise ErroCorretora("biblioteca MetaTrader5 não instalada (só existe no Windows)") from e
        self.mt5 = mt5
        self.espera = espera_confirmacao
        self.espera_cotacao = 0.5 if espera_confirmacao else 0.0

    # ---------- conexão e conta ----------
    def conectar(self) -> None:
        args = {}
        if env("MT5_CAMINHO"):
            args["path"] = env("MT5_CAMINHO")
        if env("MT5_LOGIN"):
            args.update(login=int(env("MT5_LOGIN")), password=env("MT5_SENHA"), server=env("MT5_SERVIDOR"))
        if not self.mt5.initialize(**args):
            raise ErroCorretora(f"não conectou ao MT5 ({self.mt5.last_error()}): ele está aberto e logado?")
        term = self.mt5.terminal_info()
        if term is None or not term.connected:
            raise ErroCorretora("o MT5 está aberto, mas sem conexão com a corretora")

    def desconectar(self) -> None:
        self.mt5.shutdown()

    def conta(self) -> Conta:
        c, t = self.mt5.account_info(), self.mt5.terminal_info()
        if c is None:
            raise ErroCorretora(f"não leu a conta ({self.mt5.last_error()})")
        return Conta(servidor=c.server, demo=MODOS_CONTA.get(c.trade_mode) == "DEMO", saldo=float(c.balance),
                     patrimonio=float(c.equity), pode_operar=bool(t.trade_allowed and c.trade_allowed))

    # ---------- leitura ----------
    def _selecionar(self, simbolo: str):
        if not self.mt5.symbol_select(simbolo, True):
            info = self.mt5.symbol_info(simbolo)
            if info is not None and getattr(info, "visible", False):
                return info              # já está na Observação do Mercado: segue (a lista pode estar cheia)
            erro = self.mt5.last_error()
            if info is None:
                raise ErroCorretora(f"ativo {simbolo} não encontrado no MT5 — erro do MT5: {erro}")
            raise ErroCorretora(f"ativo {simbolo} existe, mas o MT5 não deixou colocá-lo na Observação do Mercado "
                                f"(lista cheia? limite de 5.000 ativos: clique com o botão direito nela e "
                                f"escolha 'Ocultar tudo') — erro do MT5: {erro}")
        info = self.mt5.symbol_info(simbolo)
        if info is None:
            raise ErroCorretora(f"sem informações de {simbolo}")
        return info

    TENTATIVAS_COTACAO = 10      # x 0,5 s: até ~5 s esperando a 1ª cotação de um ativo recém-aberto

    def cotacao(self, ativo: str) -> tuple[float, float]:
        """(compra, venda) de agora. Um ativo que não estava na "Observação do Mercado" do MT5
        acaba de ser adicionado por _selecionar e a 1ª cotação demora um pouco a chegar:
        por isso esperamos alguns instantes antes de desistir."""
        self._selecionar(ativo)
        tick = None
        for n in range(self.TENTATIVAS_COTACAO):
            tick = self.mt5.symbol_info_tick(ativo)
            if tick is not None and tick.ask > 0 and tick.bid > 0:
                return float(tick.bid), float(tick.ask)
            if n < self.TENTATIVAS_COTACAO - 1:
                time.sleep(self.espera_cotacao)
        if tick is not None and (tick.ask > 0 or tick.bid > 0):
            lado = "venda" if tick.ask <= 0 else "compra"
            raise ErroCorretora(f"{ativo}: livro sem ofertas de {lado} agora (pouca liquidez, "
                                f"comum no fracionário); tento de novo na próxima execução")
        raise ErroCorretora(f"sem cotação de {ativo} agora (mercado fechado?)")

    def _posicoes_mt5(self, ativo: str | None = None) -> list:
        todas = []
        for s in ([ativo, ativo + "F"] if ativo else [None]):
            ps = self.mt5.positions_get(symbol=s) if s else self.mt5.positions_get()
            todas += [p for p in (ps or []) if p.magic == MAGICO]
        return todas

    def posicoes(self) -> list[Posicao]:
        grupos: dict[str, list] = {}
        for p in self._posicoes_mt5():
            grupos.setdefault(base(p.symbol), []).append(p)
        out = []
        for ativo, ps in grupos.items():
            qtd = int(sum(p.volume for p in ps))
            if qtd <= 0:
                continue
            stops = [p.sl for p in ps if p.sl > 0]
            alvos = [p.tp for p in ps if p.tp > 0]
            out.append(Posicao(
                ativo=ativo, qtd=qtd,
                preco_medio=sum(p.price_open * p.volume for p in ps) / qtd,
                preco_atual=float(ps[0].price_current),
                stop=max(stops) if len(stops) == len(ps) else None,     # None = alguma parte sem stop
                alvo=min(alvos) if alvos else None,
                aberta_em=_hora(min(p.time for p in ps))))
        return out

    def resultado_realizado(self, desde: date | None = None) -> float:
        """Soma as SAÍDAS das posições que o robô abriu (inclusive as fechadas pelo stop/alvo da
        corretora, que podem vir sem o número mágico): filtra pelo número da posição."""
        inicio_robo = date.fromisoformat(env("EXECUTOR_INICIO", "2026-12-01"))
        de = datetime.combine(max(desde or inicio_robo, inicio_robo), datetime.min.time(), timezone.utc)
        deals = self.mt5.history_deals_get(de, datetime.now(timezone.utc) + timedelta(days=1)) or []
        entrada, saida = getattr(self.mt5, "DEAL_ENTRY_IN", 0), getattr(self.mt5, "DEAL_ENTRY_OUT", 1)
        # entradas do robô podem ser anteriores a "desde": busca desde o início do robô
        todas = deals if desde is None else (self.mt5.history_deals_get(
            datetime.combine(inicio_robo, datetime.min.time(), timezone.utc),
            datetime.now(timezone.utc) + timedelta(days=1)) or [])
        do_robo = {d.position_id for d in todas if d.magic == MAGICO and d.entry == entrada}
        return float(sum(d.profit + d.commission + d.swap + getattr(d, "fee", 0.0)
                         for d in deals if d.entry == saida and d.position_id in do_robo))

    def negocios(self, desde: date | None = None) -> list[dict]:
        """Compras e vendas das posições abertas pelo robô (inclusive saídas pelo stop/alvo)."""
        inicio_robo = date.fromisoformat(env("EXECUTOR_INICIO", "2026-12-01"))
        de = datetime.combine(inicio_robo, datetime.min.time(), timezone.utc)
        deals = self.mt5.history_deals_get(de, datetime.now(timezone.utc) + timedelta(days=1)) or []
        entrada, saida = getattr(self.mt5, "DEAL_ENTRY_IN", 0), getattr(self.mt5, "DEAL_ENTRY_OUT", 1)
        compra = getattr(self.mt5, "DEAL_TYPE_BUY", 0)
        do_robo = {d.position_id for d in deals if d.magic == MAGICO and d.entry == entrada}
        out = []
        for d in deals:
            if d.position_id not in do_robo or d.entry not in (entrada, saida) or not d.volume:
                continue
            quando = _hora(d.time)
            if desde and quando.date() < desde:
                continue
            custos = abs(float(d.commission)) + abs(float(getattr(d, "fee", 0.0) or 0.0))
            out.append({"ticket": int(d.ticket), "data_hora": quando.isoformat(timespec="seconds"),
                        "ativo": base(d.symbol), "simbolo": d.symbol,
                        "lado": "C" if d.type == compra else "V", "qtd": int(d.volume),
                        "preco": float(d.price), "custos": round(custos, 2), "posicao": int(d.position_id),
                        "resultado": round(float(d.profit), 2) if d.entry == saida else None})
        return out

    # ---------- ordens ----------
    def _preenchimento(self, info) -> list[int]:
        """Ordem de tentativa do tipo de preenchimento (RETURN primeiro na B3)."""
        m = self.mt5
        tentativas = [m.ORDER_FILLING_RETURN]
        if info.filling_mode & 2:
            tentativas.append(m.ORDER_FILLING_IOC)
        if info.filling_mode & 1:
            tentativas.append(m.ORDER_FILLING_FOK)
        return tentativas

    def _arredondar(self, preco: float, info) -> float:
        tick = info.trade_tick_size or 0.01
        return round(round(preco / tick) * tick, info.digits)

    def _enviar(self, pedido: dict, info) -> tuple[bool, str, object]:
        ultimo = None
        for filling in self._preenchimento(info):
            r = self.mt5.order_send({**pedido, "type_filling": filling})
            if r is None:
                return False, f"pedido recusado pelo MT5 ({self.mt5.last_error()})", None
            if r.retcode in OK:
                return True, "ok", r
            ultimo = r
            if r.retcode != FILLING_INVALIDO:
                break
        return False, f"{NOMES_RETCODE.get(ultimo.retcode, 'erro')} (código {ultimo.retcode}: {ultimo.comment})", ultimo

    def _volume_robo(self, simbolo: str) -> float:
        return sum(p.volume for p in (self.mt5.positions_get(symbol=simbolo) or []) if p.magic == MAGICO)

    def _aguardar_execucao(self, simbolo: str, antes: float, pedido: float) -> float:
        """A B3 pode só "colocar" a ordem (código 10008) e executar segundos depois: confere na
        posição quanto entrou de fato. Se não entrou tudo, cancela o que sobrou no livro."""
        executado = 0.0
        for _ in range(TENTATIVAS_CONFIRMACAO):
            time.sleep(self.espera)
            executado = self._volume_robo(simbolo) - antes
            if executado >= pedido:
                return pedido
        for o in [o for o in (self.mt5.orders_get(symbol=simbolo) or []) if o.magic == MAGICO]:
            self.mt5.order_send({"action": self.mt5.TRADE_ACTION_REMOVE, "order": o.ticket})
        return max(0.0, self._volume_robo(simbolo) - antes)

    def _conferir_stop(self, simbolo: str, stop: float, alvo: float | None, info) -> bool:
        """Depois da compra: o stop pedido está mesmo registrado na posição? Se não, tenta registrar."""
        tick = info.trade_tick_size or 0.01
        for p in [p for p in (self.mt5.positions_get(symbol=simbolo) or []) if p.magic == MAGICO]:
            if p.sl > 0 and abs(p.sl - stop) <= tick / 2:
                continue
            r = self.mt5.order_send({"action": self.mt5.TRADE_ACTION_SLTP, "symbol": simbolo, "position": p.ticket,
                                     "sl": stop, "tp": alvo or 0.0, "magic": MAGICO})
            if r is None or r.retcode not in OK:
                return False
            time.sleep(self.espera)
            novo = next((q for q in (self.mt5.positions_get(symbol=simbolo) or []) if q.ticket == p.ticket), None)
            if novo is None or abs(novo.sl - stop) > tick / 2:
                return False
        return True

    def comprar(self, ativo: str, qtd: int, stop: float, alvo: float | None, comentario: str) -> Execucao:
        if qtd <= 0 or stop <= 0:
            return Execucao(False, "quantidade ou stop inválidos")
        feitas, preco_total, erros, alertas = 0, 0.0, [], []
        for sufixo, q in dividir_lotes(qtd):
            simbolo = ativo + sufixo
            try:
                info = self._selecionar(simbolo)
                _, ask = self.cotacao(simbolo)
            except ErroCorretora as e:
                erros.append(str(e))
                continue
            antes = self._volume_robo(simbolo)
            sl, tp = self._arredondar(stop, info), (self._arredondar(alvo, info) if alvo else 0.0)
            pedido = {"action": self.mt5.TRADE_ACTION_DEAL, "symbol": simbolo, "volume": float(q),
                      "type": self.mt5.ORDER_TYPE_BUY, "price": ask, "sl": sl, "tp": tp, "deviation": 20,
                      "magic": MAGICO, "comment": comentario[:30], "type_time": self.mt5.ORDER_TIME_DAY}
            ok, msg, r = self._enviar(pedido, info)
            if not ok:
                erros.append(f"{simbolo}: {msg}")
                continue
            entrou = int(self._aguardar_execucao(simbolo, antes, q))
            if entrou == 0:
                erros.append(f"{simbolo}: ordem aceita mas não executada (cancelada)")
                continue
            if not self._conferir_stop(simbolo, sl, tp or None, info):
                z = self._zerar_simbolo(simbolo, "sem stop: vendido")
                if z.ok:
                    erros.append(f"{simbolo}: a corretora não aceitou o stop; posição vendida na hora")
                else:
                    alertas.append(f"{simbolo} ESTÁ SEM STOP e a venda de emergência falhou ({z.mensagem}): "
                                   "zere ou coloque o stop À MÃO no MT5")
                continue
            feitas += entrou
            preco_total += entrou * (r.price or ask)
            if entrou < q:
                erros.append(f"{simbolo}: executou {entrou} de {q}")
        alerta = "; ".join(alertas)
        if feitas == 0:
            return Execucao(False, "; ".join(erros + alertas) or "nada executado", alerta=alerta)
        msg = "ok" if not erros else "parcial: " + "; ".join(erros)
        return Execucao(True, msg, feitas, preco_total / feitas, alerta=alerta)

    def _zerar_simbolo(self, simbolo: str, comentario: str) -> Execucao:
        feitas, preco_total, erros = 0, 0.0, []
        for p in [p for p in (self.mt5.positions_get(symbol=simbolo) or []) if p.magic == MAGICO]:
            ok, msg, r, preco = False, "sem tentativa", None, 0.0
            for tentativa in range(3):                 # preço refeito / sem cotação: tenta de novo
                try:
                    info = self._selecionar(simbolo)
                    preco = self.cotacao(simbolo)[0]
                except ErroCorretora as e:
                    msg = str(e)
                    time.sleep(self.espera)
                    continue
                pedido = {"action": self.mt5.TRADE_ACTION_DEAL, "symbol": simbolo, "volume": float(p.volume),
                          "type": self.mt5.ORDER_TYPE_SELL, "position": p.ticket, "price": preco,
                          "deviation": 20, "magic": MAGICO, "comment": comentario[:30],
                          "type_time": self.mt5.ORDER_TIME_DAY}
                ok, msg, r = self._enviar(pedido, info)
                if ok or (r is not None and r.retcode not in (10004, 10021)):
                    break
                time.sleep(self.espera)
            if ok:
                feitas += int(p.volume)
                preco_total += p.volume * (r.price or preco)
            else:
                erros.append(f"{simbolo}: {msg}")
        for o in [o for o in (self.mt5.orders_get(symbol=simbolo) or []) if o.magic == MAGICO]:
            self.mt5.order_send({"action": self.mt5.TRADE_ACTION_REMOVE, "order": o.ticket})
        if erros:
            return Execucao(False, "; ".join(erros), feitas, preco_total / feitas if feitas else 0.0)
        return Execucao(True, "ok", feitas, preco_total / feitas if feitas else 0.0)

    def zerar(self, ativo: str, comentario: str) -> Execucao:
        partes = [self._zerar_simbolo(s, comentario) for s in (ativo, ativo + "F")]
        feitas = sum(p.qtd for p in partes)
        erros = [p.mensagem for p in partes if not p.ok]
        preco = sum(p.qtd * p.preco for p in partes) / feitas if feitas else 0.0
        return Execucao(not erros and feitas > 0, "; ".join(erros) or ("ok" if feitas else "sem posição"),
                        feitas, preco)
