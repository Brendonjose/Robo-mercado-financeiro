"""Lê o texto de um PDF num processo à parte, que ia.py interrompe se demorar.

O PDF vem de fora e pode ser feito para travar: aqui não há chave, banco nem o resto do robô. Recebe o PDF pela entrada
padrão e devolve o texto pela saída.   python -I ler_pdf.py LETRAS PAGINAS MEMORIA_EM_BYTES
"""

import io
import sys


def limitar_memoria(quanto: int) -> None:
    try:
        import resource
    except ImportError:                 # Windows: só o tempo é limitado
        return
    resource.setrlimit(resource.RLIMIT_AS, (quanto, quanto))


def ler(conteudo: bytes, letras: int, paginas_max: int) -> str:
    """Um pouco mais que `letras`, se houver, para quem chamou saber que foi cortado."""
    from pypdf import PdfReader
    texto = ""
    for n, pagina in enumerate(PdfReader(io.BytesIO(conteudo)).pages):
        if n == paginas_max:
            return texto.ljust(letras + 1)
        texto += pagina.extract_text() + "\n"
        if len(texto) > letras + 1:
            break
    return texto[:letras + 1]


if __name__ == "__main__":
    letras, paginas, memoria = map(int, sys.argv[1:4])
    limitar_memoria(memoria)
    sys.stdout.buffer.write(ler(sys.stdin.buffer.read(), letras, paginas).encode("utf-8", "replace"))
