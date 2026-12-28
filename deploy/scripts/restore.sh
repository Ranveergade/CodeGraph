#!/usr/bin/env bash
# Restore a CodeGraph PostgreSQL backup. This is destructive: it replaces the
# target database schema/data. Run only after stopping the app service and
# taking a fresh backup. Requires FORCE=1 to prevent accidental execution.
# Prefer restoring into a fresh database first, verify it, then switch over:
#   FORCE=1 DATABASE_URL=postgresql://.../codegraph_restore \
#       ./restore.sh /var/backups/codegraph/codegraph-db-YYYY....sql.gz
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_FILE="${1:-}"
if [[ -z "$BACKUP_FILE" || ! -f "$BACKUP_FILE" ]]; then
    echo "Usage: FORCE=1 DATABASE_URL=... $0 /path/to/backup.sql.gz" >&2
    exit 1
fi
if [[ "${FORCE:-}" != "1" ]]; then
    echo "Refusing to restore without FORCE=1 (this overwrites the database)." >&2
    exit 1
fi

ENV_FILE="${ENV_FILE:-/etc/codegraph/codegraph.env}"
if [[ -f "$ENV_FILE" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "$ENV_FILE"
    set +a
fi

# shellcheck source=deploy/scripts/db_env.sh
source "$SCRIPT_DIR/db_env.sh"
load_libpq_env

if [[ -f "$BACKUP_FILE.sha256" ]]; then
    sha256sum -c "$BACKUP_FILE.sha256"
fi

gzip -dc "$BACKUP_FILE" | psql --set=ON_ERROR_STOP=1

MEDIA_FILE="${BACKUP_FILE/codegraph-db-/codegraph-media-}"
MEDIA_FILE="${MEDIA_FILE%.sql.gz}.tar.gz"
if [[ -f "$MEDIA_FILE" ]]; then
    sha256sum -c "$MEDIA_FILE.sha256"
    tar -xzf "$MEDIA_FILE" -C "${MEDIA_PARENT:-/opt/codegraph/current}"
fi

echo "Database restore complete. Verify the app, then: sudo systemctl restart codegraph"
echo "and run deploy/scripts/healthcheck.sh."
