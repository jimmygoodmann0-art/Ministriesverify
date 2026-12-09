#!/usr/bin/env bash
# First deployment AND every update: migrations -> build -> start -> wait until healthy.
source "$(dirname "$0")/_common.sh"
need_env
echo "== 1/3 Migrations"
bash scripts/make_migrations.sh
echo "== 2/3 Build and start"
$COMPOSE up -d --build
echo "== 3/3 Waiting for the app to become healthy (first start applies migrations, can take a minute)"
for i in $(seq 1 60); do
  cid=$($COMPOSE ps -q web 2>/dev/null || true)
  state=""
  [ -n "$cid" ] && state=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$cid" 2>/dev/null || true)
  if [ "$state" = "healthy" ]; then
    DOMAIN=$(grep -E '^DOMAIN=' .env | cut -d= -f2-)
    echo
    echo "OK. The app is running. Open: https://$DOMAIN/"
    echo "Staff portal:  https://$DOMAIN/portal/login/"
    echo "(If the browser shows a certificate warning, wait 1-2 minutes for the certificate, and check that the DNS A record points to this server.)"
    docker image prune -f >/dev/null 2>&1 || true
    exit 0
  fi
  sleep 3
done
echo "The app did not become healthy in time. Look at the log:"
echo "  docker compose -f docker-compose.prod.yml logs --tail=80 web"
exit 1
