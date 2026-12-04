"""Cliente do Hermes. O Mac lê a fila por SSH e decide cada operação."""
import argparse
import json
import os
import re
import shutil
import sqlite3
import tempfile
import sys
import time
import uuid
from pathlib import Path

ACOES = ("backup-vps", "reiniciar-gateway-vps", "abrir-desktop-mac", "reiniciar-tunel-mac")
ROOT = Path("/opt/data/acesso-operador")


FILES = Path("/tmp") / f"hermes-arquivos-{os.getuid()}"
FILE_ACTIONS = ("ler-arquivo-mac", "editar-arquivo-mac", "criar-arquivo-mac", "lixeira-mac")


def blob(rid, suffix):
    if not re.fullmatch("[a-f0-9]{32}", rid):
        raise ValueError("ID inválido")
    FILES.mkdir(mode=0o700, exist_ok=True)
    if FILES.is_symlink() or FILES.stat().st_uid != os.getuid() or FILES.stat().st_mode & 0o077:
        raise ValueError("Diretório temporário inseguro")
    return FILES / (rid + suffix)


def save_blob(rid, suffix, stream):
    dest = blob(rid, suffix)
    with tempfile.NamedTemporaryFile(dir=FILES, delete=False) as out:
        try:
            shutil.copyfileobj(stream, out)
            out.flush()
            os.replace(out.name, dest)
        finally:
            Path(out.name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="cmd", required=True)
    cmds.add_parser("estado")
    cmds.add_parser("solicitar").add_argument("acao", choices=ACOES)
    cmds.add_parser("resultado").add_argument("id")
    cmds.add_parser("coletar")
    cmds.add_parser("responder")
    for action in FILE_ACTIONS:
        sub = cmds.add_parser(action)
        sub.add_argument("leitura" if action == "editar-arquivo-mac" else "nome")
        if action in ("criar-arquivo-mac", "editar-arquivo-mac"):
            sub.add_argument("proposta", type=Path)
    for verb in ("armazenar", "baixar"):
        cmds.add_parser(verb).add_argument("id")
    args = parser.parse_args()
    os.umask(0o077)
    if args.cmd == "armazenar":
        save_blob(args.id, ".recebido", sys.stdin.buffer)
        return
    if args.cmd == "baixar":
        with blob(args.id, ".proposta").open("rb") as src:
            shutil.copyfileobj(src, sys.stdout.buffer)
        return
    ROOT.mkdir(exist_ok=True)
    with sqlite3.connect(ROOT / "fila.sqlite", timeout=10) as db:
        db.execute("CREATE TABLE IF NOT EXISTS pedidos (id TEXT PRIMARY KEY, acao TEXT, criado INTEGER, resultado TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS estado (id INTEGER PRIMARY KEY, dados TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS arquivos (id TEXT PRIMARY KEY, nome TEXT, leitura TEXT)")
        now = int(time.time())
        if args.cmd == "estado":
            row = db.execute("SELECT dados FROM estado WHERE id=1").fetchone()
            return json.loads(row[0]) if row else {"estado": "aguardando Mac"}
        if args.cmd == "resultado":
            row = db.execute("SELECT resultado FROM pedidos WHERE id=?", (args.id,)).fetchone()
            result = {"resultado": row[0] if row else "desconhecido"}
            if row and row[0] == "concluído":
                meta = db.execute("SELECT nome FROM arquivos JOIN pedidos USING(id) WHERE id=? AND acao='ler-arquivo-mac'", (args.id,)).fetchone()
                if meta:
                    path = blob(args.id, ".recebido")
                    result.update(nome=meta[0], arquivo=str(path) if path.is_file() else None)
            return result
        if args.cmd == "solicitar" or args.cmd in FILE_ACTIONS:
            request_id = uuid.uuid4().hex
            action = getattr(args, "acao", args.cmd)
            if args.cmd in FILE_ACTIONS:
                if hasattr(args, "proposta"):
                    with args.proposta.open("rb") as src:
                        save_blob(request_id, ".proposta", src)
                db.execute("INSERT INTO arquivos VALUES (?,?,?)", (request_id, getattr(args, "nome", None), getattr(args, "leitura", None)))
            db.execute("INSERT INTO pedidos VALUES (?,?,?,?)", (request_id, action, int(time.time()), "pendente"))
            return {"id": request_id, "acao": action, "resultado": "pendente"}
        data = json.load(sys.stdin)
        db.execute("BEGIN IMMEDIATE")
        if args.cmd == "responder":
            if "nome" in data:
                db.execute("UPDATE arquivos SET nome=? WHERE id=?", (data["nome"], data["id"]))
            db.execute("UPDATE pedidos SET resultado=? WHERE id=?", (data["resultado"], data["id"]))
            return {}
        db.execute("INSERT OR REPLACE INTO estado VALUES (1,?)", (json.dumps(data),))
        stale = db.execute("SELECT id FROM arquivos JOIN pedidos USING(id) WHERE criado < ?", (now - 86400,)).fetchall()
        for (rid,) in stale:
            for suffix in (".proposta", ".recebido"):
                blob(rid, suffix).unlink(missing_ok=True)
            db.execute("DELETE FROM arquivos WHERE id=?", (rid,))
        db.execute("DELETE FROM pedidos WHERE criado < ?", (now - 7 * 86400,))
        db.execute("UPDATE pedidos SET resultado='expirado' WHERE resultado='pendente' AND criado < ?", (now - 300,))
        db.execute("UPDATE pedidos SET resultado='resultado indeterminado' WHERE resultado='em análise' AND criado < ?", (now - 1200,))
        row = db.execute("SELECT id,acao FROM pedidos WHERE resultado='pendente' ORDER BY criado,rowid LIMIT 1").fetchone()
        if row:
            db.execute("UPDATE pedidos SET resultado='em análise' WHERE id=?", (row[0],))
            request = {"id": row[0], "acao": row[1]}
            meta = db.execute("SELECT nome,leitura FROM arquivos WHERE id=?", (row[0],)).fetchone()
            if meta:
                request.update(nome=meta[0], leitura=meta[1])
            if row[1] in ("editar-arquivo-mac", "criar-arquivo-mac"):
                proposal = blob(row[0], ".proposta")
                request["bytes"] = proposal.stat().st_size if proposal.is_file() else None
            return request
        return {}


if __name__ == "__main__":
    result = main()
    if result is not None:
        print(json.dumps(result, ensure_ascii=False))
