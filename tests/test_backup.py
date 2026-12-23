"""Backup: cópia consistente do banco, pacote com modelos, limpeza local e no S3 (com S3 falso)."""

import sqlite3
import tarfile
from datetime import datetime, timedelta, timezone

import pytest

from comum import backup as B


class S3Falso:
    def __init__(self):
        self.objetos = {}

    def upload_file(self, arquivo, bucket, chave):
        self.objetos[chave] = datetime.now(timezone.utc)

    def list_objects_v2(self, Bucket, Prefix):
        return {"Contents": [{"Key": k, "LastModified": d} for k, d in self.objetos.items()
                             if k.startswith(Prefix)]}

    def delete_object(self, Bucket, Key):
        del self.objetos[Key]


def _banco(tmp_path):
    caminho = tmp_path / "robo.db"
    with sqlite3.connect(caminho) as c:
        c.execute("CREATE TABLE t (x INTEGER)")
        c.execute("INSERT INTO t VALUES (42)")
    return caminho


def test_pacote_tem_banco_e_modelos(tmp_path):
    modelos = tmp_path / "models"
    modelos.mkdir()
    (modelos / "logistica.json").write_text("{}")
    pacote = B.montar_pacote(_banco(tmp_path), modelos, tmp_path / "bk")
    with tarfile.open(pacote) as tar:
        nomes = tar.getnames()
        tar.extract("robo.db", tmp_path / "x", filter="data")
    assert "robo.db" in nomes and "models/logistica.json" in nomes
    with sqlite3.connect(tmp_path / "x" / "robo.db") as c:
        assert c.execute("SELECT x FROM t").fetchone()[0] == 42


def test_mantem_so_as_ultimas_copias_locais(tmp_path):
    pasta = tmp_path / "bk"
    pasta.mkdir()
    for d in range(10):
        (pasta / f"robo_2026-12-{d + 10:02d}_2330.tar.gz").write_text("x")
    apagados = B.limpar_local(pasta, manter=7)
    assert len(apagados) == 3 and len(list(pasta.glob("*.tar.gz"))) == 7
    assert not (pasta / "robo_2026-12-10_2330.tar.gz").exists()


def test_envia_ao_s3_e_apaga_os_velhos(tmp_path):
    s3 = S3Falso()
    s3.objetos["robo-trader/robo_velho.tar.gz"] = datetime.now(timezone.utc) - timedelta(days=40)
    s3.objetos["outra-pasta/nao_mexe.txt"] = datetime.now(timezone.utc) - timedelta(days=90)
    pacote = B.montar_pacote(_banco(tmp_path), tmp_path / "sem_modelos", tmp_path / "bk")
    chave = B.enviar_s3(pacote, "meu-bucket", s3)
    apagados = B.limpar_s3("meu-bucket", s3)
    assert chave in s3.objetos and apagados == ["robo-trader/robo_velho.tar.gz"]
    assert "outra-pasta/nao_mexe.txt" in s3.objetos


def test_sem_bucket_faz_so_local(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKUP_BUCKET", "")
    monkeypatch.setattr(B, "PASTA_LOCAL", tmp_path / "bk")
    monkeypatch.setattr(B.montar_pacote, "__defaults__", (_banco(tmp_path), tmp_path / "m", tmp_path / "bk", None))
    monkeypatch.setattr(B.limpar_local, "__defaults__", (tmp_path / "bk", 7))
    texto = B.rodar()
    assert "Backup local" in texto and "não configurado" in texto


def test_pacote_inclui_banco_pessoal(tmp_path):
    import sqlite3
    import tarfile
    banco = _banco(tmp_path)
    with sqlite3.connect(banco.parent / "pessoal.db") as c:
        c.execute("CREATE TABLE t (x)")
    pacote = B.montar_pacote(banco, tmp_path / "sem_modelos", tmp_path / "bk")
    with tarfile.open(pacote) as tar:
        assert "pessoal.db" in tar.getnames()


def test_pacote_inclui_banco_do_longo_prazo(tmp_path):
    banco = _banco(tmp_path)
    with sqlite3.connect(banco.parent / "longo_prazo.db") as c:
        c.execute("CREATE TABLE t (x)")
        c.execute("INSERT INTO t VALUES (7)")
    pacote = B.montar_pacote(banco, tmp_path / "sem_modelos", tmp_path / "bk")
    with tarfile.open(pacote) as tar:
        tar.extract("longo_prazo.db", tmp_path / "x", filter="data")
    with sqlite3.connect(tmp_path / "x" / "longo_prazo.db") as c:
        assert c.execute("SELECT x FROM t").fetchone()[0] == 7


def test_banco_do_longo_prazo_quebrado_nao_impede_os_outros(tmp_path, caplog):
    banco = _banco(tmp_path)
    with sqlite3.connect(tmp_path / "pessoal.db") as c:
        c.execute("CREATE TABLE t (x)")
    (tmp_path / "longo_prazo.db").write_bytes(b"isto nao e um banco" * 500)
    pacote = B.montar_pacote(banco, tmp_path / "sem_modelos", tmp_path / "bk")
    with tarfile.open(pacote) as tar:
        assert sorted(tar.getnames()) == ["pessoal.db", "robo.db"]
    assert "longo_prazo.db" in caplog.text


def test_banco_pessoal_quebrado_da_erro_e_nao_deixa_pacote_pela_metade(tmp_path):
    banco = _banco(tmp_path)
    (tmp_path / "pessoal.db").write_bytes(b"isto nao e um banco" * 500)
    with pytest.raises(sqlite3.DatabaseError):
        B.montar_pacote(banco, tmp_path / "sem_modelos", tmp_path / "bk")
    assert list((tmp_path / "bk").iterdir()) == []
