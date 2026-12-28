"""Request ID, structured request logging, CSP nonce and cache headers."""
from __future__ import annotations

import logging
import secrets
import time
import uuid

from django.conf import settings

from .csp import build_csp

logger = logging.getLogger('codegraph.requests')


class CSPMiddleware:
    """Set a per-request nonce and Content-Security-Policy header."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(request, 'csp_nonce', None):
            request.csp_nonce = secrets.token_urlsafe(18)
        response = self.get_response(request)
        nonce = getattr(request, 'csp_nonce', '')
        response['Content-Security-Policy'] = build_csp(
            nonce, debug=getattr(settings, 'DEBUG', True)
        )
        return response


def _safe_path(request):
    """Log the path only; query strings may contain tokens or search terms."""
    path = getattr(request, 'path', '') or ''
    return path[:500]


def _scan_id_from_request(request):
    match = getattr(request, 'resolver_match', None)
    if not match:
        return None
    kwargs = getattr(match, 'kwargs', None) or {}
    value = kwargs.get('pk')
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _user_id_from_request(request):
    user = getattr(request, 'user', None)
    if not getattr(user, 'is_authenticated', False):
        return None
    return getattr(user, 'pk', None)


def _client_ip_from_request(request):
    # Only trust proxy headers when explicitly enabled for a deployment behind
    # a controlled reverse proxy (Nginx sets X-Real-IP to $remote_addr).
    if getattr(settings, 'TRUST_X_FORWARDED_FOR', False):
        real_ip = (request.META.get('HTTP_X_REAL_IP') or '').strip()
        if real_ip:
            return real_ip
        forwarded = request.META.get('HTTP_X_FORWARDED_FOR') or ''
        parts = [part.strip() for part in forwarded.split(',') if part.strip()]
        if parts:
            return parts[-1]
    return request.META.get('REMOTE_ADDR') or None


class RequestContextMiddleware:
    # Settings reference this middleware under the historical name. Keeping the
    # alias keeps MIDDLEWARE configuration explicit and backwards compatible.
    """Attach request ID/CSP nonce, log requests, and add response headers."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.request_id = uuid.uuid4().hex
        request.csp_nonce = secrets.token_urlsafe(18)
        started = time.monotonic()
        response = None
        try:
            response = self.get_response(request)
            return response
        except Exception:
            duration_ms = round((time.monotonic() - started) * 1000, 2)
            logger.exception(
                'Unhandled request exception',
                extra={
                    'request_id': request.request_id,
                    'method': request.method,
                    'path': _safe_path(request),
                    'duration_ms': duration_ms,
                    'user_id': _user_id_from_request(request),
                    'scan_id': _scan_id_from_request(request),
                    'client_ip': _client_ip_from_request(request),
                    'event': 'request.exception',
                },
            )
            raise
        finally:
            if response is not None:
                self._finalize(request, response, started)

    def _finalize(self, request, response, started):
        duration_ms = round((time.monotonic() - started) * 1000, 2)
        response['X-Request-ID'] = request.request_id
        response['Permissions-Policy'] = (
            'camera=(), microphone=(), geolocation=(), payment=()'
        )
        response['Cross-Origin-Resource-Policy'] = 'same-origin'

        path = _safe_path(request)
        user = getattr(request, 'user', None)
        if path.startswith('/static/'):
            pass
        elif getattr(user, 'is_authenticated', False):
            # Authenticated pages contain private scan/graph data and CSRF
            # tokens; never let shared caches store them.
            response.setdefault('Cache-Control', 'private, no-store')
        elif path.startswith(('/login/', '/register/', '/health')):
            response.setdefault('Cache-Control', 'private, no-store')
        else:
            response.setdefault('Cache-Control', 'no-cache')

        status = getattr(response, 'status_code', 0) or 0
        level = logging.ERROR if status >= 500 else (
            logging.WARNING if status >= 400 else logging.INFO
        )
        logger.log(
            level,
            'Request completed',
            extra={
                'request_id': request.request_id,
                'method': request.method,
                'path': path,
                'status_code': status,
                'duration_ms': duration_ms,
                'user_id': _user_id_from_request(request),
                'scan_id': _scan_id_from_request(request),
                'client_ip': _client_ip_from_request(request),
                'event': 'request.completed',
            },
        )


class RequestLoggingMiddleware(RequestContextMiddleware):
    """Alias used by settings.MIDDLEWARE."""
