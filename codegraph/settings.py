"""
Django settings for the CodeGraph project.

Local development works with zero environment variables (SQLite + DEBUG).
Production runs with DJANGO_DEBUG=False and fails fast when required
environment variables are missing or unsafe. See .env.example and
notes/AWS_DEPLOYMENT_GUIDE.md for the complete configuration reference.
"""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Environment helpers
# ---------------------------------------------------------------------------
def _load_dotenv(path: Path) -> None:
    """Load a simple KEY=VALUE .env file without overriding real env vars.

    This keeps local development convenient while production can use systemd's
    EnvironmentFile. Values are never printed or logged.
    """
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except OSError:
        return
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, _, value = line.partition('=')
        key = key.strip()
        if not key or not key.replace('_', '').isalnum():
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key not in os.environ:
            os.environ[key] = value


_load_dotenv(BASE_DIR / '.env')


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or not str(value).strip():
        return default
    return str(value).strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    lowered = raw.lower()
    if lowered in {'1', 'true', 'yes', 'on'}:
        return True
    if lowered in {'0', 'false', 'no', 'off'}:
        return False
    raise ImproperlyConfigured(f'{name} must be a boolean (true/false).')


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ImproperlyConfigured(f'{name} must be an integer.') from exc


def _env_list(name: str, default: str = '') -> list[str]:
    raw = os.environ.get(name)
    if raw is None:
        raw = default
    return [item.strip() for item in str(raw).split(',') if item.strip()]


# ---------------------------------------------------------------------------
# Core settings
# ---------------------------------------------------------------------------
DEBUG = _env_bool('DJANGO_DEBUG', False)

DEV_SECRET_KEY = (
    'django-insecure-local-dev-only-7f3c9a1e5b2d4f608c9e1a3b5d7f9c2e4a6b8d0f'
)

SECRET_KEY = _env('DJANGO_SECRET_KEY')
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = DEV_SECRET_KEY
    else:
        raise ImproperlyConfigured(
            'DJANGO_SECRET_KEY is required when DJANGO_DEBUG=False.'
        )

ALLOWED_HOSTS = 'code-graph-88rbb6qcu-b2f1.vercel.app',_env_list(
    'DJANGO_ALLOWED_HOSTS',
    'code-graph-1qpvspy85-b2f1.vercel.app'
    'localhost,127.0.0.1,[::1]' if DEBUG else '',
)
CSRF_TRUSTED_ORIGINS = _env_list('DJANGO_CSRF_TRUSTED_ORIGINS', '')

SITE_NAME = 'CodeGraph'
SITE_DESCRIPTION = (
    "CodeGraph maps a Python repository's files, classes, functions, routes "
    'and relationships into an interactive graph using static AST analysis.'
)
SITE_URL = (_env('SITE_URL', 'http://localhost:8000' if DEBUG else '') or '').rstrip('/')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'analyzer',
    'accounts',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.middleware.gzip.GZipMiddleware',
    'codegraph.middleware.RequestLoggingMiddleware',
    'codegraph.middleware.CSPMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'codegraph.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'accounts/template'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'codegraph.context_processors.site_meta',
            ],
        },
    },
]

WSGI_APPLICATION = 'codegraph.wsgi.application'
ASGI_APPLICATION = 'codegraph.asgi.application'


# ---------------------------------------------------------------------------
# Database configuration (PostgreSQL in production, SQLite locally)
# ---------------------------------------------------------------------------
def _database_from_url(raw_url: str) -> dict:
    try:
        parts = urlsplit(raw_url)
    except ValueError as exc:
        raise ImproperlyConfigured('DATABASE_URL is not a valid URL.') from exc

    scheme = parts.scheme.lower()
    if scheme in ('sqlite', 'sqlite3'):
        prefix = f'{scheme}:///'
        if raw_url in (f'{scheme}://', f'{scheme}:///:memory:', 'sqlite://:memory:'):
            name = ':memory:'
        elif raw_url.startswith(prefix):
            name = unquote(raw_url[len(prefix):])
        elif raw_url.startswith(f'{scheme}://'):
            name = unquote(raw_url[len(f'{scheme}://'):])
        else:
            raise ImproperlyConfigured('DATABASE_URL has an invalid SQLite path.')
        if not name:
            raise ImproperlyConfigured('DATABASE_URL has an empty SQLite path.')
        return {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': name,
            'CONN_MAX_AGE': 0,
            'OPTIONS': {'timeout': _env_int('DB_TIMEOUT', 20)},
        }

    if scheme not in ('postgres', 'postgresql'):
        raise ImproperlyConfigured(
            'DATABASE_URL must start with postgres://, postgresql://, or sqlite:///.'
        )

    database = unquote(parts.path.lstrip('/'))
    if not database:
        raise ImproperlyConfigured('DATABASE_URL must include a database name.')
    query = parse_qs(parts.query)
    sslmode = query.get('sslmode', [_env('DB_SSLMODE', 'prefer') or 'prefer'])[0]
    options = {
        'connect_timeout': _env_int('DB_CONNECT_TIMEOUT', 5),
        'sslmode': sslmode,
    }
    return {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': database,
        'USER': unquote(parts.username or ''),
        'PASSWORD': unquote(parts.password or ''),
        'HOST': parts.hostname or '',
        'PORT': str(parts.port or ''),
        'CONN_MAX_AGE': _env_int('DB_CONN_MAX_AGE', 60 if not DEBUG else 0),
        'CONN_HEALTH_CHECKS': True,
        'OPTIONS': options,
    }


def _database_from_parts() -> dict:
    engine = (_env('DB_ENGINE', 'postgresql') or 'postgresql').lower()
    if engine in ('sqlite', 'sqlite3', 'django.db.backends.sqlite3'):
        name = _env('DB_NAME', str(BASE_DIR / 'db.sqlite3'))
        return {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': name,
            'CONN_MAX_AGE': 0,
            'OPTIONS': {'timeout': _env_int('DB_TIMEOUT', 20)},
        }

    if engine in ('postgres', 'postgresql', 'django.db.backends.postgresql'):
        return {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': _env('DB_NAME', '') or '',
            'USER': _env('DB_USER', '') or '',
            'PASSWORD': _env('DB_PASSWORD', '') or '',
            'HOST': _env('DB_HOST', 'localhost') or 'localhost',
            'PORT': str(_env('DB_PORT', '5432') or '5432'),
            'CONN_MAX_AGE': _env_int('DB_CONN_MAX_AGE', 60 if not DEBUG else 0),
            'CONN_HEALTH_CHECKS': True,
            'OPTIONS': {
                'connect_timeout': _env_int('DB_CONNECT_TIMEOUT', 5),
                'sslmode': _env('DB_SSLMODE', 'prefer') or 'prefer',
            },
        }

    raise ImproperlyConfigured(
        'DB_ENGINE must be postgresql or sqlite3 (or use DATABASE_URL).'
    )


def _build_databases() -> dict:
    database_url = _env('DATABASE_URL')
    if database_url:
        return {'default': _database_from_url(database_url)}

    has_parts = any(
        os.environ.get(name)
        for name in (
            'DB_ENGINE',
            'DB_NAME',
            'DB_USER',
            'DB_PASSWORD',
            'DB_HOST',
            'DB_PORT',
            'DB_SSLMODE',
        )
    )
    if has_parts:
        config = _database_from_parts()
        if not DEBUG and config['ENGINE'].endswith('postgresql'):
            if not config['NAME'] or not config['USER'] or not config['HOST']:
                raise ImproperlyConfigured(
                    'DB_NAME, DB_USER, and DB_HOST are required for PostgreSQL.'
                )
        return {'default': config}

    if not DEBUG:
        raise ImproperlyConfigured(
            'Database configuration is required when DJANGO_DEBUG=False. '
            'Set DATABASE_URL (postgresql://...) or DB_NAME/DB_USER/DB_PASSWORD/DB_HOST.'
        )

    return {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
            'CONN_MAX_AGE': 0,
            'OPTIONS': {'timeout': 20},
        }
    }


DATABASES = _build_databases()

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
    'django.contrib.auth.hashers.ScryptPasswordHasher',
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = []
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        # Zero-config local development (runserver) does not need collectstatic;
        # production uses hashed/compressed static files via WhiteNoise.
        'BACKEND': (
            'django.contrib.staticfiles.storage.StaticFilesStorage'
            if DEBUG
            else 'whitenoise.storage.CompressedManifestStaticFilesStorage'
        ),
    },
}
WHITENOISE_MAX_AGE = 0 if DEBUG else 31536000

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Uploaded projects get extracted here temporarily during analysis.
# Production never stores raw uploaded archives permanently.
MEDIA_ROOT = BASE_DIR / 'media'
MEDIA_URL = '/media/'
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024

# ---------------------------------------------------------------------------
# Cache / rate limiting
# ---------------------------------------------------------------------------
# Database cache is shared by all Gunicorn workers on the single EC2 instance
# and requires no extra service (Redis is unnecessary for this deployment).
if DEBUG:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'codegraph-local-dev',
            'TIMEOUT': 300,
        }
    }
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
            'LOCATION': 'codegraph_cache_table',
            'TIMEOUT': 300,
            'OPTIONS': {
                'MAX_ENTRIES': 10000,
                'CULL_FREQUENCY': 3,
            },
        }
    }

RATE_LIMIT_ENABLED = _env_bool('RATE_LIMIT_ENABLED', True)
RATE_LIMIT_RULES = {
    'login': {
        'limit': _env_int('RATE_LIMIT_LOGIN_ATTEMPTS', 20),
        'window': _env_int('RATE_LIMIT_LOGIN_WINDOW_SECONDS', 300),
    },
    'register': {
        'limit': _env_int('RATE_LIMIT_REGISTER_ATTEMPTS', 10),
        'window': _env_int('RATE_LIMIT_REGISTER_WINDOW_SECONDS', 3600),
    },
    'analyze': {
        'limit': _env_int('RATE_LIMIT_ANALYZE_ATTEMPTS', 40),
        'window': _env_int('RATE_LIMIT_ANALYZE_WINDOW_SECONDS', 300),
    },
    'github_import': {
        'limit': _env_int('RATE_LIMIT_GITHUB_ATTEMPTS', 30),
        'window': _env_int('RATE_LIMIT_GITHUB_WINDOW_SECONDS', 300),
    },
    'graph_detail': {
        'limit': _env_int('RATE_LIMIT_GRAPH_VIEWS', 240),
        'window': _env_int('RATE_LIMIT_GRAPH_WINDOW_SECONDS', 60),
    },
    'delete_scan': {
        'limit': _env_int('RATE_LIMIT_DELETE_ATTEMPTS', 60),
        'window': _env_int('RATE_LIMIT_DELETE_WINDOW_SECONDS', 60),
    },
}

# ---------------------------------------------------------------------------
# Sessions, auth, security headers
# ---------------------------------------------------------------------------
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_SECURE = _env_bool('DJANGO_SESSION_COOKIE_SECURE', not DEBUG)
CSRF_COOKIE_SECURE = _env_bool('DJANGO_CSRF_COOKIE_SECURE', not DEBUG)

SECURE_SSL_REDIRECT = _env_bool('DJANGO_SECURE_SSL_REDIRECT', not DEBUG)
if _env_bool('DJANGO_TRUST_X_FORWARDED_PROTO', not DEBUG):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
else:
    SECURE_PROXY_SSL_HEADER = None
SECURE_HSTS_SECONDS = _env_int(
    'DJANGO_SECURE_HSTS_SECONDS', 31536000 if not DEBUG else 0
)
SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool(
    'DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS', not DEBUG
)
SECURE_HSTS_PRELOAD = _env_bool('DJANGO_SECURE_HSTS_PRELOAD', not DEBUG)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin'
SECURE_CROSS_ORIGIN_RESOURCE_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'
TRUST_X_FORWARDED_FOR = _env_bool('DJANGO_TRUST_X_FORWARDED_FOR', not DEBUG)
CSRF_FAILURE_VIEW = 'codegraph.views.csrf_failure'

LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'analyzer:index'
LOGOUT_REDIRECT_URL = 'accounts:login'

# ---------------------------------------------------------------------------
# Upload / GitHub import limits
# ---------------------------------------------------------------------------
# Max size (chars) of a source snippet stored per node, to keep DB/JSON light.
MAX_SNIPPET_CHARS = 4000
SCAN_MAX_SECONDS = _env_int('SCAN_MAX_SECONDS', 120)

# Directories to always skip while scanning any codebase.
SCAN_IGNORE_DIRS = {
    '__pycache__', '.git', 'venv', 'env', '.venv', 'node_modules',
    'migrations', 'staticfiles', 'static', 'media', 'dist', 'build',
    '.idea', '.vscode',
}

# Optional token raises GitHub API rate limits. Never expose it in templates,
# logs, or error messages. Public repositories work without a token.
GITHUB_TOKEN = _env('GITHUB_TOKEN', '') or ''

GITHUB_IMPORT_API_TIMEOUT = _env_int('GITHUB_IMPORT_API_TIMEOUT', 10)
GITHUB_IMPORT_DOWNLOAD_TIMEOUT = _env_int('GITHUB_IMPORT_DOWNLOAD_TIMEOUT', 30)
GITHUB_IMPORT_MAX_DOWNLOAD_SECONDS = _env_int(
    'GITHUB_IMPORT_MAX_DOWNLOAD_SECONDS', 120
)
GITHUB_IMPORT_MAX_ARCHIVE_BYTES = _env_int(
    'GITHUB_IMPORT_MAX_ARCHIVE_BYTES', 50 * 1024 * 1024
)
GITHUB_IMPORT_MAX_EXTRACTED_BYTES = _env_int(
    'GITHUB_IMPORT_MAX_EXTRACTED_BYTES', 200 * 1024 * 1024
)
GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES = _env_int(
    'GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES', 20 * 1024 * 1024
)
GITHUB_IMPORT_MAX_ENTRIES = _env_int('GITHUB_IMPORT_MAX_ENTRIES', 10_000)
GITHUB_IMPORT_MAX_FILES = _env_int('GITHUB_IMPORT_MAX_FILES', 10_000)
GITHUB_IMPORT_MAX_COMPRESSION_RATIO = _env_int(
    'GITHUB_IMPORT_MAX_COMPRESSION_RATIO', 200
)
GITHUB_IMPORT_MAX_REDIRECTS = _env_int('GITHUB_IMPORT_MAX_REDIRECTS', 5)
GITHUB_IMPORT_MAX_METADATA_BYTES = _env_int(
    'GITHUB_IMPORT_MAX_METADATA_BYTES', 1024 * 1024
)
GITHUB_IMPORT_ALLOWED_HOSTS = ('api.github.com', 'codeload.github.com')
GITHUB_IMPORT_MAX_PATH_LENGTH = _env_int('GITHUB_IMPORT_MAX_PATH_LENGTH', 512)
GITHUB_IMPORT_MAX_PATH_DEPTH = _env_int('GITHUB_IMPORT_MAX_PATH_DEPTH', 50)
GITHUB_IMPORT_MAX_EXTRACTION_SECONDS = _env_int(
    'GITHUB_IMPORT_MAX_EXTRACTION_SECONDS', 120
)

# Existing ZIP upload form (shared hardened extraction path).
UPLOAD_MAX_ARCHIVE_BYTES = _env_int(
    'UPLOAD_MAX_ARCHIVE_BYTES', 50 * 1024 * 1024
)

# ---------------------------------------------------------------------------
# Email (configure SMTP in production when outbound email is needed)
# ---------------------------------------------------------------------------
EMAIL_BACKEND = _env(
    'DJANGO_EMAIL_BACKEND',
    'django.core.mail.backends.console.EmailBackend'
    if DEBUG
    else 'django.core.mail.backends.smtp.EmailBackend',
)
EMAIL_HOST = _env('EMAIL_HOST', 'localhost')
EMAIL_PORT = _env_int('EMAIL_PORT', 587)
EMAIL_HOST_USER = _env('EMAIL_HOST_USER', '') or ''
EMAIL_HOST_PASSWORD = _env('EMAIL_HOST_PASSWORD', '') or ''
EMAIL_USE_TLS = _env_bool('EMAIL_USE_TLS', True)
EMAIL_TIMEOUT = _env_int('EMAIL_TIMEOUT', 10)
DEFAULT_FROM_EMAIL = _env('DEFAULT_FROM_EMAIL', 'CodeGraph <noreply@localhost>')
SERVER_EMAIL = _env('SERVER_EMAIL', DEFAULT_FROM_EMAIL)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_LEVEL = (_env('DJANGO_LOG_LEVEL', 'WARNING' if DEBUG else 'INFO') or 'INFO').upper()
LOG_FORMAT = _env('DJANGO_LOG_FORMAT', 'console' if DEBUG else 'json') or 'json'
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'console': {
            'format': '%(asctime)s %(levelname)s %(name)s %(message)s',
        },
        'json': {
            '()': 'codegraph.logging.JsonFormatter',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'console' if LOG_FORMAT == 'console' else 'json',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': LOG_LEVEL,
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': LOG_LEVEL,
            'propagate': False,
        },
        'codegraph': {
            'handlers': ['console'],
            'level': LOG_LEVEL,
            'propagate': False,
        },
    },
}


# ---------------------------------------------------------------------------
# Production validation
# ---------------------------------------------------------------------------
def _validate_production_configuration() -> None:
    if DEBUG:
        return

    if (
        SECRET_KEY == DEV_SECRET_KEY
        or SECRET_KEY.startswith('django-insecure-')
        or len(SECRET_KEY) < 50
    ):
        raise ImproperlyConfigured(
            'DJANGO_SECRET_KEY must be a new, strong, 50+ character value '
            'generated for production (do not reuse a development key).'
        )
    if not ALLOWED_HOSTS or any(host.strip() == '*' for host in ALLOWED_HOSTS):
        raise ImproperlyConfigured(
            'DJANGO_ALLOWED_HOSTS must list explicit production hostnames.'
        )
    if not CSRF_TRUSTED_ORIGINS:
        raise ImproperlyConfigured(
            'DJANGO_CSRF_TRUSTED_ORIGINS is required when DJANGO_DEBUG=False.'
        )
    for origin in CSRF_TRUSTED_ORIGINS:
        parsed_origin = urlsplit(origin)
        if parsed_origin.scheme != 'https' or not parsed_origin.netloc:
            raise ImproperlyConfigured(
                'Each DJANGO_CSRF_TRUSTED_ORIGINS entry must be an https:// origin.'
            )
    if not SITE_URL:
        raise ImproperlyConfigured(
            'SITE_URL is required when DJANGO_DEBUG=False, for example '
            'https://your-domain.example.'
        )
    parsed_site = urlsplit(SITE_URL)
    if parsed_site.scheme != 'https' or not parsed_site.netloc:
        raise ImproperlyConfigured('SITE_URL must be a full https:// URL.')
    db_config = DATABASES.get('default', {})
    if not db_config.get('NAME'):
        raise ImproperlyConfigured('A production database must be configured.')
    if not str(db_config.get('ENGINE', '')).endswith('postgresql'):
        raise ImproperlyConfigured(
            'PostgreSQL is required when DJANGO_DEBUG=False. Set DATABASE_URL '
            'to a postgresql:// URL or configure DB_ENGINE=postgresql.'
        )


_validate_production_configuration()
