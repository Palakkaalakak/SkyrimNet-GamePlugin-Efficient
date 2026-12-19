"""Connect SkyrimNet's two image variants to an existing loopback MultiProxy provider."""

import argparse
import os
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


def assign_vision(config, provider):
    variants = config['openrouter']['variants']
    if not isinstance(variants, dict):
        raise ValueError('Expected openrouter.variants in OpenRouter.yaml')
    for variant, model in VISION_MODELS.items():
        entry = variants.get(variant, {})
        if not isinstance(entry, dict):
            raise ValueError(f'Expected a settings object for {variant}')
        entry = dict(entry)  # A YAML anchor may share the old object with another task.
        params = entry.get('model_params') or []
        if not isinstance(params, list) or (params and not isinstance(params[0], dict)):
            raise ValueError(f'Unexpected model_params in {variant}')
        entry['model_name'] = model
        entry['model_params'] = [{**(params[0] if params else {}), 'name': model, 'provider_id': provider}]
        variants[variant] = entry


def configure(config_dir, port, provider_id=None, apply=False):
    import yaml

    path = config_dir / 'OpenRouter.yaml'
    original = path.read_bytes()
    try:
        config = yaml.safe_load(original)
        providers = yaml.safe_load((config_dir / 'Providers.yaml').read_bytes())['providers']
        provider = select_provider(providers, port, provider_id)
        assign_vision(config, provider)
    except (TypeError, KeyError, yaml.YAMLError) as error:
        # Do not print YAML diagnostics; they may include API keys.
        raise ValueError('Could not read the expected SkyrimNet settings structure') from error
    if not apply:
        return 'Preview only. Use --apply to write the two assignments.', provider
    if config == yaml.safe_load(original):
        return 'Already configured; no files written.', provider
    backup = path.with_name('OpenRouter.yaml.before-multiproxy-vision.bak')
    output = yaml.safe_dump(config, sort_keys=False, allow_unicode=True).encode('utf-8')
    with NamedTemporaryFile(dir=config_dir, delete=False) as staging:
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
    return f'Configured {path.name}. Original backup: {backup.name}', provider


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
