"""Small cache-backed fixed-window rate limiter.

Uses Django's configured cache (LocMem in local DEBUG, database cache in
production) so no extra Redis service is required for the single-instance
deployment. Limitations: fixed-window bursts at window boundaries and
non-atomic increments on the database cache are acceptable for abuse
mitigation, not for strict billing/auth guarantees.
"""
from __future__ import annotations

import hashlib
import logging

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from django.template.loader import render_to_string

logger = logging.getLogger('codegraph.rate_limit')


def get_client_ip(request) -> str:
    if getattr(settings, 'TRUST_X_FORWARDED_FOR', False):
        real_ip = (request.META.get('HTTP_X_REAL_IP') or '').strip()
        if real_ip:
            return real_ip
        forwarded = request.META.get('HTTP_X_FORWARDED_FOR') or ''
        parts = [part.strip() for part in forwarded.split(',') if part.strip()]
        if parts:
            return parts[-1]
    return request.META.get('REMOTE_ADDR') or 'unknown'


def _rule(scope: str) -> tuple[int, int]:
    rules = getattr(settings, 'RATE_LIMIT_RULES', {}) or {}
    rule = rules.get(scope) or {}
    limit = int(rule.get('limit', 0) or 0)
    window = int(rule.get('window', 60) or 60)
    return limit, max(window, 1)


def _cache_key(scope: str, request, identifier: str) -> str:
    ip = get_client_ip(request)
    raw = f'{scope}:{ip}:{identifier}'.encode('utf-8')
    digest = hashlib.sha256(raw).hexdigest()
    return f'cg:rl:{scope}:{digest}'


def check_rate_limit(
    request, scope: str, *, identifier: str = ''
) -> tuple[bool, int]:
    """Consume one token for this scope/key.

    Returns (allowed, retry_after_seconds). Failures in the cache backend are
    logged and requests are allowed rather than taking the whole app down.
    """
    if not getattr(settings, 'RATE_LIMIT_ENABLED', True):
        return True, 0
    limit, window = _rule(scope)
    if limit <= 0:
        return True, 0
    key = _cache_key(scope, request, identifier)
    try:
        added = cache.add(key, 1, timeout=window)
        if added:
            return True, 0
        count = cache.get(key)
        if count is None:
            # Expired between add and get; start a fresh window.
            cache.set(key, 1, timeout=window)
            return True, 0
        if int(count) >= limit:
            return False, window
        try:
            cache.incr(key)
        except ValueError:
            cache.set(key, 1, timeout=window)
        return True, 0
    except Exception:
        logger.exception(
            'Rate limit cache unavailable; allowing request.',
            extra={'event': 'rate_limit.cache_error'},
        )
        return True, 0


def rate_limited_response(request, retry_after: int) -> HttpResponse:
    try:
        html = render_to_string('429.html', {'retry_after': retry_after})
    except Exception:
        html = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="robots" content="noindex"><title>Too many requests'
            '</title></head><body><h1>Too many requests</h1>'
            '<p>Please wait a moment and try again.</p></body></html>'
        )
    response = HttpResponse(html, status=429)
    response['Retry-After'] = str(max(int(retry_after), 1))
    response['Cache-Control'] = 'private, no-store'
    return response
