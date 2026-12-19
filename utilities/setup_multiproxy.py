"""One-click SkyrimNet and MultiProxy setup for an enabled MO2 mod."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import ProxyHandler, Request, build_opener
import webbrowser

if __package__:
    from .configure_multiproxy_vision import configure
    from .check_multiproxy_vision import NoRedirect
else:
    from configure_multiproxy_vision import configure
    from check_multiproxy_vision import NoRedirect

PLUGIN = Path('SKSE/Plugins/SkyrimNet')


def instance_roots(mod, appdata):
    yield from mod.parents
    if appdata:
        instances = Path(appdata) / 'ModOrganizer'
        if instances.is_dir():
            yield from instances.iterdir()


def active_configs(mod, candidates):
    """Find winning files independently (Overwrite, then enabled mods in priority order)."""
    seen, matches = set(), []
    for root in candidates:
        root = root.resolve()
        ini = root / 'ModOrganizer.ini'
        if root in seen or not ini.is_file():
            continue
        seen.add(root)
        values = {}
        for line in ini.read_text(encoding='utf-8-sig').splitlines():
            key, sep, value = line.partition('=')
            if not sep:
                continue
            value = value.strip().strip('"')
            if value.lower().startswith('@bytearray(') and value.endswith(')'):
                value = value[11:-1]
            values.setdefault(key.strip().lower(), value.replace('\\\\', '\\'))

        def folder(key, base, default):
            value = values.get(key) or default
            return (base / re.sub(r'%BASE_DIR%', lambda _: str(base), value, flags=re.I)).resolve()

        base = folder('base_directory', root, '.')
        mods = folder('mod_directory', base, 'mods')
        if mod.parent != mods:
            continue
        profiles = folder('profiles_directory', base, 'profiles')
        profile = values.get('selected_profile')
        if not profile:
            choices = list(profiles.glob('*/modlist.txt'))
            profile = choices[0].parent.name if len(choices) == 1 else ''
        if not profile or profile in ('.', '..') or any(c in profile for c in '/\\:'):
            continue
        modlist = profiles / profile / 'modlist.txt'
        if not modlist.is_file():
            continue
        enabled = [line[1:].strip() for line in modlist.read_text(encoding='utf-8-sig').splitlines() if line.startswith('+')]
        if mod.name not in enabled:
            continue
        sources = [folder('overwrite_directory', base, 'overwrite')]
        sources.extend(mods / name for name in enabled if name and name not in ('.', '..') and not any(c in name for c in '/\\:'))
        found = {}
        for name in ('OpenRouter.yaml', 'Providers.yaml'):
            paths = (origin / suffix / PLUGIN / 'config' / name for origin in sources for suffix in ('', 'Data'))
            found[name] = next((p for p in paths if p.is_file()), None)
        if all(found.values()):
            matches.append(found)
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ValueError('Multiple active MO2 instances match. Drop the intended MO2 instance folder onto Setup MultiProxy.cmd.')
    raise ValueError('No active SkyrimNet settings found. Enable this mod, launch Skyrim through MO2 once, exit, then retry. For a portable MO2 instance with a separate mods folder, drop its instance folder onto Setup MultiProxy.cmd.')


def setup(mod, roots, port=8000, opener=None):
    if not (mod / 'SkyrimNet.esp').is_file() or not (mod / 'SKSE/Plugins/SkyrimNet.dll').is_file():
        raise ValueError('Run Setup from the installed full SkyrimNet Efficient mod, not from the ZIP.')
    configs = active_configs(mod, roots)
    config = configs['OpenRouter.yaml']
    provider_file = configs['Providers.yaml']
    opener = opener or build_opener(ProxyHandler({}), NoRedirect())
    base_url = f'http://127.0.0.1:{port}'
    with opener.open(base_url + '/config/welcome/setup', timeout=5) as response:
        summary = json.load(response)
    if not isinstance(summary, dict) or summary.get('status') not in ('found', 'not-found', 'several', 'unreadable'):
        raise ValueError('The local server did not return MultiProxy settings.')
    configure(config.parent, port, providers_path=provider_file, create_provider=True)
    target = config.parent.parent
    request = Request(base_url + '/config/skyrimnet-folder', data=json.dumps({'path': str(target)}).encode(),
                      headers={'Content-Type': 'application/json'})
    with opener.open(request, timeout=5) as response:
        result = json.load(response)
    if not isinstance(result, dict) or result.get('ok') is not True:
        raise ValueError('MultiProxy did not accept the discovered SkyrimNet folder. Update MultiProxy and retry.')
    message, _ = configure(config.parent, port, apply=True, providers_path=provider_file, create_provider=True)
    print(f'MultiProxy now sees: {target}\n{message}')
    if provider_file.parent != config.parent:
        print('MO2 splits the settings across mods. SkyrimNet can read both; MultiProxy only reads provider details from the registered folder.')
    return base_url


def main():
    mod = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('instance', type=Path, nargs='?')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')
    try:
        if os.name == 'nt':
            tasklist = Path(os.environ['SystemRoot']) / 'System32' / 'tasklist.exe'
            running = subprocess.run([str(tasklist), '/FO', 'CSV', '/NH'], capture_output=True,
                                     text=True, errors='replace', check=True).stdout.lower()
            if any(f'"{name}.exe"' in running for name in ('skyrimse', 'skyrimvr', 'skyrim')):
                raise ValueError('Close Skyrim before running setup.')
        roots = [args.instance] if args.instance else instance_roots(mod, os.getenv('LOCALAPPDATA'))
        url = setup(mod, roots, args.port)
        print('SkyrimNet now uses MultiProxy for both vision slots. If a vision route is empty, choose a model in MultiProxy Routing.')
        webbrowser.open(url)
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'Setup stopped: {error}\nMake sure MultiProxy is running and Skyrim is closed.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
