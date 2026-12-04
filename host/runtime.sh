#!/bin/bash
# Internal transactions. Every writer on this host uses the same kernel lock.
set -Eeuo pipefail
umask 077
state=/var/lib/hermes-infra
data=/srv/hermes/data
ops=/usr/local/lib/hermes-infra
compose=(docker compose -f /srv/hermes/compose.yml)
op=${1:?}; shift
if [[ $op == manual ]]; then
    exec flock -n -E 75 /run/lock/hermes-manual.lock "$0" request-service
fi
if [[ $op == request-service ]]; then
    touch /run/hermes-manual
    trap 'rm -f /run/hermes-manual' EXIT
    systemctl start hermes-backup.service
    test "$(systemctl show -p Result --value hermes-backup.service)" = success
    cat "$state/last.json"
    exit
fi
if [[ $op != locked ]]; then exec flock -n -E 75 /run/lock/hermes-infra.lock "$0" locked "$op" "$@"; fi
op=${1:?}; shift
tag=nousresearch/hermes-agent:latest
image=$(cat "$state/image" 2>/dev/null || true)
admin_run() {
    local home=$1 entry=$2; shift 2
    docker run --rm --network none --user 10000:10000 --env HOME=/opt/data --env HERMES_HOME=/opt/data \
        --mount "type=bind,src=$home,dst=/opt/data" --entrypoint "$entry" "$image" "$@"
}
remember_image() {
    if [[ $image != "$1" ]]; then
        printf '%s\n' "$1" > "$state/image.new"
        mv "$state/image.new" "$state/image"
        image=$1
    fi
}
check_gateway() {
    docker exec --user 10000 hermes /opt/hermes/.venv/bin/python -c '
from pathlib import Path
from gateway.status import live_gateway_pid_for_home, read_runtime_status
s = read_runtime_status() or {}
assert live_gateway_pid_for_home(Path("/opt/data")) and s.get("gateway_state") == "running"
platforms=s.get("platforms") or {}
assert all(p.get("state") not in ("connecting","failed","disconnected","error") for p in platforms.values())
'
}
stop_agent() {
    touch "$state/inhibit"
    systemctl disable --now hermes-backup.timer
    if docker container inspect hermes >/dev/null 2>&1; then
        docker update --restart=no hermes >/dev/null
        docker stop --time 90 hermes >/dev/null
        test "$(docker inspect -f '{{.State.Running}}' hermes)" = false
    fi
}
start_agent() {
    test -s "$data/config.yaml" && test ! -f "$state/restore-pending" || return 1
    test "$(docker image inspect -f '{{.Id}}' "$tag")" = "$image"
    if [[ -f "$data/.env" && ! -L "$data/.env" ]] &&
        timeout 5s setpriv --reuid=10000 --regid=10000 --clear-groups \
            grep -Fxqm1 'HERMES_DASHBOARD=1' "$data/.env"; then
        compose+=(-f /srv/hermes/desktop.yml)
    fi
    if ! "${compose[@]}" up -d --pull never; then
        stop_agent; return 1
    fi
    if [[ $(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' hermes) != unless-stopped ]]; then
        docker update --restart=unless-stopped hermes >/dev/null
    fi
    for ((attempt=0; attempt<60; attempt++)); do
        if check_gateway >/dev/null 2>&1; then
            rm -f "$state/inhibit"
            [[ -f "$state/active" ]] || touch "$state/active"
            rm -f "$state/fresh-setup"
            systemctl enable --now hermes-backup.timer
            return
        fi
        sleep 2
    done
    stop_agent
    echo 'Gateway não ficou pronto. Reinício automático e timer suspensos.' >&2
    return 1
}
backup() { /usr/local/bin/hermes-backup --under-lock "$1"; }
case "$op" in
restart-gateway)
    test -f "$state/active" && test ! -e "$state/inhibit" && test ! -e "$state/restore-pending" || exit 1
    docker restart --time 90 hermes >/dev/null
    start_agent
    ;;
prepare)
    # Keep the old container and image ID available until pre-update is confirmed.
    free=$(df -PB1 /var/lib | awk 'NR==2 {print $4}')
    (( free > 2147483648 )) || { echo 'Espaço insuficiente para preparar imagem' >&2; exit 1; }
    "${compose[@]}" pull --quiet
    new=$(docker image inspect -f '{{.Id}}' "$tag")
    running=$(docker inspect -f '{{.Image}}' hermes 2>/dev/null || true)
    if [[ -f "$state/active" && ! -f "$state/inhibit" && ${1:-} != restore ]]; then
        if [[ $new != "$running" ]]; then
            backup pre-update
            stop_agent
            touch "$state/update-pending"
        fi
        remember_image "$new"
        start_agent
        if [[ -f "$state/update-pending" ]]; then backup post-update; rm "$state/update-pending"; fi
    else
        remember_image "$new"
    fi
    echo "$new"
    ;;
restore)
    replace=${1:?}; expected=${2:?}; expanded=${3:?}; zipbytes=${4:?}
    [[ $expected =~ ^[a-f0-9]{64}$ && $expanded =~ ^[0-9]+$ && $zipbytes =~ ^[0-9]+$ ]]
    test -n "$image"
    [[ -z $(find "$data" -mindepth 1 -maxdepth 1 -print -quit) || $replace == yes ]] || {
        echo 'Dados existentes. Autorize a substituição no Mac.' >&2; exit 1; }
    (( $(df -PB1 /srv/hermes | awk 'NR==2{print $4}') > expanded + zipbytes + 67108864 ))
    find /srv/hermes -mindepth 1 -maxdepth 1 -type d -user root -name '.restore.????????' -mmin +1440 -exec rm -r -- {} +
    work=$(mktemp -d /srv/hermes/.restore.XXXXXXXX)
    trap 'rm -rf -- "$work"' EXIT
    trap 'exit 130' HUP INT TERM
    install -d -o 10000 -g 10000 -m 700 "$work/data"
    cat > "$work/input.zip"
    [[ $(stat -c %s "$work/input.zip") == "$zipbytes" ]]
    printf '%s  %s\n' "$expected" "$work/input.zip" | sha256sum --status -c
    chown 10000:10000 "$work/input.zip"
    if [[ -n $(find "$data" -mindepth 1 -maxdepth 1 -print -quit) && ! -s "$data/config.yaml" ]]; then
        echo "Volume existente sem configuração para backup. Preservado." >&2; exit 1
    fi
    touch "$state/restore-pending"
    stop_agent
    if [[ -s "$data/config.yaml" ]]; then backup pre-restore; fi
    if ! docker run --rm --network none --user 10000:10000 -e HOME=/opt/data -e HERMES_HOME=/opt/data \
        -v "$work/data:/opt/data" -v "$work/input.zip:/export.zip:ro" --entrypoint /opt/hermes/.venv/bin/hermes \
        "$image" import /export.zip --force >/dev/null 2>&1; then echo 'Importação nativa falhou' >&2; exit 1; fi
    docker run --rm --network none --user 10000:10000 -e HOME=/opt/data -e HERMES_HOME=/opt/data \
        -v "$work/data:/opt/data" -v "$work/input.zip:/export.zip:ro" -v "$ops/verify.py:/verify.py:ro" \
        --entrypoint /opt/hermes/.venv/bin/python "$image" /verify.py
    # Native parsing, validation and forward migration only on isolated new data.
    admin_run "$work/data" /opt/hermes/.venv/bin/python -c '
from pathlib import Path
from hermes_cli.config import require_parseable_user_config, migrate_config
import sqlite3, json
root=Path("/opt/data")
assert (root/"config.yaml").stat().st_size
require_parseable_user_config()
migrate_config(interactive=False,quiet=True)
for db in root.rglob("*.db"):
    if db.open("rb").read(16) == b"SQLite format 3\x00":
        with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True) as conn:
            assert conn.execute("PRAGMA quick_check").fetchall()==[("ok",)]
' >/dev/null
    # Atomic exchange on a single filesystem. Retain displaced user data outside the bind mount.
    previous="/srv/hermes/previous-${work##*.}"
    mv "$work/data" "$previous"
    python3 - "$previous" "$data" <<'PYCODE'
import ctypes, os, sys
lib=ctypes.CDLL(None,use_errno=True)
if lib.renameat2(-100,os.fsencode(sys.argv[1]),-100,os.fsencode(sys.argv[2]),2):
    raise OSError(ctypes.get_errno(),"renameat2")
PYCODE
    rmdir "$previous" 2>/dev/null || true
    touch "$state/restored"; rm -f "$state/active" "$state/restore-pending" "$state/fresh-setup" "$state/update-pending"
    echo 'Importado e validado. Gateway e timer suspensos.'
    ;;
drain)
    stop_agent
    backup migration
    ;;
ready)
    test ! -f "$state/restore-pending"
    test -s "$data/config.yaml"
    admin_run "$data" /opt/hermes/.venv/bin/python -c 'from hermes_cli.config import require_parseable_user_config; require_parseable_user_config()'
    ;;
activate)
    start_agent
    backup post-restore
    ;;
cli)
    cli_args=("$@")
    if [[ ${1:-} == -p || ${1:-} == --profile ]]; then
        [[ ${2:-} =~ ^[a-zA-Z0-9_-]+$ ]] || exit 64
        shift 2
    fi
    case "${1:-}" in
        --version|--help) ;;
        backup|import|update|gateway|service|dashboard|web|uninstall|-*|help-all)
            echo 'Use o fluxo administrado de operação.' >&2; exit 64;;
    esac
    ttyargs=(); [[ ! -t 0 ]] || ttyargs=(-it)
    if [[ -f "$state/active" && ! -f "$state/inhibit" ]]; then
        exec docker exec "${ttyargs[@]}" --user 10000 -e HOME=/opt/data hermes /opt/hermes/.venv/bin/hermes "${cli_args[@]}"
    fi
    network=(--network none)
    case "${1:-}" in
        setup) if [[ ! -f "$state/restored" && ! -f "$state/inhibit" ]]; then network=(); fi;;
        status|--version|--help|version|doctor|model|models|config|skills|sessions|tools|profile|auth) ;;
        *) echo 'Candidata isolada' >&2; exit 64;;
    esac
    docker run --rm "${ttyargs[@]}" "${network[@]}" --user 10000:10000 -e HOME=/opt/data \
        -v "$data:/opt/data" --entrypoint /opt/hermes/.venv/bin/hermes "$image" "${cli_args[@]}"
    if [[ ${1:-} == setup && ! -f "$state/restored" && ! -f "$state/inhibit" && -s "$data/config.yaml" ]]; then
        touch "$state/fresh-setup"
    fi
    ;;
status)
    echo "Alvo $(hostname); Docker $(docker version -f '{{.Server.Version}}'); Compose $(docker compose version --short)"
    tailscale status --json | python3 -c 'import sys,json;x=json.load(sys.stdin);s=x["Self"];print(x["BackendState"],s["ID"],s["DNSName"])'
    echo "Imagem $image"
    if [[ -n "$image" ]]; then admin_run "$data" /opt/hermes/.venv/bin/hermes --version 2>/dev/null | sed -n '1p'; fi
    degraded=0
    if [[ -f "$state/active" && ! -f "$state/inhibit" ]]; then
        check_gateway >/dev/null 2>&1 && echo 'Gateway operacional' || { echo 'Gateway degradado'; degraded=1; }
        systemctl is-active --quiet hermes-backup.timer || degraded=1
    else echo 'Candidata inativa'; fi
    systemctl list-timers --all hermes-backup.timer --no-pager
    df -h /srv/hermes | tail -1
    python3 - "$state/last.json" <<'PY' || degraded=1
import datetime as dt, json, sys
from pathlib import Path
p=Path(sys.argv[1])
if not p.exists(): sys.exit("Sem backup confirmado neste host")
d=json.loads(p.read_text())
age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(d["created-at"])).total_seconds()
print(d["object"],d["bytes"],"bytes;",round(age/3600,2),"horas")
sys.exit(age>43200)
PY
    exit "$degraded"
    ;;
*) exit 64;;
esac
