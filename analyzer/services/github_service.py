"""
github_service.py
=================
GitHub-side foundation for the repository import feature.

Phase 1 responsibilities:
- Validate a user-supplied GitHub repository URL and extract owner/repo plus
  an optional requested branch (from /tree/<branch> URLs).
- Fetch repository metadata from the fixed GitHub REST API endpoint.
- Select the requested branch or the repository's default branch.
- Translate GitHub/network failures into safe, user-facing exceptions.

This module never fetches a user-supplied URL directly. Every outbound request
is reconstructed from validated components against a hardcoded GitHub host.
"""
from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from django.conf import settings

from .github_errors import (
    GitHubAuthenticationError,
    GitHubRateLimitError,
    GitHubUnavailableError,
    InvalidGitHubURLError,
    RepositoryNotFoundError,
    UnexpectedRedirectError,
    UnsupportedRepositoryError,
)

logger = logging.getLogger(__name__)

GITHUB_API_HOST = 'api.github.com'
GITHUB_API_BASE = 'https://api.github.com'
GITHUB_API_VERSION = '2022-11-28'
GITHUB_USER_AGENT = 'CodeGraph'

ALLOWED_GITHUB_WEB_HOSTS = frozenset({'github.com', 'www.github.com'})
MAX_URL_LENGTH = 2048

# GitHub usernames/org names: alphanumeric, single hyphens, 1-39 chars.
_OWNER_RE = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$')
# Repository names: letters, digits, dot, underscore, hyphen, 1-100 chars.
_REPO_RE = re.compile(r'^[A-Za-z0-9._-]{1,100}$')
# Conservative subset of git ref names that is safe in a URL path.
_BRANCH_RE = re.compile(r'^[A-Za-z0-9._/-]{1,255}$')


@dataclass(frozen=True)
class GitHubRepoRef:
    """Validated owner/repo pair plus an optional requested branch."""

    owner: str
    repo: str
    requested_branch: str | None = None

    @property
    def full_name(self) -> str:
        return f'{self.owner}/{self.repo}'


@dataclass(frozen=True)
class GitHubRepository:
    """Repository metadata needed by the import pipeline."""

    owner: str
    repo: str
    default_branch: str
    branch: str

    @property
    def full_name(self) -> str:
        return f'{self.owner}/{self.repo}'

    @property
    def using_default_branch(self) -> bool:
        return self.branch == self.default_branch


def _invalid_url(message=None):
    return InvalidGitHubURLError(message)


def validate_branch_name(branch: str) -> str:
    """
    Validate a branch name and return it unchanged.

    This follows the parts of git-check-ref-format that matter for safely
    building GitHub API paths. We intentionally accept a conservative ASCII
    subset; unusual branch names are rejected with a clear message instead of
    being passed through to an outbound URL.
    """
    if not isinstance(branch, str) or not branch or len(branch) > 255:
        raise _invalid_url(
            'That branch name is not supported. Use letters, numbers, '
            "'.', '_', '-' or '/' (up to 255 characters)."
        )
    if not _BRANCH_RE.fullmatch(branch):
        raise _invalid_url(
            'That branch name is not supported. Use letters, numbers, '
            "'.', '_', '-' or '/' (no spaces or special characters)."
        )
    if (
        branch.startswith(('-', '/'))
        or branch.endswith(('/', '.'))
        or '//' in branch
        or '..' in branch
    ):
        raise _invalid_url('That branch name is not a valid git branch name.')
    for part in branch.split('/'):
        if not part or part.startswith('.') or part.endswith(('.', '.lock')):
            raise _invalid_url('That branch name is not a valid git branch name.')
    return branch


def _validate_owner(owner: str) -> str:
    if not _OWNER_RE.fullmatch(owner):
        raise _invalid_url(
            'The repository owner in that URL is not valid. '
            'Expected a URL like https://github.com/owner/repo.'
        )
    return owner


def _validate_repo_name(repo: str) -> str:
    if not _REPO_RE.fullmatch(repo) or repo in ('.', '..') or '..' in repo:
        raise _invalid_url(
            'The repository name in that URL is not valid. '
            'Expected a URL like https://github.com/owner/repo.'
        )
    return repo


def parse_github_url(url) -> GitHubRepoRef:
    """
    Parse and validate a public GitHub repository URL.

    Accepted forms:
      https://github.com/owner/repo
      https://github.com/owner/repo/
      https://github.com/owner/repo.git
      https://github.com/owner/repo/tree/<branch>
    Query strings and fragments are ignored because they are never fetched.
    """
    if not isinstance(url, str):
        raise _invalid_url()
    candidate = url.strip()
    if not candidate or len(candidate) > MAX_URL_LENGTH:
        raise _invalid_url()

    try:
        parts = urllib.parse.urlsplit(candidate)
        scheme = parts.scheme.lower()
        hostname = (parts.hostname or '').lower()
        port = parts.port
    except ValueError:
        raise _invalid_url() from None

    if scheme != 'https':
        raise _invalid_url(
            'Only HTTPS GitHub repository URLs are supported, for example '
            'https://github.com/owner/repo.'
        )
    if hostname not in ALLOWED_GITHUB_WEB_HOSTS:
        raise _invalid_url(
            'Only github.com repository URLs are supported, for example '
            'https://github.com/owner/repo.'
        )
    if parts.username is not None or parts.password is not None:
        raise _invalid_url('GitHub URLs must not contain a username or password.')
    if port not in (None, 443):
        raise _invalid_url('GitHub URLs must not specify a custom port.')

    raw_path = parts.path
    if not raw_path.startswith('/'):
        raise _invalid_url()
    path = raw_path[1:]
    if path.endswith('/'):
        path = path[:-1]
    if not path or '//' in path:
        raise _invalid_url()

    # Decode each segment separately so an encoded slash cannot silently
    # change the URL structure; decoded values are then whitelist-validated.
    segments = [urllib.parse.unquote(seg) for seg in path.split('/')]
    if any(not seg for seg in segments):
        raise _invalid_url()
    if len(segments) < 2:
        raise _invalid_url(
            'That GitHub URL does not point to a repository. Expected '
            'https://github.com/owner/repo.'
        )

    owner = _validate_owner(segments[0])
    repo = segments[1]
    if repo.lower().endswith('.git'):
        repo = repo[:-4]
    repo = _validate_repo_name(repo)

    requested_branch = None
    if len(segments) > 2:
        if segments[2] != 'tree' or len(segments) < 4:
            raise _invalid_url(
                'Only repository URLs are supported, optionally with a branch: '
                'https://github.com/owner/repo/tree/<branch>.'
            )
        requested_branch = validate_branch_name('/'.join(segments[3:]))

    return GitHubRepoRef(owner=owner, repo=repo, requested_branch=requested_branch)


def validate_github_url(url) -> GitHubRepoRef:
    """Public alias for parse_github_url for callers that only validate."""
    return parse_github_url(url)


def select_branch(requested_branch: str | None, default_branch: str) -> str:
    """
    Pick the branch to download: requested branch if present, otherwise the
    repository default. Both values are validated before use.
    """
    branch = requested_branch if requested_branch else default_branch
    return validate_branch_name(branch)


def validate_redirect_target(url: str, allowed_hosts) -> None:
    """
    Validate a redirect destination before urllib follows it.

    Only HTTPS URLs on the allowlisted host(s), with no credentials and no
    custom port, are accepted. Everything else raises UnexpectedRedirectError.
    """
    if not isinstance(url, str) or not url or len(url) > 4096:
        raise UnexpectedRedirectError()
    try:
        parts = urllib.parse.urlsplit(url)
        scheme = parts.scheme.lower()
        hostname = (parts.hostname or '').lower()
        port = parts.port
    except ValueError:
        raise UnexpectedRedirectError() from None

    if scheme != 'https':
        raise UnexpectedRedirectError()
    if hostname not in allowed_hosts:
        raise UnexpectedRedirectError()
    if parts.username is not None or parts.password is not None:
        raise UnexpectedRedirectError()
    if port not in (None, 443):
        raise UnexpectedRedirectError()


class ValidatingRedirectHandler(urllib.request.HTTPRedirectHandler):
    """
    Redirect handler that re-validates every hop and never forwards the
    Authorization header. Used for GitHub API metadata calls; the downloader
    will reuse the same policy with codeload.github.com added to its allowlist.
    """

    max_repeats = 2

    def __init__(self, allowed_hosts, max_redirects=5):
        super().__init__()
        self.allowed_hosts = frozenset(h.lower() for h in allowed_hosts)
        self.max_redirections = max_redirects

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            validate_redirect_target(newurl, self.allowed_hosts)
        except UnexpectedRedirectError:
            if fp is not None:
                try:
                    fp.close()
                except Exception:
                    pass
            raise
        new_request = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_request is not None:
            # Never forward GitHub credentials to a redirect destination.
            new_request.remove_header('Authorization')
        return new_request


def configured_github_token(token=None) -> str:
    """
    Resolve the optional GitHub token from an explicit argument or settings.

    Values containing whitespace/control characters are ignored (with a
    generic log line, never the value) to avoid header-injection issues.
    """
    raw = getattr(settings, 'GITHUB_TOKEN', '') if token is None else token
    if not isinstance(raw, str):
        return ''
    cleaned = raw.strip()
    if not cleaned:
        return ''
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        logger.warning('Ignoring GITHUB_TOKEN: it contains invalid characters.')
        return ''
    return cleaned


def build_github_headers(token: str) -> dict:
    headers = {
        'User-Agent': GITHUB_USER_AGENT,
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': GITHUB_API_VERSION,
    }
    if token:
        headers['Authorization'] = f'Bearer {token}'
    return headers


def header_value(headers, name):
    """Read a header from HTTPMessage/dict-like objects case-insensitively."""
    if headers is None:
        return None
    try:
        value = headers.get(name)
    except AttributeError:
        return None
    if value is not None:
        return value
    try:
        for key, val in headers.items():
            if str(key).lower() == name.lower():
                return val
    except AttributeError:
        return None
    return None


def raise_for_github_http_error(exc, *, not_found_error=None):
    """Translate an HTTPError into a safe domain exception (without chaining)."""
    status = getattr(exc, 'code', None)
    headers = getattr(exc, 'headers', None)

    if status == 404:
        raise (not_found_error if not_found_error is not None else RepositoryNotFoundError()) from None
    if status == 401:
        raise GitHubAuthenticationError() from None
    if status in (403, 429):
        remaining = header_value(headers, 'X-RateLimit-Remaining')
        retry_after = header_value(headers, 'Retry-After')
        if status == 429 or remaining == '0' or retry_after is not None:
            raise GitHubRateLimitError() from None
        raise GitHubRateLimitError(
            'GitHub refused the request (access restriction or rate limit). '
            'Try again in a few minutes.'
        ) from None
    if isinstance(status, int) and 500 <= status < 600:
        raise GitHubUnavailableError(
            'GitHub is having server trouble right now. Try again in a moment.'
        ) from None
    raise GitHubUnavailableError() from None


def _read_metadata(opener, request, timeout, max_bytes):
    """Fetch a bounded metadata response, mapping transport errors safely."""
    try:
        with opener.open(request, timeout=timeout) as response:
            content_length = header_value(getattr(response, 'headers', None), 'Content-Length')
            if content_length is not None:
                try:
                    declared = int(content_length)
                except (TypeError, ValueError):
                    declared = None
                if declared is not None and declared > max_bytes:
                    raise GitHubUnavailableError(
                        'GitHub returned a response that was too large.'
                    )
            data = response.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        try:
            raise_for_github_http_error(exc)
        finally:
            try:
                exc.close()
            except Exception:
                pass
    except urllib.error.URLError:
        raise GitHubUnavailableError(
            'Could not reach GitHub. Check the server connection and try again.'
        ) from None
    except (TimeoutError, OSError):
        raise GitHubUnavailableError(
            'The request to GitHub timed out or was interrupted. Try again.'
        ) from None

    if not isinstance(data, (bytes, bytearray)):
        raise GitHubUnavailableError()
    if len(data) > max_bytes:
        raise GitHubUnavailableError('GitHub returned a response that was too large.')
    return bytes(data)


def get_repository_metadata(ref: GitHubRepoRef, *, opener=None, token=None, timeout=None) -> GitHubRepository:
    """
    Fetch public repository metadata and resolve the branch to import.

    `opener` and `token`/`timeout` are injectable for tests. In production the
    opener is a urllib OpenerDirector with a redirect-validating handler and
    the token comes from settings.GITHUB_TOKEN (environment variable).
    """
    if timeout is None:
        timeout = getattr(settings, 'GITHUB_IMPORT_API_TIMEOUT', 10)
    if opener is None:
        max_redirects = int(getattr(settings, 'GITHUB_IMPORT_MAX_REDIRECTS', 5))
        opener = urllib.request.build_opener(
            ValidatingRedirectHandler(
                allowed_hosts={GITHUB_API_HOST},
                max_redirects=max_redirects,
            )
        )

    max_bytes = int(getattr(settings, 'GITHUB_IMPORT_MAX_METADATA_BYTES', 1024 * 1024))
    owner_q = urllib.parse.quote(ref.owner, safe='')
    repo_q = urllib.parse.quote(ref.repo, safe='')
    api_url = f'{GITHUB_API_BASE}/repos/{owner_q}/{repo_q}'

    request = urllib.request.Request(
        api_url,
        headers=build_github_headers(configured_github_token(token)),
        method='GET',
    )
    raw = _read_metadata(opener, request, timeout, max_bytes)

    try:
        payload = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        raise GitHubUnavailableError(
            'GitHub returned an unreadable response. Try again in a moment.'
        ) from None
    if not isinstance(payload, dict):
        raise GitHubUnavailableError(
            'GitHub returned an unexpected response. Try again in a moment.'
        )

    # Fail closed: only explicitly public, enabled repositories are allowed,
    # even if a server-side token could technically access a private repo.
    visibility = payload.get('visibility')
    if (
        payload.get('private') is not False
        or payload.get('disabled') is True
        or (visibility is not None and visibility != 'public')
    ):
        raise UnsupportedRepositoryError()

    default_branch = payload.get('default_branch')
    if not isinstance(default_branch, str) or not default_branch:
        raise GitHubUnavailableError(
            'GitHub did not return a usable default branch for this repository. '
            'It may be empty.'
        )
    try:
        default_branch = validate_branch_name(default_branch)
        branch = select_branch(ref.requested_branch, default_branch)
    except InvalidGitHubURLError:
        raise GitHubUnavailableError(
            'GitHub returned a branch name that CodeGraph cannot use.'
        ) from None

    return GitHubRepository(
        owner=ref.owner,
        repo=ref.repo,
        default_branch=default_branch,
        branch=branch,
    )
