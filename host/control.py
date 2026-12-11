"""Operator-side implementation of the Make operations. Public parameters are data.

Any machine with this repository, the age identity and a Tailscale login can run it:
the secrets and the admin SSH key travel in the repository, encrypted to backup/recipient.pub.
The Desktop tunnel and the hourly check use launchd and exist only on macOS.
"""

import contextlib
import fcntl
import ipaddress
import json
import os
import plistlib
import re
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from functools import cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)

os.umask(0o077)
LOCAL = Path.home() / ".config/hermes-vps"
LOCAL.mkdir(mode=0o700, parents=True, exist_ok=True)
KNOWN_HOSTS = LOCAL / "known_hosts"
VENV = ROOT / ".venv/bin"
INVENTORY = Path("host/inventory.yml")
INV = yaml.safe_load(INVENTORY.read_text())["all"]
CFG = INV["vars"]
TAG, NAME = CFG["tailscale_tag"], CFG["tailscale_hostname"]
AGE = Path(os.environ.get("AGE_KEY") or LOCAL / "backup.key").expanduser()
RECIPIENT = Path("backup/recipient.pub")
SECRETS = Path("host/secrets.age")
REQUIRED_SECRETS = {
    "TS_OAUTH_CLIENT_ID", "TS_OAUTH_CLIENT_SECRET",
    "R2_WRITER_ACCESS_KEY_ID", "R2_WRITER_SECRET_ACCESS_KEY",
    "R2_READER_ACCESS_KEY_ID", "R2_READER_SECRET_ACCESS_KEY",
}
# The admin key comes from the repository unless SSH_KEY names another one.
if os.environ.get("SSH_KEY"):
    IDENTITY = Path(os.environ["SSH_KEY"]).expanduser()
    PUBLIC_KEY = Path(str(IDENTITY) + ".pub")
else:
    IDENTITY = LOCAL / "admin_ssh"
    PUBLIC_KEY = ROOT / "host/admin_ssh.pub"
RUNTIME = "/usr/local/lib/hermes-infra/runtime"
IMAGE = re.compile(r"nousresearch/hermes-agent@sha256:[0-9a-f]{64}")
SSH = [
    "ssh",
    "-o", "StrictHostKeyChecking=yes",
    "-o", "BatchMode=yes",
    "-o", "IdentitiesOnly=yes",
    "-o", "ForwardAgent=no",
    "-o", "ConnectTimeout=8",
    "-i", str(IDENTITY),
]
MAC = sys.platform == "darwin"
AGENTS = Path.home() / "Library/LaunchAgents"
DESKTOP_LABEL = "ai.hermes.vps-desktop"
DESKTOP_PLIST = AGENTS / (DESKTOP_LABEL + ".plist")
DESKTOP_URL = "http://127.0.0.1:19119/api/status"
MONITOR_LABEL = "ai.hermes.vps-health"
AGENT_PATH = "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin"
NOTIFY = """
on run argv
    display notification (item 1 of argv) with title "Hermes VPS"
end run
"""
# One administrator at a time. The host lock still serializes each transaction.
LOCKED = {"secrets", "apply", "update", "restore", "recover", "backup", "desktop", "monitor"}


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def output(args, **kwargs):
    kwargs.setdefault("stdin", subprocess.DEVNULL)
    return run(args, stdout=subprocess.PIPE, **kwargs).stdout.decode().strip()


def atomic(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def name(value):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", value):
        raise ValueError("Nome de alvo inválido")
    return value


def short(host):
    return host.split(".")[0]


def install_agent(label, job):
    """Load a LaunchAgent in the operator's session, replacing a different definition."""
    plist = AGENTS / (label + ".plist")
    domain = "gui/" + str(os.getuid())
    service = domain + "/" + label
    loaded = subprocess.run(["launchctl", "print", service], capture_output=True).returncode == 0
    if not plist.exists() or plistlib.loads(plist.read_bytes()) != job:
        if loaded:
            run(["launchctl", "bootout", service])
            loaded = False
        plist.parent.mkdir(exist_ok=True, parents=True)
        atomic(plist, plistlib.dumps(job).decode())
    if not loaded:
        run(["launchctl", "bootstrap", domain, plist])
    return service


# Tailscale API


@cache
def secrets():
    values = yaml.safe_load(output(["age", "-d", "-i", AGE, SECRETS]))
    if not isinstance(values, dict) or set(values) != REQUIRED_SECRETS:
        raise ValueError("host/secrets.age deve conter exatamente: " + " ".join(sorted(REQUIRED_SECRETS)))
    return values


def edit_secrets():
    """Decrypt to a private file, open the editor and encrypt again to the recipient."""
    with tempfile.TemporaryDirectory() as work:
        plain = Path(work) / "secrets.yml"
        if SECRETS.exists():
            run(["age", "-d", "-i", AGE, "-o", plain, SECRETS])
        else:
            plain.write_text("".join(k + ": \n" for k in sorted(REQUIRED_SECRETS)))
        before = plain.read_bytes()
        run([*shlex.split(os.environ.get("EDITOR") or "vi"), plain])
        if plain.read_bytes() == before:
            print("Sem alterações")
            return
        values = yaml.safe_load(plain.read_text())
        if not isinstance(values, dict) or set(values) != REQUIRED_SECRETS or not all(
            isinstance(v, str) and v for v in values.values()
        ):
            raise ValueError("Preencha exatamente: " + " ".join(sorted(REQUIRED_SECRETS)))
        cipher = Path(work) / "secrets.age"
        run(["age", "-R", RECIPIENT, "-o", cipher, plain])
        os.replace(cipher, SECRETS)
        SECRETS.chmod(0o644)
    print("host/secrets.age atualizado. Faça commit e execute make apply para distribuir o writer.")


def admin_key():
    """Materialize the repository's admin SSH key from age once per machine."""
    expected = PUBLIC_KEY.read_text().split()[:2]
    if IDENTITY.exists() and output(["ssh-keygen", "-y", "-f", IDENTITY]).split()[:2] == expected:
        return
    staged = IDENTITY.with_name(IDENTITY.name + ".new")
    run(["age", "-d", "-i", AGE, "-o", staged, "host/admin_ssh.age"])
    if output(["ssh-keygen", "-y", "-f", staged]).split()[:2] != expected:
        staged.unlink()
        raise ValueError("host/admin_ssh.age não corresponde a host/admin_ssh.pub")
    os.replace(staged, IDENTITY)


@cache
def token():
    s = secrets()
    form = urllib.parse.urlencode(
        dict(
            grant_type="client_credentials",
            client_id=s["TS_OAUTH_CLIENT_ID"],
            client_secret=s["TS_OAUTH_CLIENT_SECRET"],
        )
    ).encode()
    with urllib.request.urlopen(
        "https://api.tailscale.com/api/v2/oauth/token", data=form, timeout=25
    ) as r:
        return json.load(r)["access_token"]


def ts_call(path, body=None, method=None):
    req = urllib.request.Request(
        "https://api.tailscale.com/api/v2/" + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read() or b"{}")


def devices():
    tailnet = urllib.parse.quote(CFG["tailscale_tailnet"], safe="")
    return ts_call("tailnet/" + tailnet + "/devices")["devices"]


def identity(node):
    return node.get("nodeId") or node["id"]


def device(node_id):
    matches = [d for d in devices() if identity(d) == node_id]
    if len(matches) != 1 or TAG not in matches[0].get("tags", []):
        raise ValueError("ID privado ausente, ambíguo ou sem tag")
    return matches[0]


# Pinned node identity: a binding (Tailscale ID, SSH host) plus its host key under the ID.


def bindings():
    return [json.loads(p.read_text()) for p in LOCAL.glob("node-*.json")]


def binding_path(node_id):
    return LOCAL / ("node-" + name(node_id) + ".json")


def save_binding(b):
    atomic(binding_path(b["id"]), json.dumps(b))


def node_self(access):
    return json.loads(output([*access, "tailscale status --json"]))["Self"]


def scan_host_key(host):
    """Return the ED25519 key line that the host presents (\"host ssh-ed25519 KEY\")."""
    scanned = output(["ssh-keyscan", "-T", "8", "-t", "ed25519", host], stderr=subprocess.DEVNULL)
    lines = [l for l in scanned.splitlines() if l.split()[1:2] == ["ssh-ed25519"]]
    if len(lines) != 1:
        raise ValueError("A máquina não apresentou uma chave ED25519")
    return lines[0]


def pin_host_key(node_id, public_key):
    """Record the ED25519 host key under the node ID; refuse a key that changed."""
    key = public_key.split()[:2]
    if len(key) != 2 or key[0] != "ssh-ed25519":
        raise ValueError("Host ED25519 inválido")
    lines = KNOWN_HOSTS.read_text().splitlines() if KNOWN_HOSTS.exists() else []
    entry = " ".join([name(node_id), *key])
    pinned = [l for l in lines if l.split()[:1] == [node_id]]
    if any(l != entry for l in pinned):
        raise ValueError("A chave da identidade privada mudou")
    if not pinned:
        atomic(KNOWN_HOSTS, "\n".join([*lines, entry]) + "\n")


def ssh(b, *args, tty=False):
    opts = [
        "-o", "UserKnownHostsFile=" + str(KNOWN_HOSTS),
        "-o", "HostKeyAlias=" + name(b["id"]),
    ]
    return (
        SSH
        + opts
        + (["-t"] if tty else [])
        + ["admin@" + name(b["host"])]
        + ([shlex.join(args)] if args else [])
    )


def runtime(b, *args, tty=False):
    return ssh(b, "sudo", "-n", RUNTIME, *args, tty=tty)


def remote(b, *args, **kwargs):
    return run(runtime(b, *args), **kwargs)


def verify(b):
    s = node_self(ssh(b))
    if s["ID"] != b["id"] or TAG not in s.get("Tags", []):
        raise ValueError("A identidade privada diverge do vínculo SSH")
    return s


def play(path, host, user, alias=None):
    extra = dict(ansible_host=host, ansible_user=user, admin_public_key=str(PUBLIC_KEY))
    if alias:
        extra["ansible_ssh_common_args"] = shlex.join(
            [
                "-o", "HostKeyAlias=" + name(alias),
                "-o", "UserKnownHostsFile=" + str(KNOWN_HOSTS),
            ]
        )
    with tempfile.TemporaryDirectory() as work:
        values = Path(work) / "secrets.json"
        values.write_text(json.dumps(secrets()))
        run(
            [
                VENV / "ansible-playbook",
                path,
                "--private-key", IDENTITY,
                "--limit", "primary",
                "-e", json.dumps(extra),
                "-e", "@" + str(values),
            ]
        )


def trust_public_host(host):
    """Trust a new machine's public SSH key on first use; HOSTKEY, when given, must match it."""
    known = Path.home() / ".ssh/known_hosts"
    if known.exists() and subprocess.run(["ssh-keygen", "-F", host, "-f", known],
                                         capture_output=True).returncode == 0:
        return
    line = scan_host_key(host)
    fingerprint = run(["ssh-keygen", "-lf", "-"], input=line.encode(),
                      stdout=subprocess.PIPE).stdout.decode().split()[1]
    if os.environ.get("HOSTKEY") and os.environ["HOSTKEY"] != fingerprint:
        raise ValueError(f"Chave do host {host} é {fingerprint}, não {os.environ['HOSTKEY']}")
    print(f"Chave do host {host}: {fingerprint}", flush=True)
    known.parent.mkdir(mode=0o700, exist_ok=True)
    with known.open("a") as f:
        f.write(line + "\n")


def require_admin_key(access, host):
    """The provider installs host/admin_ssh.pub for the bootstrap user; there is no other way in."""
    if subprocess.run(access + ["true"], capture_output=True).returncode != 0:
        raise ValueError(f"{host} não aceita host/admin_ssh.pub. Crie a VPS com essa chave cadastrada "
                         f"para o root")


def bootstrap(host, user):
    host = str(ipaddress.ip_address(host))
    # Reapplying HOST after public SSH closed uses the pinned private route.
    for saved in bindings():
        if saved.get("initial") == host:
            try:
                verify(saved)
                addresses = json.loads(output(ssh(saved, "ip", "-j", "address", "show")))
                if host in [a["local"] for row in addresses for a in row.get("addr_info", [])]:
                    return saved
            except (ValueError, subprocess.CalledProcessError):
                pass
    trust_public_host(host)
    access = SSH + [name(user) + "@" + host]
    require_admin_key(access, host)
    play("host/bootstrap.yml", host, name(user))
    s = node_self(access)
    d = device(s["ID"])
    ip = s["TailscaleIPs"][0]
    if ip not in d["addresses"] or ipaddress.ip_address(ip) not in ipaddress.ip_network(
        "100.64.0.0/10"
    ):
        raise ValueError("API e máquina divergem sobre o endereço Tailscale")
    pin_host_key(s["ID"], output(access + ["cat /etc/ssh/ssh_host_ed25519_key.pub"]))
    b = dict(id=s["ID"], host=ip, initial=host)
    verify(b)
    run(ssh(b, "sudo", "-n", "true"))
    save_binding(b)
    return b


def target():
    target_name = os.environ.get("TARGET") or INV["hosts"]["primary"]["ansible_host"]
    saved = bindings()
    if target_name == NAME:
        matches = [b for b in saved if short(b["host"]) == NAME]
        if not matches and len(saved) == 1:
            matches = saved
    else:
        matches = [b for b in saved if target_name in (b["id"], b["host"])]
    if len(matches) != 1:
        # A new client trusts the tailnet: the API names the tagged node, and WireGuard
        # authenticates the address the host key is read from.
        nodes = [
            d for d in devices()
            if TAG in d.get("tags", [])
            and target_name in (identity(d), short(d["name"]), d["name"].rstrip("."))
        ]
        if len(nodes) != 1:
            raise ValueError("Use HOST para verificar a máquina ou TARGET com seu ID")
        d = nodes[0]
        ip = next(
            a for a in d["addresses"]
            if ipaddress.ip_address(a) in ipaddress.ip_network("100.64.0.0/10")
        )
        pin_host_key(identity(d), scan_host_key(ip).split(maxsplit=1)[1])
        host = d["name"].rstrip(".") if short(d["name"]) == NAME else ip
        matches = [dict(id=identity(d), host=name(host))]
        save_binding(matches[0])
    verify(matches[0])
    return matches[0]


# Backup and restore


def reader_env():
    env = dict(
        os.environ,
        AWS_ACCESS_KEY_ID=secrets()["R2_READER_ACCESS_KEY_ID"],
        AWS_SECRET_ACCESS_KEY=secrets()["R2_READER_SECRET_ACCESS_KEY"],
    )
    env.update({k.upper(): v for k, v in CFG.items() if k.startswith("r2_")})
    return env


def restore(b, selector):
    # The host refuses to prepare over existing data unless REPLACE_DATA names this machine.
    replace = "yes" if os.environ.get("REPLACE_DATA") == b["id"] else "no"
    remote(b, "prepare", "restore", replace)
    with tempfile.TemporaryDirectory(prefix="hermes-restore-") as work:
        archive = Path(work) / "state.zip"
        # A child process keeps the reader credential out of this process's environment.
        record = json.loads(
            output(
                [sys.executable, "backup/store.py", "download", archive, selector, AGE],
                env=reader_env(),
            )
        )
        print(
            "Restaurando",
            record["object"],
            record["hermes-version"],
            record["image-digest"],
            "download",
            record["download_seconds"],
            "s; destino",
            b["id"],
            flush=True,
        )
        with archive.open("rb") as source:
            remote(
                b,
                "restore",
                replace,
                record["zip_sha256"],
                str(record["raw_bytes"]),
                str(archive.stat().st_size),
                stdin=source,
            )


# Hermes Desktop


def password_login(status):
    return status.get("auth_required") is True and "basic" in status.get("auth_providers", [])


def connect_desktop(b):
    if not MAC:
        raise ValueError("O túnel do Desktop usa launchd e só existe no macOS")
    fqdn = name(verify(b)["DNSName"].rstrip("."))
    if short(fqdn) != NAME:
        raise ValueError("O Desktop requer o nome de produção verificado")
    # Confirm the same pinned host answers on MagicDNS, even when TARGET was an ID.
    primary = dict(b, host=fqdn)
    verify(primary)
    if not password_login(json.loads(output(runtime(primary, "desktop")))):
        raise ValueError("O backend do Desktop precisa do login por senha ativo")
    args = ["/usr/bin/ssh", "-F", "/dev/null", "-NT",
            "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=10",
            "-o", "ServerAliveCountMax=3", "-L", "127.0.0.1:19119:127.0.0.1:9119",
            *ssh(primary)[1:]]
    job = dict(Label=DESKTOP_LABEL, ProgramArguments=args, RunAtLoad=True,
               KeepAlive=True, ThrottleInterval=5)
    service = install_agent(DESKTOP_LABEL, job)
    for _ in range(30):
        try:
            pid = re.search(r"^\s*pid = (\d+)$", output(["launchctl", "print", service]), re.M)
            listening = pid and subprocess.run([
                "/usr/sbin/lsof", "-a", "-p", pid[1], "-iTCP@127.0.0.1:19119",
                "-sTCP:LISTEN", "-Fp"
            ], capture_output=True).returncode == 0
            if listening:
                with urllib.request.urlopen(DESKTOP_URL, timeout=2) as r:
                    if password_login(json.load(r)):
                        print("Túnel privado do Desktop disponível em 127.0.0.1:19119")
                        return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise ValueError("O túnel do Desktop não respondeu")


# Activation


def requested(b):
    """Only ACTIVATE with this machine's verified ID turns a candidate into production."""
    value = os.environ.get("ACTIVATE")
    if value and value != b["id"]:
        raise ValueError("ACTIVATE deve conter o ID verificado desta máquina")
    if not value:
        print("Candidata isolada. Para produção, confirme a origem impedida de executar e use ACTIVATE="
              + b["id"])
    return bool(value)


# Old nodes fenced only because they were offline; activation refuses them if they reconnect.
OFFLINE_FENCE = set()


def fenced_node():
    """Before changing anything: the old production node must be offline in Tailscale or named by FENCED."""
    old = [d for d in devices() if short(d["name"]) == NAME]
    if len(old) > 1:
        raise ValueError("Há mais de um nó " + NAME + " na tailnet; resolva antes")
    if not old:
        return
    old_id, fenced = identity(old[0]), os.environ.get("FENCED")
    if fenced and fenced != old_id:
        raise ValueError(f"FENCED não corresponde ao nó antigo {old_id}")
    if not fenced:
        if old[0].get("connectedToControl"):
            raise ValueError(f"O nó antigo {old_id} está online na Tailscale. Desligue a máquina antiga no "
                             f"provedor ou, se ela não puder executar o agente, repita com FENCED={old_id}")
        print(f"Nó antigo {old_id} offline desde {old[0].get('lastSeen')}: será removido na ativação",
              flush=True)
        os.environ["FENCED"] = old_id
        OFFLINE_FENCE.add(old_id)


def activate(b):
    # Explicit operator fencing covers the Mac, disconnected machines and external restarts.
    remote(b, "ready")
    peers = devices()
    old = [d for d in peers if short(d["name"]) == NAME and identity(d) != b["id"]]
    controller_id = json.loads(output(["tailscale", "status", "--json"]))["Self"]["ID"]
    if len(old) > 1 or any(
        TAG not in d.get("tags", [])
        or d.get("os") != "linux"
        or identity(d) == controller_id
        for d in old
    ):
        raise ValueError("Colisão de hostname; nenhum dispositivo alterado")
    extra = [
        d
        for d in peers
        if TAG in d.get("tags", []) and identity(d) != b["id"] and d not in old
    ]
    if extra:
        raise ValueError("Existem outros candidatos com a tag; resolva a ambiguidade")
    device(b["id"])
    if old:
        old_id = identity(old[0])
        if os.environ.get("FENCED") != old_id:
            raise ValueError("Confirme que o nó antigo está desligado com FENCED=" + old_id)
        if old_id in OFFLINE_FENCE and old[0].get("connectedToControl"):
            raise ValueError(f"O nó antigo {old_id} voltou a ficar online; nada foi ativado")
        ts_call("device/" + name(old_id), method="DELETE")
    if short(device(b["id"])["name"]) != NAME:
        ts_call("device/" + name(b["id"]) + "/name", {"name": NAME})
    for _ in range(30):
        fqdn = device(b["id"])["name"].rstrip(".")
        if short(fqdn) == NAME:
            updated = dict(b, host=name(fqdn))
            try:
                verify(updated)
                break
            except subprocess.CalledProcessError:
                pass
        time.sleep(2)
    else:
        raise ValueError("MagicDNS pendente; repita pelo ID privado")
    save_binding(updated)
    remote(updated, "activate")
    if DESKTOP_PLIST.exists():
        connect_desktop(updated)
    if old:
        binding_path(identity(old[0])).unlink(missing_ok=True)
    return updated


# Operations


def pin_image(b):
    ref = output(runtime(b, "resolve"))
    if not IMAGE.fullmatch(ref):
        raise ValueError("Digest do canal estável inválido")
    text = INVENTORY.read_text()
    pinned, count = re.subn(r"(?m)^(\s*hermes_image:\s*)\S+$", lambda m: m[1] + ref, text)
    if count != 1:
        raise ValueError("hermes_image ausente ou repetido no inventário")
    if pinned == text:
        print("A imagem fixada já é a atual do canal estável", flush=True)
        return
    atomic(INVENTORY, pinned)
    INVENTORY.chmod(0o644)
    print("Imagem fixada", ref, "- faça commit do inventário após a verificação", flush=True)


def check():
    # Hourly LaunchAgent. A Mac outside the tailnet has nothing to report.
    try:
        if json.loads(output(["tailscale", "status", "--json"]))["BackendState"] != "Running":
            return
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError):
        return
    try:
        ok = subprocess.run(runtime(target(), "status"),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=300).returncode == 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        ok = False
    if not ok:
        subprocess.run(["/usr/bin/osascript", "-e", NOTIFY,
                        "Backup atrasado, gateway degradado ou VPS inacessível. Execute make status."])


def monitor():
    if not MAC:
        raise ValueError("A verificação horária usa launchd e só existe no macOS")
    overrides = {k: str(v) for k, v in (("SSH_KEY", IDENTITY), ("AGE_KEY", AGE)) if os.environ.get(k)}
    job = dict(Label=MONITOR_LABEL, RunAtLoad=True, StartInterval=3600,
               ProgramArguments=[str(VENV / "python"), str(ROOT / "host/control.py"), "check"],
               EnvironmentVariables={"PATH": AGENT_PATH, **overrides})
    install_agent(MONITOR_LABEL, job)
    print("Verificação horária instalada:", MONITOR_LABEL)


def recover():
    """Rebuild production on a new machine from R2 in one operation."""
    if not os.environ.get("HOST"):
        raise ValueError("Use make recover IP_DA_VPS_NOVA")
    fenced_node()
    b = bootstrap(os.environ["HOST"], os.environ.get("BOOT_USER") or "root")
    print("Alvo", b["id"], b["host"], flush=True)
    converge(b)
    restore(b, os.environ.get("BACKUP") or "latest")
    updated = activate(b)
    if MAC:
        if not DESKTOP_PLIST.exists():
            try:
                connect_desktop(updated)
            except (ValueError, subprocess.CalledProcessError) as e:
                print("Desktop não configurado:", e)
        monitor()
    remote(updated, "status")


def converge(b):
    play("host/configure.yml", b["host"], "admin", b["id"])
    play("hermes/deploy.yml", b["host"], "admin", b["id"])


def setup():
    """Check the operator machine: age identity, tools, Tailscale login and decryptable secrets."""
    version = re.search(r"(\d+)\.(\d+)", output(["age", "--version"]))
    if not version or (int(version[1]), int(version[2])) < (1, 4):
        raise ValueError("Instale age 1.4 ou mais recente (identidade pós-quântica)")
    if not AGE.is_file():
        raise ValueError(f"Coloque a identidade age em {AGE} ou indique AGE_KEY")
    AGE.chmod(0o600)
    if output(["age-keygen", "-y", AGE]) != RECIPIENT.read_text().strip():
        raise ValueError("A identidade age não corresponde a backup/recipient.pub")
    if json.loads(output(["tailscale", "status", "--json"]))["BackendState"] != "Running":
        raise ValueError("Faça login na Tailscale com a conta da tailnet")
    secrets()
    if not os.environ.get("SSH_KEY"):
        admin_key()
    print("Máquina pronta para administrar a VPS")


def main(op):
    if op == "setup":
        setup()
    elif op == "secrets":
        edit_secrets()
    elif op == "check":
        check()
    elif op == "monitor":
        monitor()
    elif op == "recover":
        recover()
    else:
        b = (
            bootstrap(os.environ["HOST"], os.environ.get("BOOT_USER") or "root")
            if op == "apply" and os.environ.get("HOST")
            else target()
        )
        print("Alvo", b["id"], b["host"], flush=True)
        operate(op, b)


def operate(op, b):
    if op == "update":
        pin_image(b)
        op = "apply"
    if op == "apply":
        converge(b)
        remote(b, "prepare", "normal")
        if os.environ.get("ACTIVATE") and requested(b):
            activate(b)
    elif op == "restore":
        restore(b, os.environ.get("BACKUP") or "latest")
        if requested(b):
            activate(b)
    elif op == "backup":
        stop = os.environ.get("STOP")
        if stop and stop != b["id"]:
            raise ValueError("STOP deve conter o ID verificado desta máquina")
        # STOP: final backup with the gateway stopped and its restart and timer disabled.
        remote(b, "drain" if stop else "manual")
    elif op == "status":
        remote(b, "status")
    elif op == "desktop":
        connect_desktop(b)
    elif op == "hermes":
        args = shlex.split(os.environ.get("ARGS", ""))
        run(runtime(b, "cli", *args, tty=sys.stdin.isatty()))
    elif op == "logs":
        source = "backup" if os.environ.get("SERVICE") == "backup" else "gateway"
        run(runtime(b, "logs", source, "follow" if os.environ.get("FOLLOW") == "1" else "once"))
    elif op == "ssh":
        run(ssh(b, tty=sys.stdin.isatty()))
    else:
        raise ValueError("Operação desconhecida")


if __name__ == "__main__":
    try:
        op = sys.argv[1]
        with contextlib.ExitStack() as stack:
            if op in LOCKED:
                lock = stack.enter_context((LOCAL / "operation.lock").open("a"))
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if op not in ("setup", "secrets") and not os.environ.get("SSH_KEY"):
                admin_key()
            main(op)
    except BlockingIOError:
        sys.exit("Outra operação do Mac está em andamento")
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as e:
        sys.exit(f"Operação interrompida: {e}")
