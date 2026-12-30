#!/usr/bin/env bash
# For developers: run after changing a models.py, then commit the new files in the migrations/ folders.
# Not part of a deployment; deploys only apply the migrations that are in the repository.
# Safe to run any time: prints "No changes detected" when nothing is new.
source "$(dirname "$0")/_common.sh"
need_env
$COMPOSE build web
$COMPOSE run --rm --no-deps --user root -v "$ROOT":/app \
  -e DATABASE_URL=sqlite:////tmp/m.db -e DEBUG=1 --entrypoint python web \
  manage.py makemigrations $APPS --noinput
# files were written by root inside the container: give them back to you
sudo chown -R "$(id -u):$(id -g)" ./*/migrations 2>/dev/null || chown -R "$(id -u):$(id -g)" ./*/migrations 2>/dev/null || true
