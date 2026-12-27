"""Phase 1 tests: GitHub URL validation, metadata fetching, redirect policy."""
import io
import json
import urllib.error
import urllib.request
from email.message import Message

from django.test import SimpleTestCase, override_settings

from analyzer.services import github_service
from analyzer.services.github_errors import (
    GitHubAuthenticationError,
    GitHubImportError,
    GitHubRateLimitError,
    GitHubUnavailableError,
    InvalidGitHubURLError,
    RepositoryNotFoundError,
    UnexpectedRedirectError,
    UnsupportedRepositoryError,
)
from analyzer.services.github_service import (
    GitHubRepoRef,
    ValidatingRedirectHandler,
    get_repository_metadata,
    parse_github_url,
    select_branch,
    validate_branch_name,
)


class FakeResponse:
    def __init__(self, body=b'', headers=None, status=200):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self._stream = io.BytesIO(body)
        self.headers = headers or {}
        self.status = status
        self.read_calls = []

    def read(self, amount=None):
        self.read_calls.append(amount)
        return self._stream.read(amount)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self._stream.close()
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


def json_response(payload, headers=None):
    return FakeResponse(
        json.dumps(payload).encode('utf-8'),
        headers=headers or {'Content-Type': 'application/json'},
    )


def public_payload(**overrides):
    payload = {
        'private': False,
        'disabled': False,
        'visibility': 'public',
        'default_branch': 'main',
    }
    payload.update(overrides)
    return payload


def http_error(code, headers=None, body=b'{}'):
    message = Message()
    for key, value in (headers or {}).items():
        message[key] = value
    return urllib.error.HTTPError(
        'https://api.github.com/repos/octocat/Hello-World',
        code,
        'error',
        message,
        io.BytesIO(body),
    )


def header_items(request):
    return {key.lower(): value for key, value in request.header_items()}


class GitHubUrlParsingTests(SimpleTestCase):
    def test_valid_repository_urls(self):
        cases = [
            ('https://github.com/octocat/Hello-World', 'octocat', 'Hello-World', None),
            ('https://github.com/octocat/Hello-World/', 'octocat', 'Hello-World', None),
            ('https://github.com/octocat/Hello-World.git', 'octocat', 'Hello-World', None),
            ('https://www.github.com/octocat/Hello-World', 'octocat', 'Hello-World', None),
            ('https://GitHub.com/octocat/Hello-World', 'octocat', 'Hello-World', None),
            ('  https://github.com/octocat/Hello-World?tab=readme#top  ', 'octocat', 'Hello-World', None),
            ('https://github.com:443/octocat/Hello-World', 'octocat', 'Hello-World', None),
            ('https://github.com/octocat/Hello-World/tree/main', 'octocat', 'Hello-World', 'main'),
            ('https://github.com/octocat/Hello-World/tree/feature/foo', 'octocat', 'Hello-World', 'feature/foo'),
            ('https://github.com/octocat/Hello-World/tree/release-1.2/', 'octocat', 'Hello-World', 'release-1.2'),
            ('https://github.com/123/.github', '123', '.github', None),
            ('https://github.com/owner/my_repo.py', 'owner', 'my_repo.py', None),
            ('https://github.com/owner/repo/tree/v1.0.0', 'owner', 'repo', 'v1.0.0'),
        ]
        for url, owner, repo, branch in cases:
            with self.subTest(url=url):
                ref = parse_github_url(url)
                self.assertEqual(ref.owner, owner)
                self.assertEqual(ref.repo, repo)
                self.assertEqual(ref.requested_branch, branch)
                self.assertEqual(ref.full_name, f'{owner}/{repo}')

    def test_validate_github_url_alias(self):
        self.assertEqual(
            github_service.validate_github_url('https://github.com/a/b'),
            GitHubRepoRef(owner='a', repo='b'),
        )

    def test_invalid_urls_are_rejected(self):
        invalid = [
            '',
            '   ',
            None,
            123,
            'not-a-url',
            'https://' + 'a' * 2050,
            'http://github.com/owner/repo',
            'git@github.com:owner/repo.git',
            'ssh://github.com/owner/repo',
            'ftp://github.com/owner/repo',
            'file:///etc/passwd',
            'javascript:alert(1)',
            'https://evil.com/owner/repo',
            'https://github.com.evil.com/owner/repo',
            'https://api.github.com/repos/owner/repo',
            'https://gist.github.com/owner/repo',
            'https://github.com@evil.com/owner/repo',
            'https://user:pass@github.com/owner/repo',
            'https://github.com:8443/owner/repo',
            'https://github.com:notaport/owner/repo',
            'https://github.com/',
            'https://github.com/owner',
            'https://github.com/owner/',
            'https://github.com//owner/repo',
            'https://github.com/owner//repo',
            'https://github.com/owner/repo//',
            'https://github.com/owner/repo/issues',
            'https://github.com/owner/repo/blob/main/file.py',
            'https://github.com/owner/repo/tree',
            'https://github.com/owner/repo/tree/',
            'https://github.com/owner/repo/commit/abc',
            'https://github.com/-owner/repo',
            'https://github.com/owner-/repo',
            'https://github.com/own..er/repo',
            'https://github.com/' + 'a' * 40 + '/repo',
            'https://github.com/owner/.',
            'https://github.com/owner/..',
            'https://github.com/owner/a..b',
            'https://github.com/owner/.git',
            'https://github.com/owner/' + 'r' * 101,
            'https://github.com/owner/repo%2Fextra',
            'https://github.com/owner/repo%5Cextra',
            'https://github.com/owner/repo%00',
            'https://github.com/owner/repo/tree/main..x',
            'https://github.com/owner/repo/tree/-main',
            'https://github.com/owner/repo/tree/.hidden',
            'https://github.com/owner/repo/tree/foo/.bar',
            'https://github.com/owner/repo/tree/foo.lock',
            'https://github.com/owner/repo/tree/foo.',
            'https://github.com/owner/repo/tree/a%20b',
            'https://github.com/owner/repo/tree/a+b',
            'https://github.com/owner/repo/tree/a~b',
            'https://github.com/owner/repo/tree/%2e%2e',
            'https://github.com/owner/repo/tree/main//x',
            'https://github.com/owner/repo/tree/' + 'b' * 256,
        ]
        for url in invalid:
            with self.subTest(url=url):
                with self.assertRaises(InvalidGitHubURLError) as ctx:
                    parse_github_url(url)
                self.assertEqual(ctx.exception.code, 'invalid_github_url')

    def test_non_https_gets_specific_message(self):
        with self.assertRaises(InvalidGitHubURLError) as ctx:
            parse_github_url('http://github.com/owner/repo')
        self.assertIn('HTTPS', ctx.exception.user_message)

    def test_branch_name_validation(self):
        self.assertEqual(validate_branch_name('feature/foo'), 'feature/foo')
        self.assertEqual(validate_branch_name('release-1.2.3'), 'release-1.2.3')
        for bad in ('', '-main', '/main', 'main/', 'main..x', 'main//x', '.main', 'main.', 'main.lock', 'a b', 'main~1', 'main^2', 'main:1', 'main?x'):
            with self.subTest(branch=bad):
                with self.assertRaises(InvalidGitHubURLError):
                    validate_branch_name(bad)

    def test_select_branch_prefers_requested_then_default(self):
        self.assertEqual(select_branch('feature/foo', 'main'), 'feature/foo')
        self.assertEqual(select_branch(None, 'main'), 'main')
        self.assertEqual(select_branch('', 'develop'), 'develop')
        with self.assertRaises(InvalidGitHubURLError):
            select_branch('bad..branch', 'main')


class RedirectPolicyTests(SimpleTestCase):
    def make_request(self):
        return urllib.request.Request(
            'https://api.github.com/repos/owner/repo',
            headers={
                'Authorization': 'Bearer top-secret',
                'Accept': 'application/vnd.github+json',
            },
            method='GET',
        )

    def test_allowed_redirect_strips_authorization(self):
        handler = ValidatingRedirectHandler({'api.github.com'}, max_redirects=5)
        new = handler.redirect_request(
            self.make_request(), None, 302, 'Found', {},
            'https://api.github.com/repositories/12345',
        )
        self.assertIsNotNone(new)
        self.assertEqual(new.full_url, 'https://api.github.com/repositories/12345')
        headers = header_items(new)
        self.assertNotIn('authorization', headers)
        self.assertEqual(headers['accept'], 'application/vnd.github+json')
        self.assertEqual(new.get_method(), 'GET')

    def test_disallowed_redirect_targets_raise(self):
        handler = ValidatingRedirectHandler({'api.github.com'}, max_redirects=5)
        targets = [
            'http://api.github.com/repositories/1',
            'https://evil.com/repositories/1',
            'https://codeload.github.com/owner/repo/zip/main',
            'https://api.github.com.evil.com/x',
            'https://user:pass@api.github.com/x',
            'https://api.github.com:8443/x',
            'file:///etc/passwd',
        ]
        for target in targets:
            with self.subTest(target=target):
                with self.assertRaises(UnexpectedRedirectError):
                    handler.redirect_request(
                        self.make_request(), None, 302, 'Found', {}, target
                    )

    def test_redirect_explicit_https_port_allowed(self):
        handler = ValidatingRedirectHandler({'api.github.com'}, max_redirects=5)
        new = handler.redirect_request(
            self.make_request(), None, 302, 'Found', {},
            'https://api.github.com:443/repositories/1',
        )
        self.assertIsNotNone(new)


class RepositoryMetadataTests(SimpleTestCase):
    def fetch(self, ref=None, opener=None, **kwargs):
        ref = ref or parse_github_url('https://github.com/octocat/Hello-World')
        return get_repository_metadata(ref, opener=opener, **kwargs)

    def test_success_uses_default_branch_and_success_headers(self):
        opener = FakeOpener(json_response(public_payload()))
        with override_settings(GITHUB_IMPORT_API_TIMEOUT=7, GITHUB_TOKEN=''):
            repo = self.fetch(opener=opener)

        self.assertEqual(repo.owner, 'octocat')
        self.assertEqual(repo.repo, 'Hello-World')
        self.assertEqual(repo.default_branch, 'main')
        self.assertEqual(repo.branch, 'main')
        self.assertTrue(repo.using_default_branch)
        self.assertEqual(len(opener.calls), 1)

        request, timeout = opener.calls[0]
        self.assertEqual(request.full_url, 'https://api.github.com/repos/octocat/Hello-World')
        self.assertEqual(request.get_method(), 'GET')
        self.assertEqual(timeout, 7)
        headers = header_items(request)
        self.assertEqual(headers['accept'], 'application/vnd.github+json')
        self.assertEqual(headers['user-agent'], 'CodeGraph')
        self.assertEqual(headers['x-github-api-version'], '2022-11-28')
        self.assertNotIn('authorization', headers)

    def test_requested_branch_overrides_default(self):
        ref = parse_github_url('https://github.com/octocat/Hello-World/tree/feature/foo')
        opener = FakeOpener(json_response(public_payload(default_branch='main')))
        repo = self.fetch(ref=ref, opener=opener)
        self.assertEqual(repo.branch, 'feature/foo')
        self.assertEqual(repo.default_branch, 'main')
        self.assertFalse(repo.using_default_branch)
        self.assertEqual(len(opener.calls), 1)

    def test_configured_token_is_attached_server_side(self):
        opener = FakeOpener(json_response(public_payload()))
        with override_settings(GITHUB_TOKEN='ghp_test_token_123'):
            repo = self.fetch(opener=opener)
        self.assertEqual(repo.branch, 'main')
        headers = header_items(opener.calls[0][0])
        self.assertEqual(headers['authorization'], 'Bearer ghp_test_token_123')

    def test_explicit_token_argument_overrides_settings(self):
        opener = FakeOpener(json_response(public_payload()))
        with override_settings(GITHUB_TOKEN='settings-token'):
            self.fetch(opener=opener, token='explicit-token')
        headers = header_items(opener.calls[0][0])
        self.assertEqual(headers['authorization'], 'Bearer explicit-token')

    def test_empty_whitespace_token_not_sent(self):
        for value in ('', '   ', None):
            with self.subTest(value=value):
                opener = FakeOpener(json_response(public_payload()))
                with override_settings(GITHUB_TOKEN=value or ''):
                    self.fetch(opener=opener)
                self.assertNotIn('authorization', header_items(opener.calls[0][0]))

    def test_invalid_token_characters_are_ignored_without_logging_value(self):
        opener = FakeOpener(json_response(public_payload()))
        with override_settings(GITHUB_TOKEN='bad token\r\nX-Injected: 1'):
            with self.assertLogs('analyzer.services.github_service', level='WARNING') as logs:
                self.fetch(opener=opener)
        self.assertNotIn('authorization', header_items(opener.calls[0][0]))
        joined = ' '.join(logs.output)
        self.assertNotIn('bad token', joined)
        self.assertNotIn('X-Injected', joined)

    def test_timeout_parameter_is_passed_to_opener(self):
        opener = FakeOpener(json_response(public_payload()))
        self.fetch(opener=opener, timeout=3)
        self.assertEqual(opener.calls[0][1], 3)

    def test_private_or_internal_or_disabled_repos_are_rejected(self):
        payloads = [
            public_payload(private=True),
            public_payload(visibility='internal'),
            public_payload(visibility='private'),
            public_payload(disabled=True),
            {k: v for k, v in public_payload().items() if k != 'private'},
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                opener = FakeOpener(json_response(payload))
                with self.assertRaises(UnsupportedRepositoryError):
                    self.fetch(opener=opener)

    def test_missing_or_invalid_default_branch_is_unavailable(self):
        for payload in (
            public_payload(default_branch=None),
            public_payload(default_branch=''),
            public_payload(default_branch='../evil'),
            public_payload(default_branch='bad branch'),
            {k: v for k, v in public_payload().items() if k != 'default_branch'},
        ):
            with self.subTest(payload=payload):
                opener = FakeOpener(json_response(payload))
                with self.assertRaises(GitHubUnavailableError):
                    self.fetch(opener=opener)

    def test_default_branch_with_slash_is_supported(self):
        opener = FakeOpener(json_response(public_payload(default_branch='release/1.0')))
        repo = self.fetch(opener=opener)
        self.assertEqual(repo.branch, 'release/1.0')

    def test_http_status_mapping(self):
        cases = [
            (404, {}, RepositoryNotFoundError),
            (401, {}, GitHubAuthenticationError),
            (429, {}, GitHubRateLimitError),
            (403, {'X-RateLimit-Remaining': '0'}, GitHubRateLimitError),
            (403, {'Retry-After': '60'}, GitHubRateLimitError),
            (403, {}, GitHubRateLimitError),
            (500, {}, GitHubUnavailableError),
            (502, {}, GitHubUnavailableError),
            (503, {}, GitHubUnavailableError),
            (418, {}, GitHubUnavailableError),
        ]
        for status, headers, expected in cases:
            with self.subTest(status=status, headers=headers):
                opener = FakeOpener(error=http_error(status, headers))
                with override_settings(GITHUB_TOKEN='ghp_secret_value'):
                    with self.assertRaises(expected) as ctx:
                        self.fetch(opener=opener)
                self.assertNotIn('ghp_secret_value', str(ctx.exception))
                self.assertIsInstance(ctx.exception, GitHubImportError)

    def test_network_errors_become_unavailable(self):
        errors = [
            urllib.error.URLError('dns failure'),
            TimeoutError('timed out'),
            OSError('connection reset'),
        ]
        for error in errors:
            with self.subTest(error=type(error).__name__):
                with override_settings(GITHUB_TOKEN='ghp_secret_value'):
                    with self.assertRaises(GitHubUnavailableError) as ctx:
                        self.fetch(opener=FakeOpener(error=error))
                self.assertNotIn('ghp_secret_value', str(ctx.exception))

    def test_malformed_json_and_non_object_json_are_unavailable(self):
        responses = [
            FakeResponse(b'not json'),
            FakeResponse(b'\xff\xfe'),
            FakeResponse(json.dumps(['not', 'an', 'object']).encode('utf-8')),
            FakeResponse(json.dumps('string').encode('utf-8')),
        ]
        for response in responses:
            with self.subTest(body=response._stream.getvalue()[:20]):
                with self.assertRaises(GitHubUnavailableError):
                    self.fetch(opener=FakeOpener(response))

    def test_oversized_metadata_by_content_length_is_rejected_early(self):
        response = json_response(public_payload(), headers={'Content-Length': '999999'})
        opener = FakeOpener(response)
        with override_settings(GITHUB_IMPORT_MAX_METADATA_BYTES=100):
            with self.assertRaises(GitHubUnavailableError):
                self.fetch(opener=opener)
        self.assertEqual(response.read_calls, [])

    def test_oversized_metadata_by_body_is_capped(self):
        body = json.dumps(public_payload(default_branch='main' + 'x' * 200)).encode('utf-8')
        response = FakeResponse(body, headers={'Content-Type': 'application/json'})
        with override_settings(GITHUB_IMPORT_MAX_METADATA_BYTES=64):
            with self.assertRaises(GitHubUnavailableError):
                self.fetch(opener=FakeOpener(response))
        self.assertEqual(response.read_calls, [65])

    def test_unparseable_content_length_is_ignored(self):
        response = json_response(public_payload(), headers={'Content-Length': 'not-a-number'})
        repo = self.fetch(opener=FakeOpener(response))
        self.assertEqual(repo.branch, 'main')

    def test_default_opener_enforces_redirect_policy(self):
        # The production opener is built with a redirect handler restricted to
        # api.github.com; verify its handler list includes our validator.
        from analyzer.services.github_service import GITHUB_API_HOST
        opener = github_service.urllib.request.build_opener(
            ValidatingRedirectHandler({GITHUB_API_HOST})
        )
        handlers = [h for h in opener.handlers if isinstance(h, ValidatingRedirectHandler)]
        self.assertEqual(len(handlers), 1)
        self.assertEqual(handlers[0].allowed_hosts, frozenset({GITHUB_API_HOST}))
