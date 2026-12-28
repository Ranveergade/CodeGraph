#!/usr/bin/env bash
# Verify the local application and database health endpoint.
set -euo pipefail
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8000/health/}"
response="$(curl --fail --silent --show-error --max-time 10 "$HEALTH_URL")"
echo "$response"
echo "$response" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"'
echo "$response" | grep -Eq '"database"[[:space:]]*:[[:space:]]*"ok"'
