"""A porta única da importação: descobre qual é o arquivo, manda ler e monta o resultado que a página mostra."""

from __future__ import annotations

import threading
from pathlib import Path

from cerebro.investimentos import banco, carteira, desdobramentos, importar_b3, importar_planilha
from cerebro.investimentos.importar_comum import ErroArquivo, dia_br, duvida, ler_abas

ACEITOS = ("O site aceita três arquivos em Excel (.xlsx): Movimentação e Negociação, da Área do Investidor da B3, e a sua planilha "
           "Controle de Patrimônio (com as abas Operações - B3 e Proventos - B3).")
_uma_por_vez = threading.Lock()         # duas importações juntas não veriam o que a outra está gravando


def _o_que_achei(nome: str, abas) -> str:
    """Curto, porque vai no endereço da página."""
    partes = []
    for titulo, linhas in abas[:3]:
        cabecalho = next((c for linha in linhas if (c := [" ".join(str(v).split())[:30] for v in linha if v is not None and str(v).strip()])), [])
        partes.append(f'a aba "{titulo[:30]}", ' + (f"que começa com {', '.join(cabecalho[:5])}" if cabecalho else "vazia"))
    resto = f" e mais {len(abas) - 3}" if len(abas) > 3 else ""
    return f"Não reconheci {nome or 'o arquivo'}. Ele tem {'; '.join(partes)}{resto}. {ACEITOS}"


def _fora(rel: dict) -> list[dict]:
    """O que não entrou, por motivo: [{"motivo", "qtd", "itens"}]."""
    return [{"motivo": motivo, "qtd": n, "itens": []} for motivo, n in rel.get("linhas_ignoradas", {}).items()
            if motivo != importar_b3.SO_EMPRESTIMO or not rel["emprestimos"]] + (
        [{"motivo": importar_b3.SO_EMPRESTIMO, "qtd": rel["linhas_ignoradas"].get(importar_b3.SO_EMPRESTIMO, 0) + len(rel["emprestimos"]),
          "itens": rel["emprestimos"]}] if rel.get("emprestimos") else [])


def _depois_de_gravar(con, rel: dict) -> None:
    """O que só se vê com tudo gravado: venda sem as cotas e desdobramento em dúvida."""
    mexidos = {o["ticker"] for o in rel["operacoes"]}
    for p in carteira.calcular(con, incluir_zeradas=True):
        if p.descoberta and p.ticker in mexidos:
            duvida(rel, f"{p.ticker}, venda em {dia_br(p.descoberta)}", "Você vendeu mais do que o site mostra que tinha nesse dia: falta uma "
                   "compra, ou um desdobramento, de antes. A quantidade de hoje pode estar errada.",
                   "Envie um arquivo que comece antes, ou lance à mão o que falta.")
    for a in carteira.automaticos(con):
        if frase := desdobramentos.compras_parecidas(a):
            duvida(rel, f"{a['ticker']}, {carteira.NOMES_ESPECIE[a['especie']].lower()} em {dia_br(a['data'])}",
                   "O site já tinha lançado esse evento sozinho.", frase)
    for d in carteira.desdobramentos_pendentes(con):
        if d["suspenso"]:
            duvida(rel, f"{d['ticker']}, desdobramento em {dia_br(d['data'])}", "O site tinha lançado esse evento, ele ficou em dúvida e saiu da "
                   "conta.", "Veja o aviso no alto de Investimentos.")


def importar_arquivo(con, caminho: Path | str, nome: str = "") -> dict:
    """Importa e devolve o que mostrar. Com `erro`, nada foi lido."""
    try:
        abas = ler_abas(caminho, ate=15)
    except ErroArquivo as e:
        return {"erro": f"{f'{nome[:60]}: ' if nome else ''}{e} {ACEITOS}"}
    da_b3 = "" if importar_planilha.reconhece(abas) else importar_b3.reconhece(abas)
    if not da_b3 and not importar_planilha.reconhece(abas):
        return {"erro": _o_que_achei(nome[:60], abas)}
    nao_lida = "" if da_b3 else importar_b3.reconhece(abas)
    with _uma_por_vez:
        rel = importar_b3.importar_b3(con, caminho) if da_b3 else importar_planilha.importar_planilha(con, caminho)
    desdobramentos.rever(con)
    _depois_de_gravar(con, rel)
    observacoes = rel["erros"] if da_b3 else importar_planilha.observacoes(rel)
    if nao_lida:
        observacoes.append(f"A aba de {nao_lida} da B3 dentro da planilha não foi lida. Para importar, envie o arquivo que você baixou da B3.")
    return {"erro": "", "fonte": f"{da_b3} da B3" if da_b3 else "Planilha Controle de Patrimônio",
            "lidas": rel["operacoes_lidas"] + rel["proventos_lidos"],
            "operacoes": sorted(rel["operacoes"], key=lambda o: o["data"], reverse=True), "operacoes_ja": rel["operacoes_ja_existiam"],
            "proventos": sorted(rel["proventos"], key=lambda p: p["data"], reverse=True), "proventos_ja": rel["proventos_ja_existiam"],
            "proventos_iguais": sorted(rel["proventos_iguais"], key=lambda p: p["data"], reverse=True), "voltaram": rel.get("voltaram", []),
            "completados": rel["proventos_completados"], "duvidas": rel["duvidas"], "outro_dia": rel["outro_dia"], "fora": _fora(rel),
            "observacoes": observacoes}
