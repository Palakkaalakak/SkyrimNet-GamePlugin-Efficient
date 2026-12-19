"""One-click SkyrimNet and MultiProxy setup for an enabled MO2 mod."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
import webbrowser

if __package__:
    from .configure_multiproxy_vision import configure
    from .check_multiproxy_vision import NoRedirect
else:
    # The Windows embeddable interpreter enables safe_path and does not add the script directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from configure_multiproxy_vision import configure
    from check_multiproxy_vision import NoRedirect

PLUGIN = Path('SKSE/Plugins/SkyrimNet')
CLAUDE_TASKS = frozenset({'dialogue', 'vision', 'vision_quality'})
CLAUDE_CARD = '/'
PORTABLE = Path('EfficientPrompts-Tools/MultiProxy')
INSTALLER = Path('EfficientPrompts-Tools/MultiProxy/MultiProxy-Setup-5.1.0.exe')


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
            found['companion_ini'] = next((origin / suffix / 'SKSE/Plugins/SkyrimNetMultiProxy.ini'
                                           for origin in sources for suffix in ('', 'Data')
                                           if (origin / suffix / 'SKSE/Plugins/SkyrimNetMultiProxy.ini').is_file()),
                                          mod / 'SKSE/Plugins/SkyrimNetMultiProxy.ini')
            matches.append(found)
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ValueError('Multiple active MO2 instances match. Drop the intended MO2 instance folder onto Start Claude for Skyrim VR.cmd.')
    raise ValueError('No active SkyrimNet settings found. Enable this mod, launch Skyrim through MO2 once, exit, then retry. For a portable MO2 instance with a separate mods folder, drop its instance folder onto Start Claude for Skyrim VR.cmd.')


def proxy_json(opener, base_url, path, payload=None, *, timeout=15):
    request = base_url + path
    if payload is not None:
        request = Request(request, data=json.dumps(payload).encode(),
                          headers={'Content-Type': 'application/json', 'X-MultiProxy': '1'})
    with opener.open(request, timeout=timeout) as response:
        data = json.load(response)
    if not isinstance(data, dict):
        raise ValueError(f'Unexpected reply from MultiProxy at {path}.')
    return data


def check_proxy(opener, base_url):
    summary = proxy_json(opener, base_url, '/config/welcome/setup')
    if summary.get('status') not in ('found', 'not-found', 'several', 'unreadable'):
        raise ValueError('The local server did not return MultiProxy settings.')


def portable_files(mod, port):
    local = Path(os.environ['LOCALAPPDATA'])
    program = mod / PORTABLE
    installed = local / 'Programs' / 'SkyrimNet MultiProxy'
    old_pointer = installed / 'settings-location.txt'
    pointer = program / 'settings-location.txt'
    if not pointer.is_file():
        old_location = old_pointer.read_text(encoding='utf-8-sig').strip().strip('"') if old_pointer.is_file() else ''
        settings = Path(old_location) if old_location else local / 'SkyrimNet Efficient' / 'MultiProxy'
        if not settings.is_absolute():
            raise ValueError('The previous MultiProxy settings directory is not absolute.')
        settings.mkdir(parents=True, exist_ok=True)
        pointer.write_text(str(settings), encoding='utf-8')
    (program / 'efficient-port.txt').write_text(str(port), encoding='ascii')
    return program, Path(pointer.read_text(encoding='utf-8').strip())


def start_portable(mod, opener, base_url, port):
    program = mod / PORTABLE
    script = program / 'multiproxy.py'

    def ready():
        try:
            data = proxy_json(opener, base_url, '/health', timeout=3)
        except URLError as error:
            if not isinstance(error, HTTPError) and isinstance(error.reason, ConnectionRefusedError):
                return False
            raise
        if (data.get('efficient_provider_mode') not in ('claude', 'all')
                or Path(data.get('proxy_path') or '').resolve() != script.resolve()):
            raise ValueError('Another proxy is using this port. Quit the older MultiProxy from its tray icon '
                             'and turn off its Start with Windows option, then open Start Claude for Skyrim VR.cmd again.')
        return True

    running = ready()
    program, settings = portable_files(mod, port)
    if running:
        return settings
    with (settings / 'efficient-start.log').open('ab') as log:
        process = subprocess.Popen([str(program / 'python/python.exe'), '-B', str(script)], cwd=program,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and process.poll() is None:
        if ready():
            return settings
        time.sleep(0.5)
    raise ValueError(f'Portable MultiProxy did not start. See {settings / "efficient-start.log"}.')


def configure_companion(mod, settings, port, file=None):
    program = mod / PORTABLE
    file = file or mod / 'SKSE/Plugins/SkyrimNetMultiProxy.ini'
    if file.exists() and not file.with_suffix('.ini.efficient.bak').exists():
        file.with_suffix('.ini.efficient.bak').write_bytes(file.read_bytes())
    text = (f'[General]\r\nPythonExe={program / "python/python.exe"}\r\n'
            f'ProxyScript={program / "multiproxy.py"}\r\nWorkDir={settings}\r\nPort={port}\r\n')
    file.write_bytes(text.encode('utf-16'))


def start_proxy(mod, opener, base_url):
    try:
        check_proxy(opener, base_url)
        return
    except URLError as error:
        if isinstance(error, HTTPError) or not isinstance(error.reason, ConnectionRefusedError):
            raise
    if os.name != 'nt' or not (mod / INSTALLER).is_file():
        raise ValueError(f'Start MultiProxy at {base_url}, then try again.')
    installed = (Path(os.environ['LOCALAPPDATA']) / 'Programs' / 'SkyrimNet MultiProxy'
                 / 'SkyrimNet MultiProxy.exe')
    if installed.is_file():
        subprocess.Popen([str(installed)], cwd=installed.parent)
    else:
        print('Opening the bundled MultiProxy installer. Finish installation to continue.', flush=True)
        subprocess.run([str(mod / INSTALLER)], check=True)
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        try:
            check_proxy(opener, base_url)
            return
        except URLError as error:
            if isinstance(error, HTTPError) or not isinstance(error.reason, ConnectionRefusedError):
                raise
            time.sleep(1)
    raise ValueError(f'MultiProxy did not start at {base_url}. Open it from Start and check its port.')


def claude_ready(opener, base_url):
    return proxy_json(opener, base_url, '/health').get('auth_cached') is True


def claude_route_plan(view):
    tasks = view.get('tasks')
    if not isinstance(tasks, list):
        raise ValueError('Expected the MultiProxy 5.1.0 routing map.')
    covered, plan = set(), []
    for row in tasks:
        if not isinstance(row, dict) or not isinstance(row.get('keys'), list) or not all(
                isinstance(key, str) for key in row['keys']):
            raise ValueError('Unexpected task entry in the MultiProxy routing map.')
        keys = set(row['keys'])
        if not keys & CLAUDE_TASKS:
            continue
        if keys - CLAUDE_TASKS:
            raise ValueError(f'MultiProxy groups {", ".join(sorted(keys))} together. '
                             'Separate those tasks with named routes in MultiProxy Routing before retrying.')
        if (covered & keys or row.get('id') not in keys or not isinstance(row.get('version'), str)
                or not row['version'] or not isinstance(row.get('savedAis'), list)):
            raise ValueError('Unexpected Claude task entry in the MultiProxy routing map.')
        covered.update(keys)
        plan.append((keys, row))
    if missing := CLAUDE_TASKS - covered:
        raise ValueError(f'MultiProxy did not find {", ".join(sorted(missing))}. '
                         'Check that the registered SkyrimNet folder contains the active OpenRouter.yaml.')
    return plan


def configure_claude_routes(opener, base_url):
    if not claude_ready(opener, base_url):
        raise ValueError('Connect Claude in MultiProxy first, then retry setup.')
    models = proxy_json(opener, base_url, '/config/claude-models', timeout=40).get('models')
    model = next((row[0] for row in (models if isinstance(models, list) else [])
                  if isinstance(row, list) and row and isinstance(row[0], str)
                  and re.fullmatch(r'claude-sonnet-[a-z0-9-]+', row[0])), None)
    if model is None:
        raise ValueError('MultiProxy did not list a Claude Sonnet model.')
    # Preflight every group before touching any routes. The server checks each save's version.
    plan = claude_route_plan(proxy_json(opener, base_url, '/config/routing/live', timeout=40))
    for keys, row in plan:
        if row['savedAis'] == [model]:
            continue
        reply = proxy_json(opener, base_url, '/config/routing/task', {
            'task': row['id'], 'version': row['version'], 'ais': [model], 'how': 'order',
        }, timeout=40)
        if not any(saved_keys == keys and saved['savedAis'] == [model]
                   for saved_keys, saved in claude_route_plan(reply)):
            raise ValueError(f'MultiProxy did not confirm the route for {row["id"]}.')
    return model


def setup(mod, roots, port=8000, opener=None, *, claude=False, interactive=False):
    if not (mod / 'SkyrimNet.esp').is_file() or not (mod / 'SKSE/Plugins/SkyrimNet.dll').is_file():
        raise ValueError('Run Setup from the installed full SkyrimNet Efficient mod, not from the ZIP.')
    configs = active_configs(mod, roots)
    config = configs['OpenRouter.yaml']
    provider_file = configs['Providers.yaml']
    opener = opener or build_opener(ProxyHandler({}), NoRedirect())
    base_url = f'http://127.0.0.1:{port}'
    portable = (mod / PORTABLE / 'multiproxy.py').is_file()
    options = dict(providers_path=provider_file, create_provider=True, dialogue=claude, vr=claude and portable)
    configure(config.parent, port, **options)
    settings = None
    if interactive and portable:
        settings = start_portable(mod, opener, base_url, port)
    elif interactive:
        start_proxy(mod, opener, base_url)
    else:
        check_proxy(opener, base_url)
    if claude and not portable and interactive and not claude_ready(opener, base_url):
        print(f'Claude dashboard: {base_url + CLAUDE_CARD}')
        webbrowser.open(base_url + CLAUDE_CARD)
        input('Connect Claude on the page that opened, then return here and press Enter. ')
    if claude and not portable and not claude_ready(opener, base_url):
        raise ValueError(f'Claude is not connected. Open {base_url + CLAUDE_CARD} and retry when ready.')
    target = config.parent.parent
    result = proxy_json(opener, base_url, '/config/skyrimnet-folder', {'path': str(target)})
    if result.get('ok') is not True:
        raise ValueError('MultiProxy did not accept the discovered SkyrimNet folder. Update MultiProxy and retry.')
    if claude and not portable:
        try:
            model = configure_claude_routes(opener, base_url)
        except (OSError, ValueError) as error:
            print('SkyrimNet YAML was not changed. If a later route save failed, earlier MultiProxy saves may remain.',
                  file=sys.stderr)
            raise
        print(f'Claude route: {model} (dialogue and both image tasks; no backup models assigned in those flows).')
    message, _ = configure(config.parent, port, apply=True, **options)
    if settings is not None:
        configure_companion(mod, settings, port, configs['companion_ini'])
    print(f'SkyrimNet folder detected: {target}' if portable else message)
    if provider_file.parent != config.parent:
        print('MO2 splits the settings across mods. SkyrimNet reads both; MultiProxy only reads provider details from the registered folder.')
    return base_url


def main():
    mod = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('instance', type=Path, nargs='?')
    parser.add_argument('--claude', action='store_true')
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
        if args.claude:
            print('Claude for Skyrim VR · Finding your SkyrimNet profile…', flush=True)
        url = setup(mod, roots, args.port, claude=args.claude, interactive=True)
        if args.claude:
            print(f'Claude for Skyrim VR: {url + CLAUDE_CARD}')
            webbrowser.open(url + CLAUDE_CARD)
        else:
            print('Vision aliases are set. Choose an image-capable model for any empty route in MultiProxy.')
            webbrowser.open(url + '/#routing')
        return 0
    except HTTPError as error:
        print(f'Setup stopped: HTTP {error.code} at {error.url}. Check that this is MultiProxy 5.1.0.', file=sys.stderr)
        return 1
    except (OSError, ValueError, EOFError, subprocess.SubprocessError) as error:
        print(f'Setup stopped: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
