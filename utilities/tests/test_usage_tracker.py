import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from utilities import usage_tracker as tracker


class UsageTrackerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / 'usage.sqlite'
        self.file = Path(tmp.name) / 'usage.jsonl'

    def cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            status = tracker.main(['--db', str(self.db), *args])
        return status, out.getvalue(), err.getvalue()

    def test_idempotent_import_and_missing_counts(self):
        self.file.write_text('\n'.join(json.dumps(row | {'date': '2026-12-19'}) for row in [
            dict(id='d1', prompt='dialogue', input_tokens=900, output_tokens=80, cached_tokens=500,
                 reasoning_tokens=20, messages='this should never be stored'),
            dict(id='d2', prompt='dialogue', output_tokens=20),
            dict(id='m1', prompt='memory', input_tokens=120, output_tokens=100),
        ]), encoding='utf-8')
        for _ in range(2):
            self.assertEqual(self.cli('import', str(self.file), '--scope', 'test')[0], 0)
        status, out, err = self.cli('report', '--scope', 'test', '--group', 'prompt')
        self.assertEqual(status, 0)
        self.assertIn('dialogue\tunknown\t2\t900*\t100\t500*\t20*\t?\t?', out)
        self.assertIn('memory\tunknown\t1\t120\t100', out)
        self.assertLess(out.index('dialogue'), out.index('memory'))
        self.assertNotIn(b'this should never be stored', self.db.read_bytes())
        self.assertIn('partial', err)
        self.assertIn('No usage', self.cli('report', '--scope', 'test', '--until', '2026-12-18')[1])

    def test_bad_import_rolls_back(self):
        self.file.write_text('{"id":"ok","date":"2026-12-19"}\n'
                             '{"id":"bad","date":"2026-12-19","input_tokens":true}\n', encoding='utf-8')
        status, _, err = self.cli('import', str(self.file), '--scope', 'test')
        self.assertEqual(status, 1)
        self.assertIn('usage.jsonl:2', err)
        self.assertIn('No usage', self.cli('report', '--scope', 'test')[1])

    def test_openrouter_refresh_replaces_snapshot(self):
        row = dict(date='2026-12-18', endpoint_id='endpoint', provider_name='Example', model='model',
                   requests=4, prompt_tokens=200, completion_tokens=50, cached_tokens=300,
                   reasoning_tokens=15, usage=2, byok_usage_inference=1)
        with patch.dict(os.environ, {'OPENROUTER_MANAGEMENT_KEY': 'not-stored'}):
            with patch.object(tracker, 'activity', side_effect=[[row], [row | {'usage': 3}]]) as activity:
                for _ in range(2):
                    status, _, _ = self.cli('openrouter', '--api-key-hash', 'hash', '--date', '2026-12-18')
                    self.assertEqual(status, 0)
                activity.assert_called_with('not-stored', 'hash', date(2026, 12, 18))
        self.assertIn('model\tUSD\t4\t200\t50\t300\t15\t3\t1', self.cli('report')[1])
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM usage').fetchone(), (1,))
        self.assertNotIn(b'not-stored', self.db.read_bytes())
        self.assertEqual(self.cli('openrouter', '--api-key-hash', 'other')[0], 1)

    def test_missing_charge_does_not_split_prompt_totals(self):
        rows = [dict(id='a', input_tokens=100, cost=0.25, unit='USD'), dict(id='b', input_tokens=200)]
        self.file.write_text('\n'.join(json.dumps(row | dict(date='2026-12-19', prompt='dialogue'))
                                      for row in rows), encoding='utf-8')
        self.assertEqual(self.cli('import', str(self.file), '--scope', 'test')[0], 0)
        out = self.cli('report', '--scope', 'test', '--group', 'prompt', '--sort', 'charge')[1]
        self.assertIn('dialogue\tUSD\t2\t300\t?\t?\t?\t0.25*', out)

    def test_incomparable_costs_not_ranked(self):
        self.file.write_text('\n'.join(json.dumps(dict(id=unit, unit=unit, cost=1, date='2026-12-19'))
                                      for unit in ('USD', 'credits')), encoding='utf-8')
        self.assertEqual(self.cli('import', str(self.file), '--scope', 'mixed')[0], 0)
        self.assertEqual(self.cli('report', '--scope', 'mixed', '--sort', 'charge')[0], 1)

    def test_invalid_dates_fail(self):
        with self.assertRaisesRegex(ValueError, 'YYYY-MM-DD'):
            tracker.iso_day('20261219')
