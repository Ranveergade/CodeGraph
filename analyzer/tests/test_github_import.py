"""Phase 4 tests: GitHub import orchestration and workspace ownership."""
import dataclasses
import io
import os
import shutil
import tempfile
import zipfile
from unittest import mock

from django.test import SimpleTestCase

from analyzer.services import github_import
from analyzer.services.github_errors import (
    ArchiveExtractionError,
    ArchiveTooLargeError,
    InvalidGitHubURLError,
    NoPythonFilesError,
    RepositoryNotFoundError,
)
from analyzer.services.github_import import (
    GitHubImportResult,
    import_github_repository,
)
from analyzer.services.github_service import GitHubRepoRef, GitHubRepository
from analyzer.services.repository_downloader import DownloadedArchive


def make_zip(pairs):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in pairs:
            zf.writestr(name, data)
    return buffer.getvalue()


class GitHubImportOrchestratorTests(SimpleTestCase):
    def setUp(self):
        self.control = tempfile.mkdtemp(prefix='cg_gh_import_test_')
        self.addCleanup(shutil.rmtree, self.control, True)
        real_mkdtemp = tempfile.mkdtemp
        self.created_workspaces = []

        def fake_mkdtemp(*args, **kwargs):
            kwargs.pop('dir', None)
            path = real_mkdtemp(*args, dir=self.control, **kwargs)
            self.created_workspaces.append(path)
            return path

        patcher = mock.patch(
            'analyzer.services.github_import.tempfile.mkdtemp',
            side_effect=fake_mkdtemp,
        )
        self.mock_mkdtemp = patcher.start()
        self.addCleanup(patcher.stop)

    def assertWorkspaceClean(self, workspace):
        self.assertTrue(workspace)
        self.assertFalse(os.path.exists(workspace))
        self.assertEqual(os.listdir(self.control), [])

    def test_success_orchestrates_pipeline_and_cleans_workspace(self):
        zip_bytes = make_zip([
            ('repo-main/app.py', b'def hello():\n    return 1\n'),
            ('repo-main/README.md', b'ignored'),
        ])
        expected_repo = GitHubRepository(
            owner='octocat',
            repo='Hello-World',
            default_branch='main',
            branch='feature/demo',
        )
        fake_scan_result = {
            'nodes': [{'id': 'app.py', 'label': 'app.py'}],
            'edges': [],
            'stats': {
                'total_files': 1,
                'total_nodes': 1,
                'total_edges': 0,
                'dead_code_count': 0,
                'cycle_count': 0,
            },
        }
        captured = {}

        def fake_metadata(ref):
            captured['ref'] = ref
            return expected_repo

        def fake_download(repository, workspace_dir):
            self.assertEqual(repository, expected_repo)
            captured['download_dir'] = workspace_dir
            self.assertTrue(os.path.isdir(workspace_dir))
            self.assertEqual(os.listdir(workspace_dir), [])
            archive_path = os.path.join(workspace_dir, 'archive.zip')
            with open(archive_path, 'wb') as handle:
                handle.write(zip_bytes)
            return DownloadedArchive(
                path=archive_path, size_bytes=len(zip_bytes)
            )

        def fake_scan(root_path):
            captured['root'] = root_path
            captured['files'] = sorted(os.listdir(root_path))
            with open(os.path.join(root_path, 'app.py'), 'rb') as handle:
                captured['app_source'] = handle.read()
            return fake_scan_result

        with mock.patch(
            'analyzer.services.github_import.get_repository_metadata',
            side_effect=fake_metadata,
        ) as metadata_mock, mock.patch(
            'analyzer.services.github_import.download_repository_archive',
            side_effect=fake_download,
        ) as download_mock, mock.patch(
            'analyzer.services.github_import.scan_project',
            side_effect=fake_scan,
        ) as scan_mock:
            result = import_github_repository(
                'https://github.com/octocat/Hello-World/tree/feature/demo'
            )

        self.assertEqual(
            captured['ref'],
            GitHubRepoRef(
                owner='octocat',
                repo='Hello-World',
                requested_branch='feature/demo',
            ),
        )
        metadata_mock.assert_called_once_with(captured['ref'])
        self.assertEqual(download_mock.call_count, 1)
        self.assertEqual(
            os.path.basename(captured['download_dir']), 'download'
        )
        expected_root = os.path.join(
            os.path.realpath(
                os.path.join(captured['download_dir'], '..', 'extracted')
            ),
            'repo-main',
        )
        self.assertEqual(
            os.path.normcase(captured['root']),
            os.path.normcase(expected_root),
        )
        self.assertEqual(captured['files'], ['app.py'])
        self.assertEqual(
            captured['app_source'], b'def hello():\n    return 1\n'
        )
        scan_mock.assert_called_once_with(captured['root'])

        self.assertIsInstance(result, GitHubImportResult)
        self.assertEqual(result.repository, expected_repo)
        self.assertEqual(result.scan_name, 'octocat/Hello-World')
        self.assertEqual(
            result.source_label,
            'github.com/octocat/Hello-World@feature/demo',
        )
        self.assertEqual(result.scan_result, fake_scan_result)

        workspace = os.path.dirname(captured['download_dir'])
        self.assertWorkspaceClean(workspace)

    def test_success_flat_archive_root_and_default_branch(self):
        zip_bytes = make_zip([('app.py', b'x = 1\n')])
        repo = GitHubRepository(
            owner='octocat', repo='Hello-World', default_branch='main', branch='main'
        )
        captured_root = {}

        def fake_download(repository, workspace_dir):
            archive_path = os.path.join(workspace_dir, 'archive.zip')
            with open(archive_path, 'wb') as handle:
                handle.write(zip_bytes)
            return DownloadedArchive(path=archive_path, size_bytes=len(zip_bytes))

        def fake_scan(root_path):
            captured_root['path'] = root_path
            return {
                'nodes': [],
                'edges': [],
                'stats': {
                    'total_files': 1,
                    'total_nodes': 0,
                    'total_edges': 0,
                    'dead_code_count': 0,
                    'cycle_count': 0,
                },
            }

        with mock.patch(
            'analyzer.services.github_import.get_repository_metadata',
            return_value=repo,
        ), mock.patch(
            'analyzer.services.github_import.download_repository_archive',
            side_effect=fake_download,
        ), mock.patch(
            'analyzer.services.github_import.scan_project',
            side_effect=fake_scan,
        ):
            result = import_github_repository(
                'https://github.com/octocat/Hello-World'
            )

        self.assertEqual(
            os.path.basename(captured_root['path']), 'extracted'
        )
        self.assertEqual(result.source_label, 'github.com/octocat/Hello-World@main')
        self.assertEqual(len(self.created_workspaces), 1)
        self.assertWorkspaceClean(self.created_workspaces[0])

    def test_invalid_url_fails_before_metadata_or_workspace(self):
        with mock.patch(
            'analyzer.services.github_import.get_repository_metadata'
        ) as metadata_mock:
            with self.assertRaises(InvalidGitHubURLError) as ctx:
                import_github_repository(
                    'http://github.com/octocat/Hello-World'
                )
        self.assertEqual(ctx.exception.code, 'invalid_github_url')
        metadata_mock.assert_not_called()
        self.mock_mkdtemp.assert_not_called()
        self.assertEqual(os.listdir(self.control), [])

    def test_metadata_failure_creates_no_workspace(self):
        with mock.patch(
            'analyzer.services.github_import.get_repository_metadata',
            side_effect=RepositoryNotFoundError(),
        ), mock.patch(
            'analyzer.services.github_import.download_repository_archive'
        ) as download_mock, mock.patch(
            'analyzer.services.github_import.scan_project'
        ) as scan_mock:
            with self.assertRaises(RepositoryNotFoundError) as ctx:
                import_github_repository(
                    'https://github.com/octocat/missing-repo'
                )
        self.assertEqual(ctx.exception.code, 'repository_not_found')
        self.mock_mkdtemp.assert_not_called()
        download_mock.assert_not_called()
        scan_mock.assert_not_called()
        self.assertEqual(os.listdir(self.control), [])

    def test_download_failure_cleans_workspace(self):
        repo = GitHubRepository(
            owner='octocat', repo='Hello-World', default_branch='main', branch='main'
        )
        captured = {}

        def failing_download(repository, workspace_dir):
            captured['workspace'] = workspace_dir
            self.assertTrue(os.path.isdir(workspace_dir))
            self.assertEqual(os.listdir(workspace_dir), [])
            raise ArchiveTooLargeError('archive too large')

        with mock.patch(
            'analyzer.services.github_import.get_repository_metadata',
            return_value=repo,
        ), mock.patch(
            'analyzer.services.github_import.download_repository_archive',
            side_effect=failing_download,
        ), mock.patch(
            'analyzer.services.github_import.scan_project'
        ) as scan_mock:
            with self.assertRaises(ArchiveTooLargeError):
                import_github_repository(
                    'https://github.com/octocat/Hello-World'
                )

        scan_mock.assert_not_called()
        self.assertWorkspaceClean(
            os.path.dirname(captured['workspace'])
        )

    def test_extraction_failure_cleans_workspace(self):
        repo = GitHubRepository(
            owner='octocat', repo='Hello-World', default_branch='main', branch='main'
        )
        captured = {}

        def fake_download(repository, workspace_dir):
            captured['workspace'] = workspace_dir
            archive_path = os.path.join(workspace_dir, 'archive.zip')
            with open(archive_path, 'wb') as handle:
                handle.write(b'not a zip archive')
            return DownloadedArchive(path=archive_path, size_bytes=16)

        with mock.patch(
            'analyzer.services.github_import.get_repository_metadata',
            return_value=repo,
        ), mock.patch(
            'analyzer.services.github_import.download_repository_archive',
            side_effect=fake_download,
        ), mock.patch(
            'analyzer.services.github_import.scan_project'
        ) as scan_mock:
            with self.assertRaises(ArchiveExtractionError):
                import_github_repository(
                    'https://github.com/octocat/Hello-World'
                )

        scan_mock.assert_not_called()
        self.assertWorkspaceClean(
            os.path.dirname(captured['workspace'])
        )

    def test_no_python_archive_failure_cleans_workspace(self):
        repo = GitHubRepository(
            owner='octocat', repo='Hello-World', default_branch='main', branch='main'
        )
        zip_bytes = make_zip([('README.md', b'no python here')])
        captured = {}

        def fake_download(repository, workspace_dir):
            captured['workspace'] = workspace_dir
            archive_path = os.path.join(workspace_dir, 'archive.zip')
            with open(archive_path, 'wb') as handle:
                handle.write(zip_bytes)
            return DownloadedArchive(path=archive_path, size_bytes=len(zip_bytes))

        with mock.patch(
            'analyzer.services.github_import.get_repository_metadata',
            return_value=repo,
        ), mock.patch(
            'analyzer.services.github_import.download_repository_archive',
            side_effect=fake_download,
        ), mock.patch(
            'analyzer.services.github_import.scan_project'
        ) as scan_mock:
            with self.assertRaises(NoPythonFilesError) as ctx:
                import_github_repository(
                    'https://github.com/octocat/Hello-World'
                )

        self.assertEqual(ctx.exception.code, 'no_python_files')
        scan_mock.assert_not_called()
        self.assertWorkspaceClean(
            os.path.dirname(captured['workspace'])
        )

    def test_scanner_unexpected_failure_cleans_workspace_and_propagates(self):
        repo = GitHubRepository(
            owner='octocat', repo='Hello-World', default_branch='main', branch='main'
        )
        zip_bytes = make_zip([('repo-main/app.py', b'x = 1\n')])
        captured = {}

        def fake_download(repository, workspace_dir):
            captured['workspace'] = workspace_dir
            archive_path = os.path.join(workspace_dir, 'archive.zip')
            with open(archive_path, 'wb') as handle:
                handle.write(zip_bytes)
            return DownloadedArchive(path=archive_path, size_bytes=len(zip_bytes))

        with mock.patch(
            'analyzer.services.github_import.get_repository_metadata',
            return_value=repo,
        ), mock.patch(
            'analyzer.services.github_import.download_repository_archive',
            side_effect=fake_download,
        ), mock.patch(
            'analyzer.services.github_import.scan_project',
            side_effect=RuntimeError('scanner exploded'),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                import_github_repository(
                    'https://github.com/octocat/Hello-World'
                )

        self.assertEqual(str(ctx.exception), 'scanner exploded')
        self.assertWorkspaceClean(
            os.path.dirname(captured['workspace'])
        )

    def test_cleanup_failure_is_logged_and_does_not_mask_result(self):
        workspace = os.path.join(self.control, 'leftover')
        os.makedirs(workspace)
        with mock.patch(
            'analyzer.services.github_import.shutil.rmtree',
            side_effect=OSError('busy'),
        ), mock.patch(
            'analyzer.services.github_import.logger.warning'
        ) as warning:
            github_import._remove_workspace(workspace)
        warning.assert_called_once()
        self.assertTrue(os.path.isdir(workspace))

    def test_missing_workspace_cleanup_is_silent(self):
        missing = os.path.join(self.control, 'does-not-exist')
        with mock.patch(
            'analyzer.services.github_import.logger.warning'
        ) as warning:
            github_import._remove_workspace(missing)
        warning.assert_not_called()

    def test_result_is_frozen_and_label_is_bounded(self):
        repo = GitHubRepository(
            owner='a' * 39,
            repo='b' * 100,
            default_branch='main',
            branch='c' * 255,
        )
        result = GitHubImportResult(repository=repo, scan_result={})
        self.assertEqual(result.scan_name, repo.full_name)
        self.assertLessEqual(len(result.source_label), 255)
        self.assertTrue(result.source_label.startswith('github.com/'))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            result.scan_result = {}
