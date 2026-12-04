"""Mac-side implementation of the Make operations. Public parameters are data."""

import contextlib
import fcntl
import getpass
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
sys.path.insert(0, str(ROOT / "backup"))
import store

os.umask(0o077)
LOCAL = Path.home() / ".config/hermes-vps"
LOCAL.mkdir(mode=0o700, parents=True, exist_ok=True)
VENV = ROOT / ".venv/bin"
INV = yaml.safe_load(Path("host/inventory.yml").read_text())["all"]
CFG = INV["vars"]
TAG, NAME = CFG["tailscale_tag"], CFG["tailscale_hostname"]
IDENTITY = Path(
    os.environ.get("SSH_KEY")
    or next(
        (
            p
            for p in (
                Path.home() / ".ssh" / n
                for n in ("hermes-vps-control", "hermes-vps", "hermes-infra")
            )
            if p.exists()
        ),
        Path.home() / ".ssh/hermes-infra",
    )
).expanduser()
AGE = Path(os.environ.get("AGE_KEY") or LOCAL / "backup.key").expanduser()
RUNTIME = "/usr/local/lib/hermes-infra/runtime"
SSH = [
    "ssh",
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "BatchMode=yes",
    "-o",
    "IdentitiesOnly=yes",
    "-o",
    "ForwardAgent=no",
    "-o",
    "UseKeychain=yes",
    "-o",
    "ConnectTimeout=8",
    "-i",
    str(IDENTITY),
]
VAULT = Path("host/secrets.yml")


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


def ts_call(path, body=None, method=None):
    url = "https://api.tailscale.com/api/v2/" + path
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={
            "Authorization": "Bearer " + token(),
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read() or b"{}")


@cache
def secrets():
    return yaml.safe_load(output([VENV / "ansible-vault", "view", VAULT]))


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


def devices():
    return ts_call(
        "tailnet/" + urllib.parse.quote(CFG["tailscale_tailnet"], safe="") + "/devices"
    )["devices"]


def identity(node):
    return node.get("nodeId") or node["id"]


def device(node_id):
    matches = [d for d in devices() if identity(d) == node_id]
    if len(matches) != 1 or TAG not in matches[0].get("tags", []):
        raise ValueError("ID privado ausente, ambíguo ou sem tag")
    return matches[0]


def binding_path(node_id):
    return LOCAL / ("node-" + name(node_id) + ".json")


def ssh(b, *args, tty=False):
    opts = [
        "-o",
        "UserKnownHostsFile=" + str(LOCAL / "known_hosts"),
        "-o",
        "HostKeyAlias=" + name(b["id"]),
    ]
    return (
        SSH
        + opts
        + (["-t"] if tty else [])
        + ["admin@" + name(b["host"])]
        + ([shlex.join(args)] if args else [])
    )


def remote(b, *args, **kwargs):
    return run(ssh(b, "sudo", "-n", RUNTIME, *args), **kwargs)


def verify(b):
    s = json.loads(output(ssh(b, "tailscale", "status", "--json")))["Self"]
    if s["ID"] != b["id"] or TAG not in s.get("Tags", []):
        raise ValueError("A identidade privada diverge do vínculo SSH")
    return s


def play(path, host, user, alias=None):
    extra = dict(
        ansible_host=host, ansible_user=user, admin_public_key=str(IDENTITY) + ".pub"
    )
    workspace_ip = LOCAL / "workspace-ipv4"
    if alias and workspace_ip.exists():
        addr = ipaddress.IPv4Address(workspace_ip.read_text().strip())
        if addr not in ipaddress.IPv4Network("100.64.0.0/10"):
            raise ValueError("Endereço privado do workspace inválido")
        extra["workspace_ipv4"] = str(addr)
    if alias:
        extra["ansible_ssh_common_args"] = shlex.join(
            [
                "-o",
                "HostKeyAlias=" + name(alias),
                "-o",
                "UserKnownHostsFile=" + str(LOCAL / "known_hosts"),
            ]
        )
    run(
        [
            VENV / "ansible-playbook",
            path,
            "--private-key",
            IDENTITY,
            "--limit",
            "primary",
            "-e",
            json.dumps(extra),
        ]
    )


@contextlib.contextmanager
def exclusive(access, sudo=True):
    # Keep stdin open for the duration of the transaction. SSH disconnect releases flock.
    argv = (["sudo", "-n"] if sudo else []) + [
        "flock",
        "-n",
        "-E",
        "75",
        "/run/lock/hermes-control.lock",
        "sh",
        "-c",
        "echo locked; cat >/dev/null",
    ]
    with subprocess.Popen(
        access + [shlex.join(argv)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            if proc.stdout.readline() != b"locked\n":
                raise RuntimeError(
                    "Outra administração está em andamento ou a sessão falhou"
                )
            yield
            if proc.poll() is not None:
                raise RuntimeError("O lock remoto foi perdido")
        finally:
            proc.stdin.close()
            proc.wait(timeout=15)


def bootstrap(host, user):
    host = str(ipaddress.ip_address(host))
    # Reapplying HOST after public SSH closed uses the pinned private route.
    for path in LOCAL.glob("node-*.json"):
        saved = json.loads(path.read_text())
        if saved.get("initial") == host:
            try:
                verify(saved)
                addresses = json.loads(
                    output(ssh(saved, "ip", "-j", "address", "show"))
                )
                if host in [
                    a["local"] for row in addresses for a in row.get("addr_info", [])
                ]:
                    return saved
            except (ValueError, subprocess.CalledProcessError):
                pass
    access = SSH + [name(user) + "@" + host]
    with exclusive(access, sudo=(user != "root")):
        play("host/bootstrap.yml", host, name(user))
    s = json.loads(output(access + ["tailscale status --json"]))["Self"]
    d = device(s["ID"])
    ip = s["TailscaleIPs"][0]
    if ip not in d["addresses"] or not ipaddress.ip_address(ip) in ipaddress.ip_network(
        "100.64.0.0/10"
    ):
        raise ValueError("API e máquina divergem sobre o endereço Tailscale")
    pub = output(access + ["cat /etc/ssh/ssh_host_ed25519_key.pub"]).split()[:2]
    if len(pub) != 2 or pub[0] != "ssh-ed25519":
        raise ValueError("Host ED25519 inválido")
    known = LOCAL / "known_hosts"
    lines = known.read_text().splitlines() if known.exists() else []
    entry = " ".join([name(s["ID"]), *pub])
    old = [l for l in lines if l.split(maxsplit=1)[0] == s["ID"]]
    if old and old != [entry]:
        raise ValueError("A chave da identidade privada mudou")
    if not old:
        atomic(known, "\n".join([*lines, entry]) + "\n")
    b = dict(id=s["ID"], host=ip, initial=host)
    verify(b)
    run(ssh(b, "sudo", "-n", "true"))
    atomic(binding_path(b["id"]), json.dumps(b))
    return b


def target():
    target_name = os.environ.get("TARGET") or INV["hosts"]["primary"]["ansible_host"]
    bindings = [json.loads(p.read_text()) for p in LOCAL.glob("node-*.json")]
    if target_name == NAME:
        matches = [b for b in bindings if b["host"].split(".")[0] == NAME]
        if not matches and len(bindings) == 1:
            matches = bindings
    else:
        matches = [b for b in bindings if target_name in (b["id"], b["host"])]
    if len(matches) != 1:
        # A replacement Mac may trust the already verified MagicDNS key in OpenSSH.
        h = name(target_name)
        access = SSH + ["admin@" + h]
        s = json.loads(output(access + ["tailscale status --json"]))["Self"]
        if TAG not in s.get("Tags", []) or h not in (
            s["DNSName"].rstrip("."),
            s["DNSName"].split(".")[0],
        ):
            raise ValueError("Use HOST para verificar a máquina ou TARGET com seu ID")
        key = output(access + ["cat /etc/ssh/ssh_host_ed25519_key.pub"]).split()[:2]
        known = LOCAL / "known_hosts"
        existing = known.read_text().splitlines() if known.exists() else []
        entry = " ".join([name(s["ID"]), *key])
        if any(l.split()[0] == s["ID"] and l != entry for l in existing):
            raise ValueError("Chave privada do nó diverge do registro")
        if entry not in existing:
            atomic(known, "\n".join([*existing, entry]) + "\n")
        matches = [dict(id=s["ID"], host=h)]
        atomic(binding_path(s["ID"]), json.dumps(matches[0]))
    verify(matches[0])
    return matches[0]


def reader_env():
    env = dict(
        os.environ,
        AWS_ACCESS_KEY_ID=secrets()["R2_READER_ACCESS_KEY_ID"],
        AWS_SECRET_ACCESS_KEY=secrets()["R2_READER_SECRET_ACCESS_KEY"],
    )
    env.update({k.upper(): v for k, v in CFG.items() if k.startswith("r2_")})
    return env


def restore(b, selector):
    populated = output(
        ssh(
            b,
            "sudo",
            "find",
            CFG["hermes_data_dir"],
            "-mindepth",
            "1",
            "-maxdepth",
            "1",
            "-printf",
            "x",
            "-quit",
        )
    )
    replace = os.environ.get("REPLACE_DATA") == b["id"]
    if populated and not replace:
        raise ValueError(
            "Dados existentes. Para autorizar backup prévio e troca: REPLACE_DATA="
            + b["id"]
        )
    env = reader_env()
    with tempfile.TemporaryDirectory(prefix="hermes-restore-") as work:
        archive = Path(work) / "state.zip"
        record = json.loads(
            output(
                ["bash", "backup/restore.sh", str(archive), selector, str(AGE)], env=env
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
                "yes" if replace else "no",
                store.sha(archive),
                str(record["raw_bytes"]),
                str(archive.stat().st_size),
                stdin=source,
            )


def primary_nodes(rows):
    return [d for d in rows if d["name"].split(".")[0] == NAME]


DESKTOP_LABEL = "ai.hermes.vps-desktop"
DESKTOP_PLIST = Path.home() / "Library/LaunchAgents" / (DESKTOP_LABEL + ".plist")


def connect_desktop(b):
    fqdn = name(verify(b)["DNSName"].rstrip("."))
    if fqdn.split(".")[0] != NAME:
        raise ValueError("O Desktop requer o nome de produção verificado")
    # Confirm the same pinned host answers on MagicDNS, even when TARGET was an ID.
    primary = dict(b, host=fqdn)
    verify(primary)
    run(ssh(primary, "sudo", "test", "-f", "/var/lib/hermes-infra/active"))
    run(ssh(primary, "sudo", "test", "!", "-f", "/var/lib/hermes-infra/inhibit"))
    status = json.loads(output(ssh(
        primary, "curl", "-fsS", "--retry", "10", "--retry-delay", "1",
        "--retry-connrefused", "--max-time", "8", "http://127.0.0.1:9119/api/status"
    )))
    if status.get("auth_required") is not True or "basic" not in status.get("auth_providers", []):
        raise ValueError("O backend do Desktop precisa do login por senha ativo")
    target_args = ssh(primary)
    args = ["/usr/bin/ssh", "-F", "/dev/null", "-NT",
            "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=10",
            "-o", "ServerAliveCountMax=3", "-L", "127.0.0.1:19119:127.0.0.1:9119",
            *target_args[1:]]
    job = dict(Label=DESKTOP_LABEL, ProgramArguments=args, RunAtLoad=True,
               KeepAlive=True, ThrottleInterval=5)
    domain = "gui/" + str(os.getuid())
    service = domain + "/" + DESKTOP_LABEL
    loaded = subprocess.run(["launchctl", "print", service], capture_output=True).returncode == 0
    if not DESKTOP_PLIST.exists() or plistlib.loads(DESKTOP_PLIST.read_bytes()) != job:
        if loaded:
            run(["launchctl", "bootout", service])
            loaded = False
        DESKTOP_PLIST.parent.mkdir(exist_ok=True, parents=True)
        atomic(DESKTOP_PLIST, plistlib.dumps(job).decode())
    if not loaded:
        run(["launchctl", "bootstrap", domain, DESKTOP_PLIST])
    for _ in range(30):
        try:
            pid = re.search(r"^\s*pid = (\d+)$", output(["launchctl", "print", service]), re.M)
            if not pid or subprocess.run([
                "/usr/sbin/lsof", "-a", "-p", pid[1], "-iTCP@127.0.0.1:19119",
                "-sTCP:LISTEN", "-Fp"
            ], capture_output=True).returncode:
                time.sleep(1)
                continue
            with urllib.request.urlopen("http://127.0.0.1:19119/api/status", timeout=2) as r:
                status = json.load(r)
                if status.get("auth_required") is True and "basic" in status.get("auth_providers", []):
                    print("Túnel privado do Desktop disponível em 127.0.0.1:19119")
                    return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise ValueError("O túnel do Desktop não respondeu")


def activate(b):
    # Explicit operator fencing covers the Mac, disconnected machines and external restarts.
    requested = os.environ.get("ACTIVATE")
    if requested and requested != b["id"]:
        raise ValueError("ACTIVATE deve conter o ID verificado desta máquina")
    if not requested:
        print(
            "Candidata isolada. Para produção, confirme a origem impedida de executar e use ACTIVATE="
            + b["id"]
        )
        return
    remote(b, "ready")
    peers = devices()
    old = [d for d in primary_nodes(peers) if identity(d) != b["id"]]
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
        if os.environ.get("REPLACE_ID") != old_id or os.environ.get("FENCED") != old_id:
            raise ValueError("Confirme fencing e remoção do nó antigo por ID")
        ts_call("device/" + name(old_id), method="DELETE")
    if device(b["id"])["name"].split(".")[0] != NAME:
        ts_call("device/" + name(b["id"]) + "/name", {"name": NAME})
    for _ in range(30):
        if device(b["id"])["name"].split(".")[0] == NAME:
            fqdn = device(b["id"])["name"].rstrip(".")
            updated = dict(b, host=name(fqdn))
            try:
                verify(updated)
                break
            except subprocess.CalledProcessError:
                pass
        time.sleep(2)
    else:
        raise ValueError("MagicDNS pendente; repita pelo ID privado")
    atomic(binding_path(b["id"]), json.dumps(updated))
    remote(updated, "activate")
    if DESKTOP_PLIST.exists():
        connect_desktop(updated)
    if old:
        binding_path(identity(old[0])).unlink(missing_ok=True)


def backup_mac():
    identity_file = Path(os.environ.get("AGE_KEY") or AGE)
    recipient = Path("backup/recipient.pub")
    if output(["age-keygen", "-y", identity_file]) != recipient.read_text().strip():
        raise ValueError("Destinatário público e identidade de recuperação divergem")
    version_output = output(["hermes", "--version"])
    version = re.search(r"Hermes Agent v([0-9.]+)", version_output)
    install = re.search(r"^Install directory: (.+)$", version_output, re.M)
    if not version or not install:
        raise ValueError("A instalação nativa não informou sua versão e diretório")
    revision = subprocess.run(
        ["git", "-C", install[1], "rev-parse", "HEAD"], capture_output=True, text=True
    )
    if revision.returncode:
        raise ValueError("Identificação imutável da instalação de origem indisponível")
    with tempfile.TemporaryDirectory(prefix="hermes-seed-") as work:
        archive = Path(work) / "state.zip"
        start = time.monotonic()
        run(
            ["hermes", "backup", "--output", archive],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        duration = round(time.monotonic() - start, 2)
        env = {
            **os.environ,
            **{k.upper(): v for k, v in CFG.items() if k.startswith("r2_")},
            "AWS_ACCESS_KEY_ID": secrets()["R2_WRITER_ACCESS_KEY_ID"],
            "AWS_SECRET_ACCESS_KEY": secrets()["R2_WRITER_SECRET_ACCESS_KEY"],
        }
        record = json.loads(
            output(
                [
                    VENV / "python",
                    "backup/store.py",
                    "upload",
                    archive,
                    recipient,
                    version[1],
                    "git:" + revision.stdout.strip(),
                    "mac",
                    "migration",
                ],
                env=env,
            )
        )
        print(json.dumps(dict(record, export_seconds=duration)))


def main(op):
    if op == "backup" and os.environ.get("SOURCE") == "mac":
        backup_mac()
        return
    if op == "secrets":
        run([VENV / "ansible-vault", "edit" if VAULT.exists() else "create", VAULT])
        return
    b = (
        bootstrap(os.environ["HOST"], os.environ.get("BOOT_USER") or "root")
        if op == "apply" and os.environ.get("HOST")
        else target()
    )
    print("Alvo", b["id"], b["host"], flush=True)
    with (
        exclusive(ssh(b))
        if op in ("apply", "restore", "hermes", "backup")
        else contextlib.nullcontext()
    ):
        operate(op, b)


def operate(op, b):
    if op == "apply":
        play("host/configure.yml", b["host"], "admin", b["id"])
        play("hermes/deploy.yml", b["host"], "admin", b["id"])
        selector = os.environ.get("RESTORE")
        remote(b, "prepare", "restore" if selector else "normal")
        drain_id = os.environ.get("DRAIN_ID")
        if os.environ.get("ACTIVATE") == b["id"] and not os.environ.get("FENCED"):
            drain_id = drain_id or os.environ.get("REPLACE_ID")
        if selector and drain_id:
            old_id = name(drain_id)
            if (
                old_id == b["id"]
                or identity(device(old_id)) != old_id
                or device(old_id)["name"].split(".")[0] != NAME
            ):
                raise ValueError("Origem de migração inválida")
            old = json.loads(binding_path(old_id).read_text())
            verify(old)
            with exclusive(ssh(old)):
                remote(old, "drain")
                record = json.loads(
                    output(ssh(old, "sudo", "cat", "/var/lib/hermes-infra/last.json"))
                )
            if record["purpose"] != "migration":
                raise ValueError("Backup final ausente")
            selector = record["object"]
            os.environ["FENCED"] = old_id
        if selector:
            restore(b, selector)
        if not selector and not os.environ.get("ACTIVATE"):
            fresh = subprocess.run(
                ssh(b, "sudo", "test", "-f", "/var/lib/hermes-infra/fresh-setup")
            )
            if fresh.returncode == 0 and not [
                d
                for d in devices()
                if TAG in d.get("tags", []) and identity(d) != b["id"]
            ]:
                os.environ["ACTIVATE"] = b["id"]
        if os.environ.get("ACTIVATE") or selector:
            activate(b)
    elif op == "restore":
        remote(b, "prepare", "restore")
        restore(b, os.environ.get("BACKUP") or "latest")
        activate(b)
    elif op == "backup":
        remote(b, "manual")
    elif op == "status":
        remote(b, "status")
    elif op == "desktop":
        connect_desktop(b)
    elif op == "hermes":
        args = shlex.split(os.environ.get("ARGS", ""))
        run(ssh(b, "sudo", "-n", RUNTIME, "cli", *args, tty=sys.stdin.isatty()))
    elif op == "logs":
        if os.environ.get("SERVICE") != "backup":
            exists = subprocess.run(
                ssh(
                    b,
                    "sudo",
                    "docker",
                    "container",
                    "inspect",
                    "--format",
                    "{{.Name}}",
                    "hermes",
                ),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if exists.returncode == 1:
                print(
                    "Gateway ainda não implantado. SERVICE=backup consulta o journal."
                )
                return
            exists.check_returncode()
        cmd = (
            ["journalctl", "-u", "hermes-backup.service", "-n", "60", "--no-pager"]
            if os.environ.get("SERVICE") == "backup"
            else ["docker", "logs", "--tail", "60"]
        )
        if os.environ.get("FOLLOW") == "1":
            cmd.append("-f")
        if cmd[0] == "docker":
            cmd.append("hermes")
        run(ssh(b, "sudo", "-n", *cmd))
    elif op == "ssh":
        run(ssh(b, tty=sys.stdin.isatty()))
    else:
        raise ValueError("Operação desconhecida")


if __name__ == "__main__":
    try:
        op = sys.argv[1]
        with contextlib.ExitStack() as stack:
            if op in ("secrets", "apply", "restore", "backup", "hermes", "desktop"):
                lock = stack.enter_context((LOCAL / "operation.lock").open("a"))
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if (
                op in ("apply", "restore", "secrets")
                or (op == "backup" and os.environ.get("SOURCE") == "mac")
            ) and not os.environ.get("ANSIBLE_VAULT_PASSWORD_FILE"):
                result = subprocess.run(
                    [
                        "security",
                        "find-generic-password",
                        "-s",
                        "hermes-vps-vault",
                        "-w",
                    ],
                    capture_output=True,
                )
                password = (
                    result.stdout
                    if result.returncode == 0
                    else getpass.getpass("Senha do Vault: ").encode()
                )
                work = Path(stack.enter_context(tempfile.TemporaryDirectory()))
                secret = work / "vault"
                secret.write_bytes(password.strip() + b"\n")
                os.environ["ANSIBLE_VAULT_PASSWORD_FILE"] = str(secret)
            main(op)
    except BlockingIOError:
        sys.exit("Outra operação do Mac está em andamento")
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as e:
        sys.exit(f"Operação interrompida: {e}")
