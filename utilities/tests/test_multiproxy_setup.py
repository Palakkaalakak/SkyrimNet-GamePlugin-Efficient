from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from utilities.setup_multiproxy import PLUGIN, active_configs, setup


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
