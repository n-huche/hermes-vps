"""One-time import of the previous access queue and approval audit."""
from pathlib import Path
import sqlite3
import os

ACTIONS = {
    "reiniciar-gateway-vps": "restart-vps-gateway",
    "abrir-desktop-mac": "open-mac-desktop",
    "reiniciar-tunel-mac": "restart-mac-tunnel",
    "ler-arquivo-mac": "read-mac-file",
    "editar-arquivo-mac": "edit-mac-file",
    "criar-arquivo-mac": "create-mac-file",
    "lixeira-mac": "trash-mac-file",
}
RESULTS = {
    "pendente": "pending", "em análise": "under review", "concluído": "completed",
    "expirado": "expired", "recusado ou expirado": "declined or expired",
    "resultado indeterminado": "outcome unknown", "pedido repetido": "duplicate request",
    "operação desconhecida": "unknown operation", "falha ao confirmar execução": "execution unconfirmed",
}


def migrate(source, dest, *, audit):
    if not source.is_file():
        return
    dest.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as old, sqlite3.connect(dest) as new:
        new.execute("BEGIN IMMEDIATE")
        new.execute("CREATE TABLE IF NOT EXISTS migrations (name TEXT PRIMARY KEY)")
        if new.execute("SELECT 1 FROM migrations WHERE name='access-v1'").fetchone():
            return
        if audit:
            new.execute("CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, action TEXT, node TEXT, utc INTEGER, result TEXT)")
            rows = old.execute("SELECT id,acao,no,utc,resultado FROM pedidos")
        else:
            new.execute("CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, action TEXT, created INTEGER, result TEXT)")
            rows = old.execute("SELECT id,acao,criado,resultado FROM pedidos")
        for rid, action, *fields, result in rows:
            translated = (rid, ACTIONS.get(action, action), *fields, RESULTS.get(result, "legacy outcome"))
            placeholders = ",".join("?" for _ in translated)
            new.execute(f"INSERT OR IGNORE INTO requests VALUES ({placeholders})", translated)
        new.execute("INSERT INTO migrations VALUES ('access-v1')")


if __name__ == "__main__":
    os.umask(0o077)
    root = Path("/opt/data")
    migrate(root / "acesso-operador/fila.sqlite", root / "access/queue.sqlite", audit=False)
    # Preserve prior files outside skill discovery on the volume.
    archive = root / "access/legacy"
    for previous in ("skills/acesso-operador", "scripts/acesso-operador.py"):
        path = root / previous
        if path.exists():
            archive.mkdir(mode=0o700, parents=True, exist_ok=True)
            dest = archive / path.name
            if dest.exists():
                raise RuntimeError("An archived access installation already exists")
            path.rename(dest)
