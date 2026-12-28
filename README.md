# CodeGraph

**Turn a Python codebase into an interactive architecture graph.**

CodeGraph is a Django web application that statically analyzes Python and Django projects and renders their structure as an explorable graph. Import a public GitHub repository or upload a ZIP archive to inspect files, models, views, URLs, call relationships, dead-code candidates, and circular imports.

**Live app:** [codegraphh.onrender.com](https://codegraphh.onrender.com)  
*(Free hosting may take a moment to wake up on the first request.)*

---

## Features

- **Two ways to analyze a project**
  - Import a public GitHub repository by URL, optionally targeting a branch with `/tree/<branch>`.
  - Upload a project ZIP with drag-and-drop or file browsing.
- **Static AST analysis**
  - Uses Python's built-in `ast` module. Repository code is never executed or imported.
  - Resolves imports, class inheritance, model relations, URL routing, and function/method calls.
- **Interactive graph explorer**
  - Powered by `vis-network` with hierarchical levels, collapse/expand, and PNG export.
  - Filter by node type and relationship type; search nodes by name.
  - Highlight dead-code candidates and circular imports, with cycle paths listed in the sidebar.
- **Node details and notes**
  - View a node's source snippet, incoming/outgoing relationships, and add browser-local notes.
- **Personal workspace**
  - Registration and login, user-owned scan history, workspace statistics, search/filter, pagination, and scan deletion.
  - Scans are isolated per user; one user cannot view or delete another user's scans.
- **Production-ready foundations**
  - Environment-driven settings with fail-fast production validation.
  - PostgreSQL support, Argon2 password hashing, CSRF/CSP/security headers, rate limiting, structured logs, safe error pages, health checks, and deployment assets.

---

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Django 5.2 |
| Analysis engine | Python `ast` (built-in, no third-party parser) |
| Database | SQLite locally, PostgreSQL in production |
| Graph rendering | `vis-network` |
| Static files | WhiteNoise + compressed manifest storage in production |
| Server | Gunicorn + Nginx (deployment configs included) |
| Frontend | Django templates, plain CSS and JavaScript |

---

## Quick start

### Prerequisites

- Python 3.10+ (3.12+ recommended)
- Git

### Setup

```bash
# 1. Create and activate a virtual environment
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Apply database migrations
python manage.py migrate

# 4. Start the development server
python manage.py runserver
```

Open **http://127.0.0.1:8000/**, register an account, and start an analysis.

Local development works without any environment variables using SQLite and Django's development settings. No `.env` file is required locally; `.env.example` is a production configuration template—do not copy it unchanged.

Optional admin access:

```bash
python manage.py createsuperuser
```

Then visit **http://127.0.0.1:8000/admin/**.

---

## Using CodeGraph

1. **Create an account** at `/register/` and sign in.
2. Open **Analysis** from the sidebar.
3. Choose one method:
   - **GitHub repository** — paste a public repository URL, for example `https://github.com/owner/repository` or `https://github.com/owner/repository/tree/main`.
   - **ZIP archive** — upload a `.zip` of a Python project. Exclude `venv/`, `node_modules/`, and `.git/` to keep the scan focused.
4. CodeGraph extracts the source safely (with size, file-count, path-depth, compression-ratio, and timeout limits), parses Python files, and stores the resulting scan.
5. Explore the graph:
   - Toggle node types (files, models, classes, views, functions, methods, URLs, tests).
   - Toggle relationships (imports, calls, inheritance, model relations, URL routing, structure).
   - Search for a node, click it for details, and add browser-local notes.
   - Use **Highlight dead code** or **Highlight circular imports** to focus on findings.
   - Export the current view as a PNG.
6. Revisit saved scans from **Home** or **History** at any time.

---

## How analysis works

The scanner lives in `analyzer/services/code_scanner.py`.

1. **Discover** Python files under the project root, skipping common generated/vendor folders such as migrations, virtualenvs, and `node_modules`.
2. **Register nodes** by parsing each file with `ast.parse`:
   - Files
   - Top-level classes (including Django models and class-based views)
   - Functions and methods, with source snippets via `ast.get_source_segment`
3. **Build relationships**
   - Import statements → file-to-file import edges
   - Class inheritance → inheritance edges
   - Django model fields (`ForeignKey`, `OneToOneField`, `ManyToManyField`) → model relation edges
   - `path()` / `re_path()` calls in `urls.py` → URL routing edges
   - Function calls matched by name → call edges
4. **Detect dead-code candidates**
   - Functions/methods with no incoming call, URL, or inheritance edges, excluding dunder methods, tests, and common framework hooks.
5. **Detect circular imports**
   - DFS over the file-level import graph using a recursion stack.
6. **Store the scan**
   - The result (`nodes`, `edges`, `stats`) is saved as one JSON field on a `Scan` record, owned by the requesting user.

Supporting services:

- `analyzer/services/archive_handler.py` — safe ZIP extraction with path traversal, symlink, special-file, size, count, depth, ratio, and timeout protections.
- `analyzer/services/github_import.py` — public GitHub repository download with URL validation, timeouts, redirect limits, and response-size limits.
- `analyzer/services/github_errors.py` — user-facing import error definitions.

---

## Configuration

Local defaults target development out of the box. Production is configured through environment variables (or a `.env` file loaded without overriding real environment values).

Key production variables:

| Variable | Purpose |
|---|---|
| `DJANGO_DEBUG` | `False` in production; enables validation and secure defaults |
| `DJANGO_SECRET_KEY` | Required strong secret key in production |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated allowed hostnames |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | HTTPS CSRF origins for the deployed site |
| `SITE_URL` | Canonical public HTTPS URL |
| `DATABASE_URL` | PostgreSQL connection URL (or discrete `DB_*` variables) |
| `DJANGO_TRUST_X_FORWARDED_PROTO` / `DJANGO_TRUST_X_FORWARDED_FOR` | Set when running behind Nginx with HTTPS |
| `RATE_LIMIT_*` | Per-action rate-limit thresholds and windows |
| `UPLOAD_MAX_ARCHIVE_BYTES` | Upload size cap (default 50 MB) |
| `GITHUB_IMPORT_*` | GitHub import size, timeout, redirect, and extraction limits |
| `SCAN_MAX_SECONDS` | Maximum scan wall-clock time (default 120 seconds) |
| `DJANGO_LOG_LEVEL` / `DJANGO_LOG_FORMAT` | Logging level and JSON logging in production |

See [`.env.example`](.env.example) for the complete list.

Production notes:

- With `DJANGO_DEBUG=False`, the app rejects weak or missing secrets, wildcard hosts, non-HTTPS URLs, and non-PostgreSQL databases.
- Run `python manage.py createcachetable` for the database-backed cache used by rate limiting.
- Run `python manage.py collectstatic --noinput` when deploying with WhiteNoise's compressed manifest storage.
- Health check endpoints: `/health/` and `/healthz/`.

Deployment assets are in [`deploy/`](deploy): Gunicorn config, systemd services, Nginx TLS config, CloudWatch Agent config, and deploy/backup/restore/rollback scripts. Local deployment and readiness guides are kept in `notes/AWS_DEPLOYMENT_GUIDE.md` and `notes/PRODUCTION_READINESS_REPORT.md` (the `notes/` folder is gitignored).

---

## Testing and checks

```bash
# Full Django test suite
python manage.py test analyzer accounts

# Migration drift check
python manage.py makemigrations --check --dry-run

# System check
python manage.py check

# Deployment check with production-like environment
DJANGO_DEBUG=False python manage.py check --deploy --fail-level WARNING
```

The GitHub Actions workflow in `.github/workflows/ci.yml` runs the test suite against PostgreSQL 16 and verifies production settings, migrations, cache table creation, and static file collection. No AWS credentials or deployments are configured in CI.

---

## Project structure

```text
.
├── manage.py
├── requirements.txt
├── .env.example
├── codegraph/                  # Django project configuration
│   ├── settings.py             # Environment-driven settings and validation
│   ├── urls.py                 # Root URLs and error handlers
│   ├── middleware.py           # Request logging, request IDs, CSP nonce/headers
│   ├── csp.py                  # Content Security Policy builder
│   ├── rate_limit.py           # Cache-backed rate limiting
│   ├── logging.py              # JSON log formatter
│   ├── context_processors.py   # Site metadata for templates
│   └── views.py                # Health, robots.txt, sitemap, error handlers
├── accounts/                   # Registration, login, logout
├── analyzer/
│   ├── models.py               # Scan model
│   ├── views.py                # Landing, workspace, analysis, graph, history
│   ├── urls.py
│   ├── migrations/
│   ├── services/
│   │   ├── code_scanner.py     # AST-based static analysis engine
│   │   ├── archive_handler.py  # Safe ZIP extraction
│   │   ├── github_import.py    # Public GitHub repository import
│   │   └── github_errors.py
│   ├── templatetags/           # CSP-aware JSON helpers
│   ├── templates/              # Landing, app shell, graph, error pages
│   ├── static/analyzer/        # CSS and JavaScript
│   └── tests/                  # Analyzer and hardening tests
├── deploy/                     # Gunicorn, systemd, Nginx, CloudWatch, scripts
└── .github/workflows/ci.yml    # PostgreSQL tests and production checks
```

---

## Security and privacy

- **Uploaded code is never executed.** Files are parsed statically with `ast.parse`; ZIPs are extracted with path-traversal, symlink, special-file, size, count, depth, ratio, and timeout checks.
- **GitHub imports are restricted** to public repository URLs with timeout, redirect, size, and extraction limits.
- **Authentication uses Django's auth system** with Argon2id as the primary hasher and strong password validation.
- **Scans are user-owned.** Graph, history, and delete views enforce ownership.
- **Rate limits** protect login, registration, upload/scan creation, GitHub import, graph views, and deletion.
- **Browser hardening** includes per-request nonce CSP, HTTPS redirect/HSTS in production, secure cookies, `nosniff`, referrer policy, clickjacking protection, and private `no-store` caching on authenticated pages.
- **Logging** is structured JSON in production and avoids request bodies, credentials, cookies, tokens, or source code.

---

## Known limitations

- **Call-graph resolution is name-based**, not type-resolved. If unrelated classes define the same method name, a call may appear connected to multiple definitions.
- **Python files only.** JavaScript, HTML templates, and other languages are not analyzed yet.
- **Static analysis only.** Dynamic patterns such as `getattr` dispatch, runtime imports, and framework-generated routes may not be represented.
- **Dead-code candidates are review prompts**, not confirmed defects.
- **Notes are stored in the browser** (`localStorage`), scoped per user and scan; they are not synced to the server.
- **Rate limiting uses a fixed-window cache implementation** (cache-backed; no Redis required for the initial deployment).
