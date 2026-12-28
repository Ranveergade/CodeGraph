"""Structured JSON logging formatter for production observability.

Log records include only metadata supplied by the application (request method,
path, status, duration, user id, scan id). Request bodies, cookies, auth
headers, passwords, tokens and uploaded source are never logged.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone


EXTRA_FIELDS = (
    'request_id',
    'method',
    'path',
    'status_code',
    'duration_ms',
    'user_id',
    'scan_id',
    'client_ip',
    'event',
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            'timestamp': datetime.now(timezone.utc).isoformat(
                timespec='milliseconds'
            ).replace('+00:00', 'Z'),
            'severity': record.levelname,
            'logger': record.name,
            'message': record.getMessage(),
        }
        for field in EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload['exception'] = self.formatException(record.exc_info)
        elif record.exc_text:
            payload['exception'] = record.exc_text
        return json.dumps(payload, default=str, ensure_ascii=False)
