from django.conf import settings


def portal_globals(request):
    """Provide lightweight global context across all UniDesk templates."""
    return {
        'UNIDESK_BRAND_NAME': 'UniDesk',
        'UNIDESK_TAGLINE': 'One Portal, Every University Service.',
        'GEMINI_CONFIGURED': bool(getattr(settings, 'GEMINI_API_KEY', '')),
    }
