#!/usr/bin/env bash
# Back up PostgreSQL database and persistent media/artifacts.
# Usage: /opt/codegraph/current/deploy/scripts/backup.sh
# Reads /etc/codegraph/codegraph.env (or ENV_FILE=...). Retains backups for
# BACKUP_RETENTION_DAYS (default 14). Schedule via deploy/systemd timer.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/codegraph}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
ENV_FILE="${ENV_FILE:-/etc/codegraph/codegraph.env}"
MEDIA_DIR="${MEDIA_DIR:-/opt/codegraph/current/media}"

if [[ -f "$ENV_FILE" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "$ENV_FILE"
    set +a
fi

# shellcheck source=deploy/scripts/db_env.sh
source "$SCRIPT_DIR/db_env.sh"
load_libpq_env

umask 077
mkdir -p "$BACKUP_DIR"
DB_FILE="$BACKUP_DIR/codegraph-db-$TIMESTAMP.sql.gz"

pg_dump --no-owner --no-privileges --format=plain | gzip -9 > "$DB_FILE"
sha256sum "$DB_FILE" > "$DB_FILE.sha256"

if [[ -d "$MEDIA_DIR" ]]; then
    ARTIFACT_FILE="$BACKUP_DIR/codegraph-media-$TIMESTAMP.tar.gz"
    tar -czf "$ARTIFACT_FILE" -C "$(dirname "$MEDIA_DIR")" "$(basename "$MEDIA_DIR")"
    sha256sum "$ARTIFACT_FILE" > "$ARTIFACT_FILE.sha256"
fi

find "$BACKUP_DIR" -type f \( \
    -name 'codegraph-db-*.sql.gz' -o \
    -name 'codegraph-db-*.sql.gz.sha256' -o \
    -name 'codegraph-media-*.tar.gz' -o \
    -name 'codegraph-media-*.tar.gz.sha256' \
\) -mtime +"$RETENTION_DAYS" -delete

echo "Backup written to $DB_FILE"
