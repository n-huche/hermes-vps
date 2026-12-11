"""Connect the Hermes SFTP client to ~/hermes-workspace on the Mac and install the access skill."""
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import tempfile

import control as c


def install():
    b = c.target()
    if b["host"].split(".")[0] != c.NAME:
        raise ValueError("Install on the production VPS")
    root = Path.home() / "hermes-workspace"
    root.mkdir(mode=0o700, exist_ok=True)
    if root.is_symlink() or root.resolve() != root or root.stat().st_uid != os.getuid():
        raise ValueError("The workspace must be a directory owned by the operator")
    ip = ipaddress.IPv4Address(c.output(["tailscale", "ip", "-4"]))
    if ip not in ipaddress.IPv4Network("100.64.0.0/10"):
        raise ValueError("Address outside the tailnet")
    binary = shutil.which("rclone")
    if not binary:
        raise ValueError("Install rclone with Homebrew")
    state = c.LOCAL / "workspace"
    state.mkdir(mode=0o700, exist_ok=True)
    host_key = state / "host_ed25519"
    if not host_key.exists():
        c.run(["/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", host_key])
    public = c.output(["/usr/bin/ssh-keygen", "-y", "-f", host_key]).split()[:2]
    remote_dir = "/opt/data/credentials/mac-neo"
    identity = remote_dir + "/id_ed25519"
    container = ["sudo", "-n", "docker", "exec", "-i", "--user", "10000:10000", "hermes"]
    agent_key = c.output(c.ssh(b, *container, "ssh-keygen", "-y", "-P", "", "-f", identity)).split()[:2]
    if len(agent_key) != 2 or agent_key[0] != "ssh-ed25519" or not re.fullmatch("[a-zA-Z0-9+/=]+", agent_key[1]):
        raise ValueError("Hermes requires an ED25519 key")
    auth = state / "authorized_keys"
    c.atomic(auth, " ".join(agent_key) + "\n")
    profile = state / "workspace.sb"
    c.atomic(profile, (c.ROOT / "host/workspace.sb").read_text())
    args = ["/usr/bin/sandbox-exec", "-D", f"WORKSPACE={root}", "-D", f"USER_HOME={Path.home()}",
            "-D", f"HOST_KEY={host_key}", "-D", f"AUTHORIZED={auth}", "-f", str(profile),
            binary, "serve", "sftp", ":local:" + str(root), "--config", "/dev/null",
            "--authorized-keys", str(auth), "--key", str(host_key), "--addr", f"{ip}:19222",
            "--dir-cache-time", "1s", "--umask", "077"]
    label = "ai.hermes.workspace"
    # Restart so rclone reads the current authorized key.
    c.install_agent(label, dict(Label=label, ProgramArguments=args, RunAtLoad=True,
                                KeepAlive=True, ThrottleInterval=5), restart=True)
    c.atomic(c.LOCAL / "workspace-ipv4", str(ip) + "\n")
    with tempfile.TemporaryDirectory() as td:
        play = Path(td) / "workspace.yml"
        play.write_text(json.dumps([dict(hosts="primary", gather_facts=False, become=True, tasks=[
            {"ansible.builtin.import_tasks": str(c.ROOT / "host/tasks/firewall.yml")}])]))
        c.play(play, b["host"], "admin", b["id"])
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
    c.run(c.ssh(b, *container, "/opt/data/scripts/mac-workspace"), input=b"pwd\n")


if __name__ == "__main__":
    install()
