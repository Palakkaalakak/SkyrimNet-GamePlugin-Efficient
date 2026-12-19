"""Connect SkyrimNet's two image variants to an existing loopback MultiProxy provider."""

import argparse
import os
import re
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

VISION_MODELS = {'vision': 'multiproxy/vision', 'vision_quality': 'multiproxy/vision-quality'}


def select_provider(providers, port, provider_id):
    matches = []
    for item in providers:
        if not isinstance(item, dict) or not isinstance(item.get('id'), str):
            continue
        if provider_id and item['id'] != provider_id:
            continue
        try:
            address = urlsplit(item.get('endpoint') or '')
            if (address.scheme == 'http' and address.hostname in ('localhost', '127.0.0.1', '::1')
                    and address.port == port and address.path == '/v1/chat/completions'
                    and not any((address.username, address.password, address.query, address.fragment))
                    and item.get('api_style', 'chat') == 'chat'):
                matches.append(item['id'])
        except (ValueError, TypeError):
            continue
    if len(matches) != 1:
        raise ValueError('Expected one loopback MultiProxy Chat Completions provider. Add it in SkyrimNet first, or select its ID with --provider-id.')
    return matches[0]


def assign_model(entry, model, provider, task):
    if not isinstance(entry, dict):
        raise ValueError(f'Expected a settings object for {task}')
    entry = dict(entry)  # A YAML anchor may share the old object with another task.
    params = entry.get('model_params') or []
    if not isinstance(params, list) or (params and not isinstance(params[0], dict)):
        raise ValueError(f'Unexpected model_params in {task}')
    entry['model_name'] = model
    entry['model_params'] = [{**(params[0] if params else {}), 'name': model, 'provider_id': provider}]
    return entry


def assign_vision(config, provider, *, dialogue=False):
    block = config['openrouter']
    variants = block['variants']
    if not isinstance(variants, dict):
        raise ValueError('Expected openrouter.variants in OpenRouter.yaml')
    updated = {variant: assign_model(variants.get(variant, {}), model, provider, variant)
               for variant, model in VISION_MODELS.items()}
    if dialogue:
        config['openrouter'] = {**assign_model(block, 'multiproxy/dialogue', provider, 'dialogue'),
                                'variants': {**variants, **updated}}
    else:
        variants.update(updated)


def assign_vr(config, provider, decisions):
    assign_vision(config, provider, dialogue=True)
    variants = config['openrouter']['variants']
    for task, entry in list(variants.items()):
        if task.casefold() == 'decisions':
            variants[task] = assign_model(entry, 'multiproxy/decisions', decisions, task)
        elif re.fullmatch(r'[A-Za-z0-9_-]+', task) and isinstance(entry, dict):
            alias = 'multiproxy/' + task.lower() if task not in VISION_MODELS else VISION_MODELS[task]
            variants[task] = assign_model(entry, alias, provider, task)
    if not any(task.casefold() == 'decisions' for task in variants):
        variants['decisions'] = assign_model({}, 'multiproxy/decisions', decisions, 'decisions')


def vr_providers(providers, port):
    specs = [('efficient-claude-vr', 'Claude for Skyrim VR', 'chat', '/v1/chat/completions'),
             ('efficient-claude-vr-decisions', 'Claude for Skyrim VR Decisions', 'systemone', '/v1/systemone')]
    ids = {spec[0] for spec in specs}
    return [row for row in providers if not isinstance(row, dict) or row.get('id') not in ids] + [
        dict(id=key, name=name, endpoint=f'http://127.0.0.1:{port}{path}', api_key='', api_style=style, builtin=False)
        for key, name, style, path in specs]


def save_settings(path, original, output):
    backup = path.with_name(path.name + '.before-multiproxy-vision.bak')
    with NamedTemporaryFile(dir=path.parent, delete=False) as staging:
        temporary = Path(staging.name)
    try:
        temporary.write_bytes(output)
        if path.read_bytes() != original:
            raise ValueError('Settings changed during setup; close Skyrim and try again')
        if not backup.exists():
            with backup.open('xb') as output_file:
                output_file.write(original)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def configure(config_dir, port, provider_id=None, apply=False, *, providers_path=None, create_provider=False, dialogue=False, vr=False):
    import yaml

    path = config_dir / 'OpenRouter.yaml'
    providers_path = providers_path or config_dir / 'Providers.yaml'
    original = path.read_bytes()
    original_providers = providers_path.read_bytes()
    try:
        config = yaml.safe_load(original)
        doc = yaml.safe_load(original_providers)
        providers = doc['providers']
        if not isinstance(providers, list):
            raise TypeError('providers')
        if vr:
            provider = 'efficient-claude-vr'
            doc = {**doc, 'providers': vr_providers(providers, port)}
            assign_vr(config, provider, 'efficient-claude-vr-decisions')
        else:
            try:
                provider = select_provider(providers, port, provider_id)
            except ValueError:
                provider = 'efficient-multiproxy-vision'
                candidate = dict(id=provider, name='MultiProxy', endpoint=f'http://127.0.0.1:{port}/v1/chat/completions',
                                 api_key='', api_style='chat', builtin=False)
                if not create_provider or provider_id or any(isinstance(row, dict) and row.get('id') == provider for row in providers):
                    raise
                select_provider([*providers, candidate], port, None)  # Reject ambiguous existing providers.
                doc = {**doc, 'providers': [*providers, candidate]}
            assign_vision(config, provider, dialogue=dialogue)
        if not apply:
            return 'Preview only. Use --apply to save the assignments.', provider
        pending = [(file, data, yaml.safe_dump(new, sort_keys=False, allow_unicode=True).encode('utf-8'))
                   for file, data, new in ((providers_path, original_providers, doc), (path, original, config))
                   if new != yaml.safe_load(data)]
    except (TypeError, KeyError, yaml.YAMLError) as error:
        raise ValueError('Could not read the expected SkyrimNet settings structure') from error
    if not pending:
        return 'Already configured; no files written.', provider
    for file, data, output in pending:
        save_settings(file, data, output)
    tasks = 'Dialogue and vision' if dialogue else 'Vision'
    return f'{tasks} configured. Backups saved beside changed settings files.', provider


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config_dir', type=Path, help='The active SkyrimNet config folder containing OpenRouter.yaml and Providers.yaml')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--provider-id')
    parser.add_argument('--apply', action='store_true', help='Save configuration. Close Skyrim before using this option.')
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')
    try:
        message, provider = configure(args.config_dir, args.port, args.provider_id, args.apply)
        print(message)
        for name, model in VISION_MODELS.items():
            print(f'{name} -> {provider} / {model}')
    except ImportError:
        print('PyYAML is required: py -m pip install PyYAML', file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f'Vision setup: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
