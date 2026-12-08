#!/usr/bin/env bash
set -euo pipefail
umask 077

project=$(cd "$(dirname "$0")/.." && pwd)
runtime="$project/.local/mysql"
data="$runtime/data"
socket="$runtime/mysql.sock"
pidfile="$runtime/mysql.pid"
mysql_bin=${MYSQL_BIN_DIR:-/usr/local/mysql/bin}
port=${SERVICEPILOT_DB_PORT:-3407}
log="$runtime/mysql.log"

mysql_client() {
  "$mysql_bin/mysql" --no-defaults --protocol=SOCKET --socket="$socket" -upilot -Dservicepilot "$@"
}

ready() {
  MYSQL_PWD=pilot mysql_client --execute='SELECT 1' > /dev/null 2>&1
}

case "${1:-start}" in
  status)
    MYSQL_PWD=pilot mysql_client --execute='SELECT VERSION() AS mysql_version, @@port AS port, DATABASE() AS database_name'
    ;;
  test-db)
    if ! ready; then
      echo "Start the private MySQL instance first." >&2
      exit 1
    fi
    "$mysql_bin/mysql" --defaults-file="$runtime/root.cnf" --protocol=SOCKET --socket="$socket" <<'SQL'
CREATE DATABASE IF NOT EXISTS servicepilot_test CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER IF NOT EXISTS 'pilot_test'@'localhost' IDENTIFIED WITH caching_sha2_password BY 'pilot_test';
CREATE USER IF NOT EXISTS 'pilot_test'@'127.0.0.1' IDENTIFIED WITH caching_sha2_password BY 'pilot_test';
GRANT ALL PRIVILEGES ON servicepilot_test.* TO 'pilot_test'@'localhost';
GRANT ALL PRIVILEGES ON servicepilot_test.* TO 'pilot_test'@'127.0.0.1';
SQL
    ;;
  v2-demo-db)
    if ! ready; then
      echo "Start the private MySQL instance first." >&2
      exit 1
    fi
    "$mysql_bin/mysql" --defaults-file="$runtime/root.cnf" --protocol=SOCKET --socket="$socket" <<'SQL'
CREATE DATABASE IF NOT EXISTS servicepilot_v2_demo CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
GRANT ALL PRIVILEGES ON servicepilot_v2_demo.* TO 'pilot'@'localhost', 'pilot'@'127.0.0.1';
SQL
    ;;
  stop)
    if ready; then
      "$mysql_bin/mysqladmin" --defaults-file="$runtime/root.cnf" --protocol=SOCKET --socket="$socket" shutdown
    else
      echo "ServicePilot MySQL socket is unavailable." >&2
      exit 1
    fi
    ;;
  start)
    mkdir -p "$runtime"
    if ready; then
      echo "ServicePilot MySQL is already accepting connections."
      exit 0
    fi
    if [[ ! -d "$data/mysql" ]]; then
      "$mysql_bin/mysqld" --no-defaults --initialize-insecure --datadir="$data" --log-error="$log"
    fi
    bootstrap=()
    if [[ ! -f "$runtime/bootstrapped" ]]; then
      if [[ ! -f "$runtime/root.cnf" ]]; then
        root_password=$(openssl rand -hex 24)
        printf '[client]\nuser=root\npassword=%s\n' "$root_password" > "$runtime/root.cnf"
        cat > "$runtime/bootstrap.sql" <<SQL
ALTER USER 'root'@'localhost' IDENTIFIED WITH caching_sha2_password BY '$root_password';
CREATE DATABASE IF NOT EXISTS servicepilot CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER IF NOT EXISTS 'pilot'@'localhost' IDENTIFIED WITH caching_sha2_password BY 'pilot';
CREATE USER IF NOT EXISTS 'pilot'@'127.0.0.1' IDENTIFIED WITH caching_sha2_password BY 'pilot';
GRANT ALL PRIVILEGES ON servicepilot.* TO 'pilot'@'localhost';
GRANT ALL PRIVILEGES ON servicepilot.* TO 'pilot'@'127.0.0.1';
SQL
      fi
      bootstrap=("--init-file=$runtime/bootstrap.sql")
    fi
    "$mysql_bin/mysqld" --no-defaults --daemonize --datadir="$data" \
      --socket="$socket" --pid-file="$pidfile" --log-error="$log" \
      --port="$port" --bind-address=127.0.0.1 --mysqlx=OFF --skip-log-bin \
      ${bootstrap[@]+"${bootstrap[@]}"}
    for ((attempt=0; attempt<30; attempt++)); do
      if ready; then
        touch "$runtime/bootstrapped"
        rm -f "$runtime/bootstrap.sql"
        echo "ServicePilot MySQL is listening on 127.0.0.1:$port."
        exit 0
      fi
      sleep 1
    done
    echo "MySQL started but the ServicePilot database is unavailable. Inspect $log." >&2
    exit 1
    ;;
  *)
    echo "Usage: $0 start|status|test-db|v2-demo-db|stop" >&2
    exit 2
    ;;
esac
