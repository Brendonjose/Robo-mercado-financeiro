"""Um servidor de mentira para simular o mês do robô de longo prazo: relógio, bolsa, CVM, Yahoo, IA e Telegram inventados.

O que roda é o programa de verdade: `main()` de cada agendamento, na hora do timer, e os tratadores do bot. Só a
internet e o relógio são falsos.
"""

import asyncio
import copy
import io
import json
import sys
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace as NS

import pandas as pd
import pytest
import yaml

from cerebro import rotina_pessoal
from cerebro.coleta import atualizar as coleta, cotahist, cvm
from cerebro.investimentos import banco as inv, cotacoes, historico
from cerebro.longo_prazo import ciclo, ia, mercado, rotina
from cerebro.relatorios import longo_prazo_pdf  # noqa: F401  (o relógio falso precisa achar os módulos já abertos)
from cerebro.telegram import bot
from comum import avisos, pessoal_db
from comum.calendario import tem_pregao
from comum.estado import FUSO, EstadoRobo
from tests.test_cvm import COLUNAS_CAPITAL, COLUNAS_CONTA, PERIODO, PL, conta
from tests.test_ia import PDF, resposta

CHAT = 42
ACOES = 1e9                                     # quantidade de ações de cada empresa
PRIMEIRO_PREGAO = date(2026, 8, 3)
LINK = "https://www.rad.cvm.gov.br/ENET/frmDownloadDocumento.aspx?numProtocolo={}"

# código: (cnpj, nome, setor, preço, por ação: lucro do ano, patrimônio, dividendo do ano)
EMPRESAS = {
    "ENER3": ("01", "LUZ INVENTADA S.A.", "Energia Elétrica", 30, 4.0, 20, 2.4),
    "BANC4": ("02", "BANCO INVENTADO S.A.", "Bancos", 20, 3.0, 15, 1.6),
    "SANE3": ("03", "AGUA INVENTADA S.A.", "Saneamento, Serv. Água e Gás", 18, 2.0, 12, 1.44),
    "PAPE3": ("04", "PAPEL INVENTADO S.A.", "Papel e Celulose", 40, 5.0, 28, 2.9),
    "INDU3": ("05", "MAQUINA INVENTADA S.A.", "Máquinas, Equipamentos, Veículos e Peças", 25, 3.2, 16, 1.9),
    "VARE3": ("06", "LOJA INVENTADA S.A.", "Comércio (Atacado e Varejo)", 10, 0.5, 8, 0.3),
}
# código: (cnpj, nome, preço, rendimento por mês, valor patrimonial da cota)
FUNDOS = {"FUNA11": ("11", "FUNDO INVENTADO A", 95, 0.90, 100), "FUNB11": ("12", "FUNDO INVENTADO B", 100, 0.85, 105)}
# só esta já fechou o ano de 2026: o balanço anual das outras sai em fevereiro e março
ANO_FECHADO_EM_JUNHO = ("99", "", "", 0, 1.0, 5, 0)


def isin(ticker: str) -> str:
    return f"BR{ticker[:4]}{'CTF' if ticker in FUNDOS else 'ACN'}OR1"


# ---------- relógio ----------

class _Tipo(type):
    """O tipo falso reconhece as datas de verdade no isinstance."""
    def __instancecheck__(cls, valor):
        return isinstance(valor, cls.__mro__[1])


class Relogio:
    def __init__(self, monkeypatch, agora: str):
        self.agora = datetime.fromisoformat(agora).replace(tzinfo=FUSO)
        relogio = self

        class Data(date, metaclass=_Tipo):
            @classmethod
            def today(cls):
                return relogio.agora.date()

        class DataHora(datetime, metaclass=_Tipo):
            @classmethod
            def now(cls, tz=None):
                return relogio.agora.astimezone(tz) if tz else relogio.agora.replace(tzinfo=None)
        for nome, modulo in list(sys.modules.items()):
            if nome.startswith(("cerebro.", "comum.")):
                for atributo, verdadeiro, falso in (("date", date, Data), ("datetime", datetime, DataHora)):
                    if getattr(modulo, atributo, None) is verdadeiro:
                        monkeypatch.setattr(modulo, atributo, falso)


# ---------- o mundo lá fora ----------

class Mundo:
    """O que a internet responde em cada dia. `fora`: fontes fora do ar (cvm, fatos, yahoo, b3)."""

    def __init__(self, relogio: Relogio):
        self.relogio, self.fora = relogio, set()
        self.vezes: dict[str, tuple[str, float]] = {}       # papel: (desde quando, preço vezes quanto)
        self.recuperacao: dict[str, str] = {}               # papel: dia em que a CVM passa a dizer
        self.fatos: list[tuple[str, str, str]] = []         # (dia, papel, assunto)
        self.pedidos_ia: list[dict] = []

    @property
    def hoje(self) -> str:
        return self.relogio.agora.date().isoformat()

    def _conferir(self, fonte: str) -> None:
        if fonte in self.fora:
            raise ConnectionError("fora do ar")

    def preco(self, ticker: str, dia: str) -> float:
        base = EMPRESAS[ticker][3] if ticker in EMPRESAS else FUNDOS[ticker][2]
        desde, vezes = self.vezes.get(ticker, ("9999", 1))
        return float(base * (vezes if dia >= desde else 1))

    # ---- B3

    def baixar_dia(self, dia: date, fiis: bool = False) -> pd.DataFrame | None:
        self._conferir("b3")
        if not tem_pregao(dia) or datetime.combine(dia, time(20), FUSO) > self.relogio.agora:
            return None
        return pregoes(self, [dia], FUNDOS if fiis else EMPRESAS)

    # ---- Yahoo

    def historico(self, ticker: str, desde: str) -> dict:
        self._conferir("yahoo")
        dias = [d.date().isoformat() for d in pd.bdate_range(desde, self.hoje)]
        if ticker in FUNDOS:
            pagos = [(f"{a}-{m:02d}-11", FUNDOS[ticker][3]) for a in range(2020, 2028) for m in range(1, 13)]
        else:
            pagos = [(f"{a}-{d}", EMPRESAS[ticker][6] / 2) for a in range(2020, 2028) for d in ("05-15", "11-16")]
        return {"precos": [(d, self.preco(ticker, d)) for d in dias], "desdobramentos": [],
                "dividendos": [(d, v) for d, v in pagos if desde <= d <= self.hoje]}

    def cotacoes(self, tickers: list[str]) -> dict:
        return {} if "yahoo" in self.fora else {t: (self.hoje, self.preco(t, self.hoje)) for t in tickers}

    # ---- CVM

    def marca(self, url: str) -> str | None:
        arquivos = self._arquivos(url)
        return None if arquivos is None else str(hash(json.dumps(arquivos)))

    def baixar(self, url: str) -> bytes | None:
        arquivos, saida = self._arquivos(url), io.BytesIO()
        if arquivos is None:
            return None
        with zipfile.ZipFile(saida, "w") as z:
            for nome, linhas in arquivos.items():
                z.writestr(nome, "\r\n".join(linhas).encode("latin-1"))
        return saida.getvalue()

    def _arquivos(self, url: str) -> dict[str, list[str]] | None:
        self._conferir("cvm")
        nome = url.rsplit("/", 1)[1].removesuffix(".zip")
        tipo, ano = nome[:3], int(nome[-4:])
        if tipo == "ipe":
            self._conferir("fatos")
        if ano > int(self.hoje[:4]) or (ano == 2027 and tipo != "ipe"):
            return None                         # em janeiro, só a lista de fatos do ano novo já existe
        return {"dfp": self._balancos, "itr": self._balancos, "fca": self._cadastro, "ipe": self._lista_de_fatos,
                "inf": self._informes}[tipo](tipo, ano)

    def _balancos(self, tipo: str, ano: int) -> dict[str, list[str]]:
        partes: dict[str, list[str]] = {d: [] for d in ("DRE", "BPP", "BPA", "DVA")}
        capital, mes, parte = [], *(("12-31", 1.0) if tipo == "dfp" else ("09-30", 0.75))
        crescimento, empresas = 1 + 0.04 * (ano - 2025), EMPRESAS.values()
        if (tipo, ano) == ("dfp", 2026):
            mes, empresas = "06-30", [ANO_FECHADO_EM_JUNHO]
        for cnpj, _, _, _, lucro, patrimonio, _ in empresas:
            datas = dict(ini="2025-07-01" if mes == "06-30" else f"{ano}-01-01", fim=f"{ano}-{mes}", cnpj=cnpj)
            v = lucro * ACOES * crescimento * parte
            partes["DRE"] += [conta("3.01", "Receita de Venda de Bens e/ou Serviços", 5 * v, **datas),
                              conta("3.05", "Resultado Antes do Resultado Financeiro e dos Tributos", 1.5 * v, **datas),
                              conta("3.11", PERIODO, v, **datas)]
            partes["DVA"].append(conta("7.04.01", "Depreciação, Amortização e Exaustão", -0.2 * v, **datas))
            partes["BPP"] += [conta("2.03", PL, patrimonio * ACOES, **datas),
                              conta("2.01.04", "Empréstimos e Financiamentos", lucro * ACOES, **datas),
                              conta("2.02.01", "Empréstimos e Financiamentos", lucro * ACOES, **datas)]
            partes["BPA"] += [conta("1.01.01", "Caixa e Equivalentes de Caixa", 0.3 * lucro * ACOES, **datas),
                              conta("1.01.02", "Aplicações Financeiras", 0.2 * lucro * ACOES, **datas)]
            capital.append(f"{cnpj};{ano}-{mes};1;INVENTADA;{ACOES:.0f};0")
        arquivos = {f"{tipo}_cia_aberta_composicao_capital_{ano}.csv": [COLUNAS_CAPITAL, *capital]}
        for d, linhas in partes.items():
            arquivos[f"{tipo}_cia_aberta_{d}_con_{ano}.csv"] = [COLUNAS_CONTA, *linhas]
            arquivos[f"{tipo}_cia_aberta_{d}_ind_{ano}.csv"] = [COLUNAS_CONTA]
        return arquivos

    def _cadastro(self, tipo: str, ano: int) -> dict[str, list[str]]:
        geral, papeis = [], []
        for ticker, (cnpj, nome, setor, *_) in EMPRESAS.items():
            mal = ano == 2026 and self.recuperacao.get(ticker, "9999") <= self.hoje
            situacao = "Em Recuperação Judicial ou Equivalente" if mal else "Fase Operacional"
            geral.append(f"{cnpj};{ano}-01-01;{2 if mal else 1};{nome};{setor};{situacao}")
            especie = "Ordinárias" if ticker.endswith("3") else "Preferenciais"
            papeis.append(f"{cnpj};{ano}-01-01;1;Ações {especie};{ticker};;")
        return {f"fca_cia_aberta_geral_{ano}.csv": [
                    "CNPJ_Companhia;Data_Referencia;Versao;Nome_Empresarial;Setor_Atividade;Situacao_Emissor", *geral],
                f"fca_cia_aberta_valor_mobiliario_{ano}.csv": [
                    "CNPJ_Companhia;Data_Referencia;Versao;Valor_Mobiliario;Codigo_Negociacao;Composicao_BDR_Unit;"
                    "Data_Fim_Negociacao", *papeis]}

    def _informes(self, tipo: str, ano: int) -> dict[str, list[str]]:
        geral, valores = [], []
        for ticker, (cnpj, nome, _, _, vp) in FUNDOS.items():
            geral.append(f"{cnpj};{ano}-11-01;1;{nome};{isin(ticker)};Logística")
            valores.append(f"{cnpj};{ano}-11-01;1;1000;{vp}")
        return {f"inf_mensal_fii_geral_{ano}.csv": [
                    "CNPJ_Fundo_Classe;Data_Referencia;Versao;Nome_Fundo_Classe;Codigo_ISIN;Segmento_Atuacao", *geral],
                f"inf_mensal_fii_complemento_{ano}.csv": [
                    "CNPJ_Fundo_Classe;Data_Referencia;Versao;Cotas_Emitidas;Valor_Patrimonial_Cotas", *valores]}

    def _lista_de_fatos(self, tipo: str, ano: int) -> dict[str, list[str]]:
        antigo = [(f"{ano}-01-02", "VARE3", "Assunto antigo")]
        linhas = [f"{EMPRESAS[t][0]};Fato Relevante;{assunto};{dia};{dia}-{t};{LINK.format(dia.replace('-', ''))}"
                  for dia, t, assunto in antigo + self.fatos if dia <= self.hoje and dia[:4] == str(ano)]
        return {f"ipe_cia_aberta_{ano}.csv": [
            "CNPJ_Companhia;Categoria;Assunto;Data_Entrega;Protocolo_Entrega;Link_Download", *linhas]}

    # ---- IA

    def create(self, **pedido):
        self.pedidos_ia.append(pedido)
        campos = pedido["output_config"]["format"]["schema"]["properties"]
        if "peso" in campos:
            return resposta({"resumo": "A empresa publicou um comunicado. Leia o documento.", "peso": "neutro"})
        if "texto" in campos:
            return resposta({"texto": "A carteira tem poucos papéis. Os próximos aportes ajudam a equilibrar."})
        return resposta({"empresa": "É uma empresa inventada.", "pontos_fortes": ["Paga dividendos com frequência."],
                         "riscos": ["O lucro pode cair."], "selo": "Os números vieram das regras."})


def pregoes(mundo: Mundo, dias: list[date], papeis) -> pd.DataFrame:
    fii = papeis is FUNDOS
    return pd.DataFrame([{"data": pd.Timestamp(d.isoformat()), "ticker": t, "nome": t, "especi": "CI" if fii else "ON",
                          "isin": isin(t), "fechamento": mundo.preco(t, d.isoformat()), "volume": 5e7}
                         for d in dias for t in papeis]).reindex(columns=cotahist.COLUNAS)


# ---------- Telegram ----------

@dataclass(frozen=True)
class Mensagem:
    quando: datetime
    do_robo: bool                               # False = resposta a um toque, texto ou comando
    texto: str
    botoes: list[tuple[str, str]] = field(default_factory=list)
    arquivo: str | None = None

    @property
    def primeira_linha(self) -> str:
        return self.texto.split("\n")[0]


class Telegram:
    """Recebe o que o robô manda, com as regras do Telegram, e deixa o dono tocar, digitar e mandar comandos."""

    def __init__(self, relogio: Relogio, app):
        self.relogio, self.app, self.mensagens = relogio, app, []

    def _guardar(self, do_robo: bool, texto: str, linhas, arquivo: str | None = None) -> None:
        botoes = [b for linha in linhas or [] for b in linha]
        assert 0 < len(texto) <= (1024 if arquivo else 4096) and len(botoes) <= 100
        assert all(nome and 0 < len(dado.encode()) <= 64 for nome, dado in botoes)
        self.mensagens.append(Mensagem(self.relogio.agora, do_robo, texto, botoes, arquivo))

    def post(self, url, data=None, files=None, timeout=None):
        """No lugar de requests.post, dentro de comum.avisos."""
        assert url.startswith("https://api.telegram.org/bot123:teste/") and data["chat_id"] == str(CHAT)
        if files:
            nome, arquivo = files["document"]
            assert arquivo.read(5) == b"%PDF-"
            self._guardar(True, data["caption"], None, nome)
        else:
            teclado = json.loads(data["reply_markup"])["inline_keyboard"] if "reply_markup" in data else []
            self._guardar(True, data["text"], [[(b["text"], b["callback_data"]) for b in linha] for linha in teclado])
        return NS(raise_for_status=lambda: None)

    # ---- o dono

    def _entregar(self, tratador, *, texto=None, dado=None, palavras=()) -> Mensagem | None:
        antes = len(self.mensagens)

        async def responder(texto, reply_markup=None, **_):
            linhas = reply_markup.inline_keyboard if reply_markup else []
            self._guardar(False, texto, [[(b.text, b.callback_data) for b in linha] for linha in linhas])

        async def confirmar(*_):
            pass

        async def send_message(chat_id, text, reply_markup=None):
            assert chat_id == CHAT
            await responder(text, reply_markup)
        chat = NS(id=CHAT)
        update = NS(effective_chat=chat, message=NS(text=texto, reply_text=responder) if texto else None,
                    callback_query=NS(data=dado, answer=confirmar) if dado else None)
        asyncio.run(tratador(update, NS(args=list(palavras), bot=NS(send_message=send_message))))
        assert len(self.mensagens) <= antes + 1
        return self.mensagens[-1] if len(self.mensagens) > antes else None

    def _tratadores(self):
        return [h for grupo in self.app.handlers.values() for h in grupo]

    def comando(self, texto: str) -> Mensagem:
        nome, *palavras = texto.removeprefix("/").split()
        return self._entregar(next(h.callback for h in self._tratadores() if nome in getattr(h, "commands", ())),
                              texto=texto, palavras=palavras)

    def tocar(self, mensagem: Mensagem, trecho: str) -> Mensagem:
        """`trecho`: parte do nome do botão, ou o fim do código dele (os 3 botões de cada papel têm nome repetido)."""
        dado = next(d for nome, d in mensagem.botoes if trecho.lower() in nome.lower() or d.endswith(trecho))
        return self._entregar(next(h.callback for h in self._tratadores() if type(h).__name__ == "CallbackQueryHandler"),
                              dado=dado)

    def digitar(self, texto: str) -> Mensagem | None:
        return self._entregar(next(h.callback for h in self._tratadores() if type(h).__name__ == "MessageHandler"),
                              texto=texto)

    # ---- para conferir

    def do_robo(self, trecho: str = "") -> list[Mensagem]:
        return [m for m in self.mensagens if m.do_robo and trecho in m.texto]

    def avisos(self) -> dict[int, str]:
        """{dia do mês: aviso da noite}. Falha se um dia teve mais de um."""
        achados = self.do_robo("📌 Longo prazo: novidades")
        por_dia = Counter(m.quando.date() for m in achados)
        assert not [d for d, n in por_dia.items() if n > 1]
        return {m.quando.day: m.texto for m in achados}

    def por_dia(self) -> dict[str, tuple[int, int]]:
        """{dia: (mandadas pelo robô, respostas ao dono)}."""
        dias = dict.fromkeys(m.quando.date().isoformat() for m in self.mensagens)
        return {d: tuple(sum(m.quando.date().isoformat() == d and m.do_robo is quem for m in self.mensagens)
                         for quem in (True, False)) for d in dias}


# ---------- o servidor ----------

def _yaml_lido_uma_vez(monkeypatch) -> None:
    """O mês lê os mesmos arquivos de config/ centenas de vezes; ler o YAML é metade do tempo da simulação."""
    ler, lidos = yaml.safe_load, {}

    def safe_load(fonte):
        texto = fonte if isinstance(fonte, str) else fonte.read()
        if texto not in lidos:
            lidos[texto] = ler(texto)
        return copy.deepcopy(lidos[texto])
    monkeypatch.setattr(yaml, "safe_load", safe_load)


class Servidor:
    """Roda cada agendamento na hora dele, como os arquivos .timer da pasta deploy."""

    def __init__(self, relogio: Relogio, mundo: Mundo, telegram: Telegram):
        self.relogio, self.mundo, self.telegram = relogio, mundo, telegram
        self.pode_falhar = False                # o teste estragou alguma coisa de propósito

    def _coletar(self) -> None:
        """A coleta das 21h30, só na parte que o longo prazo usa: preços das ações e dos FIIs."""
        dia = cotahist.ultima_data(cotahist.PASTA_PRECOS)
        try:
            while (dia := dia + timedelta(days=1)) <= self.relogio.agora.date():
                if (df := cotahist.baixar_dia(dia)) is not None:
                    cotahist.acrescentar(df, cotahist.PASTA_PRECOS)
        except ConnectionError:
            pass
        coleta.coletar_fiis()

    def _agenda(self, dia: date) -> list[tuple[time, object]]:
        semana = dia.weekday()
        tarefas = [(time(h), ciclo.main) for h in range(9, 21)] if semana < 5 else []
        tarefas += [(time(20, 1), rotina_pessoal.main)]
        tarefas += [(time(21, 30), self._coletar)] if semana < 6 else []
        return tarefas + ([(time(22, 15), rotina.main)] if semana < 5 else [])

    def rodar(self, de: str, ate: str, acoes: dict | None = None, desligado: tuple[str, str] | None = None) -> None:
        """De um dia a outro, inclusive. `acoes`: {"2027-01-08T10:30": função}. `desligado`: de quando a quando."""
        dia, tarefas = date.fromisoformat(de), []
        while dia <= date.fromisoformat(ate):
            tarefas += [(datetime.combine(dia, h, FUSO), t) for h, t in self._agenda(dia)]
            dia += timedelta(days=1)
        if desligado:
            sai, volta = (datetime.fromisoformat(d).replace(tzinfo=FUSO) for d in desligado)
            tarefas = [(q, t) for q, t in tarefas if not sai <= q < volta]
            # Persistent=true na coleta e na rotina: rodam assim que o servidor liga
            tarefas += [(volta, self._coletar), (volta + timedelta(minutes=1), rotina.main)]
        acoes = [(datetime.fromisoformat(q).replace(tzinfo=FUSO), a) for q, a in (acoes or {}).items()]
        for quando, tarefa in sorted(tarefas + acoes, key=lambda x: x[0]):
            self.relogio.agora = quando
            saiu = tarefa()
            assert self.pode_falhar or not saiu or not isinstance(saiu, int), f"{quando}: {tarefa} devolveu {saiu}"

    def pessoal(self, ler):
        con = pessoal_db.conectar()
        try:
            return ler(con)
        finally:
            con.close()

    def mercado(self, ler):
        con = mercado.conectar()
        try:
            return ler(con)
        finally:
            con.close()


def _carteira(con) -> None:
    """R$ 10 mil: INDU3, FUNB11 e um título público."""
    inv.criar_tabelas(con)
    for ticker, tipo, cotas, preco in (("INDU3", "Ações", 40, 2500), ("FUNB11", "FII", 15, 10000),
                                       ("Tesouro IPCA 2035", "Renda fixa", 1, 750000)):
        inv.registrar_operacao(con, "2025-06-02", ticker, "compra", cotas, preco, tipo=tipo)


def montar(monkeypatch, tmp_path, com_ia: bool = True) -> Servidor:
    """O servidor em 28/12/2026, pouco antes de o robô de longo prazo ser ligado."""
    relogio = Relogio(monkeypatch, "2026-12-28T08:00")
    mundo = Mundo(relogio)
    _yaml_lido_uma_vez(monkeypatch)
    for modulo in (ciclo, rotina, rotina_pessoal):
        monkeypatch.setattr(modulo, "configurar_logs", lambda *_: None)
        monkeypatch.setattr(modulo, "carregar_env", lambda: None)       # nunca o .env de verdade
    for nome, valor in (("TELEGRAM_TOKEN", "123:teste"), ("TELEGRAM_CHAT_ID", str(CHAT)), ("PAINEL_DOMINIO", "")):
        monkeypatch.setenv(nome, valor)
    monkeypatch.setattr(pessoal_db, "CAMINHO_PADRAO", tmp_path / "pessoal.db")
    monkeypatch.setattr(mercado, "CAMINHO_PADRAO", tmp_path / "longo_prazo.db")
    monkeypatch.setattr(cotahist, "PASTA_PRECOS", tmp_path / "acoes")
    monkeypatch.setattr(cotahist, "PASTA_FIIS", tmp_path / "fiis")
    atualizar_fiis = cotahist.atualizar_fiis                            # a pasta dele é fixada quando o módulo abre
    monkeypatch.setattr(cotahist, "atualizar_fiis", lambda: atualizar_fiis(pasta=tmp_path / "fiis"))
    monkeypatch.setattr(cotahist, "baixar_dia", mundo.baixar_dia)
    monkeypatch.setattr(rotina, "REDE", rotina.Rede(mundo.marca, mundo.baixar, mundo.historico))
    monkeypatch.setattr(cotacoes, "buscar_yahoo", mundo.cotacoes)
    monkeypatch.setattr(historico, "buscar_yahoo", mundo.historico)
    monkeypatch.setattr(rotina.time, "sleep", lambda s: None)
    for metodo in ("get", "head"):
        monkeypatch.setattr(cvm.rede.requests, metodo, lambda *a, **k: pytest.fail("internet num teste"))
    estado = EstadoRobo(tmp_path / "robo.db")
    monkeypatch.setattr(bot, "EstadoRobo", lambda: estado)
    telegram = Telegram(relogio, bot.criar_app("123:teste", str(CHAT)))
    monkeypatch.setattr(avisos.requests, "post", telegram.post)
    if com_ia:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-inventada")
        monkeypatch.setattr(ia, "_criar_cliente", lambda: NS(messages=mundo))
        monkeypatch.setattr(ia, "_baixar_pdf", lambda url: PDF)
    servidor = Servidor(relogio, mundo, telegram)
    dias = [d.date() for d in pd.bdate_range(PRIMEIRO_PREGAO, "2026-12-23") if tem_pregao(d.date())]
    cotahist.acrescentar(pregoes(mundo, dias, EMPRESAS), cotahist.PASTA_PRECOS)
    cotahist.acrescentar(pregoes(mundo, dias, FUNDOS), cotahist.PASTA_FIIS)
    servidor.pessoal(_carteira)
    return servidor
