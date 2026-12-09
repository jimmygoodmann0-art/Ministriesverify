#!/usr/bin/env bash
# Restore:  scripts/restore.sh /var/backups/puntland-verify/db-2026-12-07-0300.sql.gz [media-...tar.gz]
# WARNING: replaces the current database (and media, if a media file is given).
source "$(dirname "$0")/_common.sh"
need_env
set -a; . ./.env; set +a
DBFILE="${1:?usage: restore.sh db-backup.sql.gz [media-backup.tar.gz]}"
MEDIAFILE="${2:-}"
U="${POSTGRES_USER:-verify}"; D="${POSTGRES_DB:-puntland_verify}"
read -r -p "This REPLACES the live data with the backup. Type YES to continue: " ok
[ "$ok" = "YES" ] || { echo "Cancelled."; exit 1; }

$COMPOSE stop web caddy
$COMPOSE exec -T db psql -U "$U" -d postgres -c "DROP DATABASE IF EXISTS \"$D\" WITH (FORCE);"
$COMPOSE exec -T db psql -U "$U" -d postgres -c "CREATE DATABASE \"$D\" OWNER \"$U\";"
gunzip -c "$DBFILE" | $COMPOSE exec -T db psql -U "$U" -d "$D" -v ON_ERROR_STOP=1 >/dev/null
if [ -n "$MEDIAFILE" ]; then
  docker run --rm -v puntland-verify_media:/data -v "$(dirname "$(readlink -f "$MEDIAFILE")")":/in alpine \
    sh -c "rm -rf /data/* && tar xzf /in/$(basename "$MEDIAFILE") -C /data"
fi
$COMPOSE up -d
echo "Restore finished."
