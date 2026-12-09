#!/usr/bin/env bash
# Run any Django command in the running app, e.g.:
#   scripts/manage.sh createsuperuser
#   scripts/manage.sh reset_2fa some_user
source "$(dirname "$0")/_common.sh"
$COMPOSE exec web python manage.py "$@"
