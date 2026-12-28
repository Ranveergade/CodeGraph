"""Health, SEO endpoints and safe production error handlers."""
from __future__ import annotations

import logging

from django.conf import settings
from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils.html import escape
from django.views.decorators.http import require_GET

logger = logging.getLogger('codegraph.health')


@require_GET
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
    except Exception:
        logger.exception(
            'Health check database failure.',
            extra={'event': 'health.database_error'},
        )
        response = JsonResponse(
            {'status': 'error', 'database': 'unavailable'}, status=503
        )
    else:
        response = JsonResponse({'status': 'ok', 'database': 'ok'})
    response['Cache-Control'] = 'no-store'
    return response


@require_GET
def robots_txt(request):
    site_url = (getattr(settings, 'SITE_URL', '') or '').rstrip('/')
    lines = [
        'User-agent: *',
        'Allow: /',
        'Disallow: /analyzer/',
        'Disallow: /login/',
        'Disallow: /register/',
        'Disallow: /logout/',
        'Disallow: /dashboard/',
        'Disallow: /admin/',
        'Disallow: /health/',
        '',
        f'Sitemap: {site_url}/sitemap.xml',
        '',
    ]
    response = HttpResponse('\n'.join(lines), content_type='text/plain; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=3600'
    return response


@require_GET
def sitemap_xml(request):
    site_url = (getattr(settings, 'SITE_URL', '') or '').rstrip('/')
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f'  <url><loc>{escape(site_url)}/</loc></url>\n'
        '</urlset>\n'
    )
    response = HttpResponse(content, content_type='application/xml; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=3600'
    return response


def _render_error(request, template_name, status):
    try:
        return render(request, template_name, status=status)
    except Exception:
        logger.exception('Could not render custom error template %s', template_name)
        return HttpResponse(
            'An error occurred. Please try again later.',
            status=status,
            content_type='text/plain; charset=utf-8',
        )


def handler400(request, exception=None):
    return _render_error(request, '400.html', 400)


def handler403(request, exception=None):
    return _render_error(request, '403.html', 403)


def handler404(request, exception=None):
    return _render_error(request, '404.html', 404)


def handler500(request):
    return _render_error(request, '500.html', 500)


def csrf_failure(request, reason=''):
    return _render_error(request, '403.html', 403)
