#!/bin/sh
set -e

APPS="ministries documents verify portal api"
MEDIA_ROOT="${MEDIA_ROOT:-/app/media}"

# Migrations must be committed to the repo. Fail loudly instead of starting with an empty schema.
missing=""
for a in $APPS; do
  ls "$a"/migrations/0001_*.py >/dev/null 2>&1 || missing="$missing $a"
done
if [ -n "$missing" ]; then
  # They are part of the repo, so this only happens when files were left out. Generating is off unless asked for.
  AUTO=$(printf '%s' "${ALLOW_AUTO_MIGRATIONS:-0}" | tr -d ' "'"'"'' | tr 'A-Z' 'a-z')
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

# Garowe Local Government + Birth Certificate type (idempotent; never overwrites edits). A failure must not stop the app.
python manage.py seed_garowe || echo "WARNING: seed_garowe failed; Garowe Local Government was not created."

# Optional: load demo data (idempotent). Set SEED_DEMO=1 and DEMO_PASSWORD.
if [ "$SEED_DEMO" = "1" ]; then
  python manage.py seed_demo
fi

exec "$@"
