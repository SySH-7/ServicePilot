#!/usr/bin/env bash
set -euo pipefail

project=$(cd "$(dirname "$0")/.." && pwd)
"$project/scripts/local-mysql.sh" start
"$project/scripts/local-mysql.sh" v2-demo-db
port=${SERVICEPILOT_DB_PORT:-3407}
export DATABASE_URL="mysql+pymysql://pilot:pilot@127.0.0.1:$port/servicepilot_v2_demo?charset=utf8mb4"
export SERVICEPILOT_PORT="${SERVICEPILOT_PORT:-8130}"
export PILOT_MODEL_ADMIN_EMAILS="${PILOT_MODEL_ADMIN_EMAILS:-reviewer@servicepilot.demo}"
"$project/scripts/bootstrap.sh" --demo
key_file="$project/.local/v2-model.key"
if [[ -z "${PILOT_MODEL_MASTER_KEY:-}" ]]; then
  if [[ ! -s "$key_file" ]]; then
    (cd "$project/backend"; umask 077; uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())' > "$key_file")
  fi
  export PILOT_MODEL_MASTER_KEY="$(cat "$key_file")"
fi
exec "$project/scripts/serve.sh"
