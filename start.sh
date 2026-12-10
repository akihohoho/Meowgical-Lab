#!/usr/bin/env bash
set -euo pipefail

: "${LAB_PASSWORD:?Set LAB_PASSWORD in Railway}"
export LAB_PASSWORD_HASH="$(caddy hash-password --plaintext "$LAB_PASSWORD")"
unset LAB_PASSWORD
export LAB_DB_PATH=/data/lab.sqlite3
python bootstrap.py
unset LAB_DB_SEED

streamlit run app.py --server.address 127.0.0.1 --server.port 8501 &
streamlit_pid=$!
caddy run --config /app/Caddyfile --adapter caddyfile &
proxy_pid=$!
trap 'kill "$streamlit_pid" "$proxy_pid" 2>/dev/null || true' EXIT
trap 'exit 0' TERM INT
wait -n "$streamlit_pid" "$proxy_pid"
