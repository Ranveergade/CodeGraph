"""Phase 2 tests: authenticated application shell and responsive navigation."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlparse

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


class SidebarLinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = {}

    def handle_starttag(self, tag, attrs):
        if tag != 'a':
            return
        attributes = dict(attrs)
        key = attributes.get('data-nav-key')
        if key:
            self.links[key] = attributes


def parse_sidebar_links(response):
    parser = SidebarLinkParser()
    parser.feed(response.content.decode('utf-8'))
    return parser.links


@override_settings(STORAGES=TEST_STORAGES)
class AppShellTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='shell-user', password='secret'
        )
        self.client.force_login(self.user)

    def test_workspace_index_uses_authenticated_shell_and_navigation(self):
        response = self.client.get(reverse('analyzer:index'))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'analyzer/app_base.html')
        self.assertContains(response, 'data-app-shell')
        self.assertContains(response, 'id="app-sidebar"')
        self.assertContains(response, 'data-sidebar-toggle')
        self.assertContains(response, 'data-drawer-open')
        self.assertContains(response, 'data-drawer-close')
        self.assertContains(response, 'data-drawer-backdrop')
        self.assertContains(response, 'aria-controls="app-sidebar"')
        self.assertContains(response, 'id="main-content"')
        self.assertContains(response, 'Skip to content')

        links = parse_sidebar_links(response)
        self.assertEqual(set(links), {'home', 'analysis', 'history'})
        self.assertEqual(links['home']['href'], reverse('analyzer:index'))
        self.assertEqual(
            links['analysis']['href'],
            reverse('analyzer:analysis'),
        )
        self.assertEqual(links['history']['href'], reverse('analyzer:history'))

        self.assertContains(response, self.user.username)
        self.assertContains(
            response,
            f'href="{reverse("accounts:logout")}"',
        )
        self.assertContains(response, 'Signed in as')
        self.assertContains(response, 'Logout')
        self.assertNotContains(response, 'data-nav-key="settings"')
        self.assertNotContains(response, 'data-nav-key="profile"')

    def test_home_is_active_on_workspace_index(self):
        response = self.client.get(reverse('analyzer:index'))
        links = parse_sidebar_links(response)

        self.assertIn('is-active', links['home']['class'])
        self.assertEqual(links['home'].get('aria-current'), 'page')
        self.assertNotIn('is-active', links['analysis']['class'])
        self.assertNotIn('is-active', links['history']['class'])
        self.assertNotIn('aria-current', links['analysis'])
        self.assertNotIn('aria-current', links['history'])

    def test_analysis_route_uses_shell_and_marks_analysis_active(self):
        response = self.client.get(reverse('analyzer:analysis'))
        links = parse_sidebar_links(response)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.request['PATH_INFO'], '/analyzer/analysis/')
        self.assertIn('is-active', links['analysis']['class'])
        self.assertEqual(links['analysis'].get('aria-current'), 'page')
        self.assertNotIn('is-active', links['home']['class'])
        self.assertNotIn('aria-current', links['home'])
        self.assertNotIn('is-active', links['history']['class'])
        self.assertContains(response, 'id="analysis"')
        self.assertContains(response, 'id="github-import-form"')
        self.assertContains(response, 'id="zip-upload-form"')

    def test_history_page_uses_shell_and_marks_history_active(self):
        response = self.client.get(reverse('analyzer:history'))
        links = parse_sidebar_links(response)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'analyzer/app_base.html')
        self.assertIn('is-active', links['history']['class'])
        self.assertEqual(links['history'].get('aria-current'), 'page')
        self.assertNotIn('is-active', links['home']['class'])
        self.assertNotIn('is-active', links['analysis']['class'])

    def test_shell_assets_are_linked_and_exist(self):
        response = self.client.get(reverse('analyzer:index'))

        for static_name in (
            'analyzer/css/tokens.css',
            'analyzer/css/components.css',
            'analyzer/css/app-shell.css',
            'analyzer/js/sidebar.js',
        ):
            asset_path = (
                Path(settings.BASE_DIR)
                / 'analyzer'
                / 'static'
                / static_name
            )
            self.assertTrue(
                asset_path.is_file(),
                msg=f'Missing static file: {asset_path}',
            )
            self.assertContains(response, static(static_name))

        self.assertContains(
            response,
            f'<script src="{static("analyzer/js/sidebar.js")}" defer></script>',
            html=True,
        )
        self.assertContains(response, 'cg.appSidebarCollapsed')
        self.assertNotContains(response, 'analyzer/css/landing.css')
        self.assertNotContains(response, 'analyzer/js/landing.js')

    def test_shell_css_covers_collapse_drawer_active_and_reduced_motion(self):
        css_dir = (
            Path(settings.BASE_DIR)
            / 'analyzer'
            / 'static'
            / 'analyzer'
            / 'css'
        )
        tokens = (css_dir / 'tokens.css').read_text(encoding='utf-8')
        shell = (css_dir / 'app-shell.css').read_text(encoding='utf-8')
        components = (css_dir / 'components.css').read_text(encoding='utf-8')

        for marker in (
            '--cg-black: #090909',
            '--cg-accent: #FF6B35',
            '--cg-accent-ink: #B54010',
            '--cg-page: #F7F7F5',
        ):
            self.assertIn(marker, tokens)

        for marker in (
            'html.sidebar-collapsed',
            '--cg-sidebar-width: 256px',
            '--cg-sidebar-collapsed-width: 76px',
            '@media (max-width: 900px)',
            'body.drawer-open .app-sidebar',
            'body.drawer-open .app-drawer-backdrop',
            '.sidebar-link.is-active',
            'visibility 0s linear 220ms',
            'transition-delay: 0s !important',
            '@media (prefers-reduced-motion: reduce)',
        ):
            self.assertIn(marker, shell)

        for marker in (
            '.app-content .btn-primary',
            '.app-content .analyze-grid',
            '.app-content .scan-row',
            '.app-message-error',
            '.app-message-label',
            '@media (max-width: 1020px)',
            '@media (max-width: 640px)',
            '@media (prefers-reduced-motion: reduce)',
        ):
            self.assertIn(marker, components)

    def test_sidebar_script_handles_persistence_keyboard_and_viewport(self):
        js_path = (
            Path(settings.BASE_DIR)
            / 'analyzer'
            / 'static'
            / 'analyzer'
            / 'js'
            / 'sidebar.js'
        )
        script = js_path.read_text(encoding='utf-8')

        for marker in (
            'cg.appSidebarCollapsed',
            '[data-sidebar-toggle]',
            '[data-drawer-open]',
            '[data-drawer-close]',
            '[data-drawer-backdrop]',
            'aria-expanded',
            "event.key === 'Escape'",
            "event.key === 'Tab'",
            "'(max-width: 900px)'",
            'localStorage',
            'pageshow',
        ):
            self.assertIn(marker, script)

    def test_analysis_page_preserves_import_forms_without_sample_ui(self):
        response = self.client.get(reverse('analyzer:analysis'))

        self.assertContains(
            response, f'action="{reverse("analyzer:github_import")}"'
        )
        self.assertContains(response, 'id="github-import-form"')
        self.assertContains(response, 'data-github-import-form')
        self.assertContains(response, 'data-github-import-submit')
        self.assertContains(response, 'data-github-import-status')
        self.assertContains(response, 'name="github_url"')
        self.assertContains(response, f'action="{reverse("analyzer:analyze")}"', count=1)
        self.assertNotContains(response, 'name="source" value="sample"')
        self.assertContains(response, 'name="source" value="upload"')
        self.assertContains(response, 'name="project_zip"')
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.assertContains(
            response,
            f'<script src="{static("analyzer/js/import.js")}" defer></script>',
            html=True,
        )
        self.assertContains(
            response,
            f'<script src="{static("analyzer/js/analysis.js")}" defer></script>',
            html=True,
        )

    def test_error_messages_render_inside_app_shell(self):
        response = self.client.post(
            reverse('analyzer:analyze'),
            {'source': 'upload'},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'analyzer/app_base.html')
        self.assertContains(response, 'app-message-error')
        self.assertContains(response, 'app-message-label')
        self.assertContains(response, 'Error')
        self.assertContains(response, 'Please choose a .zip file to upload.')
        self.assertContains(response, 'id="app-sidebar"')

    def test_sample_analysis_still_creates_scan_and_opens_graph(self):
        response = self.client.post(
            reverse('analyzer:analyze'), {'source': 'sample'}
        )

        self.assertEqual(response.status_code, 302)
        scan = Scan.objects.get()
        self.assertEqual(scan.user, self.user)
        self.assertEqual(
            response.url,
            reverse('analyzer:graph_detail', args=[scan.pk]),
        )
        graph = self.client.get(response.url)
        self.assertEqual(graph.status_code, 200)
        self.assertContains(graph, 'id="graph-data"')

    def test_graph_page_uses_shell_and_keeps_graph_internals(self):
        scan = Scan.objects.create(
            user=self.user,
            name='Legacy graph scan',
            source_label='manual',
            result_json={'nodes': [], 'edges': [], 'stats': {}},
        )

        response = self.client.get(
            reverse('analyzer:graph_detail', args=[scan.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'analyzer/graph.html')
        self.assertTemplateUsed(response, 'analyzer/app_base.html')
        self.assertTemplateNotUsed(response, 'analyzer/base.html')
        self.assertContains(response, 'id="graph-data"')
        self.assertContains(response, 'id="network"')
        self.assertContains(response, 'id="detail-panel"')
        self.assertContains(response, 'class="graph-page"')
        self.assertContains(response, 'data-graph-page')
        self.assertContains(response, 'id="graph-controls"')
        self.assertContains(response, 'id="graph-context-menu"')
        self.assertContains(response, 'id="btn-export"')
        self.assertContains(response, static('analyzer/js/graph.js'))
        self.assertContains(response, static('analyzer/css/graph.css'))
        self.assertContains(response, 'vis-network@9.1.9')
        self.assertContains(response, static('analyzer/favicon.svg'))
        self.assertContains(response, 'data-app-sidebar')
        self.assertContains(response, 'data-app-shell')
        self.assertContains(response, static('analyzer/css/app-shell.css'))
        self.assertContains(response, static('analyzer/js/sidebar.js'))
        self.assertNotContains(response, static('analyzer/css/style.css'))
        links = parse_sidebar_links(response)
        self.assertIn('is-active', links['analysis']['class'])

    def test_public_and_auth_pages_do_not_render_workspace_shell(self):
        self.client.logout()

        for url in ('/', '/login/', '/register/'):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, 'data-app-sidebar')
                self.assertNotContains(response, 'data-app-shell')
                self.assertNotContains(response, static('analyzer/js/sidebar.js'))

    def test_anonymous_workspace_routes_redirect_to_login(self):
        self.client.logout()

        for name, expected_path in (
            ('analyzer:index', '/analyzer/index/'),
            ('analyzer:analysis', '/analyzer/analysis/'),
            ('analyzer:history', '/analyzer/history/'),
        ):
            with self.subTest(route=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 302)
                parsed = urlparse(response.url)
                self.assertEqual(parsed.path, '/login/')
                self.assertEqual(
                    parse_qs(parsed.query).get('next'), [expected_path]
                )
