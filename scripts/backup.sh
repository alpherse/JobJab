#!/bin/sh
# Run from the host with Docker Compose available.
set -eu
umask 077
cd "$(dirname "$0")/.."
dest=${JOBJAB_BACKUPS:-"$HOME/JobJab-backups"}
mkdir -p "$dest"
tmp=$(mktemp "$dest/.backup.XXXXXX")
trap 'rm -f "$tmp"' EXIT
docker compose exec -T db sh -ec 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$tmp"
docker compose exec -T db pg_restore --list < "$tmp" > /dev/null
out="$dest/jobjab-$(date -u +%Y%m%dT%H%M%SZ)-$$.dump"
mv "$tmp" "$out"
printf '%s\n' "$out"
