from types import SimpleNamespace as NS

from executor.corretoras import diagnostico_ativo as D


class Falso:
    def symbols_get(self):
        return [NS(name="PETR4", visible=True), NS(name="ALUP11", visible=False)]

    def symbols_total(self):
        return 2

    def symbol_info(self, s):
        return {"PETR4": NS(visible=True), "ALUP11": NS(visible=False)}.get(s)

    def symbol_select(self, s, _):
        return s == "PETR4"

    def symbol_info_tick(self, s):
        return NS(bid=10.0, ask=10.01)

    def last_error(self):
        return (-1, "limite")

    def order_send(self, *a):
        raise AssertionError("diagnóstico nunca envia ordem")


def test_diagnostico_mostra_falha_ao_adicionar():
    t = "\n".join(D.diagnosticar(Falso(), ["PETR4", "ALUP11"]))
    assert "na Observação do Mercado: 1" in t
    assert "✅ PETR4: estava na lista: sim" in t
    assert "❌ ALUP11: estava na lista: não · adicionar: FALHOU — erro do MT5: (-1, 'limite')" in t
    assert "❌ ALUP11F: não existe" in t
