"""Read the Pinnacle feed key. Never write the key in code: this repository is public.

Order: the PINNACLE_API_KEY environment variable (GitHub secret on hosted jobs), then the
PC's .env.local or env.local at the project root. Missing means an empty string, never a
default, so a job without the key fails loudly instead of using an old one.
"""
import os
from pathlib import Path

NAME = 'PINNACLE_API_KEY'


def read_key(root=None):
    value = os.environ.get(NAME, '').strip()
    if value:
        return value
    root = Path(root) if root else Path(__file__).resolve().parents[1]
    for name in ('.env.local', 'env.local'):
        path = root / name
        if not path.is_file():
            continue
        for line in path.read_text(encoding='utf-8', errors='ignore').splitlines():
            line = line.strip()
            if line.startswith('#') or '=' not in line:
                continue
            key, _, val = line.partition('=')
            if key.strip().removeprefix('export ').strip() == NAME:
                return val.strip().strip('"').strip("'")
    return ''


def require_key(root=None):
    value = read_key(root)
    if not value:
        raise SystemExit('PINNACLE_API_KEY is not set (GitHub secret or the PC .env.local).')
    return value
