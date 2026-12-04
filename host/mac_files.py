"""Acesso por arquivo com seleção e confirmação na sessão do operador."""
import contextlib
import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

ACTIONS = {
    "ler-arquivo-mac": "Enviar um arquivo escolhido no Mac ao Hermes.",
    "editar-arquivo-mac": "Revisar uma proposta para um arquivo lido anteriormente.",
    "criar-arquivo-mac": "Escolher onde salvar um novo arquivo.",
    "lixeira-mac": "Mover um arquivo escolhido no Mac para a Lixeira.",
}
PICK = """
on run argv
    try
        if item 2 of argv is "novo" then
            set f to choose file name with prompt (item 1 of argv) default name (item 3 of argv)
        else
            set f to choose file with prompt (item 1 of argv)
        end if
        return POSIX path of f
    on error number -128
        return ""
    end try
end run
"""


def choose(action, name):
    if not isinstance(name, str) or not name or len(name) > 255 or not name.isprintable() or Path(name).name != name or name in (".", ".."):
        raise ValueError("Nome inválido")
    prompt = ACTIONS[action] + "\nNome sugerido pelo Hermes: " + name
    mode = "novo" if action == "criar-arquivo-mac" else "existente"
    p = subprocess.run(["/usr/bin/osascript", "-e", PICK, prompt, mode, name], capture_output=True, timeout=180)
    selected = os.fsdecode(p.stdout.removesuffix(b"\n"))
    return Path(selected) if p.returncode == 0 and selected else None


@contextlib.contextmanager
def regular(path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("Escolha um arquivo regular.")
        yield stream, st


def identity(st):
    return (st.st_dev, st.st_ino, st.st_ctime_ns, st.st_size)


def review(work, path, original, proposed, ask):
    preview = proposed
    if original and max(original.stat().st_size, proposed.stat().st_size) <= 1024 * 1024:
        try:
            for p in (original, proposed):
                if "\0" in p.read_text(encoding="utf-8"):
                    raise ValueError
            preview = work / "Diferenças.txt"
            with preview.open("wb") as out:
                rc = subprocess.run(["/usr/bin/diff", "-u", str(original), str(proposed)], stdout=out).returncode
            if rc not in (0, 1):
                raise ValueError("Falha ao preparar a diferença")
        except (UnicodeError, ValueError):
            preview = proposed
    if not ask(f"Revisar a proposta para {path}?\nFeche a prévia para decidir se deseja gravar."):
        return False
    subprocess.run(["/usr/bin/qlmanage", "-p", str(preview)], check=True, timeout=300,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return ask(f"Gravar a versão revisada neste destino?\n\n{path}\n{proposed.stat().st_size:,} bytes")


def transfer(request, audit, node, ask, send, receive):
    audit.execute("CREATE TABLE IF NOT EXISTS arquivos (id TEXT PRIMARY KEY, no TEXT, caminho TEXT, sha TEXT, dev INTEGER, ino INTEGER)")
    rid, action = request["id"], request["acao"]
    if action == "editar-arquivo-mac":
        if not isinstance(request.get("leitura"), str):
            return "ID de leitura inválido", {}
        row = audit.execute("SELECT caminho,sha,dev,ino FROM arquivos WHERE id=? AND no=?",
                            (request.get("leitura"), node)).fetchone()
        if not row:
            return "leitura anterior desconhecida neste Mac", {}
        path = Path(row[0])
    else:
        path = choose(action, request.get("nome"))
        if path is None:
            return "cancelado", {}

    if action == "lixeira-mac":
        st = path.lstat()
        if not stat.S_ISREG(st.st_mode):
            return "escolha um arquivo regular", {}
        if not ask(f"Mover para a Lixeira?\n\n{path}\n{st.st_size:,} bytes"):
            return "recusado ou expirado", {}
        if identity(st) != identity(path.lstat()):
            return "arquivo mudou; solicite novamente", {}
        subprocess.run(["/usr/bin/trash", str(path)], check=True)
        return "concluído", {}

    with tempfile.TemporaryDirectory(prefix="hermes-arquivo-") as temp:
        work = Path(temp)
        size = request.get("bytes")
        if action != "ler-arquivo-mac":
            if type(size) is not int or size < 0:
                return "proposta indisponível; faça novo pedido", {}
            if size >= shutil.disk_usage(work).free:
                return "espaço insuficiente para revisar a proposta", {}
            if not ask(f"Receber a proposta do Hermes para revisão?\n\n{path}\n{size:,} bytes"):
                return "recusado ou expirado", {}
        original = None
        if action != "criar-arquivo-mac":
            original = work / "Original"
            with regular(path) as (stream, st):
                if action == "ler-arquivo-mac" and not ask(f"Enviar este arquivo ao Hermes na VPS?\n\n{path}\n{st.st_size:,} bytes"):
                    return "recusado ou expirado", {}
                if st.st_size >= shutil.disk_usage(work).free:
                    return "espaço insuficiente para copiar o original", {}
                with original.open("wb") as out:
                    remaining = st.st_size
                    while remaining:
                        chunk = stream.read(min(remaining, 1024 * 1024))
                        if not chunk:
                            return "arquivo mudou; solicite novamente", {}
                        out.write(chunk)
                        remaining -= len(chunk)
                if identity(st) != identity(path.lstat()):
                    return "arquivo mudou; solicite novamente", {}
            with original.open("rb") as src:
                sha = hashlib.file_digest(src, "sha256").hexdigest()
            if action == "ler-arquivo-mac":
                with original.open("rb") as src:
                    send(src)
                audit.execute("INSERT INTO arquivos VALUES (?,?,?,?,?,?)", (rid, node, str(path), sha, st.st_dev, st.st_ino))
                return "concluído", {"nome": path.name}
            if (sha, st.st_dev, st.st_ino) != row[1:]:
                return "arquivo mudou desde a leitura; solicite nova leitura", {}
            if st.st_nlink != 1 or st.st_uid != os.getuid() or not os.access(path, os.W_OK):
                return "arquivo sem permissão de substituição", {}
        elif os.path.lexists(path):
            return "destino já existe; use editar-arquivo-mac", {}

        proposed = work / ("Proposta" + path.suffix)
        if size >= shutil.disk_usage(work).free:
            return "espaço insuficiente para revisar a proposta", {}
        with proposed.open("wb") as out:
            receive(out, size)
        if proposed.stat().st_size != size:
            return "transferência incompleta; faça novo pedido", {}
        if not review(work, path, original, proposed, ask):
            return "recusado ou expirado", {}
        if size >= shutil.disk_usage(path.parent).free:
            return "espaço insuficiente no destino", {}
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".hermes-", delete=False) as handle:
            stage = Path(handle.name)
        try:
            if original:
                subprocess.run(["/bin/cp", "-p", str(path), str(stage)], check=True)
            with proposed.open("rb") as src, stage.open("wb") as out:
                shutil.copyfileobj(src, out)
                out.flush()
                os.fsync(out.fileno())
            if original:
                if identity(path.lstat()) != identity(st):
                    return "arquivo mudou durante a revisão; solicite nova leitura", {}
                os.replace(stage, path)
            else:
                os.link(stage, path)
        finally:
            stage.unlink(missing_ok=True)
    return "concluído", {}
