#!/usr/bin/env bash
set -euo pipefail

project=$(cd "$(dirname "$0")/.." && pwd)
if [[ -z "${DATABASE_URL:-}" ]]; then
  "$project/scripts/local-mysql.sh" start
  port=${SERVICEPILOT_DB_PORT:-3407}
  export DATABASE_URL="mysql+pymysql://pilot:pilot@127.0.0.1:$port/servicepilot?charset=utf8mb4"
fi

cd "$project/backend"
uv sync --locked
uv run alembic upgrade head
if [[ "${1:-}" == "--demo" ]]; then
  uv run python -m servicepilot.seed_v2
fi

cd "$project/frontend"
pnpm install --frozen-lockfile
pnpm build
