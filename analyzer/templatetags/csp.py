"""CSP-aware script helpers for templates."""
from __future__ import annotations

import json

from django import template
from django.core.serializers.json import DjangoJSONEncoder
from django.utils.html import escape, json_script
from django.utils.safestring import mark_safe

register = template.Library()


def _nonce_from_context(context) -> str:
    request = context.get('request')
    return str(getattr(request, 'csp_nonce', '') or '')


@register.simple_tag(takes_context=True)
def json_script_nonce(context, value, element_id):
    """Like Django's json_script, with the request CSP nonce attribute."""
    rendered = json_script(value, element_id, encoder=DjangoJSONEncoder)
    nonce = _nonce_from_context(context)
    if not nonce:
        return rendered
    marker = f'<script id="{escape(element_id)}"'
    replacement = f'{marker} nonce="{escape(nonce)}"'
    if marker in rendered:
        rendered = rendered.replace(marker, replacement, 1)
    return mark_safe(rendered)


@register.simple_tag(takes_context=True)
def json_ld(context, value):
    """Render a JSON-LD block with CSP nonce and safe script escaping."""
    nonce = _nonce_from_context(context)
    payload = json.dumps(value, ensure_ascii=False, cls=DjangoJSONEncoder)
    payload = (
        payload.replace('<', '\\u003c')
        .replace('>', '\\u003e')
        .replace('&', '\\u0026')
    )
    nonce_attr = f' nonce="{escape(nonce)}"' if nonce else ''
    return mark_safe(
        f'<script type="application/ld+json"{nonce_attr}>{payload}</script>'
    )
