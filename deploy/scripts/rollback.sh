#!/usr/bin/env bash
# Roll back the application code to a known-good git revision and restart.
# Database migrations are not automatically reversed; if a release changed the
# schema, restore the matching database backup with restore.sh instead.
# Usage: sudo ./rollback.sh <git-ref> [app-dir]
set -euo pipefail

TARGET_REF="${1:-}"
APP_DIR="${2:-/opt/codegraph/current}"
VENV_DIR="${VENV_DIR:-/opt/codegraph/venv}"
SERVICE_NAME="${SERVICE_NAME:-codegraph}"
ENV_FILE="${ENV_FILE:-/etc/codegraph/codegraph.env}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8000/health/}"

if [[ -z "$TARGET_REF" ]]; then
    echo "Usage: $0 <git-ref> [app-dir]" >&2
    exit 1
fi

cd "$APP_DIR"
git fetch --tags --prune
git checkout --detach "$TARGET_REF"

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

"$VENV_DIR/bin/python" -m pip install -r requirements.txt
"$VENV_DIR/bin/python" manage.py check --deploy --fail-level WARNING
"$VENV_DIR/bin/python" manage.py migrate --noinput
"$VENV_DIR/bin/python" manage.py collectstatic --noinput --clear
sudo systemctl restart "$SERVICE_NAME"
sleep 2
curl --fail --silent --show-error --max-time 10 "$HEALTH_URL"
echo
echo "Rolled back to $TARGET_REF. If the schema changed, restore the DB backup."
