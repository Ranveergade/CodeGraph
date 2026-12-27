"""
Typed, user-safe exceptions for the GitHub repository import feature.

Rules:
- Exception messages are shown to logged-in users, so they must never contain
  tokens, response bodies, tracebacks, filesystem paths, or internal URLs
  beyond what is safe and useful to explain the failure.
- Unexpected/unclassified exceptions are *not* wrapped here; callers log those
  server-side and show a generic message.
"""


class GitHubImportError(Exception):
    """Base class for expected GitHub import failures."""

    code = 'github_import_error'
    default_message = 'Could not import that GitHub repository.'

    def __init__(self, message=None):
        self.user_message = message or self.default_message
        super().__init__(self.user_message)


class InvalidGitHubURLError(GitHubImportError):
    """The submitted URL is not a supported GitHub repository URL."""

    code = 'invalid_github_url'
    default_message = (
        'Enter a valid public GitHub repository URL, for example '
        'https://github.com/owner/repo.'
    )


class RepositoryNotFoundError(GitHubImportError):
    """The repository does not exist or is not publicly visible."""

    code = 'repository_not_found'
    default_message = (
        'Repository not found. Check the URL, or make sure the repository '
        'is public.'
    )


class UnsupportedRepositoryError(GitHubImportError):
    """The repository exists but cannot be imported under current rules."""

    code = 'repository_not_supported'
    default_message = 'Only public GitHub repositories can be imported.'


class GitHubRateLimitError(GitHubImportError):
    """GitHub refused the request because of rate limiting."""

    code = 'github_rate_limited'
    default_message = (
        'GitHub is rate-limiting requests right now. Wait a few minutes '
        'and try again.'
    )


class GitHubAuthenticationError(GitHubImportError):
    """The configured server-side GitHub token was rejected."""

    code = 'github_authentication_failed'
    default_message = (
        'GitHub authentication failed for this server. Ask the site admin '
        'to check the GitHub token configuration.'
    )


class GitHubUnavailableError(GitHubImportError):
    """GitHub could not be reached or returned an unusable response."""

    code = 'github_unavailable'
    default_message = (
        'GitHub could not be reached or returned an unexpected response. '
        'Try again in a moment.'
    )


class UnexpectedRedirectError(GitHubUnavailableError):
    """GitHub returned a redirect outside the allowed hosts/schemes."""

    code = 'unexpected_redirect'
    default_message = (
        'GitHub returned an unexpected redirect. The import was cancelled '
        'for safety.'
    )


class ArchiveDownloadError(GitHubImportError):
    """The repository archive could not be downloaded or validated."""

    code = 'archive_download_failed'
    default_message = 'Could not download the repository archive from GitHub. Try again.'


class ArchiveTooLargeError(ArchiveDownloadError):
    """The archive exceeds the configured download size limit."""

    code = 'archive_too_large'
    default_message = 'That repository archive is too large to import.'


class DownloadInterruptedError(ArchiveDownloadError):
    """The download timed out, stalled, or ended before completion."""

    code = 'download_interrupted'
    default_message = 'The download from GitHub was interrupted. Try again.'


class BranchNotFoundError(GitHubImportError):
    """The requested branch does not exist in the repository."""

    code = 'branch_not_found'
    default_message = 'That branch could not be found in the repository.'


class RepositoryEmptyError(GitHubImportError):
    """The repository has no files/commits to import."""

    code = 'repository_empty'
    default_message = (
        'That repository appears to be empty, so there is nothing to analyze.'
    )


class ArchiveExtractionError(GitHubImportError):
    """An archive could not be read, is corrupt, or uses unsupported features."""

    code = 'archive_extraction_failed'
    default_message = (
        'That archive could not be read. It may be corrupt or use an '
        'unsupported format.'
    )


class ArchiveUnsafeError(ArchiveExtractionError):
    """An archive contains unsafe paths, links, duplicates, or file types."""

    code = 'archive_unsafe'
    default_message = (
        'That archive contains unsafe paths or file types and was rejected.'
    )


class ArchiveLimitError(ArchiveExtractionError):
    """An archive exceeds configured extraction safety limits."""

    code = 'archive_limit_exceeded'
    default_message = 'That archive exceeds safe extraction limits.'


class NoPythonFilesError(GitHubImportError):
    """The archive contained no extractable .py source files."""

    code = 'no_python_files'
    default_message = 'No Python (.py) files were found in that archive.'
