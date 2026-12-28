#!/usr/bin/env bash
# Source this helper after loading /etc/codegraph/codegraph.env. It converts a
# DATABASE_URL or DB_* settings into libpq environment variables (PGHOST,
# PGPORT, PGUSER, PGPASSWORD, PGDATABASE, PGSSLMODE) so pg_dump/psql never
# receive the database password as a command-line argument visible in `ps`.
load_libpq_env() {
    eval "$(python3 - <<'PY'
import os
import shlex
from urllib.parse import parse_qs, unquote, urlsplit

url = os.environ.get('DATABASE_URL', '').strip()
if url:
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    values = {
        'PGHOST': parts.hostname or os.environ.get('DB_HOST', ''),
        'PGPORT': str(parts.port or os.environ.get('DB_PORT', '5432')),
        'PGUSER': unquote(parts.username or os.environ.get('DB_USER', '')),
        'PGPASSWORD': unquote(parts.password or os.environ.get('DB_PASSWORD', '')),
        'PGDATABASE': unquote(parts.path.lstrip('/')),
        'PGSSLMODE': query.get('sslmode', [os.environ.get('DB_SSLMODE', 'prefer')])[0],
    }
else:
    values = {
        'PGHOST': os.environ.get('DB_HOST', 'localhost'),
        'PGPORT': os.environ.get('DB_PORT', '5432'),
        'PGUSER': os.environ.get('DB_USER', ''),
        'PGPASSWORD': os.environ.get('DB_PASSWORD', ''),
        'PGDATABASE': os.environ.get('DB_NAME', ''),
        'PGSSLMODE': os.environ.get('DB_SSLMODE', 'prefer'),
    }
if not values['PGDATABASE']:
    raise SystemExit('PGDATABASE/DB_NAME is not configured')
for key, value in values.items():
    if value:
        print(f'export {key}={shlex.quote(value)}')
PY
)"
}
