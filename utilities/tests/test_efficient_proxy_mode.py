import ast
from pathlib import Path
import unittest

from utilities import efficient_proxy_mode as mode
from utilities.patch_multiproxy import patch


class EfficientModeTests(unittest.TestCase):
    def test_only_explicit_boolean_opt_in(self):
        for value in (None, False, 'true', 1, [], {}):
            self.assertFalse(mode.enabled({mode.KEY: value}))
        self.assertFalse(mode.enabled({'openai_api_key': 'already configured'}))
        self.assertTrue(mode.enabled({mode.KEY: True}))

    def test_model_allowlist_validates_actual_provider(self):
        aliases = ['claude-sonnet-5-5', 'openai/gpt-4o', 'claude-sonnet-4-6', 'claude-local', 'claude/a', 'multiproxy/vision']
        service = lambda name: 'openai' if name == 'claude-local' else 'claude'
        self.assertEqual(mode.models(aliases, service), [aliases[0], aliases[2]])

    def test_provider_paths_do_not_break_claude_setup_or_vision(self):
        for path in ('/v1/models', '/v1/chat/completions', '/config/claude-models', '/config/efficient-provider-mode',
                     '/config/routing/test', '/config/skyrimnet-folder'):
            self.assertFalse(mode.blocked_path(path), path)
        for path in ('/config/openai-key', '/config/ollama-models', '/v1/audio/speech', '/config/local-models/start'):
            self.assertTrue(mode.blocked_path(path), path)

    def test_pinned_source_patch_and_guard(self):
        source = Path(__file__).resolve().parents[2] / 'vendor/multiproxy/multiproxy/multiproxy.py'
        if not source.is_file():
            self.skipTest('Initialize the MultiProxy submodule first')
        changed = patch(source.read_text(encoding='utf-8'))
        self.assertIn('app.add_middleware(local_guard.LocalGuard', changed)
        self.assertIn('async def efficient_provider_mode(', changed)
        self.assertIn('await call_jev_stand_in(model, req.state, questions, request_id, via=via, claude_only=True)', changed)
        ast.parse(changed)

    def test_economy_never_selects_premium_and_uses_task_policy(self):
        catalog = [{'id': 'claude-opus-5-5'}, {'id': 'claude-sonnet-4-6'},
                   {'id': 'claude-fable-5-2'}, {'id': 'claude-haiku-4-5'}]
        for task in ('vision', 'decisions', 'meta', 'universaltranslator', 'action_evaluation'):
            self.assertEqual(mode.economy_model(task, catalog), 'claude-haiku-4-5')
        for task in ('dialogue', 'memory', 'vision_quality', 'new-addon'):
            self.assertEqual(mode.economy_model(task, catalog), 'claude-sonnet-4-6')
        self.assertEqual(mode.economy_model('vision', catalog[:2]), 'claude-sonnet-4-6')
        self.assertTrue(mode.economy_model('vision', catalog[:1]).startswith('claude-haiku-'))

    def test_orange_dashboard_replaces_provider_wizard(self):
        page = mode.vr_dashboard()
        self.assertIn('<title>Claude for Skyrim VR</title>', page)
        self.assertIn('--orange:', page)
        self.assertIn('Enable other providers', page)
        self.assertNotIn('Choose a provider', page)
