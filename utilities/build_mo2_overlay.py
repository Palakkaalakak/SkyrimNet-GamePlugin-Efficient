"""Package the MO2 prompt overlay, optionally including SkyrimNet and MultiProxy."""

import argparse
from hashlib import sha256
import json
import sys
from tempfile import TemporaryDirectory
import re
import shutil
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / 'plugins/skyrimnet/base'
UPSTREAM_SHA256 = 'dd3bb658453dd2eeef5776125afec8ca7fe787d0b9b789df49422f7933424c1a'
PACK_ID = 'palakkaalakak.efficient-prompts'
DEST = f'SKSE/Plugins/SkyrimNet/external/{PACK_ID}'
PROMPTS = (
    'decisions/dialogue_speaker_selector.prompt',
    'dialogue_response.prompt',
    'helpers/generate_search_query.prompt',
    'memory/generate_memory.prompt',
    'native_action_selector.prompt',
    'native_action_selector_drilldown.prompt',
    'submodules/user_final_instructions/0500_response_format.prompt',
    'submodules/user_final_instructions/0650_audio_tags.prompt',
    'transformers/universal_translator.prompt',
)


RUNTIME_SHA256 = '1ec066fb61ba5e8c73e29e048cd07c26850f74585e3a116005135b31b8004890'
YAML_SHA256 = '79005a0d97d5ddabfeeea4cf676af11e647e41d81c9a7722a193022accdb6b7c'
PROXY_INSTALLER_SHA256 = 'a7d5103570c541c57b2e6719bdc80abbf8deacfab43687a6953844563c41e475'
PROXY_COMPANION_SHA256 = '6500939f40671dfdefc4b07eb80b1a9632617430e5c4f9f49318eef4ab06b73b'
PROXY_RUNTIME_SHA256 = '90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159'
PROXY_TOOLS = 'EfficientPrompts-Tools/MultiProxy/'


def portable_setup(runtime, yaml_wheel):
    prefix = 'EfficientPrompts-Tools/runtime/'
    result = {}
    for source, expected in ((runtime, RUNTIME_SHA256), (yaml_wheel, YAML_SHA256)):
        if sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError(f'Unexpected bundled dependency digest: {source.name}')
        with ZipFile(source) as package:
            result.update({prefix + item: package.read(item) for item in package.namelist() if not item.endswith('/')})
    result[prefix + 'python313._pth'] = b'python313.zip\r\n.\r\n..\r\n'
    result['Setup MultiProxy.cmd'] = (ROOT / 'utilities/Setup MultiProxy.cmd').read_text().replace('\n', '\r\n').encode()
    result['EfficientPrompts-Tools/setup_multiproxy.py'] = (ROOT / 'utilities/setup_multiproxy.py').read_bytes()
    result['SKSE/Plugins/SkyrimNet/config/Efficient-discovery.txt'] = (
        b'This file lets MultiProxy identify the mod directory before the game initializes settings.\r\n'
        b'Run the setup launcher after the first launch to register the active settings location.\r\n')
    return result


def multiproxy_bundle(installer, companion):
    for source, expected in ((installer, PROXY_INSTALLER_SHA256), (companion, PROXY_COMPANION_SHA256)):
        if sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError(f'Unexpected MultiProxy 5.1.0 digest: {source.name}')
    files = {PROXY_TOOLS + 'MultiProxy-Setup-5.1.0.exe': installer.read_bytes()}
    with ZipFile(companion) as package:
        for item in package.infolist():
            name = item.filename.replace('\\', '/')
            if not name.endswith('/'):
                files[name] = package.read(item)
    for name in ('LICENSE', 'THIRD-PARTY-NOTICES.md'):
        source = ROOT / 'vendor/multiproxy' / name
        if not source.is_file():
            raise ValueError('Run git submodule update --init to include MultiProxy license notices.')
        files[PROXY_TOOLS + name] = source.read_bytes()
    return files


def portable_proxy(companion, runtime, wheels, work):
    if sha256(companion.read_bytes()).hexdigest() != PROXY_COMPANION_SHA256:
        raise ValueError('Unexpected MultiProxy companion ZIP digest')
    if sha256(runtime.read_bytes()).hexdigest() != PROXY_RUNTIME_SHA256:
        raise ValueError('Unexpected MultiProxy Python runtime digest')
    source = ROOT / 'vendor/multiproxy/multiproxy'
    if not (source / 'installer/build.py').is_file():
        raise ValueError('Run git submodule update --init before building')
    if __package__:
        from .patch_multiproxy import patch
    else:
        from patch_multiproxy import patch
    import importlib.util

    spec = importlib.util.spec_from_file_location('upstream_bundle', source / 'installer/build.py')
    upstream = importlib.util.module_from_spec(spec)
    saved_path = sys.path[:]
    try:
        spec.loader.exec_module(upstream)
        with TemporaryDirectory(dir=work) as temp:
            program = Path(temp) / 'program'
            staged = upstream.stage_program('multiproxy', program)
            result = {PROXY_TOOLS + name: (program / name).read_bytes() for name in staged}
    finally:
        sys.path[:] = saved_path
    proxy = PROXY_TOOLS + 'multiproxy.py'
    result[proxy] = patch(result[proxy].decode().replace('\r\n', '\n')).encode()
    result[PROXY_TOOLS + 'efficient_proxy_mode.py'] = (ROOT / 'utilities/efficient_proxy_mode.py').read_bytes()
    # Keep the runtime and application as siblings. The launcher also uses this Python for YAML.
    python = PROXY_TOOLS + 'python/'
    with ZipFile(runtime) as package:
        result.update({python + name: package.read(name) for name in package.namelist() if not name.endswith('/')})
    result[python + 'python314._pth'] = b'python314.zip\r\n.\r\n..\r\n..\\..\r\n'
    lock = (source / 'installer/locks/multiproxy.lock.txt').read_text()
    locked = {name.replace('-', '_'): (version, set(re.findall(r'sha256:([0-9a-f]{64})', hashes)))
              for name, version, hashes in re.findall(r'^([\w-]+)==([^ \n]+)([^\n]*(?:\n +--hash[^\n]+)*)', lock, re.M)}
    for wheel in sorted(wheels.glob('*.whl')):
        name, version = wheel.name.split('-')[:2]
        item = locked.pop(name, None)
        if not item or version != item[0] or sha256(wheel.read_bytes()).hexdigest() not in item[1]:
            raise ValueError(f'Unexpected or duplicate Windows wheel: {wheel.name}')
        if not wheel.name.endswith(('-win_amd64.whl', '-any.whl')):
            raise ValueError(f'Not a Windows x64 or portable wheel: {wheel.name}')
        with ZipFile(wheel) as package:
            for entry in package.namelist():
                if not entry.endswith('/'):
                    key = python + entry
                    if key in result or '.data/' in entry:
                        raise ValueError(f'Unexpected wheel layout: {entry}')
                    result[key] = package.read(entry)
    if locked:
        raise ValueError('Missing pinned Windows wheels: ' + ', '.join(sorted(locked)))
    with ZipFile(companion) as package:
        result.update({item.filename.replace('\\', '/'): package.read(item) for item in package.infolist() if not item.is_dir()})
    # Also ship the companion package where the upstream dashboard expects it.
    result[PROXY_TOOLS + 'mod/SkyrimNetMultiProxy.zip'] = companion.read_bytes()
    launcher = (ROOT / 'utilities/Setup MultiProxy.cmd').read_text()
    launcher = launcher.replace(r'runtime\python.exe', r'MultiProxy\python\python.exe').replace(' %*\n', ' --claude %*\n')
    launcher = launcher.replace('\npause\n', '\nif not \"%setup_status%\"==\"0\" pause\n')
    result['Start Claude for Skyrim VR.cmd'] = launcher.replace('\n', '\r\n').encode()
    result['EfficientPrompts-Tools/setup_multiproxy.py'] = (ROOT / 'utilities/setup_multiproxy.py').read_bytes()
    result['SKSE/Plugins/SkyrimNet/config/Efficient-discovery.txt'] = b'Claude for Skyrim VR automatically links the active MO2 settings.\r\n'
    return result


def build(output, version, upstream=None, runtime=None, yaml_wheel=None,
          proxy_installer=None, proxy_companion=None, proxy_runtime=None, proxy_wheels=None):
    manifest = {
        'id': PACK_ID, 'type': 'bundle', 'title': 'Efficient Prompts for SkyrimNet',
        'tagline': 'Smaller versions of selected SkyrimNet prompts',
        'description': 'Unofficial prompt overlay for SkyrimNet 1.4.2. Original prompts copyright (c) 2025-2026 Fateless.Ai.',
        'author': 'palakkaalakak', 'version': version, 'min_skyrimnet_version': '1.4.2',
    }
    files = {f'{DEST}/manifest.json': (json.dumps(manifest, indent=2) + '\n').encode()}
    for name in PROMPTS:
        files[f'{DEST}/prompts/{name}'] = (CONTENT / 'prompts' / name).read_bytes()
    files[f'{DEST}/LICENSE.txt'] = (ROOT / 'LICENSE').read_bytes()
    files['EfficientPrompts-Tools/usage_tracker.py'] = (ROOT / 'utilities/usage_tracker.py').read_bytes()
    files['EfficientPrompts-Tools/check_multiproxy_vision.py'] = (ROOT / 'utilities/check_multiproxy_vision.py').read_bytes()
    files['EfficientPrompts-Tools/configure_multiproxy_vision.py'] = (ROOT / 'utilities/configure_multiproxy_vision.py').read_bytes()
    files['EfficientPrompts-Tools/README.md'] = (ROOT / 'docs/Agents.md').read_bytes()
    if runtime is not None or yaml_wheel is not None:
        if runtime is None or yaml_wheel is None:
            raise ValueError('Both --runtime and --yaml-wheel are required for portable setup')
        files.update(portable_setup(runtime, yaml_wheel))
    if proxy_runtime is not None or proxy_wheels is not None:
        if runtime or yaml_wheel or proxy_installer or not all((upstream, proxy_companion, proxy_runtime, proxy_wheels)):
            raise ValueError('Portable proxy requires --upstream, --proxy-companion, --proxy-runtime, and --proxy-wheels only')
        files.update(portable_proxy(proxy_companion, proxy_runtime, proxy_wheels, output.parent))
    elif proxy_installer is not None or proxy_companion is not None:
        if any(item is None for item in (upstream, runtime, yaml_wheel, proxy_installer, proxy_companion)):
            raise ValueError('The combined archive needs --upstream, --runtime, --yaml-wheel, --proxy-installer and --proxy-companion')
        files.update(multiproxy_bundle(proxy_installer, proxy_companion))
        launcher = files.pop('Setup MultiProxy.cmd')
        files['Setup Claude.cmd'] = launcher.replace(b' %*\r\n', b' --claude %*\r\n')
    # Fixed timestamps and explicit members keep the archive deterministic and exclude working files.
    if upstream is not None:
        digest = sha256()
        with upstream.open('rb') as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                digest.update(chunk)
        if digest.hexdigest() != UPSTREAM_SHA256:
            raise ValueError('Expected the original official SkyrimNet-1.4.2-rc1.zip (SHA-256 mismatch)')
    created = False
    try:
        with output.open('xb') as destination:
            created = True
            with ZipFile(destination, 'w') as zipfile:
                if upstream is not None:
                    with ZipFile(upstream) as original:
                        if {name.casefold() for name in files} & {name.casefold() for name in original.namelist()}:
                            raise ValueError('Duplicate paths with the official ZIP')
                        for entry in original.infolist():
                            with original.open(entry) as src, zipfile.open(entry, 'w') as dst:
                                shutil.copyfileobj(src, dst, 1024 * 1024)
                for name, data in sorted(files.items()):
                    zipfile.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    except BaseException:
        if created:
            output.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--upstream', type=Path, help='Include the original official SkyrimNet-1.4.2-rc1.zip')
    parser.add_argument('--runtime', type=Path, help='Pinned Windows CPython 3.13.11 embeddable ZIP')
    parser.add_argument('--yaml-wheel', type=Path, help='Pinned Windows PyYAML 6.0.3 CPython 3.13 wheel')
    parser.add_argument('--proxy-installer', type=Path, help='Pinned MultiProxy-Setup-5.1.0.exe')
    parser.add_argument('--proxy-companion', type=Path, help='Pinned SkyrimNetMultiProxy.zip from v5.1.0')
    parser.add_argument('--proxy-runtime', type=Path, help='Pinned Windows Python 3.14.10 embeddable ZIP')
    parser.add_argument('--proxy-wheels', type=Path, help='Directory of Windows x64 wheels from the upstream lock')
    parser.add_argument('--version', default='1.0.0')
    args = parser.parse_args()
    if not re.fullmatch(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)', args.version):
        parser.error('--version must use MAJOR.MINOR.PATCH')
    try:
        build(args.output, args.version, args.upstream, args.runtime, args.yaml_wheel,
              args.proxy_installer, args.proxy_companion, args.proxy_runtime, args.proxy_wheels)
    except (OSError, ValueError) as error:
        parser.exit(1, f'Build failed: {error}\n')


if __name__ == '__main__':
    main()
