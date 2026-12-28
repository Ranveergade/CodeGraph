"""Phase 1 tests: public landing page and login routing configuration."""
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


@override_settings(STORAGES=TEST_STORAGES)
class LandingPageTests(TestCase):
    def test_landing_loads_publicly_at_root(self):
        response = self.client.get('/')

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'analyzer/landing.html')
        self.assertContains(response, 'Your codebase has a structure.')
        self.assertContains(response, 'See it.')
        self.assertContains(response, 'id="features"')
        self.assertContains(response, 'id="how-it-works"')
        self.assertContains(response, 'id="about"')
        self.assertContains(response, 'id="product-preview"')
        self.assertContains(response, 'Public GitHub repositories')
        self.assertContains(response, 'other languages are not supported yet.')
        self.assertContains(response, 'Understand what lives inside your codebase.')
        self.assertContains(response, 'Explore CodeGraph')
        self.assertContains(response, 'data-story-track')
        self.assertContains(response, 'data-story-stage')
        self.assertContains(response, 'data-story-step', count=6)
        self.assertContains(response, 'data-scene="2"')
        self.assertContains(response, 'data-scene="7"')
        self.assertContains(response, 'actual scan values')
        self.assertContains(response, f'href="{reverse("accounts:login")}"')
        self.assertContains(response, f'href="{reverse("accounts:register")}"')
        self.assertContains(response, 'name="viewport"')

    def test_landing_renders_seven_scroll_story_points(self):
        response = self.client.get(reverse('landing'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-story-point', count=7)
        self.assertContains(response, 'data-point-visual', count=7)
        for point in range(1, 8):
            self.assertContains(response, f'data-story-point="{point}"')

        for marker in (
            'Repository &rarr; files &rarr; structure &rarr; relationships &rarr; graph',
            'From a repository folder to a readable graph.',
            'A repository is more than a folder of files.',
            'main.py',
            'services.py',
            'core/',
            'data/',
            'web/',
            'Every file reveals its internal structure.',
            'django.db.models',
            'is_recent()',
            'format_currency()',
            'Connections become visual.',
            'swatch-blue',
            'swatch-violet',
            'swatch-orange',
            'A codebase evolves into a graph.',
            '/books/',
            'book_list()',
            'Model / class',
            'Spot structure worth reviewing.',
            'Circular import candidate',
            'Potentially unused function',
            'Dependency relationship',
            'legacy_tax_calculator()',
            'helpers.py',
            'Start from a repository you already have.',
            'owner/repo',
            'project.zip',
            'Bundled sample',
            'Selected input &middot; illustrative',
            'Graph preview',
            'actual validation and scanning run in the workspace',
        ):
            self.assertContains(response, marker)

        for unsafe_wording in (
            'confirmed defect detected',
            'confirmed bug',
            'dead code confirmed',
            'scan complete',
        ):
            self.assertNotContains(response, unsafe_wording)

    def test_landing_story_points_have_scroll_and_static_fallbacks(self):
        css_dir = (
            Path(settings.BASE_DIR) / 'analyzer' / 'static' / 'analyzer' / 'css'
        )
        js_dir = (
            Path(settings.BASE_DIR) / 'analyzer' / 'static' / 'analyzer' / 'js'
        )
        landing_css = (css_dir / 'landing.css').read_text(encoding='utf-8')
        landing_js = (js_dir / 'landing.js').read_text(encoding='utf-8')

        for marker in (
            '.story-point',
            '.point-visual',
            '.point-frame',
            'var(--sp, 1)',
            'calc(50% + (var(--x, 50%) - 50%) * var(--p))',
            'stroke-dashoffset: calc(1 - var(--p, 1))',
            '--sp: 1 !important',
            '.pv-summary .point-frame',
            '.pv-import .point-frame',
        ):
            self.assertIn(marker, landing_css)

        for marker in (
            '[data-story-point]',
            '[data-point-visual]',
            '--sp',
            'points-ready',
            'requestAnimationFrame',
            'cancelAnimationFrame',
            "removeProperty('--sp')",
            'prefers-reduced-motion',
        ):
            self.assertIn(marker, landing_js)

        # Visual progress must default to the completed state, not hidden.
        self.assertNotIn('\n.story-point {\n    --sp: 0', landing_css)

    def test_landing_story_and_findings_wording_is_accurate_without_js(self):
        response = self.client.get(reverse('landing'))

        self.assertEqual(response.status_code, 200)
        for marker in (
            'Folder opens',
            'Code structure',
            'Relationships',
            'Dependency graph',
            'Problem detection',
            'Repository import',
            'dead-code candidates',
            'signal to review',
            'not a confirmed defect',
            'circular imports at file level',
            'never executed',
        ):
            self.assertContains(response, marker)

        for unsupported in (
            '99.9%',
            '10,000',
            'trusted by',
            'testimonial',
            'customer stories',
        ):
            self.assertNotContains(response, unsupported)

    def test_anonymous_landing_does_not_show_workspace_only_ui(self):
        response = self.client.get(reverse('landing'))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Open workspace')
        self.assertContains(response, 'Get started')
        self.assertNotContains(response, 'Welcome Back')

    def test_authenticated_landing_shows_workspace_entry(self):
        user = get_user_model().objects.create_user(
            username='landing-user', password='secret'
        )
        self.client.force_login(user)

        response = self.client.get(reverse('landing'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'href="{reverse("analyzer:index")}"')
        self.assertContains(response, 'Open workspace')
        self.assertContains(response, 'Analyse a repository')
        self.assertNotContains(response, f'href="{reverse("accounts:login")}"')

    def test_landing_links_expected_static_assets_and_files_exist(self):
        response = self.client.get(reverse('landing'))

        for static_name in (
            'analyzer/favicon.svg',
            'analyzer/css/tokens.css',
            'analyzer/css/landing.css',
            'analyzer/js/landing.js',
        ):
            path = (
                Path(settings.BASE_DIR)
                / 'analyzer'
                / 'static'
                / static_name
            )
            self.assertTrue(path.is_file(), msg=f'Missing static file: {path}')
            self.assertContains(response, static(static_name))

        self.assertContains(
            response,
            f'<script src="{static("analyzer/js/landing.js")}" defer></script>',
            html=True,
        )

    def test_landing_css_has_v2_tokens_and_responsive_rules(self):
        css_dir = (
            Path(settings.BASE_DIR) / 'analyzer' / 'static' / 'analyzer' / 'css'
        )
        tokens = (css_dir / 'tokens.css').read_text(encoding='utf-8')
        landing = (css_dir / 'landing.css').read_text(encoding='utf-8')

        for marker in (
            '--cg-black: #090909',
            '--cg-ink: #151515',
            '--cg-white: #FFFFFF',
            '--cg-paper: #F7F7F5',
            '--cg-orange: #FF6B35',
            '--cg-blue: #4C8DFF',
            '--cg-violet: #9270F5',
            '--cg-green: #35A875',
            '--cg-yellow: #E8B94F',
            '--cg-red: #E45B5B',
            '--cg-accent: #FF6B35',
            '--cg-accent-ink: #B54010',
            '--cg-page: #F7F7F5',
            '--cg-surface: #FFFFFF',
            '--cg-text: #151515',
            "'Space Grotesk'",
            "'Inter'",
            "'JetBrains Mono'",
        ):
            self.assertIn(marker, tokens)

        for marker in (
            '@media (max-width: 960px)',
            '@media (max-width: 820px)',
            '@media (max-width: 640px)',
            '@media (max-width: 380px)',
            '@media (prefers-reduced-motion: reduce)',
            '.feature-story',
            'html.reveal-ready',
            '.skip-link',
            '.site-nav',
            'html.story-ready .story-layout',
            '--p-emerge',
            '--p-graph-edges',
            'stroke-dashoffset',
            'overflow-x: clip',
            'width: 100%;',
        ):
            self.assertIn(marker, landing)

    def test_landing_static_fallback_hides_nothing_without_js(self):
        css_dir = (
            Path(settings.BASE_DIR) / 'analyzer' / 'static' / 'analyzer' / 'css'
        )
        landing = (css_dir / 'landing.css').read_text(encoding='utf-8')

        # Reveal opacity is only applied after JS opts in with reveal-ready.
        self.assertIn('html.reveal-ready [data-reveal]', landing)
        self.assertNotIn('\n[data-reveal] {', landing)
        self.assertIn('html.story-ready .story-layout', landing)
        # Sticky scroll choreography is opt-in via the story-ready class.
        self.assertNotIn('\n.story-stage {\n    position: sticky', landing)

    def test_landing_javascript_handles_nav_and_reduced_motion(self):
        js_path = (
            Path(settings.BASE_DIR)
            / 'analyzer'
            / 'static'
            / 'analyzer'
            / 'js'
            / 'landing.js'
        )
        script = js_path.read_text(encoding='utf-8')

        for marker in (
            '[data-nav-toggle]',
            'aria-expanded',
            'Escape',
            'prefers-reduced-motion',
            'IntersectionObserver',
            'data-reveal',
            'is-visible',
            '[data-story-track]',
            '[data-story-stage]',
            '[data-story-step]',
            'requestAnimationFrame',
            'story-ready',
            '(min-width: 901px)',
        ):
            self.assertIn(marker, script)

    def test_landing_does_not_depend_on_external_assets(self):
        response = self.client.get(reverse('landing'))

        self.assertNotContains(response, 'fonts.googleapis.com')
        self.assertNotContains(response, 'fonts.gstatic.com')
        self.assertNotContains(response, 'unpkg.com')
        self.assertNotContains(response, 'cdn.jsdelivr.net')
        self.assertNotContains(response, 'vis-network')
        self.assertNotContains(response, '<script src="http')
        self.assertNotContains(response, '<link rel="stylesheet" href="http')


@override_settings(STORAGES=TEST_STORAGES)
class AuthenticationRoutingTests(TestCase):
    def test_login_and_root_reverse_to_expected_routes(self):
        self.assertEqual(reverse('landing'), '/')
        self.assertEqual(reverse('accounts:login'), '/login/')
        self.assertEqual(reverse('accounts:register'), '/register/')
        self.assertEqual(settings.LOGIN_URL, 'accounts:login')

    def test_login_page_available_at_login_route(self):
        response = self.client.get('/login/')

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'login.html')
        self.assertContains(response, 'Welcome Back')
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.assertContains(response, static('analyzer/favicon.svg'))

    def test_login_authenticates_and_redirects_to_workspace(self):
        user = get_user_model().objects.create_user(
            username='login-user', password='secret'
        )

        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'login-user', 'password': 'secret'},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('analyzer:index'))
        self.assertEqual(
            int(self.client.session.get('_auth_user_id')), user.pk
        )
        self.assertEqual(self.client.get(reverse('analyzer:index')).status_code, 200)

    def test_invalid_login_redirects_to_login_with_error_message(self):
        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'nobody', 'password': 'wrong'},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Invalid username or password')

    def test_registration_still_works_at_existing_route(self):
        response = self.client.get('/register/')

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'register.html')
        self.assertContains(response, 'name="confirm_password"')
        self.assertContains(response, static('analyzer/favicon.svg'))

        response = self.client.post(
            reverse('accounts:register'),
            {
                'username': 'new-user',
                'email': 'new@example.com',
                'password': 'Str0ng-Passw0rd!2026',
                'confirm_password': 'Str0ng-Passw0rd!2026',
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Register successfully,Please login')
        user = get_user_model().objects.get(username='new-user')
        self.assertTrue(user.check_password('Str0ng-Passw0rd!2026'))

    def test_registration_password_mismatch_is_rejected(self):
        response = self.client.post(
            reverse('accounts:register'),
            {
                'username': 'mismatch',
                'email': 'mismatch@example.com',
                'password': 'one',
                'confirm_password': 'two',
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Password does not match')
        self.assertFalse(
            get_user_model().objects.filter(username='mismatch').exists()
        )

    def test_protected_routes_redirect_to_login_with_next(self):
        protected = [
            ('analyzer:index', '/analyzer/index/'),
            ('analyzer:analysis', '/analyzer/analysis/'),
            ('analyzer:history', '/analyzer/history/'),
            ('analyzer:analyze', '/analyzer/analyze/'),
            ('analyzer:github_import', '/analyzer/import/github/'),
            ('analyzer:graph_detail', '/analyzer/graph/1/'),
            ('analyzer:delete_scan', '/analyzer/graph/1/delete/'),
            ('accounts:dashboard', '/dashboard/'),
        ]

        for name, expected_path in protected:
            kwargs = (
                {'args': [1]}
                if name in ('analyzer:graph_detail', 'analyzer:delete_scan')
                else {}
            )
            with self.subTest(route=name):
                response = self.client.get(reverse(name, **kwargs))
                self.assertEqual(response.status_code, 302)
                parsed = urlparse(response.url)
                self.assertEqual(parsed.path, '/login/')
                self.assertEqual(
                    parse_qs(parsed.query).get('next'), [expected_path]
                )
                self.assertNotIn('/accounts/login/', response.url)

    def test_authenticated_user_can_still_use_workspace_and_graph(self):
        user = get_user_model().objects.create_user(
            username='workspace-user', password='secret'
        )
        self.client.force_login(user)

        index = self.client.get(reverse('analyzer:index'))
        self.assertEqual(index.status_code, 200)
        self.assertContains(index, 'data-home-page')
        self.assertNotContains(index, 'name="github_url"')
        self.assertNotContains(index, 'name="project_zip"')
        self.assertNotContains(index, 'name="source" value="sample"')

        analysis = self.client.get(reverse('analyzer:analysis'))
        self.assertEqual(analysis.status_code, 200)
        self.assertContains(analysis, 'name="github_url"')
        self.assertContains(analysis, 'name="project_zip"')
        self.assertNotContains(analysis, 'name="source" value="sample"')

        history = self.client.get(reverse('analyzer:history'))
        self.assertEqual(history.status_code, 200)

        response = self.client.post(reverse('analyzer:analyze'), {'source': 'sample'})
        self.assertEqual(response.status_code, 302)
        scan = Scan.objects.get()
        self.assertEqual(scan.user, user)
        self.assertEqual(response.url, reverse('analyzer:graph_detail', args=[scan.pk]))

        graph = self.client.get(response.url)
        self.assertEqual(graph.status_code, 200)
        self.assertContains(graph, 'id="graph-data"')

    def test_authenticated_login_redirects_to_workspace(self):
        user = get_user_model().objects.create_user(
            username='already-in', password='secret'
        )
        self.client.force_login(user)

        response = self.client.get(reverse('accounts:login'))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('analyzer:index'))

    def test_logout_still_works(self):
        user = get_user_model().objects.create_user(
            username='leaving', password='secret'
        )
        self.client.force_login(user)

        response = self.client.get(reverse('accounts:logout'))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('accounts:login'))
        self.assertNotIn('_auth_user_id', self.client.session)
