#!/bin/sh
# Restore a trusted backup to a NEW database only. Never overwrite the active DB.
set -eu
file=${1:?Pass the path to a JobJab dump}
exec 3< "$file"
cd "$(dirname "$0")/.."
name="jj_restore_$(date -u +%Y%m%d%H%M%S)_$$"
printf 'Test database %s\n' "$name"
docker compose exec -T db sh -ec '
    createdb -U "$POSTGRES_USER" --maintenance-db="$POSTGRES_DB" "$1"
    pg_restore -U "$POSTGRES_USER" -d "$1" --no-owner --no-acl --single-transaction --exit-on-error
    psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1" -c "SELECT version_num FROM alembic_version; SELECT count(*) FROM vacancies;"
' sh "$name" <&3
