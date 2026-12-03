"""Compare portable user state to the native ZIP before making it active.

Runs as the agent UID inside a network-isolated admin container. Reports only counts.
"""

import shutil
import sqlite3
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

from hermes_cli.backup import _detect_prefix, _import_member_rel

root = Path("/opt/data")
counts = Counter()


def contents_equal(left, right):
    while True:
        a, b = left.read(1024 * 1024), right.read(1024 * 1024)
        if a != b:
            return False
        if not a:
            return True


def session_counts(db):
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as conn:
        tables = {
            r[0]
            for r in conn.execute("select name from sqlite_master where type='table'")
        }
        return {
            t: conn.execute("select count(*) from " + t).fetchone()[0]
            for t in ("sessions", "messages")
            if t in tables
        }


def compare(archive):
    prefix = _detect_prefix(archive)
    for info in archive.infolist():
        if info.is_dir():
            continue
        rel, skip = _import_member_rel(info.filename, prefix)
        if skip or not rel:
            counts["exclusoes_nativas"] += 1
            continue
        p = root.joinpath(rel)
        if not p.resolve().is_relative_to(root) or not p.is_file():
            raise ValueError("Arquivo portátil ausente")
        if p.name == "state.db":
            with tempfile.TemporaryDirectory() as stage:
                source = Path(stage) / "state.db"
                with archive.open(info) as a, source.open("wb") as b:
                    shutil.copyfileobj(a, b)
                before = session_counts(source)
                if before != session_counts(p):
                    raise ValueError("Quantidade de sessões ou mensagens diverge")
                counts.update(before)
        parts = Path(rel).parts
        fields = {
            "SOUL.md": "personalidades",
            ".env": "ambientes",
            "auth.json": "autenticacoes",
            "config.yaml": "configuracoes",
            "vault.key": "chaves_do_cofre",
            "vault.json.enc": "cofres",
        }
        category = fields.get(p.name)
        if not category:
            category = next(
                (
                    k
                    for k in ("skills", "memories", "cron", "sessions", "whatsapp")
                    if k in parts
                ),
                None,
            )
        if category and p.suffix != ".db":
            with archive.open(info) as a, p.open("rb") as b:
                if not contents_equal(a, b):
                    raise ValueError("Divergência no estado recuperado: " + category)
            counts["arquivos_" + category] += 1
        counts["arquivos_presentes"] += 1


if __name__ == "__main__":
    with zipfile.ZipFile("/export.zip") as z:
        compare(z)
    print("Validação do ZIP:", dict(sorted(counts.items())))
