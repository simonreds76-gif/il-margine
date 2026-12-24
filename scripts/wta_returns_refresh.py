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
import io
import json
import re
import shutil
import subprocess
import tempfile
import types
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

FIRST_YEAR = 2022
MAX_RESULT_AGE_HOURS = 30
ARCHIVE_NAME = 'valuebetennis-{year}.csv'
WORKBOOK_NAME = 'wta-{year}.xlsx'
WORKBOOK_URL = 'http://www.tennis-data.co.uk/{year}w/{year}.xlsx'
WORKBOOK_COLUMNS = {'Date', 'Winner', 'Loser', 'Comment', 'B365W', 'B365L'}
VERSION = re.compile(r'\d{8}-[a-f0-9]{12}')
WOMEN_PATHS = ('src/data/wta-atlas-release.json', 'public/return-atlas/wta/data')


def load_builder(release):
    """This release's own builder, read from its file. Compiled in memory so no cache file lands in the release."""
    path = Path(release) / 'scripts/build_wta_returns.py'
    module = types.ModuleType('build_wta_returns')
    module.__file__ = str(path)
    exec(compile(path.read_text(encoding='utf-8'), str(path), 'exec'), module.__dict__)
    return module


def download(url, timeout=60):
    request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(8_000_001)
    if len(data) > 8_000_000:
        raise ValueError('Workbook is larger than expected')
    return data


def workbook_rows(data):
    """Number of result rows in a season workbook, after checking it is the file we expect."""
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    rows = iter(book.active.values)
    head = set(next(rows, ()) or ())
    if not WORKBOOK_COLUMNS <= head:
        raise ValueError('Workbook columns are not the expected ones')
    count = sum(1 for row in rows if row and row[0] is not None)
    book.close()
    return count


def prepare_workbooks(folder, seed, year, today, fetch, write=True):
    """Season workbooks for the Bet365 price. Kept in the publisher's own folder, never in the research data.

    Past seasons are copied once from the PC's saved files. This season's file is asked for once a day.
    A failed or shorter download changes nothing and is only noted.
    """
    folder, seed = Path(folder), Path(seed)
    folder.mkdir(parents=True, exist_ok=True)
    for season in range(FIRST_YEAR, year + 1):
        target, saved = folder / WORKBOOK_NAME.format(year=season), seed / WORKBOOK_NAME.format(year=season)
        if not target.exists() and saved.exists():
            shutil.copy2(saved, target)
    target, stamp = folder / WORKBOOK_NAME.format(year=year), folder / f'{year}-checked.txt'
    note = 'checked earlier today'
    if not stamp.exists() or stamp.read_text(encoding='utf-8') != today:
        try:
            data = fetch(WORKBOOK_URL.format(year=year))
            rows = workbook_rows(data)
            if target.exists() and rows < workbook_rows(target.read_bytes()):
                raise ValueError('Download has fewer rows than the saved workbook')
            if write:
                temporary = target.with_suffix('.tmp')
                temporary.write_bytes(data)
                temporary.replace(target)
                stamp.write_text(today, encoding='utf-8')
            note = 'updated'
        except Exception as exc:  # the Bet365 price waits a day; Pinnacle prices are not affected
            note = f'not updated ({type(exc).__name__}: {str(exc)[:120]})'
    return [folder / WORKBOOK_NAME.format(year=season) for season in range(FIRST_YEAR, year + 1)
            if (folder / WORKBOOK_NAME.format(year=season)).exists()], note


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


def build(*, release, state, oncourt, today, fetch, clock, workbooks=None, write_workbooks=True, audit=True):
    release, state, oncourt = Path(release), Path(state), Path(oncourt)
    builder = load_builder(release)
    check_results_age(oncourt, clock)
    year = int(today[:4])
    archive = builder.season_files(state / 'source-cache', ARCHIVE_NAME, FIRST_YEAR, year)
    files, note = prepare_workbooks(workbooks or state / 'wta-workbooks', oncourt.parent / 'backtest', year, today, fetch, write_workbooks)
    report = builder.build_release(oncourt, archive, files, release, today, audit_dir=state / 'wta-returns' if audit else None)
    return report | {'workbook': note}


def refresh(*, run, release, state, oncourt, live_sha=None, today=None, fetch=download, clock=None):
    """Returns (paths to save, version folders removed, report). Never raises: a failure restores the release."""
    release = Path(release)
    today = today or date.today().isoformat()
    try:
        report = build(release=release, state=state, oncourt=oncourt, today=today, fetch=fetch, clock=clock or datetime.now(timezone.utc))
        keep = {report['version'], report['previousVersion'], production_version(run, release, live_sha)}
        removed = trim(run, release, keep)
        paths = [Path(WOMEN_PATHS[0]), Path(WOMEN_PATHS[1]) / report['version']]
        summary = {key: report[key] for key in ('version', 'previousVersion', 'changed', 'checkedAt', 'through', 'newMatches', 'heldForReview', 'notFoundAtSource', 'tours', 'workbook')}
        return paths, removed, {'status': 'built', **summary}
    except Exception as exc:
        restore(run, release)
        return [], [], {'status': 'failed', 'error': f'{type(exc).__name__}: {str(exc)[:300]}'}


def check(*, release, state, oncourt, today=None, fetch=download, clock=None):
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
            report = build(release=copy, state=state, oncourt=oncourt, today=today or date.today().isoformat(), fetch=fetch,
                           clock=clock or datetime.now(timezone.utc), workbooks=books, audit=False)
            return {'status': 'built', **{key: report[key] for key in ('version', 'previousVersion', 'changed', 'newMatches', 'heldForReview', 'notFoundAtSource', 'tours', 'workbook')}}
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
    args = parser.parse_args()
    if args.check:
        report = check(release=args.release, state=args.state, oncourt=args.oncourt, today=args.today)
        print(json.dumps(report, indent=1))
        raise SystemExit(0 if report['status'] == 'built' else 1)
    paths, removed, report = refresh(run=git_run, release=args.release, state=args.state, oncourt=args.oncourt,
                                     live_sha=args.live_sha, today=args.today)
    # One line for the publisher to read. A failed refresh is a normal answer here, not a crash.
    print(RESULT_MARKER + json.dumps({'paths': [p.as_posix() for p in paths], 'removed': [p.as_posix() for p in removed], 'report': report}))


if __name__ == '__main__':
    main()
