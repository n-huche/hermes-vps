"""Connect the Hermes SFTP client to ~/hermes-workspace on the Mac and install the access skill."""
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess


LABEL = "ai.hermes.workspace"


def ensure_rclone():
    binary = shutil.which("rclone")
    if binary:
        return binary
    brew = shutil.which("brew")
    if not brew:
        raise ValueError("Instale o Homebrew ou o rclone e repita make workspace")
    print("Instalando o rclone pelo Homebrew...", flush=True)
    subprocess.run([brew, "install", "rclone"], check=True)
    binary = shutil.which("rclone")
    if not binary:
        raise ValueError("O rclone não foi encontrado no PATH após a instalação pelo Homebrew")
    return binary


def stop(c):
    service = f"gui/{os.getuid()}/{LABEL}"
    if subprocess.run(["launchctl", "print", service], capture_output=True).returncode == 0:
        c.run(["launchctl", "bootout", service])


def firewall(c, b, ip=""):
    bridge = ""
    if ip:
        network = c.output(c.ssh(b, "sudo", "-n", "docker", "network", "inspect",
                                 "--format", "{{.Id}}", "hermes_default"))
        if not re.fullmatch("[a-f0-9]{64}", network):
            raise ValueError("Rede Docker do Hermes não identificada")
        bridge = "br-" + network[:12]
    c.play("host/workspace.yml", b["host"], "admin", b["id"],
           workspace_ip=str(ip), workspace_bridge=bridge)


def configure(c, enable):
    if not enable:
        stop(c)
        (c.AGENTS / (LABEL + ".plist")).unlink(missing_ok=True)
        (c.LOCAL / "workspace/authorized_keys").unlink(missing_ok=True)
        print("Acesso ao workspace desligado neste Mac. Arquivos preservados.")
    b = c.target()
    if c.short(c.verify(b)["DNSName"]) != c.NAME:
        raise ValueError("O workspace requer a VPS de produção")
    if not enable:
        firewall(c, b)
        return
    root = Path.home() / "hermes-workspace"
    root.mkdir(mode=0o700, exist_ok=True)
    if root.is_symlink() or root.resolve() != root or root.stat().st_uid != os.getuid():
        raise ValueError("O workspace deve ser uma pasta do operador, sem links simbólicos")
    ip = ipaddress.IPv4Address(c.output(["tailscale", "ip", "-4"]))
    if ip not in ipaddress.IPv4Network("100.64.0.0/10"):
        raise ValueError("Endereço fora da tailnet")
    binary = ensure_rclone()
    state = c.LOCAL / "workspace"
    state.mkdir(mode=0o700, exist_ok=True)
    host_key = state / "host_ed25519"
    if not host_key.exists():
        c.run(["/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", host_key])
    public = c.output(["/usr/bin/ssh-keygen", "-y", "-f", host_key]).split()[:2]
    remote_dir = "/opt/data/credentials/mac-workspace"
    identity = remote_dir + "/id_ed25519"
    container = ["sudo", "-n", "docker", "exec", "-i", "--user", "10000:10000", "hermes"]
    # Only the public key crosses SSH. Old backups used a different client key.
    c.run(c.ssh(b, *container, "sh", "-ec", """
        umask 077
        mkdir -p "$1"
        if ! test -e "$2"; then
            ssh-keygen -q -t ed25519 -N '' -f "$2"
        fi
    """, "workspace", remote_dir, identity), stdin=subprocess.DEVNULL)
    agent_key = c.output(c.ssh(b, *container, "ssh-keygen", "-y", "-P", "", "-f", identity)).split()[:2]
    if len(agent_key) != 2 or agent_key[0] != "ssh-ed25519" or not re.fullmatch("[a-zA-Z0-9+/=]+", agent_key[1]):
        raise ValueError("O Hermes precisa de uma chave ED25519 válida")
    auth = state / "authorized_keys"
    profile = state / "workspace.sb"
    files = {auth: " ".join(agent_key) + "\n", profile: (c.ROOT / "host/workspace.sb").read_text()}
    if any(not path.exists() or path.read_text() != value for path, value in files.items()):
        stop(c)
        for path, value in files.items():
            c.atomic(path, value)
    args = ["/usr/bin/sandbox-exec", "-D", f"WORKSPACE={root}", "-D", f"USER_HOME={Path.home()}",
            "-D", f"HOST_KEY={host_key}", "-D", f"AUTHORIZED={auth}", "-f", str(profile),
            binary, "serve", "sftp", ":local:" + str(root), "--config", "/dev/null",
            "--authorized-keys", str(auth), "--key", str(host_key), "--addr", f"{ip}:19222",
            "--dir-cache-time", "1s", "--umask", "077"]
    c.install_agent(LABEL, dict(Label=LABEL, ProgramArguments=args, RunAtLoad=True,
                                KeepAlive=True, ThrottleInterval=5))
    firewall(c, b, ip)
    pinned = remote_dir + "/workspace_known_hosts"
    args = ["sftp", "-q", "-F", "/dev/null", "-b", "-", "-P", "19222", "-i", identity,
            "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=8", "-o", "HostKeyAlias=mac-workspace",
            "-o", "UserKnownHostsFile=" + pinned, f"hermes@{ip}"]
    script = "#!/bin/sh\nexec " + shlex.join(args) + "\n"
    payload = {pinned: ["mac-workspace " + " ".join(public) + "\n", 0o600],
               "/opt/data/scripts/mac-workspace": [script, 0o700],
               "/opt/data/skills/access/SKILL.md": [(c.ROOT / "hermes/access/SKILL.md").read_text(), 0o600]}
    writer = """from pathlib import Path
import json,tempfile,os,sys
for path,(data,mode) in json.load(sys.stdin).items():
    dest=Path(path)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=dest.parent,delete=False) as f:
        f.write(data)
        os.fchmod(f.fileno(),mode)
    os.replace(f.name,dest)
"""
    c.run(c.ssh(b, *container, "/opt/hermes/.venv/bin/python", "-I", "-S", "-c", writer),
          input=json.dumps(payload).encode())
    c.run(c.ssh(b, *container, "/opt/data/scripts/mac-workspace"), input=b"pwd\n", timeout=30)
    print(f"Workspace disponível em {root}")
