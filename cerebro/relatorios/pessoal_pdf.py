"""Relatório pessoal em PDF (A4): a primeira página responde em números grandes; depois, um assunto por vez.

Letra grande para dar para ler no celular. As tabelas são desenhadas linha a linha: cada linha é medida antes, para
nunca ser cortada entre duas páginas, e o cabeçalho se repete no alto da página nova. Período de mais de dois meses
sai resumido por mês, para continuar curto: a lista completa fica no Excel.
"""

from __future__ import annotations

import unicodedata
from pathlib import Path

from fpdf import FPDF

from cerebro.investimentos.banco import NOMES_TIPO, TIPOS_ATIVO
from cerebro.relatorios import pessoal
from comum.datas import MESES, data_br, mes_e_ano
from comum.dinheiro import brl, quantidade_br

VENDOR = Path(__file__).resolve().parents[1] / "web" / "static" / "vendor"
FONTES = {"": VENDOR / "figtree-5.3.1-regular.ttf", "B": VENDOR / "figtree-5.3.1-bold.ttf"}


def _rgb(cor: str) -> tuple[int, int, int]:
    return int(cor[1:3], 16), int(cor[3:5], 16), int(cor[5:7], 16)


# as cores claras do site (cerebro/web/static/site.css)
AZUL, AZUL_APOIO, AZUL_LINHA = _rgb("#2440E0"), _rgb("#D9DFFF"), _rgb("#5A70E8")
TEXTO, APOIO, LINHA, FUNDO, BRANCO = _rgb("#12183A"), _rgb("#5A6282"), _rgb("#E1E5F1"), _rgb("#F2F4FA"), (255, 255, 255)
GANHO, PERDA = _rgb("#0B7A53"), _rgb("#C5283D")
RECEITA, DESPESA, DIVIDENDO = _rgb("#2F5BFF"), _rgb("#D98200"), _rgb("#0A9C8A")
CORES_TIPO = dict(zip(TIPOS_ATIVO, map(_rgb, ("#2F5BFF", "#0A9C8A", "#D98200", "#C2378F", "#7C6FD6"))))

LARGURA, ALTURA, MARGEM = 210, 297, 15
UTIL = LARGURA - 2 * MARGEM
FIM = ALTURA - 17                       # daqui para baixo fica o número da página
MAX_LINHAS = 6                          # descrição maior que isso termina em reticências
MAX_ITENS = 20                          # lista maior que isso, em período longo, vira uma linha por mês
MAIORES = 10
NO_EXCEL = "A lista completa está no Excel."
ALTURA_LETRA = .47                      # mm de entrelinha para cada ponto de letra


class _Pdf(FPDF):
    def __init__(self, titulo: str):
        super().__init__(format="A4", unit="mm")
        self.set_auto_page_break(False)
        self.set_margin(MARGEM)
        for estilo, arquivo in FONTES.items():
            self.add_font("Figtree", estilo, arquivo)
        self.letras = set(self.fonts["figtree"].cmap)
        self.titulo = titulo
        self.set_title(f"Relatório: {titulo}")
        self.set_creator("Meu patrimônio")
        self.set_lang("pt-BR")
        self.alias_nb_pages(None)                       # "{nb}" digitado pela pessoa continua como está

    # -------------------------------------------------------- página
    def header(self):
        if self.page_no() == 1:
            return
        self.escrever(MARGEM, 10, "Meu patrimônio", 9, "B", AZUL)
        self.escrever(MARGEM, 10, self.titulo, 9, cor=APOIO, direita=UTIL)
        self.set_y(21)

    def numerar(self) -> None:
        """No fim, quando já se sabe quantas páginas há."""
        for n in range(1, self.pages_count + 1):
            self.page = n
            self.set_font("Figtree", "", 8)             # cada página precisa declarar a letra de novo
            self.escrever(MARGEM, ALTURA - 12, f"Página {n} de {self.pages_count}", 9, cor=APOIO, limpo=True)

    def garantir(self, altura: float) -> bool:
        """Abre página nova se `altura` não cabe no que resta desta."""
        if self.get_y() + altura <= FIM + .01:
            return False
        self.add_page()
        return True

    # -------------------------------------------------------- texto
    def limpar(self, texto) -> str:
        """Só letras que a fonte tem: a que falta vira a versão sem acento, ou "?"; figurinha some."""
        saida = []
        for c in " ".join(str(texto or "").split()):
            if ord(c) in self.letras:
                saida.append(c)
            elif unicodedata.category(c)[0] in "LNP":
                simples = "".join(x for x in unicodedata.normalize("NFKD", c) if ord(x) in self.letras)
                saida.append(simples or "?")
        return "".join(saida).strip()

    def fonte(self, tamanho: float, estilo: str = "", cor=TEXTO) -> None:
        self.set_font("Figtree", estilo, tamanho)
        self.set_text_color(*cor)

    def escrever(self, x: float, y: float, texto: str, tamanho: float, estilo: str = "", cor=TEXTO, direita: float = 0,
                 limpo: bool = False) -> float:
        """Uma linha de texto com o alto em `y`; `direita`: encosta no fim dessa largura. Devolve onde o texto acaba."""
        self.fonte(tamanho, estilo, cor)
        texto = texto if limpo else self.limpar(texto)
        largura = self.get_string_width(texto)
        if direita:
            x += direita - largura
        self.text(x, y + tamanho * .345, texto)
        return x + largura

    def quebrar(self, texto: str, largura: float, tamanho: float, estilo: str = "", maximo: int = MAX_LINHAS) -> list[str]:
        """O texto em linhas que cabem em `largura`; palavra maior que a linha é partida."""
        self.set_font("Figtree", estilo, tamanho)
        texto = self.limpar(texto)[:1_000]
        if self.get_string_width(texto) <= largura:
            return [texto]
        linhas, atual = [], ""
        for palavra in texto.split(" "):
            junto = f"{atual} {palavra}" if atual else palavra
            if self.get_string_width(junto) <= largura:
                atual = junto
                continue
            if atual:
                linhas.append(atual)
            while self.get_string_width(palavra) > largura and len(linhas) <= maximo:
                n = max(1, int(len(palavra) * largura / self.get_string_width(palavra)))
                while n > 1 and self.get_string_width(palavra[:n]) > largura:
                    n -= 1
                linhas.append(palavra[:n])
                palavra = palavra[n:]
            atual = palavra
            if len(linhas) > maximo:
                break
        linhas.append(atual)
        if len(linhas) > maximo:
            linhas = linhas[:maximo]
            while linhas[-1] and self.get_string_width(linhas[-1] + "…") > largura:
                linhas[-1] = linhas[-1][:-1]
            linhas[-1] += "…"
        return linhas

    def paragrafo(self, texto: str, tamanho: float = 11, cor=APOIO, depois: float = 3) -> None:
        for linha in self.quebrar(texto, UTIL, tamanho, maximo=30):
            self.garantir(6)
            self.escrever(MARGEM, self.get_y(), linha, tamanho, cor=cor)
            self.set_y(self.get_y() + tamanho * ALTURA_LETRA)
        self.set_y(self.get_y() + depois)

    def dinheiro(self, x: float, y: float, centavos: int, tamanho: float, largura: float, cor=BRANCO) -> None:
        """Número grande como no site: "R$" e centavos menores. Encolhe até caber em `largura`."""
        antes, _, numero = brl(centavos).partition("R$ ")
        inteiro, _, cents = numero.partition(",")
        while True:
            menor = tamanho * (.5 if tamanho > 30 else .7)
            partes = [(f"{antes}R$ ", menor), (inteiro, tamanho), (f",{cents}", menor)]
            total = 0.0
            for texto, t in partes:
                self.set_font("Figtree", "B", t)
                total += self.get_string_width(texto)
            if total <= largura or tamanho <= 8:
                break
            tamanho *= .94
        base = y + tamanho * .345
        for texto, t in partes:
            self.fonte(t, "B", cor)
            self.set_char_spacing(-.03 * t if t > 30 else 0)        # algarismo grande fica solto demais
            self.text(x, base, texto)
            x += self.get_string_width(texto)
        self.set_char_spacing(0)

    def barra(self, x: float, y: float, largura: float, altura: float, cor, raio: float = .9) -> None:
        self.set_fill_color(*cor)
        self.rect(x, y, max(largura, .4), altura, "F", round_corners=largura > 2 * raio and altura > 2 * raio, corner_radius=raio)

    def risco(self, y: float, cor=LINHA, espessura: float = .2, x: float = MARGEM, largura: float = UTIL) -> None:
        self.set_draw_color(*cor)
        self.set_line_width(espessura)
        self.line(x, y, x + largura, y)

    # -------------------------------------------------------- blocos
    def secao(self, titulo: str, explica: str = "", junto: float = 34) -> None:
        """Título de um assunto; `junto`: quanto do que vem depois precisa caber na mesma página."""
        if self.page_no() == 1:
            self.add_page()
        elif self.get_y() > 25:
            self.set_y(self.get_y() + 9)
            self.garantir(14 + (8 if explica else 0) + junto)
        self.start_section(self.limpar(titulo))
        self.escrever(MARGEM, self.get_y(), titulo, 19, "B")
        self.set_y(self.get_y() + 10)
        if explica:
            self.paragrafo(explica)
        self.set_y(self.get_y() + 1)

    def subtitulo(self, texto: str, junto: float = 30) -> None:
        self.set_y(self.get_y() + 5)
        self.garantir(8 + junto)
        self.escrever(MARGEM, self.get_y(), texto, 13, "B")
        self.set_y(self.get_y() + 8)

    def frase(self, texto: str) -> None:
        self.garantir(16)
        y = self.get_y()
        self.barra(MARGEM, y, UTIL, 13, FUNDO, 3)
        self.escrever(MARGEM + 5, y + 4.5, texto, 11, cor=APOIO)
        self.set_y(y + 15)

    def tabela(self, colunas: list[tuple[str, float, bool]], linhas: list, total: list | None = None) -> None:
        """`colunas`: [(título, largura em mm, encosta à direita)], somando UTIL. Cada linha é uma lista de células:
        texto ou {"t": texto, "sub": linha menor embaixo, "cor", "b": negrito}. Linha que é só um texto separa grupos."""
        prontas = ((linha, *self._medir(colunas, linha)) for linha in linhas)
        pe = self._medir(colunas, total, "B") if total else (None, 0)
        self.garantir(self.comeco(colunas, linhas))
        self._cabecalho(colunas)
        grupo, n, atual = "", 0, next(prontas, None)
        while atual:
            (linha, celulas, altura), seguinte = atual, next(prontas, None)
            n, separa = n + 1, isinstance(linha, str)
            # o separador vai junto da linha seguinte e o total junto da última: nenhum dos dois fica sozinho
            junto = seguinte[2] if separa and seguinte else 0
            if self.garantir(altura + junto + (pe[1] if n + bool(junto) == len(linhas) else 0)):
                self._cabecalho(colunas)
                if grupo and not separa:
                    self._separador(grupo + " (continuação)")
            if separa:
                grupo = linha
                self._separador(linha)
            else:
                self._linha(colunas, celulas, altura)
            atual = seguinte
        if total:
            self.barra(MARGEM, self.get_y(), UTIL, pe[1], _rgb("#E7ECFF"), 1.5)
            self._linha(colunas, *pe, risco=False)
        self.set_y(self.get_y() + 2)

    def comeco(self, colunas, linhas: list) -> float:
        """Altura do cabeçalho com a primeira linha (e o separador antes dela): o mínimo para a tabela começar na página."""
        n = 2 if linhas and isinstance(linhas[0], str) else 1
        return 5.8 + sum(self._medir(colunas, linha)[1] for linha in linhas[:n])

    def _cabecalho(self, colunas) -> None:
        x, y = MARGEM, self.get_y()
        for titulo, largura, direita in colunas:
            self.escrever(x + (0 if x == MARGEM else 1.5), y + .5, titulo, 9, "B", APOIO, direita=largura - (1.5 if x > MARGEM else 0) if direita else 0)
            x += largura
        self.risco(y + 5.6, APOIO)
        self.set_y(y + 5.8)

    def _separador(self, texto: str) -> None:
        y = self.get_y()
        self.escrever(MARGEM, y + 4, texto, 10.5, "B", AZUL)
        self.risco(y + 9.4)
        self.set_y(y + 9.4)

    def _medir(self, colunas, linha, estilo: str = "") -> tuple[list, float]:
        if isinstance(linha, str):
            return [], 9.4
        celulas, altura = [], 0.0
        for (_, largura, direita), v in zip(colunas, linha):
            v = v if isinstance(v, dict) else {"t": v}
            b = "B" if v.get("b") else estilo
            tamanho, cabe = 11.0, largura - 2.5
            texto = v["t"] or ""
            if direita:                                 # valor nunca quebra: encolhe
                self.set_font("Figtree", b, tamanho)
                while self.get_string_width(texto) > cabe + 1 and tamanho > 6:
                    tamanho -= .5
                    self.set_font_size(tamanho)
                partes = [texto]
            else:
                partes = self.quebrar(texto, cabe, tamanho, b) if texto else []
            sub = self.quebrar(v["sub"], cabe, 9, maximo=3) if v.get("sub") else []
            celulas.append((partes, sub, tamanho, b, v.get("cor", TEXTO)))
            altura = max(altura, len(partes) * 5.1 + len(sub) * 4.3, 5.1)
        return celulas, altura + 3

    def _linha(self, colunas, celulas, altura: float, risco: bool = True) -> None:
        x, topo = MARGEM, self.get_y()
        for (_, largura, direita), (partes, sub, tamanho, b, cor) in zip(colunas, celulas):
            y, recuo = topo + 1.9, 0 if x == MARGEM and risco else 1.5
            lado = largura - (1.5 if direita and not risco and x + largura > LARGURA - MARGEM - 1 else 0) if direita else 0
            for texto in partes:
                self.escrever(x + (0 if direita else recuo), y, texto, tamanho, b, cor, lado, limpo=True)
                y += 5.1
            y += 0 if partes else .9                    # só a letra menor: na mesma base do resto da linha
            for texto in sub:
                self.escrever(x + (0 if direita else recuo), y - .2, texto, 9, cor=APOIO, direita=lado, limpo=True)
                y += 4.3
            x += largura
        if risco:
            self.risco(topo + altura)
        self.set_y(topo + altura)

    def barras(self, itens: list[tuple[str, int, tuple]], nome: float = 58) -> None:
        """Uma barra por linha: (nome, valor, cor), com o valor na ponta. Compara tamanhos; por isso começam todas no zero."""
        maior = max((v for _, v, _ in itens), default=0) or 1
        espaco = UTIL - nome - 36
        for texto, valor, cor in itens:
            linhas = self.quebrar(texto, nome - 3, 11, maximo=2)
            altura = max(7.6, len(linhas) * 5.1 + 2)
            self.garantir(altura)
            y, meio = self.get_y(), self.get_y() + altura / 2
            for n, linha in enumerate(linhas):
                self.escrever(MARGEM, meio - 2 + (n - (len(linhas) - 1) / 2) * 5.1, linha, 11, limpo=True)
            largura = espaco * max(valor, 0) / maior
            self.barra(MARGEM + nome, meio - 2.1, largura, 4.2, cor)
            self.escrever(MARGEM + nome + max(largura, .4) + 2, meio - 2, brl(valor), 11, "B")
            self.set_y(y + altura)
        self.set_y(self.get_y() + 2)

    def legenda(self, itens: list[tuple[str, tuple]]) -> None:
        x, y = MARGEM, self.get_y()
        for nome, cor in itens:
            self.barra(x, y + .4, 3.4, 3.4, cor)
            x = self.escrever(x + 5, y, nome, 10) + 7
        self.set_y(y + 7)

    def colunas_por_mes(self, meses: list[dict], altura: float = 52) -> None:
        """Receitas e despesas lado a lado em cada mês."""
        self.garantir(altura + 20)
        self.legenda([("Recebeu", RECEITA), ("Gastou", DESPESA)])
        topo, passo = self.get_y() + 2, _passo(max([m[k] for m in meses for k in ("receitas", "despesas")] + [100_00]))
        linhas = max(3, -(-max(m[k] for m in meses for k in ("receitas", "despesas")) // passo))
        maximo = linhas * passo
        base, esquerda = topo + altura, MARGEM + 17
        for n in range(linhas + 1):
            y = base - altura * n / linhas
            self.risco(y, APOIO if n == 0 else LINHA, x=esquerda, largura=UTIL - 17)
            self.escrever(MARGEM, y - 1.6, _curto(n * passo), 9, cor=APOIO, direita=14.5)
        vaga = (UTIL - 17) / len(meses)
        largura = min(vaga * .34, 9)
        for n, m in enumerate(meses):
            meio = esquerda + vaga * (n + .5)
            for lado, chave, cor in ((-1, "receitas", RECEITA), (1, "despesas", DESPESA)):
                h = altura * m[chave] / maximo
                if m[chave] > 0:
                    x = meio - largura - .3 if lado < 0 else meio + .3
                    self.set_fill_color(*cor)
                    self.rect(x, base - h, largura, h, "F", round_corners=("TOP_LEFT", "TOP_RIGHT") if h > 2 else False, corner_radius=.9)
            nome = MESES[int(m["mes"][5:7]) - 1][:3] + (f"/{m['mes'][2:4]}" if n == 0 or m["mes"][5:7] == "01" else "")
            self.fonte(9)
            self.escrever(meio - self.get_string_width(nome) / 2, base + 2, nome, 9, cor=APOIO)
        self.set_y(base + 10)


def _passo(maior: int) -> int:
    """Distância redonda entre as linhas do gráfico, para cinco delas chegarem ao maior valor (centavos)."""
    dez = 100
    while True:
        for n in (1, 2, 2.5, 5):
            if 5 * n * dez >= maior:
                return int(n * dez)
        dez *= 10


def _curto(centavos: int) -> str:
    reais = centavos / 100
    for tamanho, nome in ((1_000_000, "mi"), (1_000, "mil")):
        if reais >= tamanho:
            return f"{quantidade_br(round(reais / tamanho, 1))} {nome}"
    return quantidade_br(reais)


def _com_sinal(v: int) -> dict:
    return {"t": brl(v, sinal=True), "b": True, "cor": GANHO if v > 0 else PERDA if v < 0 else TEXTO}


def _pct(v: float | None) -> str:
    return "" if v is None else ("−" if v < 0 else "+" if v > 0 else "") + f"{abs(v):.1f}%".replace(".", ",")


def _traco(v: int) -> str:
    return brl(v) if v else "—"


def _mes(texto: str) -> str:
    return mes_e_ano(texto).capitalize()


def _por_mes(itens: list[dict], mes_de, chaves: dict) -> list[tuple]:
    """[(mês, {nome: soma})] em ordem; `chaves`: {nome: função que diz quanto do item entra nele}."""
    meses: dict[str, dict] = {}
    for x in itens:
        m = meses.setdefault(mes_de(x), dict.fromkeys(chaves, 0))
        for nome, valor in chaves.items():
            m[nome] += valor(x)
    return sorted(meses.items())


def _parte(valor: int, total: int) -> str:
    pct = 100 * valor / total
    return f"{pct:.0f}%" if pct >= 1 else "menos de 1%"


# ---------------------------------------------------------------- primeira página
def _capa(pdf: _Pdf, d: dict) -> None:
    p, r = d["periodo"], d["resumo"]
    pdf.add_page()
    pdf.set_fill_color(*AZUL)
    pdf.rect(0, 0, LARGURA, 148, "F")
    pdf.escrever(MARGEM, 13, "Meu patrimônio", 12, "B", BRANCO)
    pdf.escrever(MARGEM, 13, f"Feito em {data_br(p['hoje'])}", 10, cor=AZUL_APOIO, direita=UTIL)
    pdf.escrever(MARGEM, 30, p["titulo"], 24, "B", BRANCO)
    if p["subtitulo"]:
        pdf.escrever(MARGEM, 41, p["subtitulo"], 12, cor=AZUL_APOIO)
    coluna = UTIL / 3
    # no que ainda não começou, a pergunta é quanto falta pagar; no que está em andamento, as duas
    titulo, valor = ("Falta pagar", r["falta"]) if p["futuro"] else ("Gastou", r["gastou"])
    pdf.escrever(MARGEM, 56, titulo, 14, cor=AZUL_APOIO)
    pdf.dinheiro(MARGEM, 63, valor, 52, UTIL if r["falta"] is None or p["futuro"] else 2 * coluna - 5)
    if r["falta"] is not None and not p["futuro"]:
        pdf.escrever(MARGEM + 2 * coluna, 56, "Falta pagar", 14, cor=AZUL_APOIO)
        pdf.dinheiro(MARGEM + 2 * coluna, 71, r["falta"], 28, coluna)
    dia = "hoje" if p["em_aberto"] else f"em {data_br(p['data_carteira'])}"
    rende = r["rendimento"]
    grade = [
        [("Recebeu", r["recebeu"], "Já lançado nessas datas"), ("Gastou", r["gastou"], "Já lançado nessas datas"),
         ("Dividendos previstos", r["previsto"], "Estimativa, valor bruto")] if p["futuro"] else
        [("Recebeu", r["recebeu"], "Sem transferências"),
         ("Sobrou" if r["sobrou"] >= 0 else "Gastou a mais", abs(r["sobrou"]), "Recebeu menos gastou" if r["sobrou"] >= 0 else "Do que recebeu"),
         ("Dividendos recebidos", r["dividendos"], f"Mais {brl(r['previsto'])} previstos" if r["previsto"] else "Já entraram")],
        [("Patrimônio investido", r["investido"], f"Rendeu {brl(rende['valor'], sinal=True)} no período" if rende and rende["valor"] else f"Valor {dia}"),
         ("Dívida", r["divida"], f"Parcelas e cartões {dia}"), ("Saldo nas contas", r["saldo"], f"Sem os cartões, {dia}")]]
    for i, linha in enumerate(grade):
        y = 90 + 28 * i
        pdf.risco(y, AZUL_LINHA, .25)
        for j, (rotulo, valor, nota) in enumerate(linha):
            x = MARGEM + coluna * j
            pdf.escrever(x, y + 5, rotulo, 11, cor=AZUL_APOIO)
            if valor is None:
                pdf.escrever(x, y + 12, "Sem registro", 14, "B", BRANCO)
                nota = "nessa data"
            else:
                pdf.dinheiro(x, y + 11.5, valor, 19, coluna - 5)
            tamanho = 9.5
            pdf.fonte(tamanho)
            while pdf.get_string_width(nota) > coluna - 3 and tamanho > 6:
                tamanho -= .25
                pdf.fonte(tamanho)
            pdf.escrever(x, y + 20, nota, tamanho, cor=AZUL_APOIO)
    pdf.set_y(158)
    _destaque(pdf, d)
    if d["notas"]:
        linhas = [pdf.quebrar(n, UTIL - 12, 10.5, maximo=5) for n in d["notas"]]
        altura = sum(len(x) * 5 + 2 for x in linhas) + 14
        y = min(pdf.get_y() + 4, FIM - altura)
        pdf.barra(MARGEM, y, UTIL, altura, FUNDO, 4)
        pdf.escrever(MARGEM + 6, y + 5.5, "Para entender os números", 11, "B")
        y += 12.5
        for nota in linhas:
            for linha in nota:
                pdf.escrever(MARGEM + 6, y, linha, 10.5, cor=APOIO, limpo=True)
                y += 5
            y += 2
        pdf.set_y(y)


def _destaque(pdf: _Pdf, d: dict) -> None:
    """O que cabe embaixo dos números: para onde foi o dinheiro."""
    if d["periodo"]["futuro"] and not d["categorias"]["despesas"]:
        return                                          # nem começou: não há o que dizer de gasto
    livre = FIM - pdf.get_y() - (sum(len(pdf.quebrar(n, UTIL - 12, 10.5, maximo=5)) * 5 + 2 for n in d["notas"]) + 18 if d["notas"] else 0)
    n = min(int((livre - 12) // 7.8), 11)
    if n < 2:
        return
    pdf.escrever(MARGEM, pdf.get_y(), "Para onde foi o dinheiro", 14, "B")
    pdf.set_y(pdf.get_y() + 9)
    categorias = d["categorias"]["despesas"]
    if not categorias:
        pdf.frase("Nenhum gasto neste período.")
        return
    itens = [(c["categoria"], c["valor"], DESPESA) for c in categorias]
    if len(itens) > n:
        resto = itens[n - 1:]
        itens = itens[:n - 1] + [(f"Outras {len(resto)} categorias", sum(v for _, v, _ in resto), DESPESA)]
    pdf.barras([(pdf.quebrar(t, 55, 11, maximo=1)[0], v, c) for t, v, c in itens])


# ---------------------------------------------------------------- assuntos
def _receitas_e_despesas(pdf: _Pdf, d: dict) -> None:
    pdf.secao("Receitas e despesas", "Transferências entre contas e dinheiro de investimento ficam fora destas somas.", 70)
    r, meses = d["resumo"], d["meses"]
    if len(meses) < 2 and not any(d["categorias"].values()):
        pdf.frase("Nenhuma receita ou despesa neste período.")
        return
    if len(meses) > 1:
        if len(meses) <= 14:
            pdf.colunas_por_mes(meses)
        pdf.tabela([("Mês", 44, False), ("Recebeu", 35, True), ("Gastou", 35, True), ("Sobrou", 35, True), ("Dividendos", 31, True)],
                   [[_mes(m["mes"]), brl(m["receitas"]), brl(m["despesas"]), _com_sinal(m["receitas"] - m["despesas"]), _traco(m["dividendos"])]
                    for m in meses], ["Total", brl(r["recebeu"]), brl(r["gastou"]), brl(r["sobrou"], sinal=True), brl(r["dividendos"])])
    for titulo, chave, total in (("Gasto por categoria", "despesas", r["gastou"]), ("Receita por categoria", "receitas", r["recebeu"])):
        itens = d["categorias"][chave]
        if itens:
            pdf.subtitulo(titulo)
            pdf.tabela([("Categoria", 104, False), ("Parte do total", 34, True), ("Valor", 42, True)],
                       [[c["categoria"], _parte(c["valor"], total), brl(c["valor"])] for c in itens], ["Total", "", brl(total)])


def _contas_a_pagar(pdf: _Pdf, d: dict) -> None:
    a, p = d["apagar"], d["periodo"]
    todas = a["atrasadas"] + a["itens"]
    como = f"Falta pagar {brl(a['falta'])} de {brl(a['total'])}." if a["falta"] else "Tudo pago."
    explica = f"Como estão hoje, {data_br(p['hoje'])}. {como}"
    if not todas:
        pdf.secao("Contas a pagar")
        pdf.frase("Nenhuma conta para pagar neste período.")
        return
    cores = {"atrasada": PERDA, "paga": APOIO}

    def linha(i: dict, valor: int) -> list:
        parte = i["falta"] and i["pago"]
        detalhe = i["detalhe"][:1].upper() + i["detalhe"][1:] + (f", {i['conta']}" if i["conta"] and i["origem"] != "fatura" else "")
        return [data_br(i["vencimento"])[:5], {"t": i["descricao"], "sub": detalhe}, {"t": pessoal.situacao(i), "cor": cores.get(i["situacao"], TEXTO)},
                {"t": brl(valor), "b": i["situacao"] != "paga", "sub": f"falta {brl(i['falta'])}" if parte and valor != i["falta"] else ""}]

    colunas = [("Vence", 25, False), ("Conta", 87, False), ("Situação", 28, False), ("Valor", 40, True)]
    if p["longo"] and len(todas) > MAX_ITENS:
        pdf.secao("Contas a pagar", explica)
        linhas = [[_mes(m), str(v["contas"]), brl(v["valor"]), _traco(v["pago"]), {"t": _traco(v["falta"]), "b": bool(v["falta"])}]
                  for m, v in _por_mes(a["itens"], lambda i: i["vencimento"][:7],
                                       {"contas": lambda i: 1, **{k: lambda i, k=k: i[k] for k in ("valor", "pago", "falta")}})]
        if a["atrasadas"]:
            atraso = brl(sum(i["falta"] for i in a["atrasadas"]))
            linhas.insert(0, ["Atrasadas de antes", str(len(a["atrasadas"])), atraso, "—", {"t": atraso, "b": True}])
        pdf.tabela([("Mês", 50, False), ("Contas", 22, True), ("Valor", 36, True), ("Pago", 36, True), ("Falta", 36, True)], linhas,
                   ["Total", str(len(todas)), brl(a["total"]), brl(a["pago"]), brl(a["falta"])])
        faltam = [i for i in todas if i["falta"]]
        if faltam:
            linhas = [[data_br(i["vencimento"]), *linha(i, i["falta"])[1:]] for i in faltam[:MAIORES]]
            pdf.subtitulo("O que falta pagar" if len(faltam) <= MAIORES else f"As {MAIORES} primeiras que faltam", pdf.comeco(colunas, linhas))
            pdf.tabela(colunas, linhas)
        pdf.paragrafo(NO_EXCEL)
        return

    linhas: list = []
    if a["atrasadas"]:
        linhas += ["Atrasadas de antes, só o que falta"]
        linhas += [[data_br(i["vencimento"]), *linha(i, i["falta"])[1:]] for i in a["atrasadas"]]
    varios = p["de"][:7] != p["ate"][:7]
    mes = ""
    for i in a["itens"]:
        if i["mes"] != mes and (varios or a["atrasadas"]):
            linhas.append(mes_e_ano(i["mes"]).capitalize())
        mes = i["mes"]
        linhas.append(linha(i, i["valor"]))
    pdf.secao("Contas a pagar", explica, pdf.comeco(colunas, linhas))
    pdf.tabela(colunas, linhas,
               ["Total", {"t": f"Já pago {brl(a['pago'])}"}, "", brl(a["total"])])


def _carteira(pdf: _Pdf, d: dict) -> None:
    c, p = d["carteira"], d["periodo"]
    pdf.secao("Carteira de investimentos", f"Como {'está hoje' if p['em_aberto'] else 'estava'}, {data_br(p['data_carteira'])}.", 60)
    if not c["posicoes"]:
        pdf.frase("Nenhum investimento na carteira nessa data.")
        return
    pdf.barras([(f"{NOMES_TIPO.get(a['tipo'], a['tipo'])}, {a['pct']:.0f}%", a["valor"], CORES_TIPO[a["tipo"]]) for a in c["alocacao"]], 66)

    def ativo(x) -> list:
        cotas = f"{quantidade_br(x.quantidade)} {'cota' if x.quantidade == 1 else 'cotas'}"
        return [{"t": x.ticker, "sub": ", ".join(filter(None, (x.nome, cotas)))}, brl(x.custo), {"t": brl(x.valor_atual), "sub": "" if x.data_cotacao else "preço pago"},
                {**_com_sinal(x.resultado), "sub": _pct(x.resultado_pct)}]

    t = c["totais"]
    pdf.set_y(pdf.get_y() + 3)
    pdf.tabela([("Ativo", 71, False), ("Custou", 35, True), ("Vale", 36, True), ("Ganho ou perda", 38, True)], [ativo(x) for x in c["posicoes"]],
               ["Total", brl(t["investido"]), brl(t["valor_atual"]), {"t": brl(t["resultado"], sinal=True), "sub": _pct(t["resultado_pct"])}])


def _detalhe_da_operacao(x: dict) -> str:
    if x["operacao"] in pessoal.NOMES_ESPECIE:
        return f"{quantidade_br(x['antes'])} para {quantidade_br(x['depois'])} cotas, sem custo"
    return f"{quantidade_br(x['quantidade'])} x {brl(x['preco'])}" + (f", {x['corretora']}" if x["corretora"] else "")


def _operacoes(pdf: _Pdf, d: dict) -> None:
    o = d["operacoes"]
    pdf.secao("Compras e vendas de ativos", f"Comprou {brl(o['compras'])} e vendeu {brl(o['vendas'])}, já com as taxas." if o["itens"] else "")
    if not o["itens"]:
        pdf.frase("Nenhuma compra ou venda neste período.")
        return
    if d["periodo"]["longo"] and len(o["itens"]) > MAX_ITENS:
        meses = _por_mes(o["itens"], lambda x: x["data"][:7], {
            "compra": lambda x: x["total"] if x["operacao"] == "compra" else 0, "venda": lambda x: x["total"] if x["operacao"] == "venda" else 0})
        pdf.tabela([("Mês", 80, False), ("Comprou", 50, True), ("Vendeu", 50, True)],
                   [[_mes(m), _traco(v["compra"]), _traco(v["venda"])] for m, v in meses], ["Total", brl(o["compras"]), brl(o["vendas"])])
        pdf.paragrafo(NO_EXCEL)
        return
    pdf.tabela([("Data", 27, False), ("Ativo", 77, False), ("Operação", 34, False), ("Total", 42, True)], [
        [data_br(x["data"]), {"t": x["ticker"], "sub": _detalhe_da_operacao(x)},
         pessoal.nome_da_operacao(x), brl(x["total"])] for x in o["itens"]])


def _dividendos(pdf: _Pdf, d: dict) -> None:
    v = d["dividendos"]
    t = v["total"]
    pdf.secao("Dividendos", f"Recebeu {brl(t['recebido'])}." + (f" Previstos: {brl(t['previsto'])}. {pessoal.dividendos.NOTA_PREVISTO}" if t["previsto"] else "")
              if v["por_ativo"] else "")
    if not v["por_ativo"]:
        pdf.frase("Nenhum dividendo recebido ou previsto neste período.")
        return
    n = 3 if t["previsto"] else 2                       # sem previsão, a coluna dela não aparece
    pdf.tabela([("Ativo", 80 if n == 3 else 130, False), ("Recebido", 50, True), ("Previsto", 50, True)][:n],
               [[x["ticker"] or "Sem ativo identificado", {"t": _traco(x["recebido"]), "b": bool(x["recebido"])},
                 {"t": _traco(x["previsto"]), "cor": APOIO}][:n] for x in v["por_ativo"]],
               ["Total", brl(t["recebido"]), brl(t["previsto"])][:n])
    if d["periodo"]["longo"] and len(v["recebidos"]) + len(v["previstos"]) > MAX_ITENS:
        meses = _por_mes([{"mes": x["data"][:7], "recebido": x["valor"], "previsto": 0} for x in v["recebidos"]]
                         + [{"mes": x["mes"], "recebido": 0, "previsto": x["valor"]} for x in v["previstos"]],
                         lambda x: x["mes"], {k: lambda x, k=k: x[k] for k in ("recebido", "previsto")})
        pdf.subtitulo("Mês a mês")
        pdf.tabela([("Mês", 80 if n == 3 else 130, False), ("Recebido", 50, True), ("Previsto", 50, True)][:n],
                   [[_mes(m), _traco(x["recebido"]), {"t": _traco(x["previsto"]), "cor": APOIO}][:n] for m, x in meses],
                   ["Total", brl(t["recebido"]), brl(t["previsto"])][:n])
        pdf.paragrafo(NO_EXCEL)
    elif v["recebidos"]:
        pdf.subtitulo("O que entrou, dia a dia")
        pdf.tabela([("Data", 30, False), ("Ativo", 68, False), ("Pagamento", 40, False), ("Recebido", 42, True)],
                   [[data_br(x["data"]), x["ticker"] or "Sem ativo identificado", x["tipo"], brl(x["valor"])] for x in v["recebidos"]],
                   ["Total", "", "", brl(t["recebido"])])


def _lancamentos(pdf: _Pdf, d: dict) -> None:
    itens, r = d["lancamentos"]["itens"], d["resumo"]
    colunas = [("Dia", 15, False), ("Descrição", 72, False), ("Categoria e conta", 59, False), ("Valor", 34, True)]
    if d["periodo"]["longo"]:
        gastos = [x for x in itens if x["tipo"] == "despesa" and not pessoal.fora_das_somas(x)]
        maiores = sorted(gastos, key=lambda x: (-x["valor"], x["data"]))[:MAIORES]
        colunas = [("Data", 26, False), ("Descrição", 65, False), ("Categoria e conta", 53, False), ("Valor", 36, True)]
        linhas = [[data_br(x["data"]), pessoal.nome_do_lancamento(x), {"t": "", "sub": f"{x['categoria']}, {x['conta']}"},
                   {"t": brl(x["valor"]), "b": True}] for x in maiores]
        pdf.secao("Maiores gastos", junto=pdf.comeco(colunas, linhas))
        if maiores:
            pdf.tabela(colunas, linhas)
        else:
            pdf.frase("Nenhum gasto neste período.")
        if itens:
            pdf.paragrafo(NO_EXCEL)
        return
    explica = "Transferências e investimentos aparecem em cinza e não entram nas somas." if any(map(pessoal.fora_das_somas, itens)) else ""
    if not itens:
        pdf.secao("Lançamentos")
        pdf.frase("Nenhum lançamento neste período.")
        return
    linhas, mes = [], ""
    for x in itens:
        if x["data"][:7] != mes:
            mes = x["data"][:7]
            linhas.append(mes_e_ano(mes).capitalize())
        fora, receita = pessoal.fora_das_somas(x), x["tipo"] == "receita"
        onde = f"De {x['conta']} para {x['conta_destino']}" if x["tipo"] == "transferencia" else f"{x['categoria']}, {x['conta']}"
        valor = ({"t": brl(x["valor"]), "cor": APOIO} if x["tipo"] == "transferencia" else
                 {"t": brl(x["valor"] if receita else -x["valor"], sinal=True), "cor": APOIO if fora else GANHO if receita else TEXTO, "b": not fora})
        linhas.append([data_br(x["data"])[:5], {"t": pessoal.nome_do_lancamento(x), "cor": APOIO if fora else TEXTO},
                       {"t": "", "sub": onde}, valor])
    pdf.secao("Lançamentos", explica, pdf.comeco(colunas, linhas))
    pdf.tabela(colunas, linhas)
    pdf.tabela([("Somas do período", 90, False), ("", 90, True)], [["Recebeu", brl(r["recebeu"])], ["Gastou", brl(r["gastou"])]],
               ["Sobrou" if r["sobrou"] >= 0 else "Gastou a mais", brl(abs(r["sobrou"]))])


def gerar(dados: dict) -> bytes:
    pdf = _Pdf(dados["periodo"]["titulo"])
    for parte in (_capa, _receitas_e_despesas, _contas_a_pagar, _carteira, _operacoes, _dividendos, _lancamentos):
        parte(pdf, dados)
    pdf.numerar()
    return bytes(pdf.output())
