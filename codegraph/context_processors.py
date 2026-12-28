"""Template context for public SEO metadata."""
from django.conf import settings


def site_meta(request):
    return {
        'SITE_NAME': getattr(settings, 'SITE_NAME', 'CodeGraph'),
        'SITE_DESCRIPTION': getattr(settings, 'SITE_DESCRIPTION', ''),
        'SITE_URL': getattr(settings, 'SITE_URL', '').rstrip('/'),
    }
