"""Adaptador de corretora: a "tomada padrão" que o executor usa para falar com qualquer corretora.

O executor só conversa com esta interface. Hoje existe o MT5 (Rico); depois podem entrar
corretoras do exterior ou de cripto sem mexer no executor (seção 4.2 do briefing).

Tudo aqui trabalha com o código da ação "cheio" (ex.: PETR4). Se a corretora separa lote
padrão e fracionário (PETR4 e PETR4F), o adaptador junta e divide por conta própria.
Só entram as posições e os resultados abertos PELO ROBÔ (operações manuais ficam de fora).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime


class ErroCorretora(Exception):
    """Falha de conexão ou de comunicação com a corretora. A mensagem explica o que fazer."""


@dataclass
class Conta:
    servidor: str
    demo: bool              # True = conta de demonstração
    saldo: float            # dinheiro na conta
    patrimonio: float       # saldo + valor das posições
    pode_operar: bool       # corretora e terminal liberam envio de ordens


@dataclass
class Posicao:
    ativo: str              # código cheio, ex.: PETR4 (já somando PETR4F)
    qtd: int
    preco_medio: float
    preco_atual: float
    stop: float | None
    alvo: float | None
    aberta_em: datetime


@dataclass
class Execucao:
    ok: bool
    mensagem: str
    qtd: int = 0            # quantidade executada
    preco: float = 0.0      # preço médio executado
    alerta: str = ""        # problema grave que exige atenção AGORA (ex.: posição ficou sem stop)


class Corretora(ABC):
    nome = "corretora"

    @abstractmethod
    def conectar(self) -> None: ...

    @abstractmethod
    def desconectar(self) -> None: ...

    @abstractmethod
    def conta(self) -> Conta: ...

    @abstractmethod
    def posicoes(self) -> list[Posicao]:
        """Posições abertas pelo robô, uma por ação."""

    @abstractmethod
    def cotacao(self, ativo: str) -> tuple[float, float]:
        """(preço de venda/bid, preço de compra/ask) agora."""

    @abstractmethod
    def comprar(self, ativo: str, qtd: int, stop: float, alvo: float | None, comentario: str) -> Execucao:
        """Compra a mercado e registra o stop (e o alvo) NA CORRETORA."""

    @abstractmethod
    def zerar(self, ativo: str, comentario: str) -> Execucao:
        """Vende a posição inteira do robô nessa ação, a mercado, e cancela stops pendentes."""

    @abstractmethod
    def resultado_realizado(self, desde: date | None = None) -> float:
        """Lucro/prejuízo (R$) das operações do robô já encerradas desde a data (None = desde sempre)."""

    def negocios(self, desde: date | None = None) -> list[dict]:
        """Negócios executados do robô (compras e vendas), para o relatório semanal e o de IR.

        Cada item: ticket, data_hora (ISO), ativo (código cheio, sem o F), simbolo, lado ("C"/"V"),
        qtd, preco, custos (R$, positivo), posicao (número da posição), resultado (R$, só nas vendas).
        """
        return []
