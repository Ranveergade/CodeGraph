"""
Django settings for the CodeGraph project.
Codebase Knowledge Graph - hackathon build.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = 'django-insecure-hackathon-demo-key-change-me'

DEBUG = True

ALLOWED_HOSTS = [
    ".onrender.com",
    "localhost",
    "127.0.0.1"
]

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
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware', 
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'codegraph.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR/"accounts/template"],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'codegraph.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

AUTH_PASSWORD_VALIDATORS = []

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATICFILES_DIRS = []

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Uploaded projects get extracted here temporarily during analysis
MEDIA_ROOT = BASE_DIR / 'media'
MEDIA_URL = '/media/'

# Max size (chars) of a source snippet stored per node, to keep DB/JSON light
MAX_SNIPPET_CHARS = 4000

# Directories to always skip while scanning any codebase
SCAN_IGNORE_DIRS = {
    '__pycache__', '.git', 'venv', 'env', '.venv', 'node_modules',
    'migrations', 'staticfiles', 'static', 'media', 'dist', 'build',
    '.idea', '.vscode',
}
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
       "staticfiles": {
           "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
       },
   }

SESSION_EXPIRE_AT_BROWSER_CLOSE = True
LOGIN_URL = 'accounts:login'


# ---------------------------------------------------------------------------
# GitHub repository import (server-side only)
# ---------------------------------------------------------------------------
# Optional token raises GitHub API rate limits. Never expose it in templates,
# logs, or error messages. Public repositories work without a token.
GITHUB_TOKEN = os.environ.get('GITHUB_TOKEN', '')

GITHUB_IMPORT_API_TIMEOUT = 10
GITHUB_IMPORT_DOWNLOAD_TIMEOUT = 30
GITHUB_IMPORT_MAX_DOWNLOAD_SECONDS = 120
GITHUB_IMPORT_MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
GITHUB_IMPORT_MAX_EXTRACTED_BYTES = 200 * 1024 * 1024
GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES = 20 * 1024 * 1024
GITHUB_IMPORT_MAX_ENTRIES = 10_000
GITHUB_IMPORT_MAX_FILES = 10_000
GITHUB_IMPORT_MAX_COMPRESSION_RATIO = 200
GITHUB_IMPORT_MAX_REDIRECTS = 5
GITHUB_IMPORT_MAX_METADATA_BYTES = 1024 * 1024
GITHUB_IMPORT_ALLOWED_HOSTS = ('api.github.com', 'codeload.github.com')
GITHUB_IMPORT_MAX_PATH_LENGTH = 512

# Existing ZIP upload form (shared hardened extraction path).
UPLOAD_MAX_ARCHIVE_BYTES = 50 * 1024 * 1024