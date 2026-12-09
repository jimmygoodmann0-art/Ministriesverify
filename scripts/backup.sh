#!/usr/bin/env bash
# Database + uploaded files -> $BACKUP_DIR (default /var/backups/puntland-verify), old files removed after
# $BACKUP_KEEP_DAYS (default 14). Optionally copies to another place with rclone: set RCLONE_REMOTE=name:folder
# Run daily from cron (see DEPLOY.md). Backups contain personal data: protect and encrypt them.
source "$(dirname "$0")/_common.sh"
need_env
set -a; . ./.env; set +a
OUT="${BACKUP_DIR:-/var/backups/puntland-verify}"
KEEP="${BACKUP_KEEP_DAYS:-14}"
mkdir -p "$OUT"; chmod 700 "$OUT"
stamp="$(date +%F-%H%M)"

$COMPOSE exec -T db pg_dump -U "${POSTGRES_USER:-verify}" "${POSTGRES_DB:-puntland_verify}" | gzip > "$OUT/db-$stamp.sql.gz"
test -s "$OUT/db-$stamp.sql.gz" && gzip -t "$OUT/db-$stamp.sql.gz"

docker run --rm -v puntland-verify_media:/data:ro -v "$OUT":/out alpine \
  tar czf "/out/media-$stamp.tar.gz" -C /data .

find "$OUT" -type f \( -name 'db-*.sql.gz' -o -name 'media-*.tar.gz' \) -mtime +"$KEEP" -delete

if [ -n "${RCLONE_REMOTE:-}" ] && command -v rclone >/dev/null 2>&1; then
  rclone copy "$OUT" "$RCLONE_REMOTE" --include "*-$stamp.*" && echo "Copied off-server to $RCLONE_REMOTE"
fi
echo "Backup done: $OUT/db-$stamp.sql.gz and media-$stamp.tar.gz"
