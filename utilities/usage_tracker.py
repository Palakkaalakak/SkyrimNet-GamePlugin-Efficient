"""Local SkyrimNet usage reporting; no changes to the engine or inference requests."""

import argparse
import json
import os
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

ACTIVITY_URL = 'https://openrouter.ai/api/v1/activity'
UNKNOWN = '(unattributed)'
METRICS = ('requests', 'input', 'output', 'cached', 'reasoning', 'charge', 'byok', 'cache_write')


class NoRedirect(HTTPRedirectHandler):
    """Do not forward the bearer key if the configured origin redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def activity(key, key_hash, day):
    params = {'api_key_hash': key_hash}
    if day:
        params['date'] = day.isoformat()
    request = Request(f'{ACTIVITY_URL}?{urlencode(params)}', headers={
        'Authorization': f'Bearer {key}', 'Accept': 'application/json',
    })
    with build_opener(NoRedirect()).open(request, timeout=30) as response:
        body = json.load(response, parse_float=Decimal)
    if not isinstance(body, dict) or not isinstance(body.get('data'), list):
        raise ValueError('Expected an OpenRouter activity object with a data array')
    return body['data']


def label(value, field, default=None):
    if value is None and default is not None:
        return default
    if not isinstance(value, str) or not value.strip() or len(value) > 256 or not value.isprintable():
        raise ValueError(f'{field} must be a non-empty printable string (max 256 characters)')
    return value


def amount(record, field, currency=False):
    value = record.get(field)
    if value is None:
        return None
    if currency and type(value) in (int, Decimal):
        value = Decimal(value)
        if value.is_finite() and value >= 0:
            return str(value)
    if not currency and type(value) is int and 0 <= value < 2**63:
        return value
    raise ValueError(f'{field} must be a finite nonnegative {"number" if currency else "integer"}')


def iso_day(value):
    day = date.fromisoformat(value)
    if value != day.isoformat():
        raise ValueError('date must use YYYY-MM-DD')
    return day


def normalized(row, provider_snapshot=False):
    if not isinstance(row, dict):
        raise ValueError('expected a JSON object')
    day = iso_day(label(row.get('date'), 'date')).isoformat()
    model = label(row.get('model'), 'model', UNKNOWN)
    if provider_snapshot:
        endpoint = label(row.get('endpoint_id'), 'endpoint_id')
        identity = json.dumps([day, model, endpoint], separators=(',', ':'))
        dimensions = ('OpenRouter', label(row.get('provider_name'), 'provider_name', UNKNOWN), model, UNKNOWN, UNKNOWN)
        metrics = [amount(row, field, field in ('usage', 'byok_usage_inference')) for field in (
            'requests', 'prompt_tokens', 'completion_tokens', 'cached_tokens', 'reasoning_tokens',
            'usage', 'byok_usage_inference',
        )]
        if any(v is None for v in metrics):
            raise ValueError('OpenRouter activity row is missing required usage metrics')
        if model == UNKNOWN:
            raise ValueError('OpenRouter activity row is missing its model')
        return (identity, day, *dimensions, 'USD', *metrics, None)

    identity = label(row.get('id'), 'id')
    source = label(row.get('provider'), 'provider', UNKNOWN)
    dimensions = ('Request capture', source, model, label(row.get('variant'), 'variant', UNKNOWN),
                  label(row.get('prompt'), 'prompt', UNKNOWN))
    charge = amount(row, 'cost', currency=True)
    unit = label(row.get('unit'), 'unit') if charge is not None else 'unknown'
    metrics = [amount(row, field) for field in ('input_tokens', 'output_tokens', 'cached_tokens', 'reasoning_tokens')]
    return (identity, day, *dimensions, unit, 1, *metrics, charge, None, amount(row, 'cache_write_tokens'))


SCHEMA = '''CREATE TABLE IF NOT EXISTS usage (
    scope TEXT, id TEXT, day TEXT, dataset TEXT, provider TEXT, model TEXT,
    variant TEXT, prompt TEXT, unit TEXT, requests INTEGER, input INTEGER,
    output INTEGER, cached INTEGER, reasoning INTEGER, charge TEXT, byok TEXT, cache_write INTEGER,
    PRIMARY KEY (scope, id)
)'''
UPSERT = '''INSERT OR REPLACE INTO usage
    (scope, id, day, dataset, provider, model, variant, prompt, unit, requests, input, output, cached, reasoning, charge, byok, cache_write)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)'''


def capture_rows(paths):
    for path in paths:
        with path.open(encoding='utf-8-sig') as source:
            for n, line in enumerate(source, 1):
                if line.strip():
                    try:
                        yield normalized(json.loads(line, parse_float=Decimal))
                    except ValueError as error:
                        raise ValueError(f'{path.name}:{n}: {error}') from None


def multiproxy_path(explicit):
    if explicit is not None:
        return explicit.resolve()
    settings = os.environ.get('MULTIPROXY_SETTINGS_DIR', '').strip()
    if settings:
        return (Path(settings) / 'speed_history.db').resolve()
    raise ValueError('Pass the MultiProxy speed_history.db path or set MULTIPROXY_SETTINGS_DIR')


def multiproxy_rows(path, subscription_only=False):
    # No server calls, credentials, raw prompts, request log files, or changes to the source.
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
        db.execute('PRAGMA query_only = ON')
        columns = {row[1] for row in db.execute('PRAGMA table_info(speed_history)')}
        required = {'ts', 'model', 'provider', 'tokens_in', 'out_tokens'}
        if not required <= columns:
            raise ValueError('No compatible MultiProxy speed_history table; use the MultiProxy 5.1+ settings database')
        optional = ('job', 'task_kind', 'cost', 'cost_note', 'facts_json')
        fields = ', '.join(name if name in columns else f'NULL AS {name}' for name in optional)
        for rid, ts, model, provider, tin, tout, job, kind, cost, note, raw in db.execute(
            f'SELECT rowid, ts, model, provider, tokens_in, out_tokens, {fields} FROM speed_history'
        ):
            try:
                facts = json.loads(raw) if raw else {}
            except (ValueError, TypeError):
                facts = {}
            facts = facts if isinstance(facts, dict) else {}
            paid = facts.get('paid')
            if subscription_only and paid != 'subscription':
                continue
            counters = facts.get('tokens')
            counters = counters if isinstance(counters, dict) else {}
            read = amount(counters, 'cache_read')
            write = amount(counters, 'cache_write')
            if provider == 'Claude' and tin is not None:
                # Anthropic input_tokens excludes cache reads and writes. Other routes already include them.
                tin += (read or 0) + (write or 0)
            # No imputed API cost for a subscription. Accept only reported metered charges.
            reported = Decimal(str(cost)) if cost is not None and note == 'reported by the AI' and paid != 'subscription' else None
            day = datetime.fromtimestamp(ts, timezone.utc).date().isoformat()
            dimensions = ('MultiProxy', label(provider or None, 'provider', UNKNOWN), label(model or None, 'model', UNKNOWN),
                          label(job or kind or None, 'task', UNKNOWN), UNKNOWN)
            metrics = dict(input_tokens=tin, output_tokens=tout)
            yield (f'{rid}:{ts!r}', day, *dimensions, 'USD' if reported is not None else 'unknown', 1,
                   amount(metrics, 'input_tokens'), amount(metrics, 'output_tokens'), read,
                   amount(counters, 'reasoning'), amount({'cost': reported}, 'cost', currency=True), None, write)


def report(db, args):
    from_day = args.since.isoformat() if args.since else '0001-01-01'
    to_day = args.until.isoformat() if args.until else '9999-12-31'
    if from_day > to_day:
        raise ValueError('--since cannot be after --until')
    units = {row[0] for row in db.execute(
        'SELECT DISTINCT unit FROM usage WHERE scope = ? AND day BETWEEN ? AND ? AND unit != ?',
        (args.scope, from_day, to_day, 'unknown'),
    )}
    if args.sort in ('charge', 'byok') and len(units) > 1:
        raise ValueError('Cannot rank unlike billing units; use a separate scope per provider or sort by tokens')

    only_unit = next(iter(units)) if len(units) == 1 else None

    # Grouping identifiers come exclusively from the CLI choices below.
    rows = db.execute(f'''SELECT {args.group}, unit, requests, input, output, cached, reasoning, charge, byok, cache_write
                         FROM usage WHERE scope = ? AND day BETWEEN ? AND ?''', (args.scope, from_day, to_day))
    bins = defaultdict(lambda: [(0, 0) for _ in METRICS])
    for group, unit, *values in rows:
        # Track known/unknown independently; unknown never means zero.
        totals = bins[group, only_unit if unit == 'unknown' and only_unit else unit]
        for i, value in enumerate(values):
            total, missing = totals[i]
            if value is None:
                totals[i] = (total, missing + values[0])
            else:
                totals[i] = (total + (Decimal(value) if i in (5, 6) else value), missing)
    if not bins:
        print('No usage in this scope/date range.')
        return

    def score(totals):
        if args.sort == 'tokens':
            return totals[1][0] + totals[2][0]
        return totals[METRICS.index(args.sort)][0]

    def display(pair, requests):
        value, missing = pair
        if missing == requests:
            return '?' if requests else '0'
        text = format(value, 'f') if isinstance(value, Decimal) else str(value)
        return f'{text}*' if missing else text

    print('\t'.join((args.group, 'unit', *METRICS)))
    ordered = sorted(bins.items(), key=lambda item: (-score(item[1]), item[0]))
    for (group, unit), totals in ordered:
        print('\t'.join((group, unit, *(display(pair, totals[0][0]) for pair in totals))))
    print('?: not reported; *: partial total. Cache reads, writes and reasoning are breakdowns, not added to total tokens.', file=sys.stderr)


def parser():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument('--db', type=Path, default=Path('skyrimnet-usage.sqlite3'))
    commands = options.add_subparsers(dest='command', required=True)
    pull = commands.add_parser('openrouter', help='Update history from OpenRouter with one non-inference API call')
    pull.add_argument('--api-key-hash', required=True, help='Hash of the SkyrimNet-only API key (not the secret)')
    pull.add_argument('--date', type=iso_day)
    pull.add_argument('--scope', default='openrouter', help='Report label, bound to this key hash')
    capture = commands.add_parser('import', help='Import normalized per-attempt JSONL records')
    capture.add_argument('files', type=Path, nargs='+')
    capture.add_argument('--scope', required=True, help='Run label; use different scopes for before and after')
    proxy = commands.add_parser('multiproxy', help='Import the existing MultiProxy speeds database read-only')
    proxy.add_argument('history', type=Path, nargs='?', help='Path to speed_history.db')
    proxy.add_argument('--scope', default='multiproxy')
    proxy.add_argument('--subscription-only', action='store_true', help='Include only attempts marked subscription')
    view = commands.add_parser('report', help='Rank aggregated spend or token usage')
    view.add_argument('--scope', default='openrouter')
    view.add_argument('--group', choices=('model', 'provider', 'variant', 'prompt', 'day'), default='model')
    view.add_argument('--sort', choices=('tokens', *METRICS), default='tokens')
    view.add_argument('--since', type=iso_day)
    view.add_argument('--until', type=iso_day)
    return options


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        scope = label(args.scope, 'scope')
        if args.command == 'multiproxy':
            history = multiproxy_path(args.history)
            if history == args.db.resolve() or (args.db.exists() and history.exists() and args.db.samefile(history)):
                raise ValueError('Tracker --db must differ from the MultiProxy history source')
        with closing(sqlite3.connect(args.db)) as db, db:
            db.execute(SCHEMA)
            if 'cache_write' not in {row[1] for row in db.execute('PRAGMA table_info(usage)')}:
                db.execute('ALTER TABLE usage ADD COLUMN cache_write INTEGER')
            db.execute('CREATE TABLE IF NOT EXISTS scopes (name TEXT PRIMARY KEY, source TEXT NOT NULL)')
            binding = db.execute('SELECT source FROM scopes WHERE name = ?', (scope,)).fetchone()
            if args.command == 'report':
                report(db, args)
                return 0
            if args.command == 'multiproxy':
                source = f'multiproxy:{history}:{args.subscription_only}'
            elif args.command == 'openrouter':
                source = f'openrouter:{args.api_key_hash}'
            else:
                source = 'request-capture'
            if binding and binding[0] != source:
                raise ValueError('Scope already binds a different source; choose a new --scope to prevent double counting')
            db.execute('INSERT OR IGNORE INTO scopes VALUES (?, ?)', (scope, source))
            if args.command == 'openrouter':
                key = os.environ.get('OPENROUTER_MANAGEMENT_KEY')
                if not key:
                    raise ValueError('Set OPENROUTER_MANAGEMENT_KEY to a read-only management key')
                rows = (normalized(row, provider_snapshot=True) for row in activity(key, args.api_key_hash, args.date))
            elif args.command == 'multiproxy':
                rows = multiproxy_rows(history, args.subscription_only)
            else:
                rows = capture_rows(args.files)
            cursor = db.executemany(UPSERT, ((scope, *row) for row in rows))
            print(f'Updated {cursor.rowcount} rows in {scope}.')
        return 0
    except HTTPError as error:
        print(f'OpenRouter activity returned HTTP {error.code}. Check read access and key hash.', file=sys.stderr)
    except (ValueError, OSError, sqlite3.Error, InvalidOperation, URLError) as error:
        print(f'Usage tracker: {error}', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
