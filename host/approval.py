"""Atende pedidos do Hermes na sessão gráfica do operador."""
import datetime as dt
import json
import os
import platform
import plistlib
import re
import resource
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

import control as c
import mac_files

LABEL = "ai.hermes.aprovacoes"
CLIENT = "/opt/data/scripts/acesso-operador.py"
ACTIONS = {
    **mac_files.ACTIONS,
    "backup-vps": "Fazer um backup da VPS e enviá-lo criptografado ao R2.",
    "reiniciar-gateway-vps": "Reiniciar o gateway na VPS. Conversas em andamento poderão ser interrompidas.",
    "abrir-desktop-mac": "Abrir o Hermes Desktop neste Mac.",
    "reiniciar-tunel-mac": "Reconectar o túnel do Desktop neste Mac. A conexão será interrompida por instantes.",
}
DIALOG = """
on run argv
    try
        set resp to display dialog (item 1 of argv) with title "Pedido do Hermes" buttons {"Recusar", "Autorizar"} default button "Recusar" cancel button "Recusar" giving up after 60
        if gave up of resp then return "recusar"
        return button returned of resp
    on error
        return "recusar"
    end try
end run
"""


def exchange(b, verb, body):
    cmd = c.ssh(b, "sudo", "-n", "docker", "exec", "-i", "--user", "10000:10000",
                "hermes", "/opt/hermes/.venv/bin/python", "-I", "-S", CLIENT, verb)
    # Only control metadata belongs here. File contents use a separately approved stream.
    limit = 16 * 1024
    def limit_reply():
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))

    with tempfile.TemporaryFile() as reply:
        c.run(cmd, input=json.dumps(body).encode(), stdout=reply, stderr=subprocess.DEVNULL,
              preexec_fn=limit_reply, timeout=15)
        if reply.tell() >= limit:
            raise ValueError("Resposta de controle excedeu o limite")
        reply.seek(0)
        value = json.load(reply)
    if not isinstance(value, dict):
        raise ValueError("Resposta de controle inválida")
    return value


def process():
    b = c.target()
    if b["host"].split(".")[0] != c.NAME:
        raise ValueError("Aguardando vínculo com a produção")
    remote = c.output(c.ssh(b, "python3", "-I", "-S", "-c",
        "import json,os,shutil; print(json.dumps([os.getloadavg()[0],shutil.disk_usage('/').free]))"))
    load, free = json.loads(remote)
    state = {
        "utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "mac": {"nome": platform.node(), "carga_1min": os.getloadavg()[0], "disco_livre_bytes": shutil.disk_usage(c.LOCAL).free},
        "vps": {"nome": b["host"], "carga_1min": load, "disco_livre_bytes": free},
    }
    request = exchange(b, "coletar", state)
    if not request:
        return
    rid, action = request.get("id"), request.get("acao")
    if not isinstance(rid, str) or not re.fullmatch("[a-f0-9]{32}", rid):
        raise ValueError("ID inválido")
    if not isinstance(action, str) or action not in ACTIONS:
        exchange(b, "responder", {"id": rid, "resultado": "operação desconhecida"})
        return
    # The audit is outside the agent and survives replays from restored backups.
    with sqlite3.connect(c.LOCAL / "aprovacoes.sqlite") as audit:
        audit.execute("CREATE TABLE IF NOT EXISTS pedidos (id TEXT PRIMARY KEY, acao TEXT, no TEXT, utc INTEGER, resultado TEXT)")
        if audit.execute("SELECT 1 FROM pedidos WHERE id=?", (rid,)).fetchone():
            exchange(b, "responder", {"id": rid, "resultado": "pedido repetido"})
            return
        audit.execute("INSERT INTO pedidos VALUES (?,?,?,?,?)", (rid, action, b["id"], int(time.time()), "em análise"))
        audit.commit()
        message = ACTIONS[action] + "\n\nVPS: " + b["host"] + "\nPedido: " + rid
        def ask(prompt):
            answer = subprocess.run(["/usr/bin/osascript", "-e", DIALOG, prompt],
                                    capture_output=True, timeout=70)
            return answer.returncode == 0 and answer.stdout.strip() == b"Autorizar"

        result, metadata = "recusado ou expirado", {}
        if action in mac_files.ACTIONS:
            def client(verb):
                return c.ssh(b, "sudo", "-n", "docker", "exec", "-i", "--user", "10000:10000",
                             "hermes", "/opt/hermes/.venv/bin/python", "-I", "-S", CLIENT, verb, rid)
            def receive(stream, size):
                # Bound the SSH writer to the byte count the operator approved.
                def limit_output():
                    resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
                c.run(client("baixar"), stdin=subprocess.DEVNULL, stdout=stream,
                      preexec_fn=limit_output, timeout=1800)

            try:
                result, metadata = mac_files.transfer(
                    request, audit, b["id"], ask,
                    lambda stream: c.run(client("armazenar"), stdin=stream, timeout=1800),
                    receive)
            except (OSError, ValueError, subprocess.SubprocessError):
                result = "falha ou prazo expirado na operação de arquivo"
        elif ask(message):
            try:
                if action in ("backup-vps", "reiniciar-gateway-vps"):
                    with c.exclusive(c.ssh(b)):
                        c.verify(b)
                        c.run(c.ssh(b, "sudo", "test", "!", "-e", "/var/lib/hermes-infra/inhibit"))
                        c.remote(b, "manual" if action == "backup-vps" else "restart-gateway", timeout=600)
                elif action == "abrir-desktop-mac":
                    c.run(["/usr/bin/open", "/Applications/Hermes Desktop.app"])
                elif action == "reiniciar-tunel-mac":
                    c.run(["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{c.DESKTOP_LABEL}"])
                    c.connect_desktop(b)
                result = "concluído"
            except (OSError, ValueError, subprocess.SubprocessError):
                result = "falha ao confirmar execução"
        audit.execute("UPDATE pedidos SET resultado=? WHERE id=?", (result, rid))
        audit.commit()
    exchange(b, "responder", {"id": rid, "resultado": result, **metadata})


def install():
    b = c.target()
    if b["host"].split(".")[0] != c.NAME:
        raise ValueError("Instale na produção ativa")
    sources = {"scripts/acesso-operador.py": "acesso.py", "skills/acesso-operador/SKILL.md": "SKILL.md"}
    payload = {dest: (c.ROOT / "hermes/acesso" / src).read_text() for dest, src in sources.items()}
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
    plist = c.DESKTOP_PLIST.with_name(LABEL + ".plist")
    job = dict(Label=LABEL, RunAtLoad=True, StartInterval=30,
               ProgramArguments=[str(c.VENV / "python"), str(c.ROOT / "host/approval.py")],
               EnvironmentVariables={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin",
                                     "SSH_KEY": str(c.IDENTITY)})
    domain = "gui/" + str(os.getuid())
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
