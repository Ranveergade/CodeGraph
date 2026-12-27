"""Phase 5 tests: GitHub import frontend card/form and static loading hook."""
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.templatetags.static import static
from django.test import TestCase, override_settings
from django.urls import reverse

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
        self.history_url = reverse('analyzer:history')
        self.github_url = reverse('analyzer:github_import')
        self.analyze_url = reverse('analyzer:analyze')

    def test_index_shows_github_form_and_keeps_existing_options(self):
        response = self.client.get(self.index_url)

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

        # Existing sample and upload cards remain available.
        self.assertContains(response, f'action="{self.analyze_url}"', count=2)
        self.assertContains(response, 'name="source" value="sample"')
        self.assertContains(response, 'name="source" value="upload"')
        self.assertContains(response, 'name="project_zip"')
        self.assertContains(response, 'Analyze sample project')
        self.assertContains(response, 'Upload &amp; analyze')

    def test_index_includes_import_js_loading_script(self):
        response = self.client.get(self.index_url)
        script_url = static('analyzer/js/import.js')

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, f'<script src="{script_url}" defer></script>', html=True
        )
        self.assertContains(response, 'data-github-import-form')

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

    def test_history_page_also_renders_github_import_form(self):
        response = self.client.get(self.history_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="github-import-form"')
        self.assertContains(response, f'action="{self.github_url}"')
        self.assertContains(
            response,
            f'<script src="{static("analyzer/js/import.js")}" defer></script>',
            html=True,
        )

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
