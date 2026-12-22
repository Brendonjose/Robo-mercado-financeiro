"""Lê a página como o navegador: segue o link que está escrito nela e envia o formulário com o que já veio
preenchido. Assim o teste falha se a tela aponta para o lugar errado ou deixa um campo de fora."""

from html import unescape
from html.parser import HTMLParser


class _Leitor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms, self.links, self._form, self._link, self._select, self._ids = [], [], None, None, None, {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._form = {"action": a.get("action", ""), "campos": {}, "opcoes": {}}
            self.forms.append(self._form)
        elif tag == "a":
            self._link = {"href": a.get("href", ""), "texto": ""}
            self.links.append(self._link)
        elif self._form is None:
            return
        elif tag == "input" and a.get("name") and "disabled" not in a:
            if a.get("type") in ("checkbox", "radio"):
                self._form["opcoes"].setdefault(a["name"], []).append(a.get("value", "on"))
                if "checked" not in a:
                    return
            self._form["campos"][a["name"]] = a.get("value", "")
        elif tag == "select" and "disabled" not in a:
            self._select = a["name"]
        elif tag == "option" and self._select:
            self._form["opcoes"].setdefault(self._select, []).append(a.get("value"))
            if "selected" in a or self._select not in self._form["campos"]:
                self._form["campos"][self._select] = a.get("value") or ""

    def handle_endtag(self, tag):
        if tag == "form":
            self._form = None
        elif tag == "a":
            self._link = None
        elif tag == "select":
            self._select = None

    def handle_data(self, data):
        if self._link is not None:
            self._link["texto"] += data


def _ler(html: str) -> _Leitor:
    leitor = _Leitor()
    leitor.feed(html)
    return leitor


def link(html: str, texto: str) -> str:
    """Endereço do link com esse texto."""
    return next(x["href"] for x in _ler(html).links if texto in " ".join(unescape(x["texto"]).split()))


def formulario(html: str, action: str) -> dict:
    """{'action', 'campos' (o que o navegador enviaria sem mexer em nada), 'opcoes'}."""
    return next(f for f in _ler(html).forms if f["action"] == action)


def enviar(site, pagina: str, action: str, sem=(), **mudancas):
    """Abre a página, muda os campos pedidos e envia. Devolve a página para onde o envio leva."""
    dados = formulario(site.get(pagina).text, action)["campos"] | {k: str(v) for k, v in mudancas.items()}
    r = site.post(action, data={k: v for k, v in dados.items() if k not in sem}, follow_redirects=False)
    assert r.status_code == 303, (action, r.status_code, r.text[:300])
    p = site.get(r.headers["location"])
    assert p.status_code == 200, r.headers["location"]
    return p
