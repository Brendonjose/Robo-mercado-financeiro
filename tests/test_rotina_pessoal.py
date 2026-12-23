"""Rotina diária: foto do patrimônio (a dívida total é injetada; nunca a internet)."""

import pytest

from cerebro import rotina_pessoal
from cerebro.financas import banco as fin
from cerebro.investimentos import banco, cotacoes, evolucao, historico
from comum import config, pessoal_db

ENVIAR = rotina_pessoal.avisos.enviar


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "p.db")
    monkeypatch.setattr(config, "RAIZ", tmp_path)            # a rotina lê o .env: aqui, só o do teste
    monkeypatch.setattr(rotina_pessoal.avisos, "enviar", lambda texto: pytest.fail("aviso fora de hora: " + texto))
    c = pessoal_db.conectar()
    banco.criar_tabelas(c)
    fin.criar_tabelas(c)
    yield c
    c.close()


def _divida(con):
    return {"parcelas": 30000, "cartoes": 5000, "total": 35000}


def _cenario(con):
    c1 = fin.salvar_conta(con, "Minha corrente", "corrente", 100000)
    fin.salvar_conta(con, "Minha corretora", "carteira", 20000)
    cartao = fin.salvar_conta(con, "Meu cartão", "cartao", 7777)
    antiga = fin.salvar_conta(con, "Conta antiga", "corrente", 8888)
    fin.salvar_conta(con, "Conta antiga", "corrente", 8888, conta_id=antiga, ativa=False)
    fin.lancar(con, "2026-03-02", "mercado", 1000, "despesa", c1)
    fin.lancar(con, "2026-03-02", "compra no cartão", 500, "despesa", cartao)
    banco.registrar_operacao(con, "2026-03-02", "ITSA4", "compra", 10, 1000)
    cotacoes.definir_manual(con, "ITSA4", 1200, "2026-03-02")


def _fotos(con):
    return [tuple(r) for r in con.execute(
        "SELECT data, contas, parcelas, cartoes, investido FROM pat_diario ORDER BY data")]


def test_foto_grava_partes_e_nao_duplica(con):
    _cenario(con)
    rotina_pessoal.foto(con, "2026-03-02", _divida)
    assert _fotos(con) == [("2026-03-02", 119000, 30000, 5000, 12000)]
    cotacoes.definir_manual(con, "ITSA4", 1300, "2026-03-02")
    rotina_pessoal.foto(con, "2026-03-02", _divida)
    assert _fotos(con) == [("2026-03-02", 119000, 30000, 5000, 13000)]
    assert con.execute("SELECT criado_em FROM pat_diario").fetchone()[0]


def test_rotina_sem_internet_grava_foto(con, monkeypatch):
    _cenario(con)

    def sem_rede(*a, **k):
        raise ConnectionError("sem internet")
    monkeypatch.setattr(cotacoes, "buscar_yahoo", sem_rede)
    monkeypatch.setattr(historico, "buscar_yahoo", sem_rede)
    monkeypatch.setattr(rotina_pessoal, "configurar_logs", lambda *a: None)
    assert rotina_pessoal.main(_divida) == 0
    assert _fotos(con) == [(banco.agora()[:10], 119000, 30000, 5000, 12000)]


def test_rotina_sai_com_erro_se_a_foto_falha(con, monkeypatch):
    monkeypatch.setattr(cotacoes, "buscar_yahoo", lambda t: {})
    monkeypatch.setattr(rotina_pessoal, "configurar_logs", lambda *a: None)

    avisos = []
    monkeypatch.setattr(rotina_pessoal.avisos, "enviar", avisos.append)

    def quebrada(con):
        raise RuntimeError("banco quebrado")
    assert rotina_pessoal.main(quebrada) == 1
    assert len(avisos) == 1 and "dívidas" in avisos[0]


# ---------------------------------------------------------------- valores que não cabem
def _divida_enorme(con, nome):
    """Linha gravada antes de existir o limite de valor."""
    con.execute("INSERT INTO fin_dividas (descricao, data_inicio, valor_parcela, qtd_parcelas) VALUES (?, '2026-01-01', ?, 1)",
                (nome, 2**63 - 1))
    con.commit()


def _sem_rede(monkeypatch):
    avisos = []
    monkeypatch.setattr(cotacoes, "atualizar_cotacoes", lambda con: "ok")
    monkeypatch.setattr(historico, "atualizar", lambda con: "ok")
    monkeypatch.setattr(rotina_pessoal, "configurar_logs", lambda *a: None)
    monkeypatch.setattr(rotina_pessoal.avisos, "enviar", avisos.append)
    return avisos


def test_dividas_enormes_nao_derrubam_a_foto(con, monkeypatch):
    _cenario(con)
    for nome in ("Dívida A", "Dívida B"):
        _divida_enorme(con, nome)
    avisos = _sem_rede(monkeypatch)
    assert rotina_pessoal.main() == 1                                          # gravou o que deu e avisou
    assert [f[1] for f in _fotos(con)] == [119000] and _fotos(con)[0][4] == 12000
    assert len(avisos) == 1 and "parcelas das dívidas" in avisos[0] and "A pagar" in avisos[0]
    hoje = banco.agora()[:10]
    (p,) = evolucao.total(con, hoje, hoje)
    assert p["total"] == 131000 and p["dividas"] is None and p["liquido"] is None     # nunca um número errado
    assert evolucao.total(con, hoje, hoje, serie="liquido") == []

    con.execute("DELETE FROM fin_dividas")                                     # corrigiu: a próxima foto fica inteira
    con.commit()
    avisos.clear()
    assert rotina_pessoal.main() == 0 and not avisos
    (p,) = evolucao.total(con, hoje, hoje, serie="liquido")
    assert p["dividas"] == 0 and p["liquido"] == 131000


def test_saldo_enorme_nao_vira_numero_errado(con, monkeypatch):
    c = fin.salvar_conta(con, "Conta A", "corrente", 1000)
    con.execute("INSERT INTO fin_lancamentos (data, valor, tipo, conta_id) VALUES ('2026-01-01', ?, 'receita', ?)", (2**63 - 1, c))
    con.commit()
    avisos = _sem_rede(monkeypatch)
    assert rotina_pessoal.main() == 1 and "saldo das contas" in avisos[0]
    hoje = banco.agora()[:10]
    assert evolucao.total(con, hoje, hoje) == []


def test_por_mes_usa_o_ultimo_dia_completo(con):
    rotina_pessoal.foto(con, "2026-03-02", _divida)
    rotina_pessoal.foto(con, "2026-03-03", lambda con: {"parcelas": 2**70, "cartoes": 0, "total": 2**70})
    assert [p["data"] for p in evolucao.total(con, None, None, "mes", serie="liquido")] == ["2026-03-02"]
    assert [p["data"] for p in evolucao.total(con, None, None, "mes", serie="total")] == ["2026-03-03"]


def test_um_valor_absurdo_sozinho_tambem_falta(con, monkeypatch):
    """A soma do banco para em 2**63 - 1: uma conta só chega exatamente nesse número, que caberia na foto."""
    con.execute("DELETE FROM fin_contas")
    c = fin.salvar_conta(con, "Conta A", "corrente", 0)
    fin.salvar_conta(con, "Conta B", "corrente", 5000)
    con.execute("INSERT INTO fin_lancamentos (data, valor, tipo, conta_id) VALUES ('2026-01-01', ?, 'receita', ?)", (2**63 - 1, c))
    con.commit()
    avisos = _sem_rede(monkeypatch)
    for ativa_b in (1, 0):                                  # com outra conta ao lado e com uma conta só
        con.execute("UPDATE fin_contas SET ativa = ? WHERE nome = 'Conta B'", (ativa_b,))
        con.commit()
        avisos.clear()
        assert rotina_pessoal.main(_divida) == 1 and "saldo das contas" in avisos[0]
        assert [f[1] for f in _fotos(con)] == [0]
        assert [r[0] for r in con.execute("SELECT parte FROM pat_diario_faltou")] == ["contas"]


def test_divida_absurda_sozinha_tambem_falta(con, monkeypatch):
    _divida_enorme(con, "Dívida A")
    avisos = _sem_rede(monkeypatch)
    assert rotina_pessoal.main() == 1 and "parcelas das dívidas" in avisos[0]


def test_foto_incompleta_nao_troca_a_parte_ja_guardada_no_dia(con):
    _cenario(con)
    rotina_pessoal.foto(con, "2026-03-02", _divida)
    cotacoes.definir_manual(con, "ITSA4", 1300, "2026-03-02")

    def quebrada(con):
        raise RuntimeError("banco quebrado")
    assert set(rotina_pessoal.foto(con, "2026-03-02", quebrada)) == {"parcelas", "cartoes"}     # avisa mesmo assim
    assert _fotos(con) == [("2026-03-02", 119000, 30000, 5000, 13000)]
    assert con.execute("SELECT COUNT(*) FROM pat_diario_faltou").fetchone()[0] == 0
    # a que já faltava continua faltando, e a do dia seguinte não herda nada
    for _ in range(2):
        rotina_pessoal.foto(con, "2026-03-03", quebrada)
        assert _fotos(con)[1] == ("2026-03-03", 119000, 0, 0, 13000)
        assert con.execute("SELECT COUNT(*) FROM pat_diario_faltou WHERE data = '2026-03-03'").fetchone()[0] == 2


def test_aviso_usa_as_credenciais_do_env(con, monkeypatch, tmp_path):
    """Quem agenda a rotina não passa variáveis: ela mesma lê o .env, como as outras rotinas."""
    from comum import avisos
    for nome in ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.setenv(nome, "")                        # o monkeypatch devolve o que havia
        monkeypatch.delenv(nome)
    (tmp_path / ".env").write_text("TELEGRAM_TOKEN=123:inventado\nTELEGRAM_CHAT_ID=42\n", encoding="utf-8")
    assert config.RAIZ == tmp_path                          # nunca o .env de verdade
    _sem_rede(monkeypatch)
    monkeypatch.setattr(rotina_pessoal.avisos, "enviar", ENVIAR)
    pedidos = []

    class Resposta:
        def raise_for_status(self):
            pass
    monkeypatch.setattr(avisos.requests, "post", lambda url, **k: pedidos.append((url, k["data"])) or Resposta())
    _divida_enorme(con, "Dívida A")
    assert rotina_pessoal.main() == 1
    ((url, dados),) = pedidos
    assert url == "https://api.telegram.org/bot123:inventado/sendMessage" and dados["chat_id"] == "42"
    assert "parcelas das dívidas" in dados["text"]
