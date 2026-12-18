"""Executor diário com corretora e API falsas: risco, prazo, conta real, falta de conexão."""

from datetime import date, datetime

import pytest

from comum.config import carregar_config
from executor import diario as X
from executor.cliente_api import ErroAPI
from executor.corretoras.base import Conta, Corretora, ErroCorretora, Execucao, Posicao

HOJE = date(2026, 12, 21)
PREGOES = [d.isoformat() for d in
           [date(2026, 12, x) for x in (1, 2, 3, 4, 7, 8, 9, 10, 11, 14, 15, 16, 17, 18)]]


class CorretoraFalsa(Corretora):
    def __init__(self, demo=True, conecta=True, pode_operar=True, posicoes=None, realizado=0.0, ask=None):
        self.demo, self.conecta, self.pode = demo, conecta, pode_operar
        self._pos = posicoes or []
        self.realizado = realizado
        self.ask = ask or {"ITUB4": 35.0, "BBAS3": 25.0}
        self.compras, self.zeradas, self.desconectou = [], [], False

    def conectar(self):
        if not self.conecta:
            raise ErroCorretora("MT5 fechado")

    def desconectar(self):
        self.desconectou = True

    def conta(self):
        return Conta("Rico-DEMO" if self.demo else "Rico-PRD", self.demo, 100_000.0, 100_000.0, self.pode)

    def posicoes(self):
        return list(self._pos)

    def cotacao(self, ativo):
        return self.ask[ativo] - 0.01, self.ask[ativo]

    def comprar(self, ativo, qtd, stop, alvo, comentario):
        self.compras.append((ativo, qtd, stop, alvo))
        return Execucao(True, "ok", qtd, self.ask[ativo])

    def zerar(self, ativo, comentario):
        self.zeradas.append(ativo)
        p = next(p for p in self._pos if p.ativo == ativo)
        return Execucao(True, "ok", p.qtd, p.preco_atual)

    def resultado_realizado(self, desde=None):
        return 0.0 if desde else self.realizado


class APIFalsa:
    def __init__(self, ligado=True, compras=None, falha=False, data_decisao="2026-12-18"):
        self.ligado, self.falha, self.data_decisao = ligado, falha, data_decisao
        self.compras = compras if compras is not None else [
            {"ativo": "ITUB4", "qtd": 5, "preco_ref": 35.0, "stop_ref": 33.0, "alvo_ref": 38.0, "prob": 0.4}]
        self.batidas = []

    def heartbeat(self, ok, detalhe=""):
        if self.falha:
            raise ErroAPI("servidor não respondeu")
        self.batidas.append(ok)
        return {"ok": True}

    def carteira(self, capital, caixa, posicoes):
        self.enviada = (capital, caixa, posicoes)
        return {"ok": True}

    def negocios(self, lista):
        self.negocios_enviados = lista
        return {"ok": True, "recebidos": len(lista)}

    def plano(self):
        return {"ligado": self.ligado, "regras": {"max_dias": 10}, "pregoes": PREGOES,
                "data_decisao": self.data_decisao,
                "compras": self.compras if self.ligado else []}


@pytest.fixture
def cfg():
    return carregar_config()


@pytest.fixture(autouse=True)
def marcas(tmp_path, monkeypatch):
    monkeypatch.setattr(X, "PASTA_MARCAS", tmp_path / "marcas")


def test_compra_com_stop_e_quantidade_pelo_risco(cfg):
    c, api = CorretoraFalsa(), APIFalsa()
    rel = X.rodar(c, api, cfg, HOJE)
    assert not rel.erros and len(c.compras) == 1
    ativo, qtd, stop, alvo = c.compras[0]
    assert (ativo, stop, alvo) == ("ITUB4", 33.0, 38.0)
    # risco 1,5% de 750 = 11,25 / R$ 2 de distância = 5 ações; 25% de 750 = 187,50 / 35 = 5
    assert qtd == 5 and c.desconectou and api.batidas == [True]
    assert api.enviada[0] == 750.0                     # carteira real enviada ao painel
    assert api.negocios_enviados == []                 # negócios enviados para os relatórios


def test_stop_recalculado_com_o_preco_de_agora(cfg):
    c = CorretoraFalsa(ask={"ITUB4": 36.0})
    X.rodar(c, APIFalsa(), cfg, HOJE)
    assert c.compras[0][2:] == (34.0, 39.0)        # mesma distância de stop e alvo


def test_conta_real_bloqueada(cfg):
    c = CorretoraFalsa(demo=False)
    rel = X.rodar(c, APIFalsa(), cfg, HOJE)
    assert not c.compras and any("REAL" in e for e in rel.erros)


def test_sem_mt5_avisa_e_nao_opera(cfg):
    api = APIFalsa()
    rel = X.rodar(CorretoraFalsa(conecta=False), api, cfg, HOJE)
    assert any("MT5" in e for e in rel.erros) and api.batidas == [False]


def test_sem_servidor_nao_abre_posicao(cfg):
    c = CorretoraFalsa()
    rel = X.rodar(c, APIFalsa(falha=True), cfg, HOJE)
    assert not c.compras and any("não abre posição nova" in e for e in rel.erros)


def test_robo_parado_nao_compra_mas_vende_por_prazo(cfg):
    velha = Posicao("VALE3", 3, 60.0, 62.0, 57.0, 66.0, datetime(2026, 12, 3, 10, 5))
    c = CorretoraFalsa(posicoes=[velha])
    rel = X.rodar(c, APIFalsa(ligado=False), cfg, HOJE)
    assert not c.compras and c.zeradas == ["VALE3"] and "PARADO" in rel.texto(False)


def test_prazo_conta_pregoes_e_nao_dias_corridos():
    entrada = datetime(2026, 12, 4, 10, 5)
    assert X.pregoes_desde(entrada, PREGOES, HOJE) == 10          # 7/12 a 18/12
    assert X.pregoes_desde(entrada, PREGOES, date(2026, 12, 18)) == 9
    # calendário do servidor parado em 18/12: soma os dias úteis depois (21 e 22/12)
    assert X.pregoes_desde(entrada, PREGOES, date(2026, 12, 23)) == 12
    # sem calendário (servidor fora): conta dias úteis
    assert X.pregoes_desde(entrada, [], HOJE) == 10


def test_posicao_recente_fica(cfg):
    nova = Posicao("VALE3", 3, 60.0, 62.0, 57.0, 66.0, datetime(2026, 12, 16, 10, 5))
    c = CorretoraFalsa(posicoes=[nova])
    X.rodar(c, APIFalsa(compras=[]), cfg, HOJE)
    assert c.zeradas == []


def test_maximo_de_posicoes(cfg):
    pos = [Posicao(a, 1, 10.0, 10.0, 9.0, 12.0, datetime(2026, 12, 17, 10, 5))
           for a in ("VALE3", "PETR4", "WEGE3", "ABEV3")]
    c = CorretoraFalsa(posicoes=pos)
    rel = X.rodar(c, APIFalsa(), cfg, HOJE)
    assert not c.compras and any("posições abertas" in r for r in rel.recusas)


def test_gap_grande_e_recusado(cfg):
    c = CorretoraFalsa(ask={"ITUB4": 40.0})                       # +14% sobre o preço de referência
    rel = X.rodar(c, APIFalsa(), cfg, HOJE)
    assert not c.compras and any("longe demais" in r for r in rel.recusas)


def test_algo_trading_desligado(cfg):
    c = CorretoraFalsa(pode_operar=False)
    rel = X.rodar(c, APIFalsa(), cfg, HOJE)
    assert not c.compras and any("Algo Trading" in e for e in rel.erros)


def test_simulacao_nao_envia(cfg):
    c = CorretoraFalsa()
    rel = X.rodar(c, APIFalsa(), cfg, HOJE, simular=True)
    assert not c.compras and "compraria" in rel.compras[0] and "SIMULAÇÃO" in rel.texto(True)


def test_posicao_sem_stop_vira_alerta(cfg):
    sem_stop = Posicao("VALE3", 3, 60.0, 62.0, None, None, datetime(2026, 12, 17, 10, 5))
    rel = X.rodar(CorretoraFalsa(posicoes=[sem_stop]), APIFalsa(compras=[]), cfg, HOJE)
    assert any("SEM stop" in e for e in rel.erros)



def test_nao_compra_acao_que_ja_esta_na_carteira(cfg):
    ja = Posicao("ITUB4", 5, 35.0, 35.0, 33.0, 38.0, datetime(2026, 12, 17, 10, 5))
    c = CorretoraFalsa(posicoes=[ja])
    rel = X.rodar(c, APIFalsa(), cfg, HOJE)
    assert not c.compras and any("já está na carteira" in r for r in rel.recusas)


def test_rodar_duas_vezes_no_mesmo_dia_nao_repete_compras(cfg):
    c = CorretoraFalsa()
    X.rodar(c, APIFalsa(), cfg, HOJE)
    c._pos = []                                     # mesmo se a posição sumir (ex.: stop), não recompra hoje
    rel = X.rodar(c, APIFalsa(), cfg, HOJE)
    assert len(c.compras) == 1 and any("já foram feitas" in l for l in rel.linhas)


def test_plano_velho_cancela_compras(cfg):
    c = CorretoraFalsa()
    rel = X.rodar(c, APIFalsa(data_decisao="2026-12-14"), cfg, HOJE)
    assert not c.compras and any("plano velho" in e for e in rel.erros)
    assert X.plano_valido({"data_decisao": "2026-12-18"}, HOJE) is None        # sexta -> segunda


def test_sem_servidor_ainda_vende_por_prazo(cfg):
    velha = Posicao("VALE3", 3, 60.0, 62.0, 57.0, 66.0, datetime(2026, 12, 3, 10, 5))
    c = CorretoraFalsa(posicoes=[velha])
    X.rodar(c, APIFalsa(falha=True), cfg, HOJE)
    assert c.zeradas == ["VALE3"] and not c.compras


def test_alerta_de_posicao_sem_stop_vira_erro(cfg):
    class SemStop(CorretoraFalsa):
        def comprar(self, ativo, qtd, stop, alvo, comentario):
            return Execucao(False, "falhou", alerta="ITUB4F ESTÁ SEM STOP")
    rel = X.rodar(SemStop(), APIFalsa(), cfg, HOJE)
    assert any("🚨" in e and "SEM STOP" in e for e in rel.erros)


def test_erro_inesperado_num_ativo_nao_para_os_outros(cfg):
    class Quebra(CorretoraFalsa):
        def cotacao(self, ativo):
            if ativo == "BBAS3":
                raise RuntimeError("bug")
            return super().cotacao(ativo)
    compras = [{"ativo": "BBAS3", "preco_ref": 25.0, "stop_ref": 24.0, "alvo_ref": 26.5, "prob": .4},
               {"ativo": "ITUB4", "preco_ref": 35.0, "stop_ref": 33.0, "alvo_ref": 38.0, "prob": .4}]
    c = Quebra()
    rel = X.rodar(c, APIFalsa(compras=compras), cfg, HOJE)
    assert [x[0] for x in c.compras] == ["ITUB4"] and any("RuntimeError" in e for e in rel.erros)


def test_main_avisa_mesmo_com_erro_inesperado(monkeypatch):
    enviados = []
    monkeypatch.setattr(X, "rodar", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(X.avisos, "enviar", lambda t: enviados.append(t))
    monkeypatch.setattr(X, "CerebroAPI", lambda: (_ for _ in ()).throw(ErroAPI("sem api")))
    import executor.corretoras.mt5 as M
    monkeypatch.setattr(M, "MT5", lambda: CorretoraFalsa())
    assert X.main([]) == 1 and "PAROU" in enviados[0]


def test_negocios_vao_com_a_conta(cfg):
    c, api = CorretoraFalsa(), APIFalsa()
    c.negocios = lambda desde=None: [{"ticket": 1, "ativo": "ITUB4"}]
    X.rodar(c, api, cfg, HOJE)
    assert api.negocios_enviados[0]["conta"] == "Rico-DEMO" and api.negocios_enviados[0]["demo"] is True


def test_erro_ao_ler_negocios_nao_derruba_o_executor(cfg):
    def quebra(desde=None):
        raise ValueError("negócio estranho")
    c2, api2 = CorretoraFalsa(), APIFalsa()
    c2.negocios = quebra
    rel = X.rodar(c2, api2, cfg, HOJE)
    assert len(c2.compras) == 1                        # a compra (com stop) aconteceu normalmente
    assert any("negócios" in e and "ValueError" in e for e in rel.erros)


def test_main_avisa_mesmo_com_saida_cp1252(monkeypatch):
    """Pela tarefa agendada a saída é um arquivo em cp1252 (sem emojis): o aviso
    no Telegram tem de sair mesmo assim."""
    import io
    import sys
    enviados = []
    falso = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", falso)
    monkeypatch.setattr(X, "rodar", lambda *a, **k: X.Relatorio(linhas=["🤖 teste"]))
    monkeypatch.setattr(X.avisos, "enviar", lambda t: enviados.append(t))
    monkeypatch.setattr(X, "CerebroAPI", lambda: (_ for _ in ()).throw(ErroAPI("sem api")))
    import executor.corretoras.mt5 as M
    monkeypatch.setattr(M, "MT5", lambda: CorretoraFalsa())
    X.main([])
    assert enviados and "teste" in enviados[0]


def test_algo_trading_desligado_nao_gasta_o_dia(cfg):
    """Sem 'Algo Trading' o dia não é marcado: ligando o botão, a próxima execução compra."""
    rel = X.rodar(CorretoraFalsa(pode_operar=False), APIFalsa(), cfg, HOJE)
    assert any("adiadas" in l for l in rel.linhas) and not X._marca(HOJE).exists()
    c = CorretoraFalsa()
    X.rodar(c, APIFalsa(), cfg, HOJE)
    assert [x[0] for x in c.compras] == ["ITUB4"] and X._marca(HOJE).exists()


def test_compra_que_falha_nao_marca_o_dia(cfg):
    class SemCotacao(CorretoraFalsa):
        def cotacao(self, ativo):
            raise ErroCorretora(f"sem cotação de {ativo} agora (mercado fechado?)")
    rel = X.rodar(SemCotacao(), APIFalsa(), cfg, HOJE)
    assert rel.erros and not X._marca(HOJE).exists()
    c = CorretoraFalsa()
    X.rodar(c, APIFalsa(), cfg, HOJE)
    assert len(c.compras) == 1
