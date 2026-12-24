"""Refresh the women's Return Atlas inside a staged release, without ever blocking it.

The work is done by golden's own scripts/wta_returns_refresh.py, run here as a separate command in
the release folder that is about to be saved. This file only starts it, reads its one answer line,
and puts the women's files back if anything went wrong. The men's archives are never held up.
"""
import json
import sys
from pathlib import Path

SCRIPT = Path('scripts/wta_returns_refresh.py')
POINTER = Path('src/data/wta-atlas-release.json')
FOLDER = Path('public/return-atlas/wta/data')
MARKER = 'WTA_RETURNS_RESULT '


def inside(path):
    path = Path(path)
    return not path.is_absolute() and '..' not in path.parts and (path == POINTER or FOLDER in path.parents)


def restore(run, destination):
    run(['git', 'reset', '-q', 'HEAD', '--', POINTER, FOLDER], destination)
    if run(['git', 'ls-files', '--', POINTER], destination).strip():
        run(['git', 'checkout', '--', POINTER, FOLDER], destination)
    run(['git', 'clean', '-fdq', '--', POINTER, FOLDER], destination)


def refresh(run, destination, state, live_sha, as_of):
    """Returns (paths to save, version folders removed, report)."""
    destination, state = Path(destination), Path(state)
    if not (destination / SCRIPT).exists():
        return [], [], {'status': 'not_installed'}
    try:
        # The machine config sits beside status.json and holds paths only.
        oncourt = json.loads((state / 'config.json').read_text(encoding='utf-8-sig'))['oncourt']
        output = run([sys.executable, destination / SCRIPT, '--refresh', '--release', destination, '--state', state,
                      '--oncourt', oncourt, '--live-sha', live_sha, '--today', as_of], destination, timeout=900)
        answers = [line[len(MARKER):] for line in output.splitlines() if line.startswith(MARKER)]
        if len(answers) != 1:
            raise RuntimeError('Women\'s refresh gave no single answer line')
        answer = json.loads(answers[0])
        report = answer['report']
        if report.get('status') != 'built':
            raise RuntimeError(str(report.get('error') or 'Women\'s refresh did not build'))
        paths, removed = [Path(p) for p in answer['paths']], [Path(p) for p in answer['removed']]
        if not all(inside(p) for p in [*paths, *removed]):
            raise RuntimeError('Women\'s refresh named a path outside its own files')
        return paths, removed, report
    except Exception as exc:
        # The last good files stay: the women's pages keep working, a day behind, and the freshness row says so.
        restore(run, destination)
        return [], [], {'status': 'retained_previous', 'error': str(exc)[-500:]}
