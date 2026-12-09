#!/usr/bin/env bash
# Shared by the other scripts.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
COMPOSE="docker compose -f docker-compose.prod.yml --env-file .env"
APPS="ministries documents verify portal api"

need_env() {
  [ -f .env ] || { echo "ERROR: .env not found. Copy env_production.txt to .env and edit it."; exit 1; }
  if grep -q "CHANGE-ME" .env; then
    echo "ERROR: .env still contains CHANGE-ME. Edit these lines first:"; grep -n "CHANGE-ME" .env; exit 1
  fi
}
