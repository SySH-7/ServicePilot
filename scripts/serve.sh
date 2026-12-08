#!/usr/bin/env bash
set -euo pipefail

project=$(cd "$(dirname "$0")/.." && pwd)
if [[ -z "${DATABASE_URL:-}" ]]; then
  "$project/scripts/local-mysql.sh" start
  port=${SERVICEPILOT_DB_PORT:-3407}
  export DATABASE_URL="mysql+pymysql://pilot:pilot@127.0.0.1:$port/servicepilot?charset=utf8mb4"
fi

export PILOT_FRONTEND_DIR="$project/frontend/dist"
cd "$project/backend"
exec uv run uvicorn servicepilot.main:app \
  --host 127.0.0.1 --port "${SERVICEPILOT_PORT:-8123}"
