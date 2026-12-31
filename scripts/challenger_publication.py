"""Validate and stage the Challenger data consumed by the public Return Atlas."""
import hashlib
import json
import re
from pathlib import Path

from build_challenger_returns import build, keep_player, validate_preserved  # noqa: F401  (keep_player is tested here)

POINTER = Path('src/data/challenger-atlas-release.json')
PUBLIC_POINTER = Path('public/return-atlas/challenger-release.json')


def index_path(manifest):
    version = manifest.get('version', '')
    if not re.fullmatch(r'[a-f0-9]{14}', version):
        raise ValueError('Invalid Challenger archive version')
    path = Path('public/return-atlas/challenger', version + '.json')
    if manifest.get('indexUrl') != '/' + path.relative_to('public').as_posix():
        raise ValueError('Invalid Challenger archive URL')
    return path


def validate_index(manifest, contents):
    index_path(manifest)
    if hashlib.sha256(contents).hexdigest()[:14] != manifest['version']:
        raise ValueError('Challenger index failed its content hash')
    data = json.loads(contents)
    if (data['tour'] != 'Challenger' or not data['matches']
            or len(data['matches']) != manifest['matches']
            or len(data['players']) != manifest['players']
            or any(manifest[key] != value for key, value in data['metadata'].items())):
        raise ValueError('Challenger archive does not agree with its manifest')
    return data


def read_release(root):
    manifest = json.loads((root / POINTER).read_bytes())
    if json.loads((root / PUBLIC_POINTER).read_bytes()) != manifest:
        raise ValueError('Challenger public and application pointers disagree')
    data = validate_index(manifest, (root / index_path(manifest)).read_bytes())
    return manifest, data


def prepare(checkout, candidate, cache, as_of):
    output = candidate / 'release'
    previous, old_data = read_release(checkout)
    build(candidate / 'oncourt', cache, output, as_of, public_players={p['id'] for p in old_data['players']})
    current, data = read_release(output)
    changed = current['version'] != previous['version']
    if changed:
        validate_preserved(old_data, data)
    return current, changed


def public_version(fetch):
    """Require the version actually available to a visitor, including the index."""
    manifest = json.loads(fetch('/return-atlas/challenger-release.json'))
    index_path(manifest)
    validate_index(manifest, fetch(manifest['indexUrl']))
    return manifest['version']
