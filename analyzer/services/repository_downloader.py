"""
repository_downloader.py
========================
Securely download a GitHub repository archive into a caller-owned workspace.

Responsibilities (Phase 2):
- Build the archive URL from a validated owner/repo/branch.
- Follow only HTTPS redirects on the configured GitHub host allowlist
  (api.github.com -> codeload.github.com), stripping Authorization.
- Stream the response to a uniquely named temp file inside `workspace_dir`,
  enforcing timeouts, a total deadline, and a maximum archive size.
- Validate status, content type, final destination URL, declared Content-Length,
  actual downloaded bytes, and basic ZIP magic.
- Remove partial files on every failure path. The caller owns the workspace and
  is responsible for deleting it (including successful archives) afterwards.
"""
from __future__ import annotations

import contextlib
import http.client
import logging
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from django.conf import settings

from .github_errors import (
    ArchiveDownloadError,
    ArchiveTooLargeError,
    BranchNotFoundError,
    DownloadInterruptedError,
    GitHubImportError,
    RepositoryEmptyError,
)
from .github_service import (
    GITHUB_API_BASE,
    ValidatingRedirectHandler,
    build_github_headers,
    configured_github_token,
    header_value,
    raise_for_github_http_error,
    validate_redirect_target,
)

logger = logging.getLogger(__name__)

ARCHIVE_CHUNK_SIZE = 64 * 1024
DEFAULT_ALLOWED_HOSTS = ('api.github.com', 'codeload.github.com')
ZIP_SIGNATURES = (b'PK\x03\x04', b'PK\x05\x06', b'PK\x07\x08')
ALLOWED_ARCHIVE_CONTENT_TYPES = frozenset({
    'application/zip',
    'application/x-zip-compressed',
    'application/octet-stream',
})


@dataclass(frozen=True)
class DownloadedArchive:
    """Result of a successful archive download."""

    path: str
    size_bytes: int


def build_archive_url(repository) -> str:
    """Build the GitHub archive API URL from validated repository fields."""
    owner = urllib.parse.quote(repository.owner, safe='')
    repo = urllib.parse.quote(repository.repo, safe='')
    # Branch names are validated/canonicalized by github_service before this.
    # Keeping '/' unencoded matches GitHub's archive endpoint (verified live
    # for slash-containing branches such as stable/5.2.x).
    branch = urllib.parse.quote(repository.branch, safe='/')
    return f'{GITHUB_API_BASE}/repos/{owner}/{repo}/zipball/{branch}'


def _allowed_hosts():
    return frozenset(
        str(host).lower()
        for host in getattr(
            settings, 'GITHUB_IMPORT_ALLOWED_HOSTS', DEFAULT_ALLOWED_HOSTS
        )
    )


def build_download_opener():
    """Create the production urllib opener with redirect validation."""
    max_redirects = int(getattr(settings, 'GITHUB_IMPORT_MAX_REDIRECTS', 5))
    return urllib.request.build_opener(
        ValidatingRedirectHandler(
            allowed_hosts=_allowed_hosts(),
            max_redirects=max_redirects,
        )
    )


def _format_byte_limit(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024:
        value = num_bytes / (1024 * 1024)
        return f'{int(value)} MB' if value.is_integer() else f'{value:.1f} MB'
    if num_bytes >= 1024:
        value = num_bytes / 1024
        return f'{int(value)} KB' if value.is_integer() else f'{value:.1f} KB'
    return f'{num_bytes} byte' if num_bytes == 1 else f'{num_bytes} bytes'


def _too_large_error(max_bytes: int) -> ArchiveTooLargeError:
    return ArchiveTooLargeError(
        f'That repository archive is larger than the '
        f'{_format_byte_limit(max_bytes)} import limit.'
    )


def _remove_partial(path):
    if not path:
        return
    try:
        os.unlink(path)
    except FileNotFoundError:
        return
    except OSError:
        logger.warning('Failed to remove partial GitHub archive file.', exc_info=True)


def _parse_content_length(headers):
    raw = header_value(headers, 'Content-Length')
    if raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value < 0:
        return None
    return value


def _validate_download_response(response, max_bytes: int, allowed_hosts):
    """
    Validate the final response before writing anything to disk.
    Returns the declared Content-Length as an int or None.
    """
    geturl = getattr(response, 'geturl', None)
    if callable(geturl):
        final_url = geturl()
        if final_url:
            # Defense in depth: the redirect handler already validated each
            # hop, but we verify the final destination too.
            validate_redirect_target(final_url, allowed_hosts)

    status = getattr(response, 'status', None)
    if status is not None and status != 200:
        raise ArchiveDownloadError(
            'GitHub returned an unexpected response while downloading the archive.'
        )

    headers = getattr(response, 'headers', None)
    content_type = header_value(headers, 'Content-Type')
    if content_type:
        mime = str(content_type).split(';', 1)[0].strip().lower()
        if mime not in ALLOWED_ARCHIVE_CONTENT_TYPES:
            raise ArchiveDownloadError(
                'GitHub returned an unexpected file type instead of a zip archive.'
            )

    declared_length = _parse_content_length(headers)
    if declared_length is not None and declared_length > max_bytes:
        raise _too_large_error(max_bytes)
    return declared_length


def _archive_not_found_error(repository):
    if repository.using_default_branch:
        return RepositoryEmptyError(
            'The repository has no files on its default branch. It may be empty.'
        )
    return BranchNotFoundError(
        f"Branch '{repository.branch}' was not found in "
        f'{repository.owner}/{repository.repo}.'
    )


def _is_timeout(exc) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    return isinstance(getattr(exc, 'reason', None), TimeoutError)


def _download_network_error(exc) -> DownloadInterruptedError:
    if _is_timeout(exc):
        return DownloadInterruptedError(
            'The download from GitHub timed out. Try again.'
        )
    return DownloadInterruptedError()


def download_repository_archive(
    repository,
    workspace_dir: str,
    *,
    opener=None,
    token=None,
    timeout=None,
    max_bytes=None,
    max_seconds=None,
) -> DownloadedArchive:
    """
    Download `repository` (a GitHubRepository from metadata) as a zip archive.

    The archive is written to a unique temp file inside `workspace_dir`. On
    success the file is left for the caller (who must delete the workspace).
    On any failure, the partial file is removed before raising a safe
    GitHubImportError subclass.
    """
    if not os.path.isdir(workspace_dir):
        raise ValueError('workspace_dir must be an existing directory')

    if timeout is None:
        timeout = getattr(settings, 'GITHUB_IMPORT_DOWNLOAD_TIMEOUT', 30)
    if max_bytes is None:
        max_bytes = int(getattr(settings, 'GITHUB_IMPORT_MAX_ARCHIVE_BYTES', 50 * 1024 * 1024))
    if max_seconds is None:
        max_seconds = getattr(settings, 'GITHUB_IMPORT_MAX_DOWNLOAD_SECONDS', 120)
    if opener is None:
        opener = build_download_opener()

    allowed_hosts = _allowed_hosts()

    archive_url = build_archive_url(repository)
    request = urllib.request.Request(
        archive_url,
        headers=build_github_headers(configured_github_token(token)),
        method='GET',
    )

    deadline = time.monotonic() + max_seconds
    archive_path = None

    try:
        with opener.open(request, timeout=timeout) as response:
            declared_length = _validate_download_response(
                response, max_bytes, allowed_hosts
            )

            temp_file = tempfile.NamedTemporaryFile(
                mode='wb',
                prefix='github_archive_',
                suffix='.zip',
                dir=workspace_dir,
                delete=False,
            )
            archive_path = temp_file.name
            size = 0
            prefix = b''

            with temp_file:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise DownloadInterruptedError(
                            'The download from GitHub took too long and was cancelled.'
                        )

                    chunk = response.read(ARCHIVE_CHUNK_SIZE)
                    if chunk is None or chunk == b'':
                        break
                    if not isinstance(chunk, (bytes, bytearray)):
                        raise ArchiveDownloadError(
                            'GitHub returned invalid data while downloading the archive.'
                        )
                    if not chunk:
                        break

                    size += len(chunk)
                    if size > max_bytes:
                        raise _too_large_error(max_bytes)

                    if len(prefix) < 4:
                        prefix += bytes(chunk[:4 - len(prefix)])
                        if len(prefix) == 4 and prefix not in ZIP_SIGNATURES:
                            raise ArchiveDownloadError(
                                'GitHub did not return a valid zip archive.'
                            )

                    temp_file.write(chunk)

            if size == 0:
                raise ArchiveDownloadError(
                    'GitHub returned an empty file instead of an archive.'
                )
            if len(prefix) < 4 or prefix not in ZIP_SIGNATURES:
                raise ArchiveDownloadError(
                    'GitHub did not return a valid zip archive.'
                )
            if declared_length is not None and size != declared_length:
                raise DownloadInterruptedError(
                    'The download from GitHub ended before all data arrived. Try again.'
                )

        return DownloadedArchive(path=archive_path, size_bytes=size)

    except GitHubImportError:
        _remove_partial(archive_path)
        raise
    except urllib.error.HTTPError as exc:
        _remove_partial(archive_path)
        try:
            if exc.code == 409:
                raise RepositoryEmptyError() from None
            not_found = _archive_not_found_error(repository)
            raise_for_github_http_error(exc, not_found_error=not_found)
        finally:
            with contextlib.suppress(Exception):
                exc.close()
    except urllib.error.URLError as exc:
        _remove_partial(archive_path)
        raise _download_network_error(exc) from None
    except (TimeoutError, OSError, http.client.HTTPException) as exc:
        _remove_partial(archive_path)
        raise _download_network_error(exc) from None
