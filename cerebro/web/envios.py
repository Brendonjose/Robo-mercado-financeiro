"""Arquivos enviados (extrato e planilha) enquanto a pessoa confere.

O resultado da importação de investimentos também fica aqui, para a página poder ser recarregada.

O arquivo em si nunca é gravado: guardamos só as linhas lidas dele, numa pasta temporária que só o dono do
serviço abre. Some ao gravar ou cancelar; o que for abandonado é apagado depois de duas horas.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import time
import zipfile
from io import BytesIO
from pathlib import Path

PASTA = Path(tempfile.gettempdir()) / "meu-patrimonio-envios"
LIMITE = 5_000_000                      # bytes
LIMITE_ABERTO = 60_000_000              # a planilha é um zip: tamanho dela depois de aberta
VALIDADE = 2 * 60 * 60                  # segundos
SEM_GUARDAR = {"Cache-Control": "no-store"}      # o botão Voltar pede a conferência de novo, em vez de mostrar a antiga
VENCIDO = "Este arquivo já foi salvo ou cancelado, ou passou de duas horas esperando. Envie o arquivo de novo só se não salvou."


def aviso_grande(limite: int, conselho: str = "") -> str:
    return f"O arquivo passa de {limite // 1_000_000} MB. {conselho}".strip()


def campo_arquivo(conselho: str = "", limite: int = LIMITE) -> dict:
    """Atributos do <input type="file">: site.js avisa, antes de enviar, com o mesmo texto do servidor."""
    return {"data-limite": limite, "data-limite-aviso": aviso_grande(limite, conselho)}


def receber(arquivo, conselho: str = "") -> tuple[str, bytes]:
    """(nome, conteúdo) do campo de arquivo; ValueError se está vazio ou é grande demais (`conselho`: o que fazer aí)."""
    nome = getattr(arquivo, "filename", "") or ""
    conteudo = arquivo.file.read(LIMITE + 1) if nome else b""
    if not conteudo:
        raise ValueError("O arquivo veio vazio. Escolha o arquivo e envie de novo.")
    if len(conteudo) > LIMITE:
        raise ValueError(aviso_grande(LIMITE, conselho))
    try:
        aberto = sum(x.file_size for x in zipfile.ZipFile(BytesIO(conteudo)).infolist())
    except zipfile.BadZipFile:          # não é planilha, ou está estragada: quem lê explica
        aberto = 0
    if aberto > LIMITE_ABERTO:
        raise ValueError("A planilha é grande demais. Envie uma cópia só com a aba das dívidas.")
    return nome, conteudo


def _caminho(envio: str) -> Path | None:
    return PASTA / f"{envio}.json" if re.fullmatch(r"[0-9a-f]{32}", envio or "", flags=re.ASCII) else None


def limpar() -> None:
    for velho in PASTA.glob("*.json"):
        try:
            if time.time() - velho.stat().st_mtime > VALIDADE:
                velho.unlink()
        except FileNotFoundError:       # outro pedido apagou antes
            pass


def guardar(dados: dict, envio: str | None = None) -> str:
    """Guarda e devolve o código do envio. Com `envio`, troca o que estava guardado."""
    PASTA.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(PASTA, 0o700)
    limpar()
    envio = envio or secrets.token_hex(16)
    provisorio = PASTA / f"{envio}.novo"
    provisorio.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    os.replace(provisorio, PASTA / f"{envio}.json")
    return envio


def ler(envio: str) -> dict | None:
    """O que foi guardado; None se o código não existe ou venceu."""
    limpar()
    caminho = _caminho(envio)
    try:
        return json.loads(caminho.read_text(encoding="utf-8")) if caminho else None
    except FileNotFoundError:
        return None


def apagar(envio: str) -> None:
    caminho = _caminho(envio)
    if caminho:
        caminho.unlink(missing_ok=True)
