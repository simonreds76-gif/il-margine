"""Daily refresh of the women's Return Atlas. Real results and real prices; no model.

The PC's morning publisher calls refresh() inside the folder it is about to save to
golden-with-speed-insights. It builds the women's files there with this branch's own
builder, protects what is already published, and hands back the paths to save.
Nothing is deployed here: the 21:00 UK deploy publishes whatever golden holds.

A failure never stops the men's archives. The women's files are put back as they
were and the failure is reported. The freshness row then shows the women's pages
are late.

Check the PC's inputs without writing anything:
  python scripts/wta_returns_refresh.py --check --release <golden checkout>
      --state D:/IlMargine/return-atlas-automation --oncourt D:/IlMargine/il-margine/data/oncourt
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import types
from datetime import date, datetime, timezone
from functools import partial
from pathlib import Path

FIRST_YEAR = 2022
MAX_RESULT_AGE_HOURS = 30
ARCHIVE_NAME = 'valuebetennis-{year}.csv'
WORKBOOK_NAME = 'wta-{year}.xlsx'
# Bet365 prices from 2027: our own recordings, saved three times a day in the private store by
# tennis-softbook-capture.yml. The PC keeps a small copy of the women's files only.
RECORDINGS_URL = 'https://github.com/simonreds76-gif/il-margine-match-archive.git'
RECORDINGS = 'prices/tennis-softbook'
VERSION = re.compile(r'\d{8}-[a-f0-9]{12}')
WOMEN_PATHS = ('src/data/wta-atlas-release.json', 'public/return-atlas/wta/data')


def load_builder(release):
    """This release's own builder, read from its file. Compiled in memory so no cache file lands in the release."""
    path = Path(release) / 'scripts/build_wta_returns.py'
    module = types.ModuleType('build_wta_returns')
    module.__file__ = str(path)
    exec(compile(path.read_text(encoding='utf-8'), str(path), 'exec'), module.__dict__)
    return module


def sync_recordings(folder, url=RECORDINGS_URL, files='*-women.csv.gz'):
    """Bring this PC's copy of the women's Bet365 recordings up to date. Read-only on the store's side.
    `files` names which recordings a new copy holds; another folder can hold the men's ('*-prices.csv.gz')."""
    folder = Path(folder)
    # Never wait for a sign-in window in a scheduled run: fail, and let the run go on without new recordings.
    env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GCM_INTERACTIVE': 'never'}
    if not (folder / '.git').is_dir():
        if folder.exists():
            shutil.rmtree(folder)
        git_run(['git', 'init', '-q', folder], env=env)
        git_run(['git', 'remote', 'add', 'origin', url], folder, env)
        git_run(['git', 'config', 'core.autocrlf', 'false'], folder, env)
        git_run(['git', 'sparse-checkout', 'set', '--no-cone', f'/{RECORDINGS}/**/{files}'], folder, env)
    git_run(['git', 'fetch', '-q', '--depth', '1', '--filter=blob:none', 'origin', 'main'], folder, env, timeout=300)
    git_run(['git', 'checkout', '-q', '--force', '--detach', 'FETCH_HEAD'], folder, env, timeout=300)


def recording_files(folder):
    return sorted((Path(folder) / RECORDINGS).glob('*/*/*/*-women.csv.gz'))


def recorded_to(files):
    """When the newest recording was taken (UTC), read from its path. None without one."""
    if not files:
        return None
    year, month, day, name = files[-1].parts[-4:]
    return f'{year}-{month}-{day}T{name[:2]}:{name[2:4]}:00+00:00'


def saved_workbooks(folder, seed, year):
    """Season workbooks already on this PC, for the older Bet365 prices. Copied once; nothing is downloaded."""
    folder, seed = Path(folder), Path(seed)
    folder.mkdir(parents=True, exist_ok=True)
    found = []
    for season in range(FIRST_YEAR, year + 1):
        name = WORKBOOK_NAME.format(year=season)
        if not (folder / name).exists() and (seed / name).exists():
            shutil.copy2(seed / name, folder / name)
        if (folder / name).exists():
            found.append(folder / name)
    return found


def check_results_age(oncourt, clock):
    receipt = json.loads((Path(oncourt) / 'extraction-status.json').read_text(encoding='utf-8'))
    completed = datetime.fromisoformat(str(receipt.get('completed_at')).replace('Z', '+00:00'))
    hours = (clock - completed).total_seconds() / 3600
    if hours > MAX_RESULT_AGE_HOURS or hours < -1:
        raise ValueError(f'Women\'s results export is older than {MAX_RESULT_AGE_HOURS} hours; nothing changed')


def restore(run, release):
    """Put the women's files back exactly as the release had them. New, unsaved folders are removed."""
    release = Path(release)
    data = (release / WOMEN_PATHS[1]).resolve()
    if run(['git', 'ls-files', '--', WOMEN_PATHS[0]], release).strip():
        run(['git', 'reset', '-q', 'HEAD', '--', *WOMEN_PATHS], release)
        run(['git', 'checkout', '--', *WOMEN_PATHS], release)
    else:
        # The women's pages are not in this release yet: nothing of theirs may be left behind.
        (release / WOMEN_PATHS[0]).unlink(missing_ok=True)
    tracked = {Path(line).parts[4] for line in run(['git', 'ls-files', '--', WOMEN_PATHS[1]], release).splitlines() if len(Path(line).parts) > 4}
    if data.is_dir():
        for folder in data.iterdir():
            if folder.is_dir() and VERSION.fullmatch(folder.name) and folder.name not in tracked and folder.resolve().parent == data:
                shutil.rmtree(folder)


def production_version(run, release, live_sha):
    if not live_sha:
        return None
    try:
        return json.loads(run(['git', 'show', f'{live_sha}:{WOMEN_PATHS[0]}'], release))['version']
    except (RuntimeError, ValueError, KeyError):
        return None  # the women's pages are not live yet


def trim(run, release, keep):
    """Keep this version, the one before it and the live one. Older folders stay in Git history."""
    release = Path(release)
    data = (release / WOMEN_PATHS[1]).resolve()
    removed = []
    for folder in sorted(data.iterdir()):
        if not folder.is_dir() or not VERSION.fullmatch(folder.name) or folder.name in keep:
            continue
        if folder.resolve().parent != data:
            raise RuntimeError('Version folder is outside the women\'s data folder')
        relative = Path(WOMEN_PATHS[1]) / folder.name
        if run(['git', 'ls-files', '--', relative.as_posix()], release).strip():
            run(['git', 'rm', '-r', '-q', '--', relative.as_posix()], release)
            removed.append(relative)
        if folder.exists():
            shutil.rmtree(folder)
    return removed


def build(*, release, state, oncourt, today, sync, clock, workbooks=None, recordings=None, audit=True):
    release, state, oncourt = Path(release), Path(state), Path(oncourt)
    builder = load_builder(release)
    check_results_age(oncourt, clock)
    year = int(today[:4])
    archive = builder.season_files(state / 'source-cache', ARCHIVE_NAME, FIRST_YEAR, year)
    files = saved_workbooks(workbooks or state / 'wta-workbooks', oncourt.parent / 'backtest', year)
    recordings, problem = recordings or state / 'wta-recordings', None
    try:
        sync(recordings)
    except Exception as exc:  # new Bet365 prices wait a day; published ones and Pinnacle prices are not affected
        problem = f'{type(exc).__name__}: {str(exc)[:200]}'
    recorded = recording_files(recordings)
    newest = recorded_to(recorded)
    report = builder.build_release(oncourt, archive, files, release, today, audit_dir=state / 'wta-returns' if audit else None,
                                   recording_files=recorded, recorded_to=newest)
    return report | {'recordings': f'not updated ({problem})' if problem else f'read to {newest}'}


def refresh(*, run, release, state, oncourt, live_sha=None, today=None, sync=sync_recordings, clock=None):
    """Returns (paths to save, version folders removed, report). Never raises: a failure restores the release."""
    release = Path(release)
    today = today or date.today().isoformat()
    try:
        report = build(release=release, state=state, oncourt=oncourt, today=today, sync=sync, clock=clock or datetime.now(timezone.utc))
        keep = {report['version'], report['previousVersion'], production_version(run, release, live_sha)}
        removed = trim(run, release, keep)
        paths = [Path(WOMEN_PATHS[0]), Path(WOMEN_PATHS[1]) / report['version']]
        summary = {key: report[key] for key in ('version', 'previousVersion', 'changed', 'checkedAt', 'through', 'newMatches', 'heldForReview', 'notFoundAtSource', 'tours', 'recordings', 'recordingRejects')}
        return paths, removed, {'status': 'built', **summary}
    except Exception as exc:
        restore(run, release)
        return [], [], {'status': 'failed', 'error': f'{type(exc).__name__}: {str(exc)[:300]}'}


def check(*, release, state, oncourt, today=None, sync=sync_recordings, clock=None):
    """The same build in a throwaway copy. Nothing in the release or the state folder changes."""
    release = Path(release)
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / 'release'
        for relative in ('scripts/build_wta_returns.py', 'config/wta-tournament-families.json', *WOMEN_PATHS):
            source = release / relative
            if source.is_dir():
                shutil.copytree(source, copy / relative)
            elif source.exists():
                (copy / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, copy / relative)
        books = Path(scratch) / 'workbooks'
        saved = Path(state) / 'wta-workbooks'
        if saved.is_dir():
            shutil.copytree(saved, books)
        try:
            report = build(release=copy, state=state, oncourt=oncourt, today=today or date.today().isoformat(), sync=sync,
                           clock=clock or datetime.now(timezone.utc), workbooks=books, recordings=Path(scratch) / 'recordings', audit=False)
            return {'status': 'built', **{key: report[key] for key in ('version', 'previousVersion', 'changed', 'newMatches', 'heldForReview', 'notFoundAtSource', 'tours', 'recordings', 'recordingRejects')}}
        except Exception as exc:
            return {'status': 'failed', 'error': f'{type(exc).__name__}: {str(exc)[:300]}'}


RESULT_MARKER = 'WTA_RETURNS_RESULT '


def git_run(args, cwd=None, env=None, timeout=600):
    """Git from this process. No window on the PC, and an error is raised, never printed with secrets."""
    done = subprocess.run([str(a) for a in args], cwd=cwd, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace',
                          timeout=timeout, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if done.returncode:
        raise RuntimeError(f'{Path(str(args[0])).name} failed ({done.returncode}): {done.stderr[-600:]}')
    return done.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true', help='Read-only: build in a throwaway copy and report')
    mode.add_argument('--refresh', action='store_true', help='Used by the publisher inside the release it is saving')
    for name in ('release', 'state', 'oncourt'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--live-sha', default=None, help='The commit the live site serves, so its version folder is kept')
    parser.add_argument('--today', default=None)
    parser.add_argument('--recordings-url', default=RECORDINGS_URL, help='Where the women\'s Bet365 recordings are kept')
    args = parser.parse_args()
    sync = partial(sync_recordings, url=args.recordings_url)
    if args.check:
        report = check(release=args.release, state=args.state, oncourt=args.oncourt, today=args.today, sync=sync)
        print(json.dumps(report, indent=1))
        raise SystemExit(0 if report['status'] == 'built' else 1)
    paths, removed, report = refresh(run=git_run, release=args.release, state=args.state, oncourt=args.oncourt,
                                     live_sha=args.live_sha, today=args.today, sync=sync)
    # One line for the publisher to read. A failed refresh is a normal answer here, not a crash.
    print(RESULT_MARKER + json.dumps({'paths': [p.as_posix() for p in paths], 'removed': [p.as_posix() for p in removed], 'report': report}))


if __name__ == '__main__':
    main()
