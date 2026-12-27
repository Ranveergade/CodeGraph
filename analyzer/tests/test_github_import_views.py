"""Phase 4 tests: GitHub import view, URL routing, error handling."""
import io
import os
import shutil
import tempfile
import zipfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse

from analyzer.models import Scan
from analyzer.services.github_errors import (
    InvalidGitHubURLError,
    RepositoryNotFoundError,
)
from analyzer.services.github_import import GitHubImportResult
from analyzer.services.github_service import GitHubRepository
from analyzer.services.repository_downloader import DownloadedArchive

TEST_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {
        'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'
    },
}

GENERIC_ERROR = (
    'Something went wrong while importing that GitHub repository. Try again.'
)


def make_zip(pairs):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in pairs:
            zf.writestr(name, data)
    return buffer.getvalue()


@override_settings(STORAGES=TEST_STORAGES)
class GitHubImportViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='github-user', password='secret'
        )
        self.client.force_login(self.user)
        self.url = reverse('analyzer:github_import')
        self.index_url = reverse('analyzer:index')
        self.analysis_url = reverse('analyzer:analysis')

    def message_texts(self, response):
        return [str(message) for message in get_messages(response.wsgi_request)]

    def sample_scan_result(self):
        return {
            'nodes': [{'id': 'app.py::run', 'label': 'run'}],
            'edges': [],
            'stats': {
                'total_files': 1,
                'total_nodes': 1,
                'total_edges': 0,
                'dead_code_count': 0,
                'cycle_count': 0,
            },
        }

    def sample_import_result(self, branch='main'):
        repo = GitHubRepository(
            owner='octocat',
            repo='Hello-World',
            default_branch='main',
            branch=branch,
        )
        return GitHubImportResult(
            repository=repo,
            scan_result=self.sample_scan_result(),
        )

    def test_url_reverses_to_expected_path(self):
        self.assertEqual(self.url, '/analyzer/import/github/')

    def test_login_required(self):
        self.client.logout()
        with mock.patch(
            'analyzer.views.import_github_repository'
        ) as import_mock:
            response = self.client.post(
                self.url,
                {'github_url': 'https://github.com/octocat/Hello-World'},
            )
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)
        import_mock.assert_not_called()
        self.assertEqual(Scan.objects.count(), 0)

    def test_get_redirects_to_analysis_without_import(self):
        with mock.patch(
            'analyzer.views.import_github_repository'
        ) as import_mock:
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self.analysis_url)
        import_mock.assert_not_called()
        self.assertEqual(Scan.objects.count(), 0)

    def test_success_creates_scan_and_redirects_to_graph(self):
        imported = self.sample_import_result(branch='feature/demo')
        with mock.patch(
            'analyzer.views.import_github_repository',
            return_value=imported,
        ) as import_mock:
            response = self.client.post(
                self.url,
                {
                    'github_url': (
                        'https://github.com/octocat/Hello-World/tree/feature/demo'
                    )
                },
                follow=False,
            )

        import_mock.assert_called_once_with(
            'https://github.com/octocat/Hello-World/tree/feature/demo'
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Scan.objects.count(), 1)
        scan = Scan.objects.get()
        self.assertEqual(scan.user, self.user)
        self.assertEqual(scan.name, 'octocat/Hello-World')
        self.assertEqual(
            scan.source_label,
            'github.com/octocat/Hello-World@feature/demo',
        )
        stats = imported.scan_result['stats']
        self.assertEqual(scan.total_files, stats['total_files'])
        self.assertEqual(scan.total_nodes, stats['total_nodes'])
        self.assertEqual(scan.total_edges, stats['total_edges'])
        self.assertEqual(scan.dead_code_count, stats['dead_code_count'])
        self.assertEqual(scan.cycle_count, stats['cycle_count'])
        self.assertEqual(scan.result_json, imported.scan_result)
        self.assertEqual(
            response.url,
            reverse('analyzer:graph_detail', args=[scan.pk]),
        )

    def test_missing_url_shows_invalid_url_message(self):
        response = self.client.post(self.url, {}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Scan.objects.count(), 0)
        self.assertIn(
            'Enter a valid public GitHub repository URL, for example '
            'https://github.com/owner/repo.',
            self.message_texts(response),
        )
        self.assertNotIn('Traceback', response.content.decode('utf-8'))

    def test_invalid_url_shows_safe_message_without_traceback(self):
        response = self.client.post(
            self.url,
            {'github_url': 'http://example.com/owner/repo'},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Scan.objects.count(), 0)
        self.assertIn(
            'Only HTTPS GitHub repository URLs are supported, for example '
            'https://github.com/owner/repo.',
            self.message_texts(response),
        )
        self.assertNotIn('Traceback', response.content.decode('utf-8'))

    def test_expected_github_error_shows_safe_message(self):
        with mock.patch(
            'analyzer.views.import_github_repository',
            side_effect=RepositoryNotFoundError(),
        ), mock.patch(
            'analyzer.views.logger.exception'
        ) as logger_mock:
            response = self.client.post(
                self.url,
                {'github_url': 'https://github.com/octocat/missing'},
                follow=True,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Scan.objects.count(), 0)
        self.assertIn(
            'Repository not found. Check the URL, or make sure the repository '
            'is public.',
            self.message_texts(response),
        )
        self.assertNotIn('Traceback', response.content.decode('utf-8'))
        logger_mock.assert_not_called()

    def test_unexpected_error_logged_and_generic_message_shown(self):
        with mock.patch(
            'analyzer.views.import_github_repository',
            side_effect=RuntimeError('super secret stack detail'),
        ), mock.patch(
            'analyzer.views.logger.exception'
        ) as logger_mock:
            response = self.client.post(
                self.url,
                {'github_url': 'https://github.com/octocat/Hello-World'},
                follow=True,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Scan.objects.count(), 0)
        self.assertIn(GENERIC_ERROR, self.message_texts(response))
        content = response.content.decode('utf-8')
        self.assertNotIn('super secret stack detail', content)
        self.assertNotIn('Traceback', content)
        logger_mock.assert_called_once()

    def test_full_view_flow_with_mocked_github_io_and_real_scanner(self):
        control_root = tempfile.mkdtemp(prefix='cg_gh_view_control_')
        self.addCleanup(shutil.rmtree, control_root, True)
        marker = os.path.join(control_root, 'executed.txt')
        source = (
            'from pathlib import Path\n'
            f'Path({marker!r}).write_text("executed")\n'
            '\n'
            'def greet():\n'
            '    return "hi"\n'
        ).encode('utf-8')
        zip_bytes = make_zip([
            ('repo-main/app.py', source),
            ('repo-main/README.md', b'ignored'),
        ])
        repo = GitHubRepository(
            owner='octocat',
            repo='Hello-World',
            default_branch='main',
            branch='main',
        )

        def fake_download(repository, workspace_dir):
            self.assertEqual(repository, repo)
            archive_path = os.path.join(workspace_dir, 'archive.zip')
            with open(archive_path, 'wb') as handle:
                handle.write(zip_bytes)
            return DownloadedArchive(path=archive_path, size_bytes=len(zip_bytes))

        real_mkdtemp = tempfile.mkdtemp

        def fake_mkdtemp(*args, **kwargs):
            kwargs.pop('dir', None)
            return real_mkdtemp(*args, dir=control_root, **kwargs)

        with mock.patch(
            'analyzer.services.github_import.get_repository_metadata',
            return_value=repo,
        ), mock.patch(
            'analyzer.services.github_import.download_repository_archive',
            side_effect=fake_download,
        ), mock.patch(
            'analyzer.services.github_import.tempfile.mkdtemp',
            side_effect=fake_mkdtemp,
        ):
            response = self.client.post(
                self.url,
                {'github_url': 'https://github.com/octocat/Hello-World'},
                follow=False,
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Scan.objects.count(), 1)
        scan = Scan.objects.get()
        self.assertEqual(scan.user, self.user)
        self.assertEqual(scan.name, 'octocat/Hello-World')
        self.assertEqual(scan.source_label, 'github.com/octocat/Hello-World@main')
        self.assertGreaterEqual(scan.total_files, 1)
        self.assertIn('nodes', scan.result_json)
        self.assertIn('edges', scan.result_json)
        self.assertIn('stats', scan.result_json)
        self.assertEqual(
            response.url,
            reverse('analyzer:graph_detail', args=[scan.pk]),
        )
        # Repository code was parsed by the AST scanner, never executed.
        self.assertFalse(os.path.exists(marker))
        # The orchestrator removed its workspace after the import.
        self.assertEqual(os.listdir(control_root), [])
