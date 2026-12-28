#!/usr/bin/env bash
# Deploy/update CodeGraph on the single EC2 instance.
# Assumes /opt/codegraph/current points at the checked-out release and
# /etc/codegraph/codegraph.env exists with production secrets (0640 root:codegraph).
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/codegraph/current}"
VENV_DIR="${VENV_DIR:-/opt/codegraph/venv}"
ENV_FILE="${ENV_FILE:-/etc/codegraph/codegraph.env}"
SERVICE_NAME="${SERVICE_NAME:-codegraph}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8000/health/}"

if [[ ! -f "$ENV_FILE" ]]; then
    echo "Missing environment file: $ENV_FILE" >&2
    exit 1
fi

cd "$APP_DIR"

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    echo "Missing virtualenv at $VENV_DIR; create it and install requirements first." >&2
    exit 1
fi

if [[ -z "${SKIP_GIT_PULL:-}" ]] && [[ -d .git ]]; then
    git pull --ff-only
fi

"$VENV_DIR/bin/python" -m pip install --upgrade pip
"$VENV_DIR/bin/python" -m pip install -r requirements.txt

# Load settings for management commands from the protected env file.
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

"$VENV_DIR/bin/python" manage.py check --deploy --fail-level WARNING
"$VENV_DIR/bin/python" manage.py migrate --noinput
"$VENV_DIR/bin/python" manage.py createcachetable
"$VENV_DIR/bin/python" manage.py collectstatic --noinput --clear

sudo systemctl restart "$SERVICE_NAME"
sleep 2
curl --fail --silent --show-error --max-time 10 "$HEALTH_URL"
echo
