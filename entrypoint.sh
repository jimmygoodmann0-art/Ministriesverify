#!/bin/sh
set -e

APPS="ministries documents verify portal api"
MEDIA_ROOT="${MEDIA_ROOT:-/app/media}"

# Drop root privileges: fix ownership of the media folder (volumes/disks are mounted root-owned), then re-run as "app".
if [ "$(id -u)" = "0" ] && command -v gosu >/dev/null 2>&1 && id app >/dev/null 2>&1; then
  if [ "$FILE_STORAGE" != "database" ]; then
    mkdir -p "$MEDIA_ROOT"
    find "$MEDIA_ROOT" ! -user app -exec chown app:app {} + 2>/dev/null || true
  fi
  exec gosu app "$0" "$@"
fi

# Migrations must be committed to the repo. Fail loudly instead of starting with an empty schema.
missing=""
for a in $APPS; do
  ls "$a"/migrations/0001_*.py >/dev/null 2>&1 || missing="$missing $a"
done
if [ -n "$missing" ]; then
  # Demo default: generate automatically unless ALLOW_AUTO_MIGRATIONS is explicitly 0/false/no.
  AUTO=$(printf '%s' "${ALLOW_AUTO_MIGRATIONS:-1}" | tr -d ' "'"'"'' | tr 'A-Z' 'a-z')
  if [ "$AUTO" != "0" ] && [ "$AUTO" != "false" ] && [ "$AUTO" != "no" ]; then
    echo "WARNING: no migrations for:$missing. Generating inside the container (first-deploy shortcut only)."
    python manage.py makemigrations $APPS --noinput
  else
    echo "ERROR: missing migrations for:$missing"
    echo "Generate them once, commit the migrations/ folders, then redeploy:"
    echo "  docker compose run --rm --entrypoint '' web python manage.py makemigrations $APPS"
    exit 1
  fi
fi

if [ "$FILE_STORAGE" != "database" ]; then
  mkdir -p "$MEDIA_ROOT/photos" "$MEDIA_ROOT/logos" "$MEDIA_ROOT/issued"
fi

python manage.py migrate --noinput
python manage.py createcachetable

# Optional: create the first superuser from environment variables (safe to repeat)
if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
  python manage.py createsuperuser --noinput \
    --email "${DJANGO_SUPERUSER_EMAIL:-admin@example.com}" >/dev/null 2>&1 || true
fi

# Optional: load demo data (idempotent). Set SEED_DEMO=1 and DEMO_PASSWORD.
if [ "$SEED_DEMO" = "1" ]; then
  python manage.py seed_demo
fi

# Optional: create the Garowe Local Government tenant and its Birth Certificate template (idempotent).
if [ "$SEED_GAROWE" = "1" ]; then
  if [ "$SEED_GAROWE_STAFF" = "1" ]; then
    python manage.py seed_garowe --demo-staff
  else
    python manage.py seed_garowe
  fi
fi

exec "$@"
