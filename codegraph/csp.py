"""CSP header builder (kept small and testable)."""
from __future__ import annotations

from django.conf import settings


def build_csp(nonce: str, *, debug: bool | None = None) -> str:
    is_debug = settings.DEBUG if debug is None else debug
    # style-src needs 'unsafe-inline': the landing page story animations and
    # graph.js use per-element CSS custom properties via style attributes.
    # Inline scripts are nonce-gated; inline event-handler attributes are
    # blocked by script-src-attr 'none'.
    directives = [
        "default-src 'self'",
        (
            "script-src 'self' 'nonce-{nonce}' "
            'https://unpkg.com https://cdn.jsdelivr.net'
        ).format(nonce=nonce),
        "script-src-attr 'none'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self'",
        "connect-src 'self'",
        "media-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
        "manifest-src 'self'",
    ]
    if not is_debug:
        directives.append('upgrade-insecure-requests')
    return '; '.join(directives) + ';'
