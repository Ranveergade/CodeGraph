"""UI redesign tests: separate Home, Analysis and History routes, graph controls,
browser-local notes hooks, shared confirmation UI and auth interactions."""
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


def read_static(*parts):
    return (
        Path(settings.BASE_DIR) / 'analyzer' / 'static' / 'analyzer' / Path(*parts)
    ).read_text(encoding='utf-8')


@override_settings(STORAGES=TEST_STORAGES)
class WorkspaceRedesignTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='design-user', password='secret'
        )
        self.client.force_login(self.user)

    def make_scan(self, **overrides):
        defaults = {
            'user': self.user,
            'name': 'Demo Shop',
            'source_label': 'demo-shop.zip',
            'total_files': 12,
            'total_nodes': 44,
            'total_edges': 51,
            'dead_code_count': 3,
            'cycle_count': 1,
            'result_json': {
                'nodes': [
                    {
                        'id': 'app.py::run',
                        'label': 'run',
                        'type': 'function',
                        'file': 'app.py',
                        'lineno': 8,
                        'source': 'def run():\n    return 1\n',
                        'dead': False,
                        'in_cycle': False,
                        'incoming': [],
                        'outgoing': [],
                    },
                    {
                        'id': 'app.py::unused',
                        'label': 'unused',
                        'type': 'function',
                        'file': 'app.py',
                        'lineno': 18,
                        'source': 'def unused():\n    pass\n',
                        'dead': True,
                        'in_cycle': False,
                        'incoming': [],
                        'outgoing': [],
                    },
                ],
                'edges': [
                    {'source': 'app.py::run', 'target': 'app.py::unused', 'type': 'call'},
                ],
                'stats': {
                    'total_files': 12,
                    'total_nodes': 44,
                    'total_edges': 51,
                    'dead_code_count': 3,
                    'cycle_count': 1,
                    'cycles': [['app.py', 'views.py', 'app.py']],
                },
            },
        }
        defaults.update(overrides)
        return Scan.objects.create(**defaults)

    def test_home_page_is_workspace_overview_without_import_forms(self):
        response = self.client.get(reverse('analyzer:index'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-home-page')
        self.assertContains(response, 'Welcome back, design-user.')
        self.assertContains(response, 'No scans yet')
        self.assertContains(response, f'href="{reverse("analyzer:analysis")}"')
        self.assertContains(response, f'href="{reverse("analyzer:history")}"')
        for marker in (
            'id="github-import-form"',
            'id="zip-upload-form"',
            'name="github_url"',
            'name="project_zip"',
            'name="source" value="sample"',
            'name="source" value="upload"',
        ):
            self.assertNotContains(response, marker)

    def test_home_page_uses_real_scan_stats_and_recent_rows(self):
        self.make_scan()
        self.make_scan(name='Second Project', source_label='github.com/a/b',
                       total_files=2, total_nodes=5, total_edges=3,
                       dead_code_count=0, cycle_count=0)

        response = self.client.get(reverse('analyzer:index'))
        self.assertContains(response, 'Total scans')
        self.assertContains(response, '<strong class="stat-value">2</strong>', html=True)
        self.assertContains(response, '<strong class="stat-value">14</strong>', html=True)
        self.assertContains(response, '<strong class="stat-value">49</strong>', html=True)
        self.assertContains(response, 'Demo Shop')
        self.assertContains(response, 'Second Project')
        self.assertContains(response, 'data-home-page')
        self.assertNotContains(response, 'No scans yet')

    def test_analysis_page_offers_exactly_two_import_methods(self):
        response = self.client.get(reverse('analyzer:analysis'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-analysis-page')
        self.assertContains(response, 'id="github-import-form"')
        self.assertContains(response, 'id="zip-upload-form"')
        self.assertContains(response, f'action="{reverse("analyzer:analyze")}"', count=1)
        self.assertContains(response, f'action="{reverse("analyzer:github_import")}"', count=1)
        self.assertContains(response, 'data-max-bytes=')
        self.assertContains(response, 'data-upload-dropzone')
        self.assertContains(response, 'data-upload-file')
        self.assertNotContains(response, 'name="source" value="sample"')
        self.assertNotContains(response, 'Analyze sample project')
        self.assertNotContains(response, 'Sample Project')

    def test_analysis_upload_limit_label_uses_settings(self):
        with override_settings(UPLOAD_MAX_ARCHIVE_BYTES=5 * 1024 * 1024):
            response = self.client.get(reverse('analyzer:analysis'))
        self.assertContains(response, 'max 5 MB')
        self.assertContains(response, 'data-max-bytes="5242880"')

    def test_history_page_renders_only_real_scans_with_delete_redirect(self):
        scan = self.make_scan()
        response = self.client.get(reverse('analyzer:history'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-history-page')
        self.assertContains(response, 'data-history-row')
        self.assertContains(response, 'Demo Shop')
        self.assertContains(response, 'demo-shop.zip')
        self.assertContains(response, f'href="{reverse("analyzer:graph_detail", args=[scan.pk])}"')
        self.assertContains(
            response,
            f'action="{reverse("analyzer:delete_scan", args=[scan.pk])}"',
        )
        self.assertContains(response, 'name="next" value="history"')
        self.assertContains(response, 'data-confirm-title="Delete scan"')
        self.assertContains(response, 'data-history-empty')
        for marker in ('github-import-form', 'zip-upload-form', 'name="project_zip"'):
            self.assertNotContains(response, marker)

    def test_delete_with_history_next_redirects_to_history(self):
        scan = self.make_scan()
        response = self.client.post(
            reverse('analyzer:delete_scan', args=[scan.pk]),
            {'next': 'history'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('analyzer:history'))
        self.assertFalse(Scan.objects.filter(pk=scan.pk).exists())

    def test_delete_without_history_next_keeps_home_redirect(self):
        scan = self.make_scan()
        response = self.client.post(reverse('analyzer:delete_scan', args=[scan.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('analyzer:index'))

    def test_get_analyze_and_errors_redirect_to_analysis_page(self):
        response = self.client.get(reverse('analyzer:analyze'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('analyzer:analysis'))

        bad_source = self.client.post(
            reverse('analyzer:analyze'), {'source': 'nonsense'}, follow=True
        )
        self.assertContains(bad_source, 'Unknown analysis source.')
        self.assertEqual(bad_source.request['PATH_INFO'], reverse('analyzer:analysis'))

    def test_sample_backend_still_available_without_user_facing_ui(self):
        response = self.client.post(reverse('analyzer:analyze'), {'source': 'sample'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Scan.objects.get().name, 'Sample Django Project')

    def test_graph_template_has_redesigned_controls_and_shell(self):
        scan = self.make_scan()
        response = self.client.get(
            reverse('analyzer:graph_detail', args=[scan.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, static('analyzer/css/graph.css'))
        self.assertContains(response, static('analyzer/js/graph.js'))
        self.assertContains(response, static('analyzer/js/ui.js'))
        self.assertContains(response, 'data-user-id="%s"' % self.user.pk)
        self.assertContains(response, 'data-scan-id="%s"' % scan.pk)
        for marker in (
            'id="stat-files"',
            'id="stat-nodes"',
            'id="stat-edges"',
            'id="stat-dead"',
            'id="stat-cycles"',
            'data-graph-context-menu',
            'data-context-action="inspect"',
            'data-context-action="focus"',
            'data-context-action="copy"',
            'data-graph-filters-toggle',
            'data-graph-filters-backdrop',
            'data-graph-filters-close',
            'id="graph-controls"',
            'id="search-input"',
            'data-search-summary',
            'data-type-summary',
            'data-edge-summary',
            'data-type-count="file"',
            'data-edge-count="import"',
            'class="type-toggle" value="function" checked',
            'class="edge-toggle" value="contains"',
            'value="contains">',
            'id="cycles-block" hidden',
            'id="cycles-list"',
            'id="btn-highlight-dead"',
            'id="btn-highlight-cycles"',
            'id="btn-zoom-in"',
            'id="btn-zoom-out"',
            'id="zoom-level"',
            'id="btn-fit"',
            'id="btn-reset"',
            'id="btn-export"',
            'id="btn-detail-toggle"',
            'data-detail-toggle',
            'aria-controls="detail-panel"',
            'data-detail-backdrop',
            'detail-empty-eyebrow',
            'id="detail-panel"',
            'data-graph-highlight="dead"',
            'data-graph-highlight="cycles"',
            'name="next" value="history"',
            'data-confirm-title="Delete scan"',
        ):
            self.assertContains(response, marker)

    def test_graph_template_keeps_legacy_control_ids_and_script_order(self):
        scan = self.make_scan()
        response = self.client.get(
            reverse('analyzer:graph_detail', args=[scan.pk])
        )
        template = response.content.decode('utf-8')
        self.assertLess(template.index('ui.js'), template.index('graph.js'))
        self.assertLess(template.index('vis-network@9.1.9'), template.index('graph.js'))
        self.assertContains(response, 'id="graph-data"')
        self.assertContains(response, 'id="network"')
        self.assertContains(response, 'id="network-status"')
        self.assertContains(response, 'data-graph-page')
        self.assertContains(response, 'type="checkbox" class="type-toggle" value="file" checked')
        self.assertContains(response, 'type="checkbox" class="edge-toggle" value="import" checked')

    def test_analysis_js_markers(self):
        script = read_static('js', 'analysis.js')
        for marker in (
            '[data-upload-form]',
            'form.dataset.maxBytes',
            'DataTransfer',
            'dragenter',
            'dragover',
            'dragleave',
            'drop',
            'validateFile',
            'Only .zip files are supported.',
            'That zip file is too large to upload.',
            'data-upload-file-name',
            'data-upload-file-size',
            'data-upload-change',
            'data-upload-remove',
            'data-upload-error',
            'aria-invalid',
            'aria-busy',
            'is-loading',
            'pageshow',
            'Choose one ZIP file at a time.',
        ):
            self.assertIn(marker, script)

    def test_history_js_markers(self):
        script = read_static('js', 'history.js')
        for marker in (
            '[data-history-page]',
            '[data-history-row]',
            'data-history-search',
            'data-history-filter',
            'data-history-count',
            'data-history-empty',
            'dataset.scanSearch',
            'dataset.scanFindings',
            "event.key === 'Escape'",
            'pageshow',
            'Showing ',
        ):
            self.assertIn(marker, script)

    def test_graph_js_markers_cover_controls_and_local_notes(self):
        script = read_static('js', 'graph.js')
        for marker in (
            "cg.notes.v1.user.",
            ".scan.",
            'localStorage',
            'getNotes',
            'saveNotes',
            'renderNotesList',
            'confirmNoteDelete',
            'window.cgConfirm',
            'data-note-edit',
            'data-note-delete',
            'data-note-cancel',
            'data-goto',
            'prefers-reduced-motion: reduce',
            'data-graph-highlight',
            'network.getNodeAt',
            'contextmenu',
            'data-context-action',
            'ArrowDown',
            'ArrowUp',
            'data-graph-filters-toggle',
            'filters-open',
            'Escape',
            'Tab',
            'network.fit',
            'network.moveTo',
            'getScale',
            'zoom-level',
            'toBlob',
            'toDataURL',
            'codegraph-',
            'is-selected-line',
            'highlightPythonLine',
            'Shows the AST source segment stored for this node',
            'Browser-local only',
            'No dead-code candidates found in this scan.',
            'data-detail-close',
            'data-detail-backdrop',
            'detail-hidden',
            'detail-open',
            'detail-backdrop',
            '(max-width: 820px)',
            'closeDetailPanel',
            'syncDetailToggle',
            'focusDetailHead',
            'buildFileBreadcrumb',
            'rel-path',
            'File path not stored',
        ):
            self.assertIn(marker, script)

    def test_detail_panel_redesign_markers_keep_light_editor(self):
        graph_css = read_static('css', 'graph.css')
        graph_js = read_static('js', 'graph.js')
        template = (
            Path(settings.BASE_DIR) / 'analyzer' / 'templates' / 'analyzer' / 'graph.html'
        ).read_text(encoding='utf-8')
        for marker in (
            'data-detail-toggle',
            'data-detail-backdrop',
            'id="detail-panel"',
            'detail-empty-eyebrow',
        ):
            self.assertIn(marker, template)
        for marker in (
            '.graph-body.detail-hidden',
            '.detail-backdrop',
            '.detail-top',
            'position: sticky;',
            '.detail-meta',
            '.detail-meta-item--wide',
            '.detail-close',
            '.code-viewer',
            'background: #FCFCFB;',
            '.code-viewer .line-code',
            '.code-breadcrumb',
            '.code-scroll',
            'overflow-x: auto;',
            'overflow-y: hidden;',
            'overscroll-behavior-x: contain;',
            '.line-no',
            '.code-line.is-selected-line',
            '.rel-path',
            '.rel-item',
            '@media (max-width: 820px)',
            '.graph-body.detail-open .graph-detail',
            '.graph-body.detail-open .detail-backdrop',
            'detail-section-in',
        ):
            self.assertIn(marker, graph_css)
        # The source viewer stays on the existing light/paper palette rather
        # than introducing a separate dark editor theme.
        self.assertNotIn('.code-viewer {\n    min-width: 0;\n    border: 1px solid var(--cg-grey-900)', graph_css)
        self.assertNotIn('box-shadow: 0 1px 0 rgba(9, 9, 9, 0.04);\n    overflow: hidden;\n}\n\n.code-viewer-head', graph_css)
        for marker in (
            'setDetailOpen',
            'isDetailOpen',
            'detailIsDrawer',
            'renderDetail',
            'showEmptyDetail',
            'focus({ preventScroll: true })',
            'detailDrawerQuery',
            'handleDetailViewportChange',
        ):
            self.assertIn(marker, graph_js)

    def test_ui_js_exposes_shared_confirm_and_toast(self):
        script = read_static('js', 'ui.js')
        for marker in (
            'window.cgConfirm = openConfirm',
            'window.cgConfirmForm = confirmForm',
            'window.cgToast = toast',
            'showModal()',
            "addEventListener('cancel'",
            'data-confirm-accept',
            'data-confirm-cancel',
            'cg-confirm-dialog',
            'cg-toast-region',
            'window.confirm(message)',
        ):
            self.assertIn(marker, script)

    def test_shared_css_includes_global_hidden_and_reduced_motion(self):
        components = read_static('css', 'components.css')
        graph = read_static('css', 'graph.css')
        auth = read_static('css', 'auth.css')
        for marker in (
            '[hidden] {',
            'display: none !important;',
            '@media (prefers-reduced-motion: reduce)',
            '.history-toolbar',
            '.history-table',
            '.upload-dropzone',
            '.cg-modal',
        ):
            self.assertIn(marker, components)
        for marker in (
            '.graph-context-menu',
            '@media (max-width: 1179px)',
            '.filters-open',
            'prefers-reduced-motion: reduce',
            '.code-line.is-selected-line',
            '[hidden]',
        ):
            self.assertIn(marker, graph)
        for marker in (
            '.auth-shell',
            '@media (max-width: 900px)',
            'prefers-reduced-motion: reduce',
            '.auth-reveal',
        ):
            self.assertIn(marker, auth)

    def test_responsive_overflow_guards_exist_in_workspace_css(self):
        shell = read_static('css', 'app-shell.css')
        components = read_static('css', 'components.css')
        graph = read_static('css', 'graph.css')
        self.assertIn('overflow-x: clip', components)
        self.assertIn('@media (max-width: 900px)', shell)
        self.assertIn('minmax(0, 1fr)', components)
        self.assertIn('overflow-wrap: anywhere', components)
        self.assertIn('min-width: 0', graph)


@override_settings(STORAGES=TEST_STORAGES)
class AuthRedesignTests(TestCase):
    def test_login_page_redesigned_and_keeps_contract(self):
        response = self.client.get(reverse('accounts:login'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'login.html')
        self.assertTemplateUsed(response, 'auth_base.html')
        self.assertContains(response, 'class="auth-shell"')
        self.assertContains(response, 'id="auth-heading"')
        self.assertContains(response, 'Welcome Back')
        self.assertContains(response, f'action="{reverse("accounts:login")}"')
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertContains(response, 'data-password-toggle')
        self.assertContains(response, 'aria-pressed="false"')
        self.assertContains(response, 'data-auth-form')
        self.assertContains(response, 'data-auth-submit')
        self.assertContains(response, 'data-loading-text="Signing in..."')
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.assertContains(response, static('analyzer/css/auth.css'))
        self.assertContains(response, static('analyzer/js/auth.js'))
        self.assertNotContains(response, 'data-app-shell')

    def test_register_page_redesigned_with_password_match_hooks(self):
        response = self.client.get(reverse('accounts:register'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'register.html')
        self.assertTemplateUsed(response, 'auth_base.html')
        self.assertContains(response, 'Create Account')
        self.assertContains(response, f'action="{reverse("accounts:register")}"')
        for name in ('username', 'email', 'password', 'confirm_password'):
            self.assertContains(response, f'name="{name}"')
        self.assertContains(response, 'data-auth-register-form')
        self.assertContains(response, 'data-password-match-error')
        self.assertContains(response, 'data-password-toggle-label', count=2)
        self.assertContains(response, 'data-loading-text="Creating account..."')
        self.assertContains(response, 'csrfmiddlewaretoken')

    def test_auth_js_handles_toggles_match_and_loading(self):
        script = read_static('js', 'auth.js')
        for marker in (
            '[data-password-toggle]',
            'aria-pressed',
            'aria-controls',
            'data-password-toggle-label',
            '[data-auth-register-form]',
            'confirm_password',
            'Passwords do not match. Please re-enter them.',
            'aria-invalid',
            '[data-auth-form]',
            'checkValidity',
            'aria-busy',
            'is-loading',
            'pageshow',
        ):
            self.assertIn(marker, script)

    def test_auth_error_messages_render_in_redesigned_shell(self):
        get_user_model().objects.create_user(
            username='existing', password='secret'
        )
        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'existing', 'password': 'wrong'},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="auth-shell"')
        self.assertContains(response, 'app-message-error')
        self.assertContains(response, 'Invalid username or password')
