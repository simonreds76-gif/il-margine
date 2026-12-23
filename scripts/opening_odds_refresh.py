"""Refresh the Atlas opening odds inside a staged release, without ever blocking it."""
import sys
from pathlib import Path

POINTER = Path('src/data/return-atlas-opening.json')
FOLDER = Path('public/return-atlas/opening')
BUILDER = Path('scripts/build_opening_odds.py')


def refresh(run, destination, cache, as_of):
    destination = Path(destination)
    if not (destination / POINTER).exists() or not (destination / BUILDER).exists():
        return [], {'status': 'not_installed'}
    try:
        run([sys.executable, destination / BUILDER, cache, as_of, '--root', destination], destination, timeout=300)
        return [POINTER, FOLDER], {'status': 'refreshed'}
    except Exception as exc:
        # The last good files stay: the page works, new matches just show no price move yet.
        run(['git', 'checkout', '--', POINTER, FOLDER], destination)
        run(['git', 'clean', '-fdq', '--', FOLDER], destination)
        return [], {'status': 'retained_previous', 'error': str(exc)[-500:]}
