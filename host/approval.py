"""Review Hermes requests in the operator’s macOS session."""
import datetime as dt
import json
import os
import plistlib
import re
import resource
import sqlite3
import subprocess
import sys
import tempfile
import time

import control as c
from access_upgrade import migrate

LABEL = "ai.hermes.approvals"
CLIENT = "/opt/data/scripts/access.py"
ACTIONS = {
    "backup-vps": "Back up the VPS and upload the encrypted backup to R2.",
    "restart-vps-gateway": "Restart the VPS gateway. Active conversations may be interrupted.",
}
DIALOG = """
on run argv
    try
        set resp to display dialog (item 1 of argv) with title "Hermes request" buttons {"Decline", "Approve"} default button "Decline" cancel button "Decline" giving up after 60
        if gave up of resp then return "decline"
        return button returned of resp
    on error
        return "decline"
    end try
end run
"""


def exchange(b, verb, body):
    cmd = c.ssh(b, "sudo", "-n", "docker", "exec", "-i", "--user", "10000:10000",
                "hermes", "/opt/hermes/.venv/bin/python", "-I", "-S", CLIENT, verb)
    # Only control metadata belongs here.
    limit = 16 * 1024
    def limit_reply():
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))

    with tempfile.TemporaryFile() as reply:
        c.run(cmd, input=json.dumps(body).encode(), stdout=reply, stderr=subprocess.DEVNULL,
              preexec_fn=limit_reply, timeout=15)
        if reply.tell() >= limit:
            raise ValueError("Control response exceeded the size limit")
        reply.seek(0)
        value = json.load(reply)
    if not isinstance(value, dict):
        raise ValueError("Invalid control response")
    return value


def process():
    b = c.target()
    if b["host"].split(".")[0] != c.NAME:
        raise ValueError("Waiting for a verified production binding")
    remote = c.output(c.ssh(b, "python3", "-I", "-S", "-c",
        "import json,os,shutil; print(json.dumps([os.getloadavg()[0],shutil.disk_usage('/').free]))"))
    load, free = json.loads(remote)
    state = {
        "utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "vps": {"name": b["host"], "load_1m": load, "free_disk_bytes": free},
    }
    request = exchange(b, "collect", state)
    if not request:
        return
    rid, action = request.get("id"), request.get("action")
    if not isinstance(rid, str) or not re.fullmatch("[a-f0-9]{32}", rid):
        raise ValueError("Invalid request ID")
    if not isinstance(action, str) or action not in ACTIONS:
        exchange(b, "respond", {"id": rid, "result": "unknown operation"})
        return
    # The audit is outside the agent and survives replays from restored backups.
    with sqlite3.connect(c.LOCAL / "approvals.sqlite") as audit:
        audit.execute("CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, action TEXT, node TEXT, utc INTEGER, result TEXT)")
        if audit.execute("SELECT 1 FROM requests WHERE id=?", (rid,)).fetchone():
            exchange(b, "respond", {"id": rid, "result": "duplicate request"})
            return
        audit.execute("INSERT INTO requests VALUES (?,?,?,?,?)", (rid, action, b["id"], int(time.time()), "under review"))
        audit.commit()
        message = ACTIONS[action] + "\n\nVPS: " + b["host"] + "\nRequest: " + rid
        def ask(prompt):
            answer = subprocess.run(["/usr/bin/osascript", "-e", DIALOG, prompt],
                                    capture_output=True, timeout=70)
            return answer.returncode == 0 and answer.stdout.strip() == b"Approve"

        result = "declined or expired"
        if ask(message):
            try:
                with c.exclusive(c.ssh(b)):
                    c.verify(b)
                    c.run(c.ssh(b, "sudo", "test", "!", "-e", "/var/lib/hermes-infra/inhibit"))
                    c.remote(b, "manual" if action == "backup-vps" else "restart-gateway", timeout=600)
                result = "completed"
            except (OSError, ValueError, subprocess.SubprocessError):
                result = "execution unconfirmed"
        audit.execute("UPDATE requests SET result=? WHERE id=?", (result, rid))
        audit.commit()
    exchange(b, "respond", {"id": rid, "result": result})


def install():
    b = c.target()
    if b["host"].split(".")[0] != c.NAME:
        raise ValueError("Install on the active production VPS")
    sources = {"scripts/access.py": "access.py", "skills/access/SKILL.md": "SKILL.md"}
    payload = {dest: (c.ROOT / "hermes/access" / src).read_text() for dest, src in sources.items()}
    write_files = """from pathlib import Path
import os,sys,json,tempfile
for name,content in json.load(sys.stdin).items():
    path = Path('/opt/data') / name
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
        f.write(content)
    os.replace(f.name,path)
"""
    c.run(c.ssh(b, "sudo", "docker", "exec", "-i", "--user", "10000:10000", "hermes",
                "/opt/hermes/.venv/bin/python", "-I", "-S", "-c", write_files),
          input=json.dumps(payload).encode())
    domain = f"gui/{os.getuid()}"
    previous = c.DESKTOP_PLIST.with_name("ai.hermes.aprovacoes.plist")
    if previous.exists():
        old_job = plistlib.loads(previous.read_bytes())
        if old_job.get("ProgramArguments") != [str(c.VENV / "python"), str(c.ROOT / "host/approval.py")]:
            raise ValueError("The previous approval service belongs to a different installation")
        old_service = domain + "/" + previous.stem
        if subprocess.run(["launchctl", "print", old_service], capture_output=True).returncode == 0:
            c.run(["launchctl", "bootout", old_service])
        previous.unlink()
    migrate(c.LOCAL / "aprovacoes.sqlite", c.LOCAL / "approvals.sqlite", audit=True)
    c.run(c.ssh(b, "sudo", "docker", "exec", "-i", "--user", "10000:10000", "hermes",
                "/opt/hermes/.venv/bin/python", "-I", "-S", "-"),
          input=(c.ROOT / "host/access_upgrade.py").read_bytes())
    plist = c.DESKTOP_PLIST.with_name(LABEL + ".plist")
    job = dict(Label=LABEL, RunAtLoad=True, StartInterval=30,
               ProgramArguments=[str(c.VENV / "python"), str(c.ROOT / "host/approval.py")],
               EnvironmentVariables={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin",
                                     "SSH_KEY": str(c.IDENTITY)})
    service = domain + "/" + LABEL
    loaded = subprocess.run(["launchctl", "print", service], capture_output=True).returncode == 0
    if not plist.exists() or plistlib.loads(plist.read_bytes()) != job:
        if loaded:
            c.run(["launchctl", "bootout", service])
            loaded = False
        plist.parent.mkdir(parents=True, exist_ok=True)
        c.atomic(plist, plistlib.dumps(job).decode())
    if not loaded:
        c.run(["launchctl", "bootstrap", domain, plist])


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["install"]:
            install()
        else:
            process()
    except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error) as exc:
        sys.exit(type(exc).__name__)
