"""Phase 5 tests: GitHub import frontend card/form and static loading hook."""
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.templatetags.static import static
from django.test import TestCase, override_settings
from django.urls import reverse

from analyzer.models import Scan

TEST_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {
        'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'
    },
}


@override_settings(STORAGES=TEST_STORAGES)
class GitHubImportUITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='ui-user', password='secret'
        )
        self.client.force_login(self.user)
        self.index_url = reverse('analyzer:index')
        self.analysis_url = reverse('analyzer:analysis')
        self.history_url = reverse('analyzer:history')
        self.github_url = reverse('analyzer:github_import')
        self.analyze_url = reverse('analyzer:analyze')

    def test_analysis_page_shows_github_form_and_upload_method_only(self):
        response = self.client.get(self.analysis_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'action="{self.github_url}"')
        self.assertContains(response, 'id="github-import-form"')
        self.assertContains(response, 'class="github-import-form"')
        self.assertContains(response, 'name="github_url"')
        self.assertContains(response, 'type="url"')
        self.assertContains(
            response, 'placeholder="https://github.com/owner/repository"'
        )
        self.assertContains(response, 'maxlength="2048"')
        self.assertContains(response, 'data-github-import-form')
        self.assertContains(
            response, 'data-loading-text="Importing from GitHub..."'
        )
        self.assertContains(response, 'data-github-import-submit')
        self.assertContains(response, 'data-github-import-status')
        self.assertContains(response, 'role="status"')
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.assertContains(response, 'Import from GitHub')
        self.assertContains(response, 'Public repositories only.')

        # The second and only other method is ZIP upload; sample is backend-only.
        self.assertContains(response, f'action="{self.analyze_url}"', count=1)
        self.assertContains(response, 'id="zip-upload-form"')
        self.assertContains(response, 'data-upload-form')
        self.assertContains(response, 'enctype="multipart/form-data"')
        self.assertContains(response, 'name="source" value="upload"')
        self.assertContains(response, 'name="project_zip"')
        self.assertContains(response, 'accept=".zip"')
        self.assertContains(response, 'data-upload-dropzone')
        self.assertContains(response, 'data-upload-input')
        self.assertContains(response, 'data-upload-file')
        self.assertContains(response, 'data-upload-change')
        self.assertContains(response, 'data-upload-remove')
        self.assertContains(response, 'data-upload-error')
        self.assertContains(response, 'Upload &amp; analyze')
        self.assertNotContains(response, 'name="source" value="sample"')
        self.assertNotContains(response, 'Analyze sample project')
        self.assertContains(response, 'class="card analyze-card', count=2)

    def test_analysis_page_includes_import_js_and_upload_script(self):
        response = self.client.get(self.analysis_url)
        import_script = static('analyzer/js/import.js')
        analysis_script = static('analyzer/js/analysis.js')

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, f'<script src="{import_script}" defer></script>', html=True
        )
        self.assertContains(
            response, f'<script src="{analysis_script}" defer></script>', html=True
        )
        self.assertContains(response, 'data-github-import-form')

        index = self.client.get(self.index_url)
        self.assertEqual(index.status_code, 200)
        self.assertNotContains(index, 'data-github-import-form')
        self.assertNotContains(index, f'<script src="{import_script}" defer></script>', html=True)
        self.assertContains(index, 'data-home-page')

    def test_import_js_static_file_exists_and_wires_loading_state(self):
        js_path = (
            Path(settings.BASE_DIR)
            / 'analyzer'
            / 'static'
            / 'analyzer'
            / 'js'
            / 'import.js'
        )
        self.assertTrue(js_path.is_file())
        script = js_path.read_text(encoding='utf-8')

        for marker in (
            '[data-github-import-form]',
            '[data-github-import-submit]',
            '[data-github-import-status]',
            'dataset.loadingText',
            'disabled = true',
            'aria-busy',
            'checkValidity',
            'pageshow',
        ):
            self.assertIn(marker, script)

    def test_history_page_lists_real_scans_without_import_forms(self):
        scan = Scan.objects.create(
            user=self.user,
            name='Reported Project',
            source_label='github.com/octocat/Hello-World',
            total_files=3,
            total_nodes=9,
            total_edges=7,
            dead_code_count=1,
            cycle_count=0,
        )

        response = self.client.get(self.history_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-history-page')
        self.assertContains(response, 'Reported Project')
        self.assertContains(response, f'href="{reverse("analyzer:graph_detail", args=[scan.pk])}"')
        self.assertContains(
            response,
            f'action="{reverse("analyzer:delete_scan", args=[scan.pk])}"',
        )
        self.assertContains(response, 'name="next" value="history"')
        self.assertContains(response, 'data-history-search')
        self.assertContains(response, 'data-history-filter')
        self.assertNotContains(response, 'id="github-import-form"')
        self.assertNotContains(response, 'name="github_url"')
        self.assertNotContains(response, 'id="zip-upload-form"')
        self.assertNotContains(response, 'name="project_zip"')
        self.assertNotContains(response, 'name="source" value="sample"')
        self.assertNotContains(
            response,
            f'<script src="{static("analyzer/js/import.js")}" defer></script>',
            html=True,
        )

    def test_history_page_empty_state_has_no_import_form(self):
        response = self.client.get(self.history_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No scans yet')
        self.assertContains(
            response, f'href="{self.analysis_url}"'
        )
        self.assertNotContains(response, 'id="github-import-form"')
        self.assertNotContains(response, 'id="zip-upload-form"')
        self.assertNotContains(response, 'name="project_zip"')

    def test_stylesheet_contains_github_form_styles(self):
        css_path = (
            Path(settings.BASE_DIR)
            / 'analyzer'
            / 'static'
            / 'analyzer'
            / 'css'
            / 'style.css'
        )
        stylesheet = css_path.read_text(encoding='utf-8')

        for marker in (
            '.github-import-form',
            '.github-url-input',
            '.github-url-input:focus',
            '.import-status',
            '.btn:disabled',
        ):
            self.assertIn(marker, stylesheet)
