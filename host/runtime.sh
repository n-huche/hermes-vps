#!/bin/bash
# Internal transactions. Every writer on this host uses the same kernel lock.
set -Eeuo pipefail
umask 077
state=/var/lib/hermes-infra
data=/srv/hermes/data
ops=/usr/local/lib/hermes-infra
compose=(docker compose -f /srv/hermes/compose.yml)
op=${1:?}; shift
active() { [[ -f $state/active && ! -f $state/inhibit ]]; }
populated() { [[ -n $(find "$data" -mindepth 1 -maxdepth 1 -print -quit) ]]; }
require_replace() {
    [[ $1 == yes ]] || ! populated || {
        echo 'Dados existentes. Para autorizar backup prévio e troca: REPLACE_DATA=ID' >&2; exit 1; }
}
cli_args() {
    if [[ ${1:-} == -p || ${1:-} == --profile ]]; then
        [[ ${2:-} =~ ^[a-zA-Z0-9_-]+$ ]] || exit 64
        sub=${3:-}
    else
        sub=${1:-}
    fi
    case "$sub" in
        --version|--help) ;;
        backup|import|update|gateway|service|dashboard|web|uninstall|-*|help-all)
            echo 'Use o fluxo administrado de operação.' >&2; exit 64;;
    esac
    ttyargs=(); [[ ! -t 0 ]] || ttyargs=(-it)
}
# Reads and sessions in the running gateway skip the lock, so they never block a backup.
case "$op" in
manual)
    # The unit waits for the transaction lock and reports its real result.
    systemctl start hermes-backup@manual.service
    cat "$state/last.json"
    exit;;
logs)
    follow=(); [[ ${2:-} != follow ]] || follow=(-f)
    case "${1:-}" in
        # Transactions run their backups inline; only these two instances go through systemd.
        backup) exec journalctl -u hermes-backup@periodic -u hermes-backup@manual -n 60 --no-pager "${follow[@]}";;
        gateway)
            docker container inspect hermes >/dev/null 2>&1 || {
                echo 'Gateway ainda não implantado. SERVICE=backup consulta o journal.'; exit 0; }
            exec docker logs --tail 60 "${follow[@]}" hermes;;
        *) exit 64;;
    esac;;
desktop)
    # The Mac checks that the loopback backend requires password login.
    active || { echo 'Gateway inativo ou suspenso' >&2; exit 1; }
    exec curl -fsS --retry 10 --retry-delay 1 --retry-connrefused --max-time 8 http://127.0.0.1:9119/api/status;;
cli)
    cli_args "$@"
    if active; then
        exec docker exec "${ttyargs[@]}" --user 10000 -e HOME=/opt/data hermes /opt/hermes/.venv/bin/hermes "$@"
    fi;;
esac
if [[ $op != locked ]]; then exec flock -n -E 75 /run/lock/hermes-infra.lock "$0" locked "$op" "$@"; fi
op=${1:?}; shift
# compose.yml pins the image by digest. Only a changed pin updates Hermes.
ref=$("${compose[@]}" config --images)
[[ $ref =~ ^nousresearch/hermes-agent@sha256:[0-9a-f]{64}$ ]]
image=$(cat "$state/image" 2>/dev/null || true)
# Isolated admin container: no network, agent UID and explicit entrypoint (the image supervises with s6).
# Usage: admin_run DATA_DIR [--mount SPEC]... hermes|python [ARGS...]
admin_run() {
    local mounts=(--mount "type=bind,src=$1,dst=/opt/data"); shift
    while [[ $1 == --mount ]]; do mounts+=("$1" "$2"); shift 2; done
    docker run --rm --network none --user 10000:10000 --env HOME=/opt/data --env HERMES_HOME=/opt/data \
        "${mounts[@]}" --entrypoint "/opt/hermes/.venv/bin/$1" "$image" "${@:2}"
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
    test "$(docker image inspect -f '{{.Id}}' "$ref")" = "$image"
    local files=("${compose[@]}")
    if [[ -f "$data/.env" && ! -L "$data/.env" ]] &&
        timeout 5s setpriv --reuid=10000 --regid=10000 --clear-groups \
            grep -Fxqm1 'HERMES_DASHBOARD=1' "$data/.env"; then
        files+=(-f /srv/hermes/desktop.yml)
    fi
    if ! "${files[@]}" up -d --pull never; then
        stop_agent; return 1
    fi
    if [[ $(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' hermes) != unless-stopped ]]; then
        docker update --restart=unless-stopped hermes >/dev/null
    fi
    for ((attempt=0; attempt<60; attempt++)); do
        if check_gateway >/dev/null 2>&1; then
            rm -f "$state/inhibit"
            [[ -f "$state/active" ]] || touch "$state/active"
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
# The first healthy start on a new image is confirmed by a backup; the old image is then unused.
finish_update() {
    backup post-update
    rm "$state/update-pending"
    docker image prune --all --force >/dev/null || echo 'Imagem antiga não removida' >&2
}
case "$op" in
resolve)
    # Report the current digest of the stable channel. The running gateway is untouched.
    docker pull --quiet nousresearch/hermes-agent:latest >/dev/null
    docker image inspect -f '{{range .RepoDigests}}{{println .}}{{end}}' nousresearch/hermes-agent:latest |
        grep -Exm1 'nousresearch/hermes-agent@sha256:[0-9a-f]{64}'
    ;;
prepare)
    mode=${1:?}
    case "$mode" in
        normal) ;;
        # Refuse before recording the pinned image: a refused restore leaves the host as it was.
        restore) require_replace "${2:?}";;
        *) exit 64;;
    esac
    # Keep the old container and image ID available until pre-update is confirmed.
    free=$(df -PB1 /var/lib | awk 'NR==2 {print $4}')
    (( free > 2147483648 )) || { echo 'Espaço insuficiente para preparar imagem' >&2; exit 1; }
    "${compose[@]}" pull --quiet
    new=$(docker image inspect -f '{{.Id}}' "$ref")
    running=$(docker inspect -f '{{.Image}}' hermes 2>/dev/null || true)
    if active && [[ $mode == normal ]]; then
        if [[ $new != "$running" ]]; then
            backup pre-update
            stop_agent
            touch "$state/update-pending"
        fi
        remember_image "$new"
        start_agent
        if [[ -f "$state/update-pending" ]]; then finish_update; fi
    else
        remember_image "$new"
    fi
    echo "$new"
    ;;
restore)
    replace=${1:?}; expected=${2:?}; expanded=${3:?}; zipbytes=${4:?}
    [[ $expected =~ ^[a-f0-9]{64}$ && $expanded =~ ^[0-9]+$ && $zipbytes =~ ^[0-9]+$ ]]
    test -n "$image"
    require_replace "$replace"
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
    if populated && [[ ! -s "$data/config.yaml" ]]; then
        echo "Volume existente sem configuração para backup. Preservado." >&2; exit 1
    fi
    touch "$state/restore-pending"
    stop_agent
    if [[ -s "$data/config.yaml" ]]; then backup pre-restore; fi
    archive=(--mount "type=bind,src=$work/input.zip,dst=/export.zip,readonly")
    if ! admin_run "$work/data" "${archive[@]}" hermes import /export.zip --force >/dev/null 2>&1; then
        echo 'Importação nativa falhou' >&2; exit 1
    fi
    admin_run "$work/data" "${archive[@]}" --mount "type=bind,src=$ops/verify.py,dst=/verify.py,readonly" \
        python /verify.py
    # Native parsing, validation and forward migration only on isolated new data.
    admin_run "$work/data" python -c '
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
    mv -T "$work/data" "$previous"
    mv --exchange -T "$previous" "$data"
    if ! rmdir "$previous" 2>/dev/null; then touch "$previous"; fi
    rm -f "$state/active" "$state/restore-pending" "$state/update-pending"
    echo 'Importado e validado. Gateway e timer suspensos.'
    ;;
drain)
    stop_agent
    backup migration
    ;;
ready)
    test ! -f "$state/restore-pending"
    test -s "$data/config.yaml"
    admin_run "$data" python -c 'from hermes_cli.config import require_parseable_user_config; require_parseable_user_config()'
    ;;
activate)
    start_agent
    # An update that failed after migrating the data is confirmed by its first healthy start.
    if [[ -f "$state/update-pending" ]]; then
        finish_update
    else
        backup post-restore
    fi
    ;;
cli)
    cli_args "$@"
    network=(--network none)
    case "$sub" in
        # Network only on a new install: every restore, stop or failed start leaves inhibit.
        setup) if [[ ! -f "$state/inhibit" ]]; then network=(); fi;;
        status|--version|--help|version|doctor|model|models|config|skills|sessions|tools|profile|auth) ;;
        *) echo 'Candidata isolada' >&2; exit 64;;
    esac
    docker run --rm "${ttyargs[@]}" "${network[@]}" --user 10000:10000 -e HOME=/opt/data \
        -v "$data:/opt/data" --entrypoint /opt/hermes/.venv/bin/hermes "$image" "$@"
    ;;
status)
    echo "Docker $(docker version -f '{{.Server.Version}}'); Compose $(docker compose version --short)"
    node=$(tailscale status --json | python3 -c 'import sys,json;x=json.load(sys.stdin);s=x["Self"];print(x["BackendState"],s["ID"],s["DNSName"])')
    read -r backend id dns <<< "$node"
    echo "$backend $id $dns"
    echo "Imagem $ref"
    degraded=0
    if [[ -n "$image" ]]; then
        admin_run "$data" hermes --version 2>/dev/null | sed -n '1p' || { echo 'Versão do Hermes indisponível'; degraded=1; }
    fi
    if active; then
        check_gateway >/dev/null 2>&1 && echo 'Gateway operacional' || { echo 'Gateway degradado'; degraded=1; }
        systemctl is-active --quiet hermes-backup.timer || { echo 'Timer de backup inativo'; degraded=1; }
        [[ $(docker inspect -f '{{.Image}}' hermes) == "$image" ]] || { echo 'Imagem em execução difere da registrada'; degraded=1; }
    elif [[ -n ${1:-} && $dns == "$1"-* && ! -f "$state/active" ]]; then
        echo 'Candidata inativa'
    else
        echo 'Gateway de produção inativo ou suspenso'
        degraded=1
    fi
    systemctl list-timers --all hermes-backup.timer --no-pager
    df -h /srv/hermes | tail -1
    if [[ -f /run/reboot-required ]]; then echo 'Atualização de segurança pede reinício: automático às 07:30 UTC'; fi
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
