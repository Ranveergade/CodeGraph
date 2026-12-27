"""Phase 2 tests: secure GitHub archive downloading."""
import http.client
import io
import os
import shutil
import tempfile
import urllib.error
import urllib.request
from email.message import Message
from unittest import mock

from django.test import SimpleTestCase, override_settings

from analyzer.services.github_errors import (
    ArchiveDownloadError,
    ArchiveTooLargeError,
    BranchNotFoundError,
    DownloadInterruptedError,
    GitHubAuthenticationError,
    GitHubRateLimitError,
    GitHubUnavailableError,
    RepositoryEmptyError,
    UnexpectedRedirectError,
)
from analyzer.services.github_service import GitHubRepository, ValidatingRedirectHandler
from analyzer.services.repository_downloader import (
    DownloadedArchive,
    build_archive_url,
    build_download_opener,
    download_repository_archive,
)

VALID_ZIP = b'PK\x03\x04' + b'hello-zip-payload'
EMPTY_ZIP = b'PK\x05\x06' + b'\x00' * 18
CODELOAD_URL = (
    'https://codeload.github.com/octocat/Hello-World/legacy.zip/refs/heads/main'
)


class FakeStreamResponse:
    def __init__(
        self,
        chunks,
        *,
        headers=None,
        status=200,
        final_url=CODELOAD_URL,
    ):
        self.chunks = list(chunks)
        self.headers = headers if headers is not None else {
            'Content-Type': 'application/zip',
        }
        self.status = status
        self._final_url = final_url
        self.read_requests = []
        self.closed = False

    def read(self, amount=None):
        self.read_requests.append(amount)
        if not self.chunks:
            return b''
        item = self.chunks.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def geturl(self):
        return self._final_url

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.closed = True
        return False


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def open(self, request, timeout=None):
        self.calls.append((request, timeout))
        if self.error is not None:
            raise self.error
        return self.response


def header_items(request):
    return {key.lower(): value for key, value in request.header_items()}


def http_error(code, headers=None, body=b'{}'):
    message = Message()
    for key, value in (headers or {}).items():
        message[key] = value
    return urllib.error.HTTPError(
        'https://codeload.github.com/octocat/Hello-World/legacy.zip/refs/heads/main',
        code,
        'error',
        message,
        io.BytesIO(body),
    )


def make_repo(branch='main', default_branch='main', owner='octocat', repo='Hello-World'):
    return GitHubRepository(
        owner=owner,
        repo=repo,
        default_branch=default_branch,
        branch=branch,
    )


class DownloaderTestCase(SimpleTestCase):
    def setUp(self):
        self.workspace = tempfile.mkdtemp(prefix='cg_downloader_test_')
        self.addCleanup(shutil.rmtree, self.workspace, True)

    def assertWorkspaceEmpty(self):
        self.assertEqual(os.listdir(self.workspace), [])

    def download(self, repo=None, response=None, opener=None, **kwargs):
        repo = repo or make_repo()
        if opener is None:
            opener = FakeOpener(response=response)
        return download_repository_archive(repo, self.workspace, opener=opener, **kwargs)


class ArchiveUrlTests(SimpleTestCase):
    def test_default_branch_url(self):
        self.assertEqual(
            build_archive_url(make_repo()),
            'https://api.github.com/repos/octocat/Hello-World/zipball/main',
        )

    def test_slash_branch_url(self):
        repo = make_repo(branch='feature/foo', default_branch='main')
        self.assertEqual(
            build_archive_url(repo),
            'https://api.github.com/repos/octocat/Hello-World/zipball/feature/foo',
        )

    def test_versioned_slash_branch_url(self):
        repo = make_repo(branch='stable/5.2.x', default_branch='main')
        self.assertTrue(build_archive_url(repo).endswith('/zipball/stable/5.2.x'))


class DownloaderSuccessTests(DownloaderTestCase):
    def test_success_writes_archive_and_request_metadata(self):
        response = FakeStreamResponse(
            [VALID_ZIP],
            headers={
                'Content-Type': 'application/zip',
                'Content-Length': str(len(VALID_ZIP)),
            },
        )
        opener = FakeOpener(response=response)
        repo = make_repo()
        with override_settings(GITHUB_TOKEN='', GITHUB_IMPORT_DOWNLOAD_TIMEOUT=7):
            result = self.download(repo=repo, opener=opener)

        self.assertIsInstance(result, DownloadedArchive)
        self.assertEqual(result.size_bytes, len(VALID_ZIP))
        self.assertTrue(os.path.isfile(result.path))
        self.assertEqual(os.path.dirname(os.path.abspath(result.path)),
                         os.path.abspath(self.workspace))
        with open(result.path, 'rb') as handle:
            self.assertEqual(handle.read(), VALID_ZIP)
        self.assertEqual(len(os.listdir(self.workspace)), 1)

        self.assertEqual(len(opener.calls), 1)
        request, timeout = opener.calls[0]
        self.assertEqual(
            request.full_url,
            'https://api.github.com/repos/octocat/Hello-World/zipball/main',
        )
        self.assertEqual(request.get_method(), 'GET')
        self.assertEqual(timeout, 7)
        headers = header_items(request)
        self.assertEqual(headers['user-agent'], 'CodeGraph')
        self.assertEqual(headers['accept'], 'application/vnd.github+json')
        self.assertEqual(headers['x-github-api-version'], '2022-11-28')
        self.assertNotIn('authorization', headers)

    def test_streaming_supports_split_prefix_and_multiple_chunks(self):
        chunks = [b'PK\x03', b'\x04abc', b'def', b'ghi']
        response = FakeStreamResponse(chunks, headers={'Content-Type': 'application/zip'})
        result = self.download(response=response)
        expected = b'PK\x03\x04abcdefghi'
        self.assertEqual(result.size_bytes, len(expected))
        with open(result.path, 'rb') as handle:
            self.assertEqual(handle.read(), expected)
        self.assertEqual(len(response.read_requests), 5)  # 4 chunks + EOF

    def test_empty_zip_signature_is_accepted_by_downloader(self):
        response = FakeStreamResponse(
            [EMPTY_ZIP],
            headers={
                'Content-Type': 'application/zip',
                'Content-Length': str(len(EMPTY_ZIP)),
            },
        )
        result = self.download(response=response)
        self.assertEqual(result.size_bytes, len(EMPTY_ZIP))

    def test_explicit_timeout_overrides_settings(self):
        response = FakeStreamResponse([VALID_ZIP])
        opener = FakeOpener(response=response)
        self.download(opener=opener, timeout=3)
        self.assertEqual(opener.calls[0][1], 3)

    def test_configured_token_attached_to_initial_request_only(self):
        response = FakeStreamResponse([VALID_ZIP])
        opener = FakeOpener(response=response)
        with override_settings(GITHUB_TOKEN='ghp_download_secret'):
            result = self.download(opener=opener)
        self.assertEqual(result.size_bytes, len(VALID_ZIP))
        headers = header_items(opener.calls[0][0])
        self.assertEqual(headers['authorization'], 'Bearer ghp_download_secret')

    def test_explicit_token_overrides_settings(self):
        response = FakeStreamResponse([VALID_ZIP])
        opener = FakeOpener(response=response)
        with override_settings(GITHUB_TOKEN='settings-token'):
            self.download(opener=opener, token='explicit-token')
        headers = header_items(opener.calls[0][0])
        self.assertEqual(headers['authorization'], 'Bearer explicit-token')

    def test_allowed_content_types_and_missing_header(self):
        allowed_headers = [
            {'Content-Type': 'application/zip'},
            {'Content-Type': 'application/zip; charset=binary'},
            {'Content-Type': 'application/x-zip-compressed'},
            {'Content-Type': 'application/octet-stream'},
            {},
        ]
        for headers in allowed_headers:
            with self.subTest(headers=headers):
                # Clean workspace between subcases.
                for name in os.listdir(self.workspace):
                    os.unlink(os.path.join(self.workspace, name))
                response = FakeStreamResponse([VALID_ZIP], headers=headers)
                result = self.download(response=response)
                self.assertEqual(result.size_bytes, len(VALID_ZIP))

    def test_exact_size_limit_is_accepted(self):
        response = FakeStreamResponse([VALID_ZIP])
        result = self.download(response=response, max_bytes=len(VALID_ZIP))
        self.assertEqual(result.size_bytes, len(VALID_ZIP))

    def test_invalid_content_length_header_is_ignored(self):
        response = FakeStreamResponse(
            [VALID_ZIP],
            headers={'Content-Type': 'application/zip', 'Content-Length': 'not-a-number'},
        )
        result = self.download(response=response)
        self.assertEqual(result.size_bytes, len(VALID_ZIP))

    def test_final_url_without_geturl_is_tolerated_for_simple_fakes(self):
        response = FakeStreamResponse([VALID_ZIP], final_url=None)
        result = self.download(response=response)
        self.assertEqual(result.size_bytes, len(VALID_ZIP))


class DownloaderRejectionTests(DownloaderTestCase):
    def test_one_byte_over_limit_is_rejected(self):
        response = FakeStreamResponse([VALID_ZIP])
        with self.assertRaises(ArchiveTooLargeError) as ctx:
            self.download(response=response, max_bytes=len(VALID_ZIP) - 1)
        self.assertEqual(ctx.exception.code, 'archive_too_large')
        self.assertWorkspaceEmpty()

    def test_content_length_over_limit_rejected_before_reading_or_writing(self):
        response = FakeStreamResponse(
            [VALID_ZIP],
            headers={
                'Content-Type': 'application/zip',
                'Content-Length': str(len(VALID_ZIP)),
            },
        )
        with self.assertRaises(ArchiveTooLargeError) as ctx:
            self.download(response=response, max_bytes=10)
        self.assertIn('10 bytes', ctx.exception.user_message)
        self.assertEqual(response.read_requests, [])
        self.assertWorkspaceEmpty()

    def test_streaming_limit_rejects_when_content_length_missing(self):
        chunks = [b'PK\x03\x04' + b'a' * 40, b'b' * 50]
        response = FakeStreamResponse(chunks, headers={'Content-Type': 'application/zip'})
        with self.assertRaises(ArchiveTooLargeError):
            self.download(response=response, max_bytes=80)
        self.assertEqual(len(response.read_requests), 2)
        self.assertWorkspaceEmpty()

    def test_disallowed_content_type_rejected_before_reading(self):
        response = FakeStreamResponse(
            [VALID_ZIP],
            headers={'Content-Type': 'text/html; charset=utf-8'},
        )
        with self.assertRaises(ArchiveDownloadError) as ctx:
            self.download(response=response)
        self.assertEqual(ctx.exception.code, 'archive_download_failed')
        self.assertEqual(response.read_requests, [])
        self.assertWorkspaceEmpty()

    def test_unexpected_status_rejected(self):
        response = FakeStreamResponse([VALID_ZIP], status=206)
        with self.assertRaises(ArchiveDownloadError):
            self.download(response=response)
        self.assertEqual(response.read_requests, [])
        self.assertWorkspaceEmpty()

    def test_final_url_outside_allowlist_rejected(self):
        targets = [
            'https://evil.com/archive.zip',
            'https://codeload.github.com.evil.com/archive.zip',
            'https://codeload.github.com:8443/archive.zip',
            'http://codeload.github.com/archive.zip',
            'https://user:pass@codeload.github.com/archive.zip',
        ]
        for final_url in targets:
            with self.subTest(final_url=final_url):
                response = FakeStreamResponse([VALID_ZIP], final_url=final_url)
                with self.assertRaises(UnexpectedRedirectError):
                    self.download(response=response)
                self.assertEqual(response.read_requests, [])
                self.assertWorkspaceEmpty()

    def test_empty_download_is_rejected(self):
        for chunks in ([], [b'']):
            with self.subTest(chunks=chunks):
                response = FakeStreamResponse(chunks)
                with self.assertRaises(ArchiveDownloadError) as ctx:
                    self.download(response=response)
                self.assertEqual(ctx.exception.code, 'archive_download_failed')
                self.assertWorkspaceEmpty()

    def test_non_zip_content_rejected(self):
        response = FakeStreamResponse([b'<html>not a zip</html>'])
        with self.assertRaises(ArchiveDownloadError) as ctx:
            self.download(response=response)
        self.assertIn('valid zip', ctx.exception.user_message)
        self.assertWorkspaceEmpty()

    def test_non_bytes_chunk_is_rejected(self):
        response = FakeStreamResponse(['not-bytes'])
        with self.assertRaises(ArchiveDownloadError):
            self.download(response=response)
        self.assertWorkspaceEmpty()

    def test_incomplete_content_length_is_rejected_and_cleaned_up(self):
        response = FakeStreamResponse(
            [VALID_ZIP],
            headers={
                'Content-Type': 'application/zip',
                'Content-Length': str(len(VALID_ZIP) + 10),
            },
        )
        with self.assertRaises(DownloadInterruptedError) as ctx:
            self.download(response=response)
        self.assertIn('ended before', ctx.exception.user_message)
        self.assertWorkspaceEmpty()

    def test_declared_length_smaller_than_actual_is_rejected(self):
        response = FakeStreamResponse(
            [VALID_ZIP],
            headers={
                'Content-Type': 'application/zip',
                'Content-Length': str(len(VALID_ZIP) - 1),
            },
        )
        with self.assertRaises(DownloadInterruptedError):
            self.download(response=response)
        self.assertWorkspaceEmpty()

    def test_missing_workspace_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            download_repository_archive(
                make_repo(),
                os.path.join(self.workspace, 'does-not-exist'),
                opener=FakeOpener(response=FakeStreamResponse([VALID_ZIP])),
            )


class DownloaderHttpErrorTests(DownloaderTestCase):
    def test_404_on_default_branch_maps_to_empty_repository(self):
        opener = FakeOpener(error=http_error(404))
        with self.assertRaises(RepositoryEmptyError) as ctx:
            self.download(opener=opener)
        self.assertEqual(ctx.exception.code, 'repository_empty')
        self.assertWorkspaceEmpty()

    def test_404_on_requested_branch_maps_to_branch_not_found(self):
        repo = make_repo(branch='feature/missing', default_branch='main')
        opener = FakeOpener(error=http_error(404))
        with self.assertRaises(BranchNotFoundError) as ctx:
            self.download(repo=repo, opener=opener)
        self.assertEqual(ctx.exception.code, 'branch_not_found')
        self.assertIn('feature/missing', ctx.exception.user_message)
        self.assertIn('octocat/Hello-World', ctx.exception.user_message)
        self.assertWorkspaceEmpty()

    def test_409_maps_to_empty_repository(self):
        repo = make_repo(branch='feature/foo', default_branch='main')
        opener = FakeOpener(error=http_error(409))
        with self.assertRaises(RepositoryEmptyError):
            self.download(repo=repo, opener=opener)
        self.assertWorkspaceEmpty()

    def test_status_mapping_and_token_not_leaked(self):
        cases = [
            (401, {}, GitHubAuthenticationError),
            (429, {}, GitHubRateLimitError),
            (403, {'X-RateLimit-Remaining': '0'}, GitHubRateLimitError),
            (403, {'Retry-After': '60'}, GitHubRateLimitError),
            (403, {}, GitHubRateLimitError),
            (500, {}, GitHubUnavailableError),
            (502, {}, GitHubUnavailableError),
            (503, {}, GitHubUnavailableError),
        ]
        for status, headers, expected in cases:
            with self.subTest(status=status, headers=headers):
                opener = FakeOpener(error=http_error(status, headers))
                with override_settings(GITHUB_TOKEN='ghp_secret_download'):
                    with self.assertRaises(expected) as ctx:
                        self.download(opener=opener)
                self.assertNotIn('ghp_secret_download', str(ctx.exception))
                self.assertWorkspaceEmpty()


class DownloaderNetworkTests(DownloaderTestCase):
    def test_open_timeouts_and_network_errors(self):
        cases = [
            (TimeoutError('timed out'), True),
            (urllib.error.URLError(TimeoutError('timed out')), True),
            (urllib.error.URLError('dns failure'), False),
            (OSError('reset'), False),
            (http.client.IncompleteRead(b''), False),
        ]
        for error, expect_timeout_text in cases:
            with self.subTest(error=repr(error)):
                with self.assertRaises(DownloadInterruptedError) as ctx:
                    self.download(opener=FakeOpener(error=error))
                self.assertEqual(ctx.exception.code, 'download_interrupted')
                if expect_timeout_text:
                    self.assertIn('timed out', ctx.exception.user_message)
                self.assertWorkspaceEmpty()

    def test_read_error_midstream_removes_partial_file(self):
        errors = [
            TimeoutError('read timed out'),
            OSError('connection reset'),
            http.client.IncompleteRead(b'partial'),
        ]
        for error in errors:
            with self.subTest(error=type(error).__name__):
                response = FakeStreamResponse([b'PK\x03\x04partial', error])
                with self.assertRaises(DownloadInterruptedError) as ctx:
                    self.download(response=response)
                if isinstance(error, TimeoutError):
                    self.assertIn('timed out', ctx.exception.user_message)
                self.assertWorkspaceEmpty()

    def test_zero_total_deadline_rejects_before_reading(self):
        response = FakeStreamResponse([VALID_ZIP])
        with override_settings(GITHUB_IMPORT_MAX_DOWNLOAD_SECONDS=0):
            with self.assertRaises(DownloadInterruptedError) as ctx:
                self.download(response=response)
        self.assertIn('took too long', ctx.exception.user_message)
        self.assertEqual(response.read_requests, [])
        self.assertWorkspaceEmpty()

    def test_deadline_checked_between_chunks(self):
        response = FakeStreamResponse([b'PK\x03\x04first', b'second'])
        # monotonic calls: start deadline, first loop check, second loop check
        with mock.patch(
            'analyzer.services.repository_downloader.time.monotonic',
            side_effect=[0.0, 1.0, 10.0],
        ):
            with self.assertRaises(DownloadInterruptedError):
                self.download(response=response, max_seconds=5)
        self.assertEqual(len(response.read_requests), 1)
        self.assertWorkspaceEmpty()


class DownloaderPolicyTests(SimpleTestCase):
    def test_download_opener_uses_settings_allowlist_and_redirect_limit(self):
        with override_settings(
            GITHUB_IMPORT_ALLOWED_HOSTS=('api.github.com', 'codeload.github.com'),
            GITHUB_IMPORT_MAX_REDIRECTS=3,
        ):
            opener = build_download_opener()
        handlers = [h for h in opener.handlers if isinstance(h, ValidatingRedirectHandler)]
        self.assertEqual(len(handlers), 1)
        self.assertEqual(
            handlers[0].allowed_hosts,
            frozenset({'api.github.com', 'codeload.github.com'}),
        )
        self.assertEqual(handlers[0].max_redirections, 3)

    def test_redirect_to_codeload_is_allowed_and_strips_authorization(self):
        handler = ValidatingRedirectHandler(
            {'api.github.com', 'codeload.github.com'},
            max_redirects=5,
        )
        request = urllib.request.Request(
            'https://api.github.com/repos/octocat/Hello-World/zipball/main',
            headers={
                'Authorization': 'Bearer top-secret',
                'Accept': 'application/vnd.github+json',
            },
        )
        new = handler.redirect_request(
            request,
            None,
            302,
            'Found',
            {},
            'https://codeload.github.com/octocat/Hello-World/legacy.zip/refs/heads/main',
        )
        self.assertIsNotNone(new)
        headers = header_items(new)
        self.assertNotIn('authorization', headers)
        self.assertEqual(headers['accept'], 'application/vnd.github+json')

    def test_redirect_to_non_allowlisted_host_is_rejected(self):
        handler = ValidatingRedirectHandler(
            {'api.github.com', 'codeload.github.com'},
            max_redirects=5,
        )
        request = urllib.request.Request(
            'https://api.github.com/repos/octocat/Hello-World/zipball/main'
        )
        for target in ('https://evil.com/archive.zip', 'http://codeload.github.com/x'):
            with self.subTest(target=target):
                with self.assertRaises(UnexpectedRedirectError):
                    handler.redirect_request(request, None, 302, 'Found', {}, target)
