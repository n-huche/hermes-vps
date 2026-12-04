"""Cliente do Hermes. O Mac lê a fila por SSH e decide cada operação."""
import argparse
import json
import os
import sqlite3
import sys
import time
import uuid
from pathlib import Path

ACOES = ("backup-vps", "reiniciar-gateway-vps", "abrir-desktop-mac", "reiniciar-tunel-mac")
ROOT = Path("/opt/data/acesso-operador")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="cmd", required=True)
    cmds.add_parser("estado")
    cmds.add_parser("solicitar").add_argument("acao", choices=ACOES)
    cmds.add_parser("resultado").add_argument("id")
    cmds.add_parser("coletar")
    cmds.add_parser("responder")
    args = parser.parse_args()
    os.umask(0o077)
    ROOT.mkdir(exist_ok=True)
    with sqlite3.connect(ROOT / "fila.sqlite", timeout=10) as db:
        db.execute("CREATE TABLE IF NOT EXISTS pedidos (id TEXT PRIMARY KEY, acao TEXT, criado INTEGER, resultado TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS estado (id INTEGER PRIMARY KEY, dados TEXT)")
        now = int(time.time())
        if args.cmd == "estado":
            row = db.execute("SELECT dados FROM estado WHERE id=1").fetchone()
            return json.loads(row[0]) if row else {"estado": "aguardando Mac"}
        if args.cmd == "resultado":
            row = db.execute("SELECT resultado FROM pedidos WHERE id=?", (args.id,)).fetchone()
            return {"resultado": row[0] if row else "desconhecido"}
        db.execute("BEGIN IMMEDIATE")
        if args.cmd == "solicitar":
            request_id = uuid.uuid4().hex
            db.execute("INSERT INTO pedidos VALUES (?,?,?,?)", (request_id, args.acao, now, "pendente"))
            return {"id": request_id, "acao": args.acao, "resultado": "pendente"}
        data = json.load(sys.stdin)
        if args.cmd == "responder":
            db.execute("UPDATE pedidos SET resultado=? WHERE id=?", (data["resultado"], data["id"]))
            return {}
        db.execute("INSERT OR REPLACE INTO estado VALUES (1,?)", (json.dumps(data),))
        db.execute("DELETE FROM pedidos WHERE criado < ?", (now - 7 * 86400,))
        db.execute("UPDATE pedidos SET resultado='expirado' WHERE resultado='pendente' AND criado < ?", (now - 300,))
        db.execute("UPDATE pedidos SET resultado='resultado indeterminado' WHERE resultado='em análise' AND criado < ?", (now - 1200,))
        row = db.execute("SELECT id,acao FROM pedidos WHERE resultado='pendente' ORDER BY criado,rowid LIMIT 1").fetchone()
        if row:
            db.execute("UPDATE pedidos SET resultado='em análise' WHERE id=?", (row[0],))
            return {"id": row[0], "acao": row[1]}
        return {}


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False))
