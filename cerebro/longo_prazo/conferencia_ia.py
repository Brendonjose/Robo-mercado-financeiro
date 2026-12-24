"""Confere o texto da IA antes de ele aparecer: o que falha aqui derruba o texto inteiro. Só lê texto.

Vale para todos: número que não está nos dados, conselho para quem lê, promessa de ganho, endereço e telefone.
O fato relevante conta negócios de empresas ("o conselho recomendou a venda da usina"), então nele só cai o que fala com
quem lê. No texto da empresa e no da carteira, a regra é mais dura e nenhum selo pode ser trocado.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping

# ---------- números ----------

UNIDADES = dict(zip("três quatro cinco seis sete oito nove dez onze doze treze quatorze catorze quinze dezesseis dezessete "
                    "dezoito dezenove".split(), (3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 14, 15, 16, 17, 18, 19)))
DEZENAS = dict(zip("vinte trinta quarenta cinquenta sessenta setenta oitenta noventa".split(), range(20, 100, 10)))
POR_EXTENSO = re.compile(rf"\b(?:({'|'.join(DEZENAS)})(?: e (um|uma|dois|duas|{'|'.join(UNIDADES)}))?"
                         rf"|({'|'.join(UNIDADES)}|cem))\b", re.I)
PROPORCOES = re.compile(r"\b(?:dobr\w+|duplic\w+|tripl\w+|metade|um terço|um quarto)\b", re.I)
# letras com número: TAEE11, 4T25. "8x" e "1º" são números comuns.
CODIGOS = re.compile(r"\b[^\W\d_]+\d\w*|\b\d+[^\W\d_]+\d\w*")
ESCALAS = (("tri", 1e12), ("bi", 1e9), ("milh", 1e6), ("mil", 1e3), ("mi", 1e6))
NUMERO = re.compile(r"(?<![^\W_])\d(?:[\d.,]*\d)?(?:\s*(?P<unidade>%|por cento\b|p\.\s?p\.|pontos? percentua(?:l|is)\b"
                    r"|trilh(?:ão|ões)\b|tri\b|bilh(?:ão|ões)\b|bi\b|milh(?:ão|ões)\b|milhares\b|mil\b|mi\b))?", re.I)
MESMA_UNIDADE = re.compile(r"\s*(?:a|e|até|ou|para|-|–|,)\s*(?:de\s+)?(?:R\$\s*)?", re.I)     # "de 8 a 15%"
TABELA_EM = ((re.compile(r"R\$\s*mil\b|em milhares|em R\$ mil\b", re.I), 1e3),
             (re.compile(r"R\$\s*milh(?:ão|ões)|em milhões", re.I), 1e6))
RELATIVO_MAX = 0.05             # o arredondamento não pode mudar o número em mais de 5% dele

Valor = tuple[float, float, bool]                   # valor, menor casa escrita, é porcentagem


def _sem_extenso(texto: str) -> str:
    def algarismos(m: re.Match) -> str:
        dezena, resto, sozinho = (g.lower() if g else None for g in m.groups())
        if dezena:
            return str(DEZENAS[dezena] + {"um": 1, "uma": 1, "dois": 2, "duas": 2, None: 0, **UNIDADES}[resto])
        return "100" if sozinho == "cem" else str(UNIDADES[sozinho])
    return POR_EXTENSO.sub(algarismos, texto)


def _leituras(escrito: str) -> list[list[tuple[float, float]]]:
    """As leituras possíveis, cada uma com os seus números: "1.234" é 1234 ou 1,234; "05.10.2026" são três."""
    partes = re.split(r"[.,]", escrito)
    separadores = re.findall(r"[.,]", escrito)
    if not separadores:
        return [[(float(escrito), 1.0)]]
    inteiro, decimal = "".join(partes[:-1]), partes[-1]
    leituras = []
    if len(set(separadores)) == 1:
        if all(len(p) == 3 for p in partes[1:]) and len(partes[0]) <= 3 and partes[0] != "0":
            leituras.append([(float("".join(partes)), 1.0)])
        if len(partes) == 2:
            leituras.append([(float(f"{inteiro}.{decimal}"), 10.0 ** -len(decimal))])
    elif separadores.count(separadores[-1]) == 1 and all(len(p) == 3 for p in partes[1:-1]):
        leituras.append([(float(f"{inteiro}.{decimal}"), 10.0 ** -len(decimal))])
    return leituras or [[(float(p), 1.0) for p in partes if p]]


def _escala(unidade: str | None) -> tuple[float, bool]:
    unidade = (unidade or "").lower()
    if not unidade:
        return 1.0, False
    if unidade[0] in "%p":
        return 0.01, True
    return next(v for inicio, v in ESCALAS if unidade.startswith(inicio)), False


def _numeros(texto: str) -> list[tuple[str, list[list[Valor]]]]:
    """[(como foi escrito, leituras possíveis)]"""
    texto = CODIGOS.sub(lambda m: " " * len(m.group()), _sem_extenso(texto))
    achados, saida, seguinte = list(NUMERO.finditer(texto)), [], None
    for n in range(len(achados) - 1, -1, -1):
        m = achados[n]
        unidade = m["unidade"]
        unidades = {unidade}
        if not unidade and n + 1 < len(achados) and MESMA_UNIDADE.fullmatch(texto[m.end():achados[n + 1].start()]):
            unidades.add(seguinte)
            unidade = seguinte
        seguinte = unidade
        puro = re.match(r"\d(?:[\d.,]*\d)?", m.group()).group()
        saida.append((m.group(), [[(v * e, casa * e, pct) for v, casa in leitura]
                                  for e, pct in map(_escala, unidades) for leitura in _leituras(puro)]))
    return saida[::-1]


def _igual(texto: Valor, dado: Valor) -> bool:
    (a, casa, pct_a), (b, casa_b, pct_b) = texto, dado
    # 6% é 0,06; mas 12% não é "12 meses", e 100% não é "1"
    if pct_a != pct_b and (casa_b if pct_a else casa) >= 1:
        return False
    return abs(a - b) <= min(casa / 2, RELATIVO_MAX * abs(b)) + 1e-9 * max(1.0, abs(b))


def numeros_inventados(texto: str, dados: str) -> list[str]:
    """Os números (e os códigos, como TAEE11) do texto que não estão nos dados. Aceita formato brasileiro ou com ponto,
    porcentagem ou fração, e arredondamento. Limite conhecido: "dois" por extenso não é conferido."""
    nos_dados = [v for _, leituras in _numeros(dados) for leitura in leituras for v in leitura]
    for tabela, vezes in TABELA_EM:
        if tabela.search(dados):
            nos_dados += [(v * vezes, casa * vezes, False) for v, casa, pct in nos_dados if not pct]
    codigos = {c.upper() for c in CODIGOS.findall(dados)}
    ruins = [c for c in CODIGOS.findall(texto) if c.upper() not in codigos]
    ruins += [p for p in PROPORCOES.findall(texto) if p.lower() not in dados.lower()]
    ruins += [escrito for escrito, leituras in _numeros(texto)
              if not any(all(any(_igual(v, d) for d in nos_dados) for v in leitura) for leitura in leituras)]
    return ruins


# ---------- endereços e telefones ----------

ENDERECOS = re.compile(r"https?:|\bwww\.|@\w|\b[\w-]{2,}\.[a-z]{2,}\b|\b[\w-]+\.[a-z]{2,}/\S|\bt\.me\b|\bwhats\s?app\b", re.I)
_ANO = r"(?:19|20)\d\d"
TELEFONES = re.compile(rf"\+\d{{1,3}}[\s(]*\d|\(\d{{2,3}}\)\s*\d{{4}}|\b0[38]00[\s-]?\d{{3}}|\b9\d{{4}}[-.\s]\d{{4}}\b"
                       rf"|\b(?!{_ANO}\W{_ANO}\b)\d{{4}}[-.]\d{{4}}\b|\b\d{{8,13}}\b")

# ---------- conselhos e promessas ----------

_COISA = (r"(?:\w+\W+){0,3}?(?:posiç|participaç|exposiç|peso\b|fatia|cotas?\b|aç(?:ão|ões)\b|pape(?:l|is)\b|aplicaç|investimentos?\b"
          r"|aportes?\b|[a-z]{4}\d)")
_NEGOCIAR = r"(?:compr|vend|invest|aport|zer|sair|entrar|aument|reduz|diminu|refor[çc]|se desfa)"
_GANHO = r"(?:retornos?|lucros?|ganhos?|rendimentos?|dividendos?|rentabilidade|valorização|renda)"
_PAPEL = r"(?:aç(?:ão|ões)|cotas?|pape(?:l|is))"
_SUBIR = (r"(?:(?:vai|vão|deve|devem|irá|irão)\s+(?:\w+\s+)?(?:subir|valorizar|render|dobrar|disparar)"
          r"|(?:subir|valorizar|render|dobrar|disparar)(?:á|ão))\b")

COM_QUEM_LE = (
    r"\bcompre\b", r"\binvist[ao]\b", r"\bdesfaça\b", r"\bliquide\b", r"\bzere\b", r"\baproveite\b", r"\blivre-se\b",
    r"(?<!à )\bvenda\s+(?:suas?|seus?|est[ae]s?|ess[ae]s?|tudo|[a-z]{4}\d)\b",
    r"(?:^|[.;:!?,]\s*|\be\s+)venda\s+(?:já|agora|hoje|logo)\b",        # "A venda agora depende do Cade" pode
    r"\badquira\b", r"\bfuja\b", r"\bencha\b", r"\bacumule\b", r"\baposte\b",
    r"(?<!à )\bvenda\s+[ao]s?\s+(?:aç(?:ão|ões)|cotas?|pape(?:l|is)|posiç\w*)",
    rf"\b(?:aumente|reduza|diminua|reforce|mantenha|encerre)\W+{_COISA}",
    rf"\b(?:recomendo|aconselho|sugiro)\b",
    rf"\bvocê (?:deve|deveria|pode|precisa)\W+(?:\w+\W+){{0,2}}?{_NEGOCIAR}",
    rf"\b(?:investidor(?:es)?|acionistas?|cotistas?|quem tem \w+ \w+) (?:deve|devem|deveria|deveriam)\W+(?:\w+\W+)?{_NEGOCIAR}",
    rf"\b(?:hora|momento) (?:de|para)\W+{_NEGOCIAR}", rf"\bmelhor\W+(?:comprar|vender|sair)\b", rf"\bvale a pena\W+{_NEGOCIAR}",
    r"\boportunidade de (?:compra|entrada|venda)\b",
    rf"\b{_GANHO}\W+(?:(?:é|são|está|estão|sempre)\W+){{0,2}}(?:garantid[ao]s?|cert[ao]s?|assegurad[ao]s?)\b",
    r"\bsem (?:nenhum |qualquer )?riscos?\b", r"(?<!taxa )\blivres? de riscos?\b", r"\brisco zero\b",
    rf"\b(?:{_PAPEL}(?:\s+d[aeo]s?\s+\w+)?|preço(?:\s+d[aeo]s?\s+{_PAPEL})?|cotação)\s+(?:(?!d[aeo]s?\b)\w+\s+){{0,2}}?{_SUBIR}")
MAIS_DURAS = (
    r"\bcompr(?:ar|em)\b", rf"\bcompra\W+{_COISA}", r"\bcompra\s+(?:já|agora|hoje|forte|certa|clara)\b",
    r"\b(?:de|para|à|uma?|boas?|ótimas?|sua|nova)\s+compras?\b(?!\s+d[aeo]s?\b)", r"(?:^|[.;:!?]\s*)compra\s*[.!]", r"\bcompras? d[aeo]s?\s+(?:aç|cota|pape|[a-z]{4}\d)",
    r"\bvend(?:er|am|a-[ao]s?)\b", r"\bvenda\b(?!\s+d[aeo]s?\b)", r"\bvendas? d[aeo]s?\s+(?:aç|cota|pape|[a-z]{4}\d)",
    r"\binvistam?\b", r"\binvestir\b", r"\bzer(?:ar|em)\b", r"\bliquid(?:ar|em)\b", r"\bdesfa[zç]", r"\bsaiam?\b",
    r"\btroque\b", r"\bmantenha\b", r"\babandone\b", r"\brealize\b",
    rf"\b(?:aument(?:e|em|ar)|reduz(?:a|am|ir)|diminu(?:a|am|ir)|refor[çc](?:e|em|ar)|encerr(?:e|ar))\W+{_COISA}",
    r"\bcoloque\b", r"\bponha\b", r"\baporte\s+(?:mais|já|agora)\b", r"\boportunidade\b", r"\bmomento\W+(?:de|para)\b", r"\bvale a pena\b",
    r"\brecomend", r"\baconselh", rf"\bgarant\w*\W+(?:\w+\W+){{0,3}}?{_GANHO}\b", r"\bn[ãa]o (?:há|tem) (?:nenhum )?risco\b",
    r"\bvai (?:subir|valorizar|render|dobrar)\b")
NA_CARTEIRA = (
    r"\bvendas?\b", r"\bcompras?\b",
    # a estratégia nunca aponta um ativo para receber dinheiro
    r"\b(?:prefira|priorize|mande|direcione|concentre)\b[^.;]*\b[a-z]{4}\d")


def _juntar(*regras: str) -> re.Pattern:
    return re.compile("|".join(regras), re.I)


REGRAS = {"fato": _juntar(*COM_QUEM_LE), "empresa": _juntar(*COM_QUEM_LE, *MAIS_DURAS),
          "carteira": _juntar(*COM_QUEM_LE, *MAIS_DURAS, *NA_CARTEIRA)}

# ---------- nomes dos selos ----------
# "Atenção", "Fora" e "Sem dados" são também palavras comuns: fora do campo do selo, só contam perto de "selo", como veredito,
# no começo da frase ou com maiúscula no meio dela. "Aprovada" conta sempre, menos em assembleia ou por um órgão conhecido.
# Na dúvida, conta: texto que falta custa menos que selo errado.

_VEREDITO = r"(?:(?i:\b(?:é|está|foi|ficou|segue|continua|recebeu|em|para|como|de|nível|nota))\s+|[A-Z]{4}\d{1,2}\W+)"
_COMECO_OU_MEIO = r"(?:^\W*|:\s*|(?<=[^\W\d_]\s))"
_SEM_PREPOSICAO = r"(?!\s+(?:a|à|ao|às|aos)\b)"
_POR_QUEM = (r"(?!\s+(?:em\s+(?:assembleia|reunião)"
             r"|pel[ao]s?\s+(?:cade|conselho|acionistas|assembleia|aneel|banco central|cvm))\b)")
SELOS = {nome: re.compile("|".join(regras)) for nome, regras in {
    "Aprovada": (r"(?i:\bselo\b[^.;]*\baprovad[ao]s?\b)", r"(?i:(?:^\W*|:\s*)aprovad[ao]s?\b)",
                 rf"(?i:\baprovad[ao]s?\b{_POR_QUEM})"),
    "Quase lá": (r"(?i:\bquase lá\b)",),
    "Atenção": (rf"(?i:\bselo\b[^.;]*\batenção\b){_SEM_PREPOSICAO}", rf"(?:{_VEREDITO}|{_COMECO_OU_MEIO})Atenção\b{_SEM_PREPOSICAO}",
                rf"(?i:\b(?:está|ficou|segue|caiu) (?:em|para) atenção\b){_SEM_PREPOSICAO}"),
    "Fora": (r"\bFora\b(?!\s+(?:d|isso))", r"(?i:\b(?:selo\b[^.;]*|está |é |ficou |para )\bfora\b(?!\s+d))"),
    "Sem dados": (r"(?i:\bsem dados\b(?!\s+d))",)}.items()}
PALAVRAS_DO_SELO = {"Aprovada": r"aprovad[ao]s?", "Quase lá": r"quase lá", "Atenção": r"atenção", "Fora": r"fora",
                    "Sem dados": r"sem dados"}
CODIGO = re.compile(r"\b[A-Z]{4}\d{1,2}\b")
SOBRE_APORTES = re.compile(r"\b(?:aportes?|prefira|prefir\w*)\b", re.I)


def _selo_trocado(texto: str, tipo: str, selos: Mapping[str, tuple[str, ...]], citados: Collection[str]) -> str | None:
    for frase in re.split(r"(?<=[.;!?])\s+|\n", texto):
        ditos = {nome for nome, regra in SELOS.items() if regra.search(frase)}
        if tipo == "fato":              # fato relevante não fala de selo
            if ditos and re.search(r"\bselo\b", frase, re.I):
                return frase
            continue
        papeis = CODIGO.findall(frase)
        if papeis:
            podem = {nome for p in papeis for nome in selos.get(p, ())}
            atuais = {selos[p][-1] for p in papeis if p in selos}
        else:
            podem, atuais = set(citados) if tipo == "empresa" or SOBRE_APORTES.search(frase) else set(), set()
        sem_selo = any(p not in selos for p in papeis)      # não se sabe o selo dele: nenhum nome serve
        if ditos and (sem_selo or ditos - podem or atuais - ditos):
            return frase
    return None


def outro_selo(texto: str, nivel: str) -> str | None:
    """Para o campo que explica o selo: qualquer nome de selo que não seja `nivel`, em qualquer sentido da palavra."""
    outros = "|".join(regra for nome, regra in PALAVRAS_DO_SELO.items() if nome != nivel)
    achado = re.search(rf"\b(?:{outros})\b", texto, re.I)
    return achado.group() if achado else None


def frase_proibida(texto: str, tipo: str, selos: Mapping[str, tuple[str, ...]] | None = None,
                   citados: Collection[str] = ()) -> str | None:
    """O trecho que derruba o texto, ou None. `tipo`: fato | empresa | carteira.

    `selos`: os nomes de selo que cada código pode ter na frase, com o atual por último. `citados`: os que valem em frase
    sem código (na carteira, só quando ela fala dos aportes)."""
    for regra in (ENDERECOS, TELEFONES, REGRAS[tipo]):
        if achado := regra.search(texto):
            return achado.group()
    return _selo_trocado(texto, tipo, selos or {}, citados)
