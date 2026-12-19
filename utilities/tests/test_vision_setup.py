from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from utilities.configure_multiproxy_vision import VISION_MODELS, assign_vision, configure, select_provider

PROVIDER = {'id': 'multi', 'endpoint': 'http://127.0.0.1:8000/v1/chat/completions', 'api_style': 'chat'}


class VisionSetupTests(unittest.TestCase):
    def test_only_vision_variants_change_even_with_shared_yaml_nodes(self):
        shared = {'model_name': 'old', 'timeout': 42, 'model_params': [{'temperature': 0.3}]}
        variants = {'vision': shared, 'memory': shared, 'decisions': {'model_name': 'other'}}
        before = deepcopy(variants)
        assign_vision({'openrouter': {'variants': variants}}, 'multi')
        for key, name in VISION_MODELS.items():
            self.assertEqual(variants[key]['model_name'], name)
            self.assertEqual(variants[key]['model_params'][0]['provider_id'], 'multi')
        self.assertEqual(variants['vision']['timeout'], 42)
        self.assertEqual(variants['vision']['model_params'][0]['temperature'], 0.3)
        self.assertEqual(variants['memory'], before['memory'])
        self.assertEqual(variants['decisions'], before['decisions'])

    def test_provider_must_be_local_chat_route_and_unambiguous(self):
        wrong = [dict(PROVIDER, endpoint='http://example.com:8000/v1/chat/completions'),
                 dict(PROVIDER, endpoint='http://127.0.0.1:8000/v1/systemone')]
        with self.assertRaises(ValueError):
            select_provider(wrong, 8000, None)
        with self.assertRaises(ValueError):
            select_provider([PROVIDER, dict(PROVIDER, id='second')], 8000, None)
        self.assertEqual(select_provider([PROVIDER, dict(PROVIDER, id='second')], 8000, 'second'), 'second')

    def test_preview_backup_and_reapply(self):
        try:
            import yaml
        except ImportError:
            self.skipTest('PyYAML not installed')
        with TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / 'OpenRouter.yaml'
            before = b'# keep as backup\nopenrouter:\n  variants:\n    memory: {model_name: old}\n'
            config.write_bytes(before)
            providers = root / 'Providers.yaml'
            providers.write_text(yaml.safe_dump({'providers': [PROVIDER]}), encoding='utf-8')
            provider_bytes = providers.read_bytes()
            backup = root / 'OpenRouter.yaml.before-multiproxy-vision.bak'
            configure(root, 8000)
            self.assertEqual(config.read_bytes(), before)
            self.assertFalse(backup.exists())
            configure(root, 8000, apply=True)
            self.assertEqual(backup.read_bytes(), before)
            self.assertEqual(providers.read_bytes(), provider_bytes)
            after = config.read_bytes()
            self.assertIn(b'multiproxy/vision-quality', after)
            self.assertIn('Already configured', configure(root, 8000, apply=True)[0])
            self.assertEqual(config.read_bytes(), after)
