from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import subprocess
import sys
import shutil
from urllib.error import HTTPError
from urllib.parse import urlsplit

from utilities.check_multiproxy_vision import check
from utilities.setup_multiproxy import PLUGIN, PORTABLE, active_configs, configure_claude_routes, setup


BASE = 'http://127.0.0.1:8000'
SONNET = 'claude-sonnet-4-6'


def entry(task, *others, saved=None):
    return dict(id=task, keys=[task, *others], version=f'version-{task}', savedAis=saved or [])


class RouteProxy:
    def __init__(self, tasks=None, authenticated=True):
        self.authenticated = authenticated
        self.tasks = tasks if tasks is not None else [entry('dialogue', saved=['unrelated-model']), entry('vision'),
                                                       entry('vision_quality'), entry('memory', saved=['keep'])]
        self.models = [['claude-opus-4-8'], ['not-a-claude-model'], [SONNET], ['claude-sonnet-4-5']]
        self.writes = []
        self.refuse = None

    def open(self, request, timeout):
        if isinstance(request, str):
            path = urlsplit(request).path
            responses = {'/health': {'auth_cached': self.authenticated}, '/config/claude-models': {'models': self.models},
                         '/config/routing/live': {'tasks': self.tasks}, '/config/welcome/setup': {'status': 'found'}}
            return BytesIO(json.dumps(responses[path]).encode())
        path = urlsplit(request.full_url).path
        payload = json.loads(request.data)
        self.writes.append((path, payload))
        if path == '/config/skyrimnet-folder':
            return BytesIO(b'{"ok": true}')
        if path != '/config/routing/task':
            raise AssertionError(path)
        if payload['task'] == self.refuse:
            raise HTTPError(request.full_url, 409, 'stale', {}, None)
        row = next(row for row in self.tasks if row['id'] == payload['task'])
        if row['version'] != payload['version']:
            raise AssertionError('Setup did not send the current route version')
        row['savedAis'] = payload['ais']
        row['version'] += '-saved'
        return BytesIO(json.dumps({'tasks': self.tasks}).encode())


class MultiProxySetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.mod = self.root / 'mods' / 'Efficient'
        self.config = self.mod / PLUGIN / 'config'
        self.config.mkdir(parents=True)
        (self.mod / 'SkyrimNet.esp').touch()
        (self.mod / 'SKSE/Plugins/SkyrimNet.dll').touch()
        self.overwrite = self.root / 'overwrite' / PLUGIN / 'config'
        self.overwrite.mkdir(parents=True)
        (self.root / 'ModOrganizer.ini').write_text('selected_profile=@ByteArray(Default)\n')
        self.modlist = self.root / 'profiles/Default/modlist.txt'
        self.modlist.parent.mkdir(parents=True)
        self.modlist.write_text('-Old SkyrimNet\n+Efficient\n')
        self.providers = self.config / 'Providers.yaml'
        self.providers.write_text('providers: []\n')
        self.settings = self.overwrite / 'OpenRouter.yaml'
        self.settings.write_text('openrouter:\n  variants:\n    memory: {model_name: original}\n')
        (self.config / 'OpenRouter.yaml').write_text('shadowed\n')

    def test_isolated_launcher_loads_sibling_tools_from_installed_mod(self):
        tools = self.mod / 'EfficientPrompts-Tools'
        tools.mkdir()
        source = Path(__file__).resolve().parents[1]
        for name in ('setup_multiproxy.py', 'configure_multiproxy_vision.py', 'check_multiproxy_vision.py'):
            shutil.copyfile(source / name, tools / name)
        command = [sys.executable, '-I', '-S', '-B', str(tools / 'setup_multiproxy.py'), '--claude', '--help']
        result = subprocess.run(command, cwd=self.root, capture_output=True, text=True, check=True)
        self.assertIn('--port', result.stdout)
        self.assertEqual(result.stderr, '')

    def test_vr_bootstrap_needs_no_auth_and_configures_winning_ini(self):
        import yaml

        program = self.mod / PORTABLE
        program.mkdir(parents=True)
        (program / 'multiproxy.py').touch()
        ini = self.overwrite.parents[1] / 'SkyrimNetMultiProxy.ini'
        ini.write_text('old ini')
        proxy = RouteProxy(authenticated=False)
        with patch('utilities.setup_multiproxy.start_portable', return_value=self.root):
            setup(self.mod, [self.root], opener=proxy, claude=True, interactive=True)
            setup(self.mod, [self.root], opener=proxy, claude=True, interactive=True)
        block = yaml.safe_load(self.settings.read_text())['openrouter']
        providers = yaml.safe_load(self.providers.read_text())['providers']
        self.assertEqual(block['variants']['memory']['model_name'], 'multiproxy/memory')
        self.assertEqual(block['variants']['vision_quality']['model_name'], 'multiproxy/vision-quality')
        self.assertEqual(block['variants']['decisions']['model_params'][0]['provider_id'], 'efficient-claude-vr-decisions')
        self.assertEqual([row['api_style'] for row in providers], ['chat', 'systemone'])
        self.assertIn('ProxyScript=', ini.read_text(encoding='utf-16'))
        self.assertEqual(ini.with_suffix('.ini.efficient.bak').read_text(), 'old ini')
        self.assertTrue(all(path == '/config/skyrimnet-folder' for path, _ in proxy.writes))

    def test_registers_active_settings_and_preserves_shadowed_file(self):
        try:
            import yaml
        except ImportError:
            self.skipTest('PyYAML not installed')
        requests = []

        class Proxy:
            def open(self, request, timeout):
                requests.append(request)
                return BytesIO(b'{"status":"not-found"}' if isinstance(request, str) else b'{"ok":true}')

        self.assertEqual(setup(self.mod, [self.root], opener=Proxy()), 'http://127.0.0.1:8000')
        self.assertEqual(requests[1].full_url, 'http://127.0.0.1:8000/config/skyrimnet-folder')
        self.assertEqual(json.loads(requests[1].data), {'path': str(self.overwrite.parent)})
        self.assertEqual((self.config / 'OpenRouter.yaml').read_text(), 'shadowed\n')
        variants = yaml.safe_load(self.settings.read_text())['openrouter']['variants']
        self.assertEqual(variants['memory'], {'model_name': 'original'})
        self.assertEqual(variants['vision_quality']['model_name'], 'multiproxy/vision-quality')
        self.assertEqual(yaml.safe_load(self.providers.read_text())['providers'][0]['id'], 'efficient-multiproxy-vision')
        self.assertTrue(self.providers.with_name('Providers.yaml.before-multiproxy-vision.bak').is_file())

    def test_disabled_mod_is_not_configured(self):
        self.modlist.write_text('-Efficient\n')
        with self.assertRaisesRegex(ValueError, 'No active'):
            active_configs(self.mod, [self.root])

    def test_no_skyrim_settings_changes_when_registration_fails(self):
        try:
            import yaml
        except ImportError:
            self.skipTest('PyYAML not installed')
        before = self.settings.read_bytes(), self.providers.read_bytes()

        class Proxy:
            def open(self, request, timeout):
                return BytesIO(b'{"status":"not-found"}' if isinstance(request, str) else b'{"ok":false}')

        with self.assertRaisesRegex(ValueError, 'did not accept'):
            setup(self.mod, [self.root], opener=Proxy())
        self.assertEqual((self.settings.read_bytes(), self.providers.read_bytes()), before)

    def test_claude_sets_default_and_vision_but_preserves_explicit_variants(self):
        import yaml

        proxy = RouteProxy()
        setup(self.mod, [self.root], opener=proxy, claude=True)
        block = yaml.safe_load(self.settings.read_text())['openrouter']
        self.assertEqual(block['model_name'], 'multiproxy/dialogue')
        self.assertEqual(block['variants']['memory'], {'model_name': 'original'})
        self.assertEqual(block['variants']['vision']['model_name'], 'multiproxy/vision')
        self.assertEqual(block['variants']['vision_quality']['model_name'], 'multiproxy/vision-quality')

    def test_stale_later_route_leaves_skyrim_yaml_unchanged(self):
        before = self.settings.read_bytes(), self.providers.read_bytes()
        proxy = RouteProxy()
        proxy.refuse = 'vision'
        with self.assertRaises(HTTPError):
            setup(self.mod, [self.root], opener=proxy, claude=True)
        self.assertEqual((self.settings.read_bytes(), self.providers.read_bytes()), before)
        self.assertEqual(proxy.tasks[0]['savedAis'], [SONNET])

    def test_missing_auth_prevents_registration_and_yaml_changes(self):
        before = self.settings.read_bytes(), self.providers.read_bytes()
        proxy = RouteProxy(authenticated=False)
        with self.assertRaisesRegex(ValueError, 'not connected'):
            setup(self.mod, [self.root], opener=proxy, claude=True)
        self.assertEqual(proxy.writes, [])
        self.assertEqual((self.settings.read_bytes(), self.providers.read_bytes()), before)

    def test_original_403_and_both_corrected_clients_against_upstream_guard(self):
        source = Path(__file__).resolve().parents[2] / 'vendor/multiproxy/multiproxy/local_guard.py'
        if not source.is_file():
            self.skipTest('Run git submodule update --init for the upstream request-guard regression')
        spec = spec_from_file_location('multiproxy_local_guard', source)
        guard = module_from_spec(spec)
        spec.loader.exec_module(guard)
        requests = []

        class GuardedProxy(RouteProxy):
            def open(self, request, timeout):
                if isinstance(request, str):
                    return super().open(request, timeout)
                path = urlsplit(request.full_url).path
                headers = {name.lower().encode(): value for name, value in request.header_items()}
                headers.update({b'host': '127.0.0.1:8000', b'content-length': str(len(request.data))})
                legacy = {name: value for name, value in headers.items() if name != b'x-multiproxy'}
                refusals = (guard.refusal('POST', path, legacy, 8000), guard.refusal('POST', path, headers, 8000))
                requests.append((path, *refusals))
                if path == '/config/routing/test':
                    return BytesIO(b'{"ok":true,"line":"Claude Sonnet answered"}')
                return super().open(request, timeout)

        proxy = GuardedProxy()
        setup(self.mod, [self.root], opener=proxy, claude=True)
        self.assertEqual(check(8000, 'Claude Sonnet', opener=proxy), 0)
        self.assertEqual([path for path, _, _ in requests].count('/config/routing/test'), 2)
        self.assertEqual(len(requests), 6)
        for path, legacy, corrected in requests:
            with self.subTest(path=path):
                self.assertEqual((legacy[0], legacy[2]), (403, 'missing X-MultiProxy header'))
                self.assertIsNone(corrected)


class ClaudeRouteTests(unittest.TestCase):
    def test_sonnet_only_versioned_saves_and_idempotence(self):
        proxy = RouteProxy()
        self.assertEqual(configure_claude_routes(proxy, BASE), SONNET)
        self.assertEqual(proxy.writes, [('/config/routing/task', {'task': task, 'version': f'version-{task}',
                                                                 'ais': [SONNET], 'how': 'order'})
                                        for task in ('dialogue', 'vision', 'vision_quality')])
        self.assertEqual(proxy.tasks[-1]['savedAis'], ['keep'])
        self.assertEqual(configure_claude_routes(proxy, BASE), SONNET)
        self.assertEqual(len(proxy.writes), 3)

    def test_validates_all_groups_before_any_save(self):
        proxy = RouteProxy([entry('vision'), entry('vision_quality'), entry('dialogue', 'combat')])
        with self.assertRaisesRegex(ValueError, 'groups combat, dialogue'):
            configure_claude_routes(proxy, BASE)
        self.assertEqual(proxy.writes, [])

    def test_missing_task_and_missing_sonnet_prevent_all_saves(self):
        proxy = RouteProxy([entry('dialogue'), entry('vision')])
        with self.assertRaisesRegex(ValueError, 'did not find vision_quality'):
            configure_claude_routes(proxy, BASE)
        proxy.models = [['claude-opus-4-8']]
        with self.assertRaisesRegex(ValueError, 'did not list a Claude Sonnet model'):
            configure_claude_routes(proxy, BASE)
        self.assertEqual(proxy.writes, [])

    def test_group_containing_only_requested_tasks_saves_once(self):
        proxy = RouteProxy([entry('dialogue'), entry('vision', 'vision_quality')])
        configure_claude_routes(proxy, BASE)
        self.assertEqual([body['task'] for _, body in proxy.writes], ['dialogue', 'vision'])
