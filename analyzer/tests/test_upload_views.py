"""Phase 3 tests: hardened ZIP upload flow (and sample regression)."""
import contextlib
import io
import os
import shutil
import tempfile
import zipfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from analyzer.models import Scan
from analyzer.services import archive_handler

TEST_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {
        'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'
    },
}


def make_zip(pairs):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in pairs:
            zf.writestr(name, data)
    return buffer.getvalue()


@override_settings(STORAGES=TEST_STORAGES)
class UploadViewTestCase(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='uploader', password='secret'
        )
        self.client.force_login(self.user)
        self.url = reverse('analyzer:analyze')
        self.index_url = reverse('analyzer:index')

    def upload(self, data, name='project.zip', follow=True):
        uploaded = SimpleUploadedFile(
            name, data, content_type='application/zip'
        )
        return self.client.post(
            self.url,
            {'source': 'upload', 'project_zip': uploaded},
            follow=follow,
        )

    def message_texts(self, response):
        return [str(message) for message in get_messages(response.wsgi_request)]

    @contextlib.contextmanager
    def controlled_temp_dirs(self):
        control_root = tempfile.mkdtemp(prefix='cg_view_control_')
        self.addCleanup(shutil.rmtree, control_root, True)
        work_parent = os.path.join(control_root, 'work')
        os.makedirs(work_parent)
        real_mkdtemp = tempfile.mkdtemp

        def fake_mkdtemp(*args, **kwargs):
            kwargs.pop('dir', None)
            return real_mkdtemp(*args, dir=work_parent, **kwargs)

        with mock.patch(
            'analyzer.views.tempfile.mkdtemp', side_effect=fake_mkdtemp
        ) as patched:
            yield control_root, work_parent, patched


class UploadAuthenticationAndSampleTests(UploadViewTestCase):
    def test_upload_requires_login(self):
        self.client.logout()
        uploaded = SimpleUploadedFile(
            'project.zip',
            make_zip([('app.py', b'x = 1\n')]),
            content_type='application/zip',
        )
        response = self.client.post(
            self.url,
            {'source': 'upload', 'project_zip': uploaded},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)
        self.assertEqual(Scan.objects.count(), 0)

    def test_sample_project_still_works(self):
        response = self.client.post(self.url, {'source': 'sample'})
        self.assertEqual(response.status_code, 302)
        scan = Scan.objects.get()
        self.assertEqual(scan.user, self.user)
        self.assertEqual(scan.name, 'Sample Django Project')
        self.assertEqual(scan.source_label, 'sample_project')
        self.assertEqual(
            response.url,
            reverse('analyzer:graph_detail', args=[scan.pk]),
        )


class UploadSuccessTests(UploadViewTestCase):
    def test_valid_zip_upload_creates_scan_and_redirects_to_graph(self):
        data = make_zip([
            ('wrapper/__init__.py', b''),
            ('wrapper/app.py', b'def run():\n    return 1\n'),
            ('wrapper/README.md', b'ignored'),
        ])

        response = self.upload(data, name='my_project.zip', follow=False)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Scan.objects.count(), 1)
        scan = Scan.objects.get()
        self.assertEqual(scan.user, self.user)
        self.assertEqual(scan.name, 'my_project')
        self.assertEqual(scan.source_label, 'my_project.zip')
        self.assertEqual(
            response.url,
            reverse('analyzer:graph_detail', args=[scan.pk]),
        )
        self.assertGreaterEqual(scan.total_files, 1)

    def test_upload_uses_fixed_temp_archive_filename(self):
        data = make_zip([('app.py', b'value = 1\n')])
        with mock.patch(
            'analyzer.views.extract_archive',
            wraps=archive_handler.extract_archive,
        ) as spy:
            response = self.upload(data)

        self.assertEqual(response.status_code, 200)
        spy.assert_called_once()
        zip_path = spy.call_args.args[0]
        self.assertEqual(os.path.basename(zip_path), 'upload.zip')
        self.assertEqual(os.path.basename(spy.call_args.args[1]), 'extracted')
        self.assertEqual(Scan.objects.count(), 1)

    def test_traversal_like_upload_filename_does_not_escape_temp_workspace(self):
        data = make_zip([('app.py', b'value = 1\n')])
        with self.controlled_temp_dirs() as (root, work_parent, _patched):
            response = self.upload(data, name='../../outside.zip')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Scan.objects.count(), 1)
        self.assertEqual(os.listdir(root), ['work'])
        self.assertEqual(os.listdir(work_parent), [])

    def test_temp_workspace_cleaned_after_successful_upload(self):
        data = make_zip([('app.py', b'value = 1\n')])
        with self.controlled_temp_dirs() as (root, work_parent, patched):
            response = self.upload(data)

        self.assertEqual(response.status_code, 200)
        patched.assert_called_once()
        self.assertEqual(Scan.objects.count(), 1)
        self.assertEqual(os.listdir(work_parent), [])
        self.assertEqual(os.listdir(root), ['work'])


class UploadRejectionTests(UploadViewTestCase):
    def test_missing_file_returns_safe_error(self):
        response = self.client.post(
            self.url, {'source': 'upload'}, follow=True
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            'Please choose a .zip file to upload.',
            self.message_texts(response),
        )
        self.assertEqual(Scan.objects.count(), 0)

    def test_non_zip_extension_rejected(self):
        uploaded = SimpleUploadedFile(
            'project.txt', b'not zip', content_type='text/plain'
        )
        response = self.client.post(
            self.url,
            {'source': 'upload', 'project_zip': uploaded},
            follow=True,
        )
        self.assertIn(
            'Only .zip files are supported.',
            self.message_texts(response),
        )
        self.assertEqual(Scan.objects.count(), 0)

    @override_settings(UPLOAD_MAX_ARCHIVE_BYTES=10)
    def test_oversized_upload_rejected_before_extraction(self):
        data = make_zip([('app.py', b'value = 1\n')])
        self.assertGreater(len(data), 10)
        with mock.patch('analyzer.views.extract_archive') as extract_mock:
            response = self.upload(data)

        self.assertEqual(response.status_code, 200)
        extract_mock.assert_not_called()
        self.assertIn(
            'That zip file is too large to upload. The maximum size is 10 bytes.',
            self.message_texts(response),
        )
        self.assertEqual(Scan.objects.count(), 0)

    def test_malicious_zip_slip_rejected_and_no_scan_created(self):
        data = make_zip([
            ('ok.py', b'value = 1\n'),
            ('../evil.py', b'evil = True\n'),
        ])
        response = self.upload(data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Scan.objects.count(), 0)
        self.assertIn(
            'That archive contains unsafe file paths or names and was rejected.',
            self.message_texts(response),
        )

    def test_no_python_files_preserves_existing_user_message(self):
        data = make_zip([('README.md', b'hello')])
        response = self.upload(data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Scan.objects.count(), 0)
        self.assertIn(
            'No .py files were found in that project — '
            'check the zip contains your source code, not just assets.',
            self.message_texts(response),
        )

    def test_corrupt_zip_rejected_with_safe_message_and_no_traceback(self):
        response = self.upload(b'definitely not a zip archive')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Scan.objects.count(), 0)
        self.assertIn(
            'That archive could not be read. It may be corrupt or use an '
            'unsupported format.',
            self.message_texts(response),
        )
        self.assertNotIn('Traceback', response.content.decode('utf-8'))

    def test_temp_workspace_cleaned_after_failed_upload(self):
        with self.controlled_temp_dirs() as (root, work_parent, patched):
            response = self.upload(b'not a zip archive')

        self.assertEqual(response.status_code, 200)
        patched.assert_called_once()
        self.assertEqual(Scan.objects.count(), 0)
        self.assertEqual(os.listdir(work_parent), [])
        self.assertEqual(os.listdir(root), ['work'])

    def test_scanner_failure_logs_and_shows_generic_message_without_traceback(self):
        data = make_zip([('app.py', b'def run():\n    return 1\n')])
        with self.controlled_temp_dirs() as (root, work_parent, patched), \
                mock.patch(
                    'analyzer.views.scan_project',
                    side_effect=RuntimeError('super secret scanner detail'),
                ), mock.patch('analyzer.views.logger.exception') as logger_mock:
            response = self.upload(data)

        self.assertEqual(response.status_code, 200)
        patched.assert_called_once()
        self.assertEqual(Scan.objects.count(), 0)
        self.assertIn(
            'Something went wrong while analyzing that project. Try again.',
            self.message_texts(response),
        )
        content = response.content.decode('utf-8')
        self.assertNotIn('super secret scanner detail', content)
        self.assertNotIn('Traceback', content)
        logger_mock.assert_called_once_with(
            'Unexpected error while scanning a project.'
        )
        self.assertEqual(os.listdir(work_parent), [])
        self.assertEqual(os.listdir(root), ['work'])
