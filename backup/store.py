"""ZIP, age and R2 operations shared by the Mac and the backup service."""

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath

OBJECT = re.compile(r"(\d{4}-\d\d-\d\dT\d\d-\d\d-\d\dZ)-[0-9a-f]{32}\.zip\.age")
STAMP = "%Y-%m-%dT%H-%M-%SZ"


def verify_zip(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if not names or len(names) != len(set(names)):
            raise ValueError("ZIP vazio ou entradas duplicadas")
        if any(
            PurePosixPath(n).is_absolute() or ".." in PurePosixPath(n).parts
            for n in names
        ):
            raise ValueError("Caminho inválido no ZIP")
        if (
            not any(PurePosixPath(n).name == "config.yaml" for n in names)
            or archive.testzip()
        ):
            raise ValueError("Backup inválido ou sem configuração Hermes")
        return sum(i.file_size for i in archive.infolist())


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def aws(*args):
    env = dict(
        os.environ,
        AWS_PAGER="",
        AWS_EC2_METADATA_DISABLED="true",
        AWS_REQUEST_CHECKSUM_CALCULATION="when_required",
        AWS_RESPONSE_CHECKSUM_VALIDATION="when_required",
    )
    cmd = [
        "aws",
        "--endpoint-url",
        env["R2_ENDPOINT"],
        "--region",
        env["R2_REGION"],
        "--output",
        "json",
        *args,
    ]
    p = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode:
        code = re.search(rb"\(([\w.-]+)\) when calling", p.stderr)
        raise RuntimeError(
            f"R2 {args[1]} falhou ({code[1].decode() if code else p.returncode})"
        )
    return json.loads(p.stdout) if p.stdout.strip().startswith((b"{", b"[")) else {}


def s3(action, *args):
    return aws("s3api", action, "--bucket", os.environ["R2_BUCKET"], *args)


def metadata(key):
    prefix = os.environ["R2_PREFIX"]
    match = OBJECT.fullmatch(key.removeprefix(prefix))
    if not key.startswith(prefix) or not match:
        raise ValueError("Objeto fora do prefixo ou nome inválido")
    date = dt.datetime.strptime(match[1], STAMP)
    h = s3("head-object", "--key", key)
    meta = h["Metadata"]
    if (
        not re.fullmatch("[0-9a-f]{64}", meta.get("sha256", ""))
        or meta.get("created-at") != date.isoformat() + "Z"
        or h["ContentLength"] <= 0
        or not all(
            meta.get(k)
            for k in ("instance", "purpose", "image-digest", "hermes-version")
        )
    ):
        raise ValueError("Metadados do objeto inválidos")
    return h


def upload(path, recipient, version, image, instance, purpose):
    verify_zip(path)
    cipher = path.with_suffix(".zip.age")
    subprocess.run(["age", "-R", recipient, "-o", cipher, path], check=True)
    zipped = path.stat().st_size
    path.unlink()
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    key = (
        os.environ["R2_PREFIX"]
        + now.strftime(STAMP)
        + "-"
        + uuid.uuid4().hex
        + ".zip.age"
    )
    size = cipher.stat().st_size
    meta = {
        "created-at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "hermes-version": version,
        "image-digest": image,
        "instance": instance,
        "purpose": purpose,
        "sha256": sha(cipher),
    }
    start = time.monotonic()
    if size <= 5_000_000_000:
        s3(
            "put-object",
            "--key",
            key,
            "--body",
            str(cipher),
            "--metadata",
            json.dumps(meta),
            "--if-none-match",
            "*",
        )
    else:
        aws(
            "s3",
            "cp",
            str(cipher),
            "s3://" + os.environ["R2_BUCKET"] + "/" + key,
            "--metadata",
            json.dumps(meta),
            "--only-show-errors",
        )
    h = metadata(key)
    if h["ContentLength"] != size or h["Metadata"] != meta:
        raise ValueError("Confirmação HEAD diverge do upload")
    return dict(
        object=key,
        bytes=size,
        zip_bytes=zipped,
        upload_seconds=round(time.monotonic() - start, 2),
        **meta,
    )


def download(selector, identity, out):
    prefix = os.environ["R2_PREFIX"]
    if selector == "latest":
        rows = s3("list-objects-v2", "--prefix", prefix).get("Contents", [])
        keys = [
            i["Key"]
            for i in rows
            if i["Size"] > 0 and OBJECT.fullmatch(i["Key"][len(prefix) :])
        ]
        if not keys:
            raise ValueError("Nenhum backup no prefixo")
        selector = max(keys)
    h = metadata(selector)
    if shutil.disk_usage(out.parent).free < 2 * h["ContentLength"] + 16 * 1024**2:
        raise ValueError("Espaço insuficiente no Mac")
    cipher = out.with_suffix(".zip.age")
    start = time.monotonic()
    s3("get-object", "--key", selector, str(cipher))
    elapsed = round(time.monotonic() - start, 2)
    if (
        cipher.stat().st_size != h["ContentLength"]
        or sha(cipher) != h["Metadata"]["sha256"]
    ):
        raise ValueError("Hash ou tamanho do download diverge")
    subprocess.run(["age", "-d", "-i", identity, "-o", out, cipher], check=True)
    cipher.unlink()
    return dict(
        object=selector,
        download_seconds=elapsed,
        raw_bytes=verify_zip(out),
        **h["Metadata"],
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        action, path, *args = sys.argv[1:]
        if action == "upload":
            result = upload(Path(path), *args)
        elif action == "download":
            result = download(args[0], args[1], Path(path))
        else:
            raise ValueError("Operação desconhecida")
        print(json.dumps(result))
    except (
        ValueError,
        OSError,
        RuntimeError,
        subprocess.CalledProcessError,
        zipfile.BadZipFile,
    ) as exc:
        sys.exit(str(exc))
