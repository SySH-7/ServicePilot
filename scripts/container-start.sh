#!/bin/sh
set -eu

python -m alembic upgrade head
if [ "${PILOT_INSTALL_DEMO:-0}" = "1" ]; then
  python -m servicepilot.seed_v2
fi
exec uvicorn servicepilot.main:app --host 0.0.0.0 --port 8130 --workers 1
