"""Production hardening tests: security headers, rate limits, auth, SEO,
health, error pages, pagination, upload streaming limits and timeouts."""
import io
import json
import zipfile
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse

from analyzer.models import Scan
from analyzer.services import archive_handler
from analyzer.services.github_errors import ArchiveLimitError
from codegraph.logging import JsonFormatter

TEST_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {
        'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'
    },
}

PROD_ENV = {
    'DEBUG': False,
    'ALLOWED_HOSTS': ['testserver', 'example.com'],
    'SECURE_SSL_REDIRECT': False,
}


def make_zip(pairs):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in pairs:
            zf.writestr(name, data)
    return buffer.getvalue()


class CacheIsolationMixin:
    def setUp(self):
        super().setUp()
        cache.clear()

    def tearDown(self):
        cache.clear()
        super().tearDown()


class SecurityHeaderAndSeoTests(CacheIsolationMixin, TestCase):
    def test_landing_has_csp_nonce_meta_canonical_og_jsonld(self):
        response = self.client.get(reverse('landing'))
        self.assertEqual(response.status_code, 200)
        csp = response['Content-Security-Policy']
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src-attr 'none'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)
        nonce = response.wsgi_request.csp_nonce
        self.assertIn(f"'nonce-{nonce}'", csp)
        self.assertContains(response, f'nonce="{nonce}"')
        self.assertContains(response, 'rel="canonical"')
        self.assertContains(response, 'property="og:title"')
        self.assertContains(response, 'name="twitter:card"')
        self.assertContains(response, 'application/ld+json')
        self.assertContains(response, 'name="robots" content="index, follow"')
        self.assertContains(response, '<html lang="en">')
        self.assertContains(response, 'rel="icon"')
        self.assertIn('X-Content-Type-Options', response)
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(response['X-Frame-Options'], 'DENY')
        self.assertEqual(response['Referrer-Policy'], 'strict-origin-when-cross-origin')
        self.assertIn('Permissions-Policy', response)
        self.assertIn('X-Request-ID', response)

    def test_private_and_auth_pages_are_noindex_and_no_store(self):
        user = get_user_model().objects.create_user(
            username='seo-user', password='Str0ng-Passw0rd!2026'
        )
        for url in ('/login/', '/register/'):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'content="noindex, nofollow"')
                self.assertEqual(response['Cache-Control'], 'private, no-store')

        self.client.force_login(user)
        for url in (reverse('analyzer:index'), reverse('analyzer:history')):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'content="noindex, nofollow"')
            self.assertEqual(response['Cache-Control'], 'private, no-store')

    def test_json_ld_is_valid_and_robots_sitemap_only_public_root(self):
        response = self.client.get(reverse('landing'))
        start = response.content.index(b'application/ld+json')
        payload_start = response.content.index(b'>', start) + 1
        payload_end = response.content.index(b'</script>', payload_start)
        data = json.loads(response.content[payload_start:payload_end].decode())
        self.assertEqual(data['@context'], 'https://schema.org')
        self.assertEqual(data['@type'], 'WebApplication')

        robots = self.client.get('/robots.txt')
        self.assertEqual(robots.status_code, 200)
        body = robots.content.decode()
        self.assertIn('Disallow: /analyzer/', body)
        self.assertIn('Disallow: /login/', body)
        self.assertIn('Sitemap:', body)

        sitemap = self.client.get('/sitemap.xml')
        self.assertEqual(sitemap.status_code, 200)
        xml = sitemap.content.decode()
        self.assertIn('<loc>http://localhost:8000/</loc>', xml)
        self.assertNotIn('/analyzer/', xml)
        self.assertNotIn('/login/', xml)
        self.assertNotIn('/graph/', xml)

    def test_templates_contain_no_inline_event_handlers(self):
        user = get_user_model().objects.create_user(
            username='csp-user', password='Str0ng-Passw0rd!2026'
        )
        scan = Scan.objects.create(
            user=user,
            name='Graph',
            source_label='manual',
            result_json={'nodes': [], 'edges': [], 'stats': {}},
        )
        self.client.force_login(user)
        for url in (
            reverse('landing'),
            reverse('analyzer:index'),
            reverse('analyzer:analysis'),
            reverse('analyzer:history'),
            reverse('analyzer:graph_detail', args=[scan.pk]),
        ):
            body = self.client.get(url).content.decode()
            self.assertNotIn('onsubmit=', body)
            self.assertNotIn('onerror=', body)
            self.assertNotIn('onclick=', body)


class AuthHardeningTests(CacheIsolationMixin, TestCase):
    @override_settings(
        RATE_LIMIT_ENABLED=True,
        RATE_LIMIT_RULES={
            'login': {'limit': 2, 'window': 60},
            'register': {'limit': 2, 'window': 60},
        },
    )
    def test_login_rate_limit_returns_429_with_retry_after(self):
        for _ in range(2):
            response = self.client.post(
                reverse('accounts:login'),
                {'username': 'rate-user', 'password': 'wrong'},
            )
            self.assertEqual(response.status_code, 302)
        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'rate-user', 'password': 'wrong'},
        )
        self.assertEqual(response.status_code, 429)
        self.assertIn('Retry-After', response)
        self.assertContains(response, 'Too many requests', status_code=429)

    @override_settings(
        RATE_LIMIT_ENABLED=True,
        RATE_LIMIT_RULES={'register': {'limit': 1, 'window': 60}},
    )
    def test_register_rate_limit_returns_429(self):
        payload = {
            'username': 'rate-register-1',
            'email': 'rate1@example.com',
            'password': 'Str0ng-Passw0rd!2026',
            'confirm_password': 'Str0ng-Passw0rd!2026',
        }
        first = self.client.post(reverse('accounts:register'), payload)
        self.assertEqual(first.status_code, 302)
        payload['username'] = 'rate-register-2'
        payload['email'] = 'rate2@example.com'
        second = self.client.post(reverse('accounts:register'), payload)
        self.assertEqual(second.status_code, 429)
        self.assertIn('Retry-After', second)

    def test_weak_password_and_invalid_inputs_are_rejected(self):
        cases = [
            (
                {
                    'username': 'weak-user',
                    'email': 'weak@example.com',
                    'password': 'secret',
                    'confirm_password': 'secret',
                },
                'too short',
            ),
            (
                {
                    'username': 'bad username!',
                    'email': 'bad@example.com',
                    'password': 'Str0ng-Passw0rd!2026',
                    'confirm_password': 'Str0ng-Passw0rd!2026',
                },
                'valid username',
            ),
            (
                {
                    'username': 'bad-email',
                    'email': 'not-an-email',
                    'password': 'Str0ng-Passw0rd!2026',
                    'confirm_password': 'Str0ng-Passw0rd!2026',
                },
                'valid email',
            ),
        ]
        for payload, expected in cases:
            with self.subTest(expected=expected):
                response = self.client.post(
                    reverse('accounts:register'), payload, follow=True
                )
                self.assertContains(response, expected)
        self.assertEqual(get_user_model().objects.count(), 0)

    def test_login_only_redirects_to_safe_next_url(self):
        user = get_user_model().objects.create_user(
            username='next-user', password='Str0ng-Passw0rd!2026'
        )
        response = self.client.post(
            reverse('accounts:login'),
            {
                'username': 'next-user',
                'password': 'Str0ng-Passw0rd!2026',
                'next': 'https://evil.example/phish',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('analyzer:index'))

        self.client.logout()
        response = self.client.post(
            reverse('accounts:login'),
            {
                'username': 'next-user',
                'password': 'Str0ng-Passw0rd!2026',
                'next': reverse('analyzer:history'),
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('analyzer:history'))

    def test_argon2_hasher_is_configured_first_and_pbkdf2_still_verified(self):
        self.assertEqual(
            settings.PASSWORD_HASHERS[0],
            'django.contrib.auth.hashers.Argon2PasswordHasher',
        )
        user = get_user_model().objects.create_user(
            username='legacy-user', password='Str0ng-Passw0rd!2026'
        )
        # Existing PBKDF2 hashes must continue to authenticate.
        from django.contrib.auth.hashers import PBKDF2PasswordHasher

        user.password = PBKDF2PasswordHasher().encode(
            'Str0ng-Passw0rd!2026', 'fixed-salt-value'
        )
        user.save(update_fields=['password'])
        self.assertTrue(user.check_password('Str0ng-Passw0rd!2026'))
        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'legacy-user', 'password': 'Str0ng-Passw0rd!2026'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn('_auth_user_id', self.client.session)


class OwnershipAndHealthTests(CacheIsolationMixin, TestCase):
    def setUp(self):
        super().setUp()
        User = get_user_model()
        self.owner = User.objects.create_user(
            username='owner', password='Str0ng-Passw0rd!2026'
        )
        self.other = User.objects.create_user(
            username='other', password='Str0ng-Passw0rd!2026'
        )
        self.scan = Scan.objects.create(
            user=self.owner,
            name='Private scan',
            source_label='private.zip',
            total_files=1,
            total_nodes=1,
            total_edges=0,
            result_json={
                'nodes': [{'id': 'n1', 'label': 'n1'}],
                'edges': [],
                'stats': {},
            },
        )

    def test_cross_user_graph_and_delete_are_404(self):
        self.client.force_login(self.other)
        graph = self.client.get(
            reverse('analyzer:graph_detail', args=[self.scan.pk])
        )
        self.assertEqual(graph.status_code, 404)
        delete = self.client.post(
            reverse('analyzer:delete_scan', args=[self.scan.pk])
        )
        self.assertEqual(delete.status_code, 404)
        self.assertTrue(Scan.objects.filter(pk=self.scan.pk).exists())

    def test_owner_graph_works_and_is_no_store(self):
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse('analyzer:graph_detail', args=[self.scan.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'private, no-store')
        self.assertContains(response, 'id="graph-data"')
        self.assertContains(response, 'nonce=')

    def test_health_reports_database_ok_and_error(self):
        response = self.client.get('/health/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {'status': 'ok', 'database': 'ok'}
        )
        self.assertEqual(response['Cache-Control'], 'no-store')

        with mock.patch(
            'codegraph.views.connection.cursor',
            side_effect=RuntimeError('db down'),
        ):
            failed = self.client.get('/health/')
        self.assertEqual(failed.status_code, 503)
        self.assertEqual(
            failed.json(), {'status': 'error', 'database': 'unavailable'}
        )
        self.assertNotIn('db down', failed.content.decode())


class ErrorPageTests(CacheIsolationMixin, TestCase):
    @override_settings(DEBUG=False, ALLOWED_HOSTS=['testserver'])
    def test_404_and_500_are_custom_and_safe(self):
        response = self.client.get('/this-page-does-not-exist/')
        self.assertEqual(response.status_code, 404)
        body = response.content.decode()
        self.assertIn('Page not found', body)
        self.assertNotIn('Traceback', body)
        self.assertNotIn('DEBUG', body)

        from codegraph import views as codegraph_views

        request = RequestFactory().get('/')
        response = codegraph_views.handler403(request)
        self.assertEqual(response.status_code, 403)
        self.assertIn('Access denied', response.content.decode())
        response = codegraph_views.handler400(request)
        self.assertEqual(response.status_code, 400)
        self.assertIn('Bad request', response.content.decode())
        response = codegraph_views.handler500(request)
        self.assertEqual(response.status_code, 500)
        body = response.content.decode()
        self.assertIn('Something went wrong', body)
        self.assertNotIn('Traceback', body)


class PerformanceAndUploadTests(CacheIsolationMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user(
            username='perf-user', password='Str0ng-Passw0rd!2026'
        )
        self.client.force_login(self.user)

    def test_index_aggregates_stats_and_limits_recent_scans(self):
        for i in range(12):
            Scan.objects.create(
                user=self.user,
                name=f'Scan {i}',
                source_label='src',
                total_files=2,
                total_nodes=3,
                total_edges=4,
                dead_code_count=1,
                cycle_count=1,
            )
        response = self.client.get(reverse('analyzer:index'))
        self.assertEqual(response.status_code, 200)
        stats = response.context['stats']
        self.assertEqual(stats['total_projects'], 12)
        self.assertEqual(stats['total_files'], 24)
        self.assertEqual(stats['total_nodes'], 36)
        self.assertEqual(len(response.context['recent_scans']), 8)

    def test_history_is_paginated(self):
        for i in range(25):
            Scan.objects.create(
                user=self.user,
                name=f'Paged {i}',
                source_label='src',
            )
        first = self.client.get(reverse('analyzer:history'))
        self.assertEqual(first.status_code, 200)
        self.assertEqual(len(list(first.context['recent_scans'])), 20)
        self.assertTrue(first.context['is_paginated'])
        self.assertContains(first, 'Page 1 of 2')

        second = self.client.get(reverse('analyzer:history'), {'page': '2'})
        self.assertEqual(second.status_code, 200)
        self.assertEqual(len(list(second.context['recent_scans'])), 5)
        self.assertContains(second, 'Page 2 of 2')

    def test_upload_streaming_byte_cap_rejects_over_limit(self):
        # Declared size is small; the actual stream exceeds the limit.
        data = make_zip([('app.py', b'x = 1\n')])
        uploaded = SimpleUploadedFile(
            'underreported.zip', data, content_type='application/zip'
        )
        uploaded.size = 1
        with override_settings(UPLOAD_MAX_ARCHIVE_BYTES=10), mock.patch(
            'analyzer.views.extract_archive'
        ) as extract_mock:
            response = self.client.post(
                reverse('analyzer:analyze'),
                {'source': 'upload', 'project_zip': uploaded},
                follow=True,
            )
        self.assertEqual(response.status_code, 200)
        extract_mock.assert_not_called()
        self.assertEqual(Scan.objects.count(), 0)
        self.assertIn(
            'That zip file is too large to upload. The maximum size is 10 bytes.',
            [str(message) for message in get_messages(response.wsgi_request)],
        )

    def test_long_upload_filename_is_truncated_before_saving(self):
        data = make_zip([('app.py', b'x = 1\n')])
        long_name = 'a' * 300 + '.zip'
        uploaded = SimpleUploadedFile(
            long_name, data, content_type='application/zip'
        )
        response = self.client.post(
            reverse('analyzer:analyze'),
            {'source': 'upload', 'project_zip': uploaded},
        )
        self.assertEqual(response.status_code, 302)
        scan = Scan.objects.get()
        self.assertLessEqual(len(scan.name), 255)
        self.assertLessEqual(len(scan.source_label), 255)


class TimeoutTests(CacheIsolationMixin, TestCase):
    def test_archive_extraction_deadline_raises_limit_error(self):
        import tempfile
        import os
        import shutil

        tmp = tempfile.mkdtemp(prefix='cg_timeout_')
        self.addCleanup(shutil.rmtree, tmp, True)
        zip_path = os.path.join(tmp, 'archive.zip')
        dest = os.path.join(tmp, 'extracted')
        os.makedirs(dest)
        with open(zip_path, 'wb') as handle:
            handle.write(make_zip([('app.py', b'x = 1\n')]))
        with override_settings(GITHUB_IMPORT_MAX_EXTRACTION_SECONDS=1), mock.patch(
            'analyzer.services.archive_handler.time.monotonic',
            side_effect=[0.0, 10.0, 10.0, 10.0, 10.0],
        ):
            with self.assertRaises(ArchiveLimitError):
                archive_handler.extract_archive(zip_path, dest)

    def test_scanner_timeout_returns_useful_message(self):
        user = get_user_model().objects.create_user(
            username='timeout-user', password='Str0ng-Passw0rd!2026'
        )
        self.client.force_login(user)
        data = make_zip([('app.py', b'x = 1\n')])
        uploaded = SimpleUploadedFile(
            'timeout.zip', data, content_type='application/zip'
        )
        from analyzer.services.code_scanner import ScanTimeoutError

        with mock.patch(
            'analyzer.views.scan_project', side_effect=ScanTimeoutError()
        ):
            response = self.client.post(
                reverse('analyzer:analyze'),
                {'source': 'upload', 'project_zip': uploaded},
                follow=True,
            )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'took too long to analyze')
        self.assertEqual(Scan.objects.count(), 0)


class LoggingTests(TestCase):
    def test_json_formatter_includes_structured_fields(self):
        import logging

        record = logging.LogRecord(
            'codegraph.test', logging.INFO, __file__, 1, 'hello', (), None
        )
        record.request_id = 'req-1'
        record.status_code = 200
        payload = json.loads(JsonFormatter().format(record))
        self.assertEqual(payload['severity'], 'INFO')
        self.assertEqual(payload['request_id'], 'req-1')
        self.assertEqual(payload['status_code'], 200)
        self.assertIn('timestamp', payload)
