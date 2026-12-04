"""Read VPS host metrics or request an operator-approved VPS operation."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import uuid

ACTIONS = ("backup-vps", "restart-vps-gateway")
ROOT = Path("/opt/data/access")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="Read the latest VPS host metrics.")
    commands.add_parser("request", help="Ask the operator to approve a VPS operation.").add_argument("action", choices=ACTIONS)
    commands.add_parser("result", help="Look up a request by ID.").add_argument("id")
    commands.add_parser("collect", help="Publish a host snapshot and collect one pending request.")
    commands.add_parser("respond", help="Record the outcome of an operator decision.")
    args = parser.parse_args()
    os.umask(0o077)
    ROOT.mkdir(exist_ok=True)
    with sqlite3.connect(ROOT / "queue.sqlite", timeout=10) as db:
        db.execute("CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, action TEXT, created INTEGER, result TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS snapshots (id INTEGER PRIMARY KEY, body TEXT)")
        now = int(time.time())
        if args.command == "status":
            row = db.execute("SELECT body FROM snapshots WHERE id=1").fetchone()
            return json.loads(row[0]) if row else {"status": "waiting for the Mac"}
        if args.command == "result":
            row = db.execute("SELECT result FROM requests WHERE id=?", (args.id,)).fetchone()
            return {"result": row[0] if row else "unknown"}
        db.execute("BEGIN IMMEDIATE")
        if args.command == "request":
            rid = uuid.uuid4().hex
            db.execute("INSERT INTO requests VALUES (?,?,?,?)", (rid, args.action, now, "pending"))
            return {"id": rid, "action": args.action, "result": "pending"}
        data = json.load(sys.stdin)
        if args.command == "respond":
            db.execute("UPDATE requests SET result=? WHERE id=?", (data["result"], data["id"]))
            return {}
        db.execute("INSERT OR REPLACE INTO snapshots VALUES (1,?)", (json.dumps(data),))
        db.execute("DELETE FROM requests WHERE created < ?", (now - 7 * 86400,))
        db.execute("UPDATE requests SET result='expired' WHERE result='pending' AND created < ?", (now - 300,))
        db.execute("UPDATE requests SET result='outcome unknown' WHERE result='under review' AND created < ?", (now - 1200,))
        row = db.execute("SELECT id,action FROM requests WHERE result='pending' ORDER BY created,rowid LIMIT 1").fetchone()
        if row:
            db.execute("UPDATE requests SET result='under review' WHERE id=?", (row[0],))
            return {"id": row[0], "action": row[1]}
        return {}


if __name__ == "__main__":
    print(json.dumps(main()))
