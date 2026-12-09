#!/usr/bin/env bash
set -euo pipefail

project=$(cd "$(dirname "$0")/.." && pwd)
if [[ -z "${SERVICEPILOT_TEST_DATABASE_URL:-}" ]]; then
  "$project/scripts/local-mysql.sh" start
  "$project/scripts/local-mysql.sh" test-db
  port=${SERVICEPILOT_DB_PORT:-3407}
  export DATABASE_URL="mysql+pymysql://pilot_test:pilot_test@127.0.0.1:$port/servicepilot_test?charset=utf8mb4"
else
  export DATABASE_URL="$SERVICEPILOT_TEST_DATABASE_URL"
fi
unset PILOT_MODEL_BASE_URL PILOT_MODEL_NAME PILOT_MODEL_API_KEY PILOT_MODEL_MASTER_KEY
unset PILOT_MODEL_ADMIN_EMAILS PILOT_LOCAL_MODEL_BASE_URLS PILOT_SECURE_COOKIE PILOT_FRONTEND_DIR
cd "$project/backend"
uv run python -c 'import os; from sqlalchemy.engine import make_url; u = make_url(os.environ["DATABASE_URL"]); assert u.get_backend_name() == "mysql" and (u.database or "").endswith("_test"), "Specify an isolated MySQL database ending in _test"'
uv run alembic upgrade head
uv run alembic check
uv run python -m servicepilot.seed_v2
uv run python -m pytest ../tests/test_*.py "$@"
