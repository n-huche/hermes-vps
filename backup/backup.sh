#!/bin/bash
set -Eeuo pipefail
umask 077
state=/var/lib/hermes-infra
# Wait for a running transaction instead of losing the slot. Transactions call this with --under-lock.
if [[ ${1:-} != --under-lock ]]; then
    exec flock -w 1800 -E 75 /run/lock/hermes-infra.lock "$0" --under-lock "${1:?}"
fi
purpose=${2:?}
case "$purpose" in periodic|manual|migration|pre-update|post-update|pre-restore|post-restore) ;; *) exit 64 ;; esac
# The file contains literal values. Do not evaluate it as shell.
while IFS='=' read -r name value; do
    case "$name" in AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|R2_ENDPOINT|R2_BUCKET|R2_REGION|R2_PREFIX) export "$name=$value";; *) exit 65;; esac
done < /etc/hermes-infra/r2.env
if ! image=$(docker container inspect --format '{{.Image}}' hermes 2>/dev/null); then image=$(cat "$state/image"); fi
test -s /srv/hermes/data/config.yaml
available=$(df -PB1 /var/tmp/hermes-infra | awk 'NR==2 {print $4}')
used=$(du -sb /srv/hermes/data | cut -f1)
(( available > 2 * used + 16777216 )) || { echo 'Espaço de backup insuficiente' >&2; exit 1; }
find /var/tmp/hermes-infra -mindepth 1 -maxdepth 1 -type d -user root -name 'backup.????????' -mmin +1440 -exec rm -r -- {} +
# Data displaced by a restore is kept as long as R2 keeps the pre-restore backup.
find /srv/hermes -mindepth 1 -maxdepth 1 -type d -user 10000 -name 'previous-????????' -mtime +30 -exec rm -r -- {} +
work=$(mktemp -d /var/tmp/hermes-infra/backup.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 130' INT TERM HUP
install -d -o 10000 -g 10000 -m 700 "$work/export"
admin=(docker run --rm --network none --user 10000:10000 --env HOME=/opt/data --env HERMES_HOME=/opt/data
       --mount type=bind,src=/srv/hermes/data,dst=/opt/data --mount "type=bind,src=$work/export,dst=/export"
       --entrypoint /opt/hermes/.venv/bin/hermes "$image")
version_output=$("${admin[@]}" --version)
version=$(printf '%s\n' "$version_output" | sed -nE 's/.*Hermes Agent v?([0-9]+\.[0-9]+\.[0-9]+[^ ]*).*/\1/p' | head -1)
test -n "$version"
SECONDS=0
if ! "${admin[@]}" backup --output /export/state.zip >/dev/null 2>&1; then
    echo 'Backup nativo falhou; nenhum upload realizado.' >&2; exit 1
fi
echo "Exportação nativa em ${SECONDS}s"
# The exporter has exited. Encrypt a regular, single-link ZIP in root's staging area.
mv -T -- "$work/export/state.zip" "$work/state.zip"
[[ ! -L "$work/state.zip" && -f "$work/state.zip" && $(stat -c %h "$work/state.zip") == 1 ]]
python3 /usr/local/lib/hermes-infra/store.py upload "$work/state.zip" /etc/hermes-infra/recipient.pub "$version" "$image" "$(cut -c1-12 /etc/machine-id)" "$purpose" >"$work/confirmed.json"
install -m 600 "$work/confirmed.json" "$state/last.json.new"
mv -T "$state/last.json.new" "$state/last.json"
cat "$state/last.json"
