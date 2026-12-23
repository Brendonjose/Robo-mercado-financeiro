"""Backup diário dos bancos (robo.db, pessoal.db e longo_prazo.db) e dos modelos treinados.

1. Faz uma cópia segura do banco (sem travar o robô) e junta com a pasta models/ num .tar.gz.
2. Guarda as 7 últimas cópias em data/backups/ (no próprio servidor).
3. Se BACKUP_BUCKET estiver no .env, envia para o S3 da AWS e apaga lá as com mais de 30 dias.
   O servidor usa a "função" (IAM role) da máquina: nenhuma chave da AWS fica no .env.

Uso:  python -m comum.backup
"""

from __future__ import annotations

import logging
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from comum import avisos
from comum.config import RAIZ, carregar_env, env
from comum.estado import CAMINHO_PADRAO, FUSO
from comum.logs import configurar_logs

log = logging.getLogger("backup")
PASTA_LOCAL = RAIZ / "data" / "backups"
PASTA_MODELOS = RAIZ / "models"
PREFIXO = "robo-trader/"
MANTER_LOCAL = 7
MANTER_DIAS_S3 = 30


def copiar_banco(origem: Path, destino: Path) -> None:
    """Cópia consistente do SQLite, mesmo com o robô usando o banco ao mesmo tempo."""
    o, d = sqlite3.connect(origem), sqlite3.connect(destino)
    try:
        o.backup(d)
    finally:
        d.close()
        o.close()


def _juntar_longo_prazo(tar: tarfile.TarFile, origem: Path, tmp: Path) -> None:
    """Dados públicos, que dá para baixar de novo: se o arquivo estiver ruim, avisa e segue sem ele."""
    copia = tmp / origem.name
    try:
        copiar_banco(origem, copia)
    except (sqlite3.Error, OSError) as e:
        texto = f"Backup feito sem o {origem.name}, que não pôde ser lido: {e}"
        log.warning(texto)
        avisos.enviar(f"⚠️ {texto}")
        return
    tar.add(copia, arcname=origem.name)


def montar_pacote(banco: Path = CAMINHO_PADRAO, modelos: Path = PASTA_MODELOS,
                  pasta: Path = PASTA_LOCAL, quando: datetime | None = None) -> Path:
    quando = quando or datetime.now(FUSO)
    pasta.mkdir(parents=True, exist_ok=True)
    pacote = pasta / f"robo_{quando:%Y-%m-%d_%H%M}.tar.gz"
    parcial = pacote.with_name(pacote.name + ".parcial")      # só ganha o nome final depois de pronto
    try:
        with tempfile.TemporaryDirectory() as pasta_tmp, tarfile.open(parcial, "w:gz") as tar:
            tmp = Path(pasta_tmp)
            copiar_banco(banco, tmp / "robo.db")
            tar.add(tmp / "robo.db", arcname="robo.db")
            if modelos.exists():
                tar.add(modelos, arcname="models")
            pessoal = banco.parent / "pessoal.db"     # finanças, dívidas e investimentos
            if pessoal.exists():
                copiar_banco(pessoal, tmp / "pessoal.db")
                tar.add(tmp / "pessoal.db", arcname="pessoal.db")
            longo_prazo = banco.parent / "longo_prazo.db"
            if longo_prazo.exists():
                _juntar_longo_prazo(tar, longo_prazo, tmp)
        parcial.replace(pacote)
    finally:
        parcial.unlink(missing_ok=True)
    return pacote


def limpar_local(pasta: Path = PASTA_LOCAL, manter: int = MANTER_LOCAL) -> list[Path]:
    antigos = sorted(pasta.glob("robo_*.tar.gz"))[:-manter]
    for a in antigos:
        a.unlink()
    return antigos


def enviar_s3(pacote: Path, bucket: str, cliente) -> str:
    chave = PREFIXO + pacote.name
    cliente.upload_file(str(pacote), bucket, chave)
    return chave


def limpar_s3(bucket: str, cliente, dias: int = MANTER_DIAS_S3, agora: datetime | None = None) -> list[str]:
    limite = (agora or datetime.now(timezone.utc)) - timedelta(days=dias)
    resp = cliente.list_objects_v2(Bucket=bucket, Prefix=PREFIXO)
    velhos = [o["Key"] for o in resp.get("Contents", []) if o["LastModified"] < limite]
    for chave in velhos:
        cliente.delete_object(Bucket=bucket, Key=chave)
    return velhos


def rodar(cliente=None) -> str:
    pacote = montar_pacote()
    limpar_local()
    tamanho = pacote.stat().st_size / 1e6
    bucket = env("BACKUP_BUCKET")
    if not bucket:
        return f"Backup local: {pacote.name} ({tamanho:.1f} MB). S3 não configurado (BACKUP_BUCKET vazio)."
    if cliente is None:
        import boto3
        cliente = boto3.client("s3", region_name=env("BACKUP_REGIAO", "us-east-2"))
    chave = enviar_s3(pacote, bucket, cliente)
    apagados = limpar_s3(bucket, cliente)
    return f"Backup enviado: s3://{bucket}/{chave} ({tamanho:.1f} MB); {len(apagados)} antigo(s) apagado(s)."


def main() -> int:
    carregar_env()
    configurar_logs("backup.log")
    try:
        texto = rodar()
    except Exception as e:
        if type(e).__name__ == "NoCredentialsError":
            texto = ("Backup local feito, mas o envio ao S3 falhou: o servidor não tem permissão da AWS. "
                     "Entregue a função robo-backup-servidor ao servidor (Guia 10, passo 3.3).")
            log.error(texto)
            avisos.enviar(f"⚠️ {texto}")
            print(texto)
            return 1
        log.exception("backup falhou")
        avisos.enviar(f"⚠️ Backup diário falhou: {type(e).__name__}: {str(e)[:200]}")
        print(f"Backup falhou: {e}")
        return 1
    log.info(texto)
    print(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
