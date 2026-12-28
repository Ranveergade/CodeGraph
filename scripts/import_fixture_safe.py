"""Safely import a Django JSON fixture into PostgreSQL without overwriting existing rows."""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "codegraph.settings")

import django  # noqa: E402

django.setup()

from django.contrib.auth.models import User  # noqa: E402
from django.core import serializers  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection, transaction  # noqa: E402


def main() -> int:
    fixture_path = Path(sys.argv[1]) if len(sys.argv) > 1 else BASE_DIR / "backups" / "sqlite_export.json"
    if not fixture_path.is_file():
        print(f"Fixture not found: {fixture_path}", file=sys.stderr)
        return 1

    engine = connection.settings_dict.get("ENGINE", "")
    if not engine.endswith("postgresql"):
        print(f"Refusing to import: active database engine is {engine}, expected postgresql.", file=sys.stderr)
        return 1

    inserted: dict[str, int] = {}
    skipped: dict[str, int] = {}

    with transaction.atomic():
        with fixture_path.open("r", encoding="utf-8") as fh:
            for obj in serializers.deserialize("json", fh):
                model = obj.object.__class__
                label = model._meta.label
                pk = obj.object.pk

                exists = model.objects.filter(pk=pk).exists()
                if not exists and model is User:
                    exists = User.objects.filter(username=obj.object.username).exists()

                if exists:
                    skipped[label] = skipped.get(label, 0) + 1
                    continue

                obj.save()
                inserted[label] = inserted.get(label, 0) + 1

        # Reset PostgreSQL sequences so future inserts do not collide with preserved PKs.
        sql_buf = io.StringIO()
        call_command("sqlsequencereset", "auth", "analyzer", "admin", "sessions", stdout=sql_buf, no_color=True)
        reset_sql = sql_buf.getvalue().strip()
        if reset_sql:
            with connection.cursor() as cursor:
                for stmt in reset_sql.split(";"):
                    stmt = stmt.strip()
                    if stmt:
                        cursor.execute(stmt)

    print("Import complete.")
    print("Inserted:", inserted)
    print("Skipped (already present):", skipped)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
