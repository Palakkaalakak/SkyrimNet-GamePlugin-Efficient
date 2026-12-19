"""Package only the optimized content, not SkyrimNet's official runtime or user data."""

import argparse
import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / 'plugins/skyrimnet/base'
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


def build(output, version):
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
    files['EfficientPrompts-Tools/README.md'] = (ROOT / 'docs/Agents.md').read_bytes()
    # Fixed timestamps and explicit members keep the archive deterministic and exclude working files.
    with ZipFile(output, 'w') as zipfile:
        for name, data in sorted(files.items()):
            zipfile.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--version', default='1.0.0')
    args = parser.parse_args()
    if not re.fullmatch(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)', args.version):
        parser.error('--version must use MAJOR.MINOR.PATCH')
    build(args.output, args.version)


if __name__ == '__main__':
    main()
