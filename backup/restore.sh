#!/bin/sh
set -eu
umask 077
project=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
exec "$project/.venv/bin/python" "$project/backup/store.py" download "$1" "$2" "$3"
