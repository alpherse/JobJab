#!/bin/bash
# Single scheduler. Manual dumps are managed by scripts/backup.sh separately.
set -eu
export LC_ALL=C
umask 077
script=$(realpath "$0")
cd "${BACKUP_DIR:-/backups}"
shopt -s nullglob
pattern='auto-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z-??????.dump'

save() (
    set -e
    # Avoid a dump of an empty cluster while waiting for the initial migrations.
    ready=$(psql -XAt -v ON_ERROR_STOP=1 -c "SELECT to_regclass('public.vacancies') IS NOT NULL")
    if [[ $ready != t ]]; then
        echo "Waiting for initial migrations" >&2
        exit 1
    fi
    tmp=$(mktemp .pending.XXXXXX)
    trap 'rm -f -- "$tmp"' EXIT
    pg_dump --format=custom --file="$tmp"
    pg_restore --list "$tmp" >/dev/null
    name="auto-$(date -u +%Y%m%dT%H%M%SZ)-${tmp##*.}.dump"
    mv -- "$tmp" "$name"
    echo "Saved $name"
    files=( $pattern )
    for ((i=0; i<${#files[@]}-7; i++)); do
        rm -- "${files[i]}"
    done
)

check_due() {
    local files=( $pattern ) last now
    if (( ${#files[@]} )); then
        last=$(stat -c %Y -- "${files[-1]}")
        now=$(date +%s)
        if (( now >= last && now - last < 86400 )); then
            return 0
        fi
    fi
    save
}

case ${1:-loop} in
    once) check_due ;;
    loop)
        trap 'exit 0' TERM INT
        while true; do
            # Run the check in a new shell so errors abort before publishing or pruning.
            bash "$script" once || echo "Backup not saved or cleanup failed, retry in 60s" >&2
            sleep 60 &
            wait "$!"
        done ;;
    *) exit 2 ;;
esac
