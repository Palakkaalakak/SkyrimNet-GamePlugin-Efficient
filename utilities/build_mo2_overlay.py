"""Package the MO2 prompt overlay, optionally including the pinned official runtime."""

import argparse
from hashlib import sha256
import json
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


def build(output, version, upstream=None):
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
    parser.add_argument('--version', default='1.0.0')
    args = parser.parse_args()
    if not re.fullmatch(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)', args.version):
        parser.error('--version must use MAJOR.MINOR.PATCH')
    try:
        build(args.output, args.version, args.upstream)
    except (OSError, ValueError) as error:
        parser.exit(1, f'Build failed: {error}\n')


if __name__ == '__main__':
    main()
