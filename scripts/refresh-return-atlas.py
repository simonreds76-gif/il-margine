"""Once-daily local archive refresh. Publish only validated, changed static data.

Runs after the existing OnCourt morning refresh; no web request triggers this job.
Machine configuration contains paths and public project IDs, never credentials.
"""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime, timezone

BRANCH = 'codex/fair-odds-daily-pitch-20260908'
REMOTE = 'https://github.com/simonreds76-gif/il-margine.git'
SITE = 'https://ilmargine.bet'
TEAM = 'team_UgA9caW5xCBxDyssrOuTQz7S'
PROJECT = 'prj_OnvAAAzkpLa5N9uZI3Iy2mwEj6IL'
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from matchup_refresh import prepare as prepare_matchup
from refresh_matchday_portraits import CATALOGUE, catalogue_is_live, release_fingerprint
from tennis_score_integrity import score_detail_enrichment


class PublicationAuthRequired(RuntimeError):
    pass


def run(args, cwd=None, env=None, timeout=600):
    is_vercel = Path(str(args[0])).name.lower() in ('vercel', 'vercel.cmd', 'vercel.exe')
    if is_vercel:
        # Scheduled publication must never open an interactive device-login flow.
        env = {**(os.environ if env is None else env), 'CI': '1', 'VERCEL_TELEMETRY_DISABLED': '1'}
    result = subprocess.run([str(a) for a in args], cwd=cwd, env=env, capture_output=True,
                            text=True, encoding='utf-8', errors='replace', timeout=timeout,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        if is_vercel and any(marker in (result.stderr + result.stdout).lower() for marker in (
                'no existing credentials', 'no-credentials-found', 'token is not valid',
                'invalid token', 'token has expired', 'authentication required')):
            raise PublicationAuthRequired('Return Atlas publication requires Vercel CLI sign-in. '
                                          'Run vercel login deliberately on this PC; forecasts and signals do not need rerunning.')
        # Never print environment variables, authenticated headers or CLI credentials.
        raise RuntimeError(f'{Path(str(args[0])).name} failed ({result.returncode}): {result.stderr[-1800:]}')
    return result.stdout


def check_publication_access(checkout):
    vercel = shutil.which('vercel.cmd') or shutil.which('vercel')
    if not vercel:
        raise RuntimeError('Vercel CLI unavailable')
    project = json.loads(run([vercel, 'api', f'/v9/projects/{PROJECT}?teamId={TEAM}', '--raw'],
                             checkout, timeout=30))
    if project.get('id') != PROJECT or project.get('accountId') != TEAM:
        raise RuntimeError('Vercel publication project/team mismatch; no deployment attempted')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write_json(path, value):
    path = Path(path)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    temp.replace(path)


def fetch(url, timeout=60):
    request = urllib.request.Request(url, headers={'User-Agent': 'IlMargine-ReturnAtlas/1.0'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f'Source returned HTTP {response.status}')
        data = response.read(30_000_001)
    if len(data) > 30_000_000:
        raise RuntimeError('Unexpectedly large archive response')
    return data


def records(index):
    players = index['players']
    return {m[0]: [m[1], players[m[2]]['id'], players[m[3]]['id'], *m[4:]] for m in index['matches']}


def validate_transition(old, new, as_of):
    """Existing prices/results cannot silently change or disappear in an automatic release."""
    previous, candidate = records(old), records(new)
    if len(candidate) != len(new['matches']):
        raise ValueError('Duplicate match ID')
    for key, value in previous.items():
        if candidate.get(key) != value:
            raise ValueError(f'Existing record changed or disappeared: {key}; review required')
    for key, value in candidate.items():
        if value[0] > as_of or value[1] == value[2] or value[5] not in [0, 1]:
            raise ValueError(f'Invalid result: {key}')
        if not all(isinstance(p, (float, int)) and 1 < p < 1001 for p in value[3:5]):
            raise ValueError(f'Invalid paired odds: {key}')
    if len(candidate) - len(previous) > 400:
        raise ValueError('More than 400 new matches; review large backfill before publication')
    return candidate != previous


def validate_descriptions(old_details, new_details):
    """Retain strict event/set-score checks; audit harmless added tie-break points."""
    old_rows, new_rows = old_details['matches'], new_details['matches']
    for rows in (old_rows, new_rows):
        if any(not isinstance(r, list) or len(r) != 3 for r in rows):
            raise ValueError('Invalid match description row')
        if len({r[0] for r in rows}) != len(rows):
            raise ValueError('Duplicate match description ID')
    by_id = {r[0]: r for r in new_rows}
    enrichments = []
    for previous in old_rows:
        candidate = by_id.get(previous[0])
        if candidate == previous:
            continue
        if (candidate is None or candidate[1] != previous[1]
                or not score_detail_enrichment(previous[2], candidate[2])):
            raise ValueError(f'Existing match description changed: {previous[0]}; '
                             f'{previous[1:]} -> {candidate[1:] if candidate else None}; review required')
        enrichments.append({'matchId': previous[0], 'previousScore': previous[2],
                            'score': candidate[2]})
    return enrichments


def source_csv(data, year):
    text = data.decode('utf-8-sig')
    rows = list(csv.DictReader(io.StringIO(text), delimiter=';'))
    required = {'genre', 'categorie', 'date', 'match_id', 'joueur1', 'joueur2',
                'joueur1_id', 'joueur2_id', 'vainqueur_id', 'tournoi', 'tour',
                'surface', 'score', 'cote1_cloture', 'cote2_cloture'}
    if not rows or not required.issubset(rows[0]):
        raise ValueError('Odds archive is empty or its schema has changed')
    if any(not r['date'].startswith(str(year)) for r in rows):
        raise ValueError('Odds archive contains an unexpected season')
    return len(rows)


def live_version(route='return-atlas', *, timeout=60):
    html = fetch(SITE + '/' + route, timeout=timeout).decode('utf-8')
    match = re.search(r'/' + re.escape(route) + r'/data/(\d{8}-[a-f0-9]{12})/index.json', html)
    if not match:
        raise RuntimeError('Cannot verify the currently published archive')
    return match.group(1)


def wait_for_live_versions(expected, *, attempts=7, delay_seconds=10,
                           read_version=None, sleep=None):
    """Allow bounded alias/cache propagation; require both public pages to agree."""
    if attempts < 1:
        raise ValueError('At least one public verification attempt is required')
    read_version = read_version or (lambda route: live_version(route, timeout=10))
    sleep = sleep or time.sleep
    observed = {}
    for attempt in range(1, attempts + 1):
        observed = {}
        for route in expected:
            try:
                observed[route] = read_version(route)
            except (OSError, RuntimeError) as exc:
                # Transport errors can contain URLs; keep diagnostics non-sensitive.
                observed[route] = 'unavailable:' + type(exc).__name__
        if observed == expected:
            return {'attempts': attempt, 'expected': expected, 'observed': observed}
        print('ATLAS_PUBLIC_VERIFICATION_PENDING ' + json.dumps({
            'attempt': attempt, 'expected': expected, 'observed': observed}), flush=True)
        if attempt < attempts:
            sleep(delay_seconds)
    raise RuntimeError('Promotion completed but public archive verification failed after '
                       + str(attempts) + ' attempts: ' + json.dumps({
                           'expected': expected, 'observed': observed}))


def obsolete_versions(versions, new_version, prior_version, live):
    keep = {new_version, prior_version, live}
    for version in sorted(versions, reverse=True):
        if len(keep) >= 3:
            break
        keep.add(version)
    return [version for version in versions if version not in keep and re.fullmatch(r'\d{8}-[a-f0-9]{12}', version)]


def publish(checkout, version, status, save):
    # Authenticated curl requires an explicitly linked project even with --deployment.
    # Public IDs only; CLI credentials stay in the user's existing secure store.
    (checkout / '.vercel').mkdir(exist_ok=True)
    write_json(checkout / '.vercel/project.json', {'projectId': PROJECT, 'orgId': TEAM, 'projectName': 'il-margine'})
    vercel = shutil.which('vercel.cmd') or shutil.which('vercel')
    if not vercel:
        raise RuntimeError('Vercel CLI unavailable')
    prior_alias = json.loads(run([vercel, 'api', f'/v4/aliases/ilmargine.bet?teamId={TEAM}', '--raw'], checkout))['deploymentId']
    sha = run(['git', 'rev-parse', 'HEAD'], checkout).strip()
    if status.get('deploymentSha') == sha and status.get('deploymentId'):
        deployment_id = status['deploymentId']
    else:
        request_path = Path(status['stateDirectory']) / 'deployment-request.json'
        write_json(request_path, {'target': 'production', 'name': 'il-margine', 'project': PROJECT,
                                 'autoAssignCustomDomains': False,
                                 'gitSource': {'type': 'github', 'repoId': '1148849644', 'ref': BRANCH, 'sha': sha}})
        response = json.loads(run([vercel, 'api', f'/v13/deployments?teamId={TEAM}', '-X', 'POST',
                                   '--input', request_path, '--raw'], checkout, timeout=120))
        deployment_id = response['id']
        status.update(deploymentId=deployment_id, deploymentSha=sha, status='building')
        save()
    deadline = time.monotonic() + 2100
    while time.monotonic() < deadline:
        deployment = json.loads(run([vercel, 'api', f'/v13/deployments/{deployment_id}?teamId={TEAM}', '--raw'], checkout, timeout=90))
        state = deployment.get('readyState') or deployment.get('status')
        if state == 'READY':
            break
        if state in ['ERROR', 'CANCELED']:
            status.pop('deploymentId', None)
            raise RuntimeError(f'Candidate deployment {state}; public alias unchanged')
        time.sleep(30)
    else:
        raise RuntimeError('Candidate build timed out; public alias unchanged')
    url = 'https://' + deployment['url']
    page = run([vercel, 'curl', '/return-atlas', '--deployment', url, '--', '--fail', '--silent'], checkout, timeout=120)
    if version not in page or re.search(r'<meta[^>]+name="robots"[^>]+content="[^"]*noindex', page, re.I):
        # Vercel protection adds noindex as a HEADER; page metadata itself must stay indexable.
        raise RuntimeError('Candidate page failed version/indexability validation')
    candidate_index = run([vercel, 'curl', f'/return-atlas/data/{version}/index.json', '--deployment', url,
                           '--', '--fail', '--silent'], checkout, timeout=120)
    if not json.loads(candidate_index).get('matches'):
        raise RuntimeError('Candidate archive unavailable')
    matchup = read_json(checkout / 'src/data/tennis-matchup-release.json')
    page = run([vercel, 'curl', '/tennis-matchup', '--deployment', url, '--', '--fail', '--silent'], checkout, timeout=120)
    manifest = run([vercel, 'curl', matchup['indexUrl'], '--deployment', url, '--', '--fail', '--silent'], checkout, timeout=120)
    if matchup['version'] not in page or json.loads(manifest).get('totalMatches') != matchup['matches']:
        raise RuntimeError('Candidate Matchup Lab failed snapshot validation')
    if release_fingerprint(checkout):
        portraits = run([vercel, 'curl', '/tennis-matchup/portraits.json', '--deployment', url,
                        '--', '--fail', '--silent'], checkout, timeout=90)
        if json.loads(portraits) != read_json(checkout / CATALOGUE):
            raise RuntimeError('Candidate portraits failed catalogue validation')
    remote_sha = run(['git', 'ls-remote', 'origin', f'refs/heads/{BRANCH}'], checkout).split()[0]
    if remote_sha != sha:
        raise RuntimeError('Deployment branch advanced during build; refusing to promote older code')
    current_alias = json.loads(run([vercel, 'api', f'/v4/aliases/ilmargine.bet?teamId={TEAM}', '--raw'], checkout))['deploymentId']
    if current_alias != prior_alias:
        raise RuntimeError('Production changed during build; refusing to replace a newer release')
    run([vercel, 'promote', url, '--yes'], checkout, timeout=180)
    expected = {'return-atlas': version, 'tennis-matchup': matchup['version']}
    status.update(status='verifying', deploymentUrl=url, expectedPublicVersions=expected)
    save()
    verification = wait_for_live_versions(expected)
    for photo_attempt in range(7):
        if catalogue_is_live(checkout, SITE, fetch):
            break
        if photo_attempt == 6:
            raise RuntimeError('Public photo catalogue has not reached the tested release')
        time.sleep(10)
    status['publicVerification'] = {**verification, 'verifiedAt': datetime.now(timezone.utc).isoformat()}
    status.update(status='published', publishedVersion=version, publishedAt=datetime.now(timezone.utc).isoformat(), deploymentUrl=url)
    save()


def update_checkout(checkout, sleep=time.sleep):
    """Bring the publication copy up to date. A pull that is only slow gets a second try; any other error stops."""
    for last in (False, True):
        try:
            return run(['git', 'pull', '--ff-only', 'origin', BRANCH], checkout, timeout=300)
        except subprocess.TimeoutExpired:
            if last:
                raise
            sleep(20)


def refresh(config, dry_run=False):
    state = Path(config['stateDirectory'])
    checkout = Path(config['checkout'])
    status_path = state / 'status.json'
    status = read_json(status_path) if status_path.exists() else {}
    status.update(stateDirectory=str(state), startedAt=datetime.now(timezone.utc).isoformat(), status='checking', dryRun=dry_run)
    save = lambda: write_json(status_path, status)
    save()
    try:
        if not dry_run:
            # Fail promptly before copying archives, committing data or starting a build.
            check_publication_access(checkout if checkout.exists() else None)
        if not (checkout / '.git').exists():
            if dry_run:
                raise RuntimeError('Provision the isolated checkout before the dry run')
            run(['git', 'clone', '--filter=blob:none', '--sparse', '--single-branch', '--depth', '1', '--branch', BRANCH, REMOTE, checkout], timeout=600)
            run(['git', 'sparse-checkout', 'set', 'scripts', 'src/data', 'src/components/return-atlas', 'public/return-atlas'], checkout, timeout=600)
        if run(['git', 'status', '--porcelain', '--untracked-files=no'], checkout).strip():
            raise RuntimeError('Isolated publication checkout has uncommitted changes; preserving it for review')
        update_checkout(checkout)
        run(['git', 'sparse-checkout', 'add', 'public/tennis-matchup', 'config'], checkout)
        as_of = date.today().isoformat()
        current_year = date.today().year
        cache = state / 'source-cache'
        cache.mkdir(exist_ok=True)
        for year in range(2021, current_year + 1):
            target = cache / f'valuebetennis-{year}.csv'
            stamp = cache / f'{year}-checked.txt'
            if target.exists() and (year < current_year or (stamp.exists() and stamp.read_text() == as_of)):
                continue
            data = fetch(f'https://www.valuebetennis.com/datasets/valuebetennis-matchs-{year}.csv')
            source_csv(data, year)
            temporary = target.with_suffix('.tmp')
            temporary.write_bytes(data)
            temporary.replace(target)
            stamp.write_text(as_of)
        candidate = state / 'candidate'
        (candidate / 'oncourt').mkdir(parents=True, exist_ok=True)
        source = Path(config['oncourt'])
        files = [source / name for name in ['games_atp.csv', 'players_atp.csv', 'tours_atp.csv', 'stat_atp.csv']]
        fingerprints = [(p.stat().st_size, p.stat().st_mtime_ns) for p in files]
        if any(time.time() - p.stat().st_mtime > 30 * 3600 for p in files):
            raise RuntimeError('OnCourt export is older than 30 hours; public archive retained')
        for p in files:
            shutil.copy2(p, candidate / 'oncourt' / p.name)
        if fingerprints != [(p.stat().st_size, p.stat().st_mtime_ns) for p in files]:
            raise RuntimeError('OnCourt files changed while being copied; retry after refresh completes')
        env = dict(os.environ, RETURN_ATLAS_CONFIG=config['_path'], RETURN_ATLAS_CANDIDATE=str(candidate),
                   RETURN_ATLAS_AS_OF=as_of, RETURN_ATLAS_OUTPUT_ROOT=str(candidate / 'release'))
        run([sys.executable, HERE / 'return_atlas_history.py'], env=env, timeout=600)
        preview = candidate / 'preview'
        for filename in ['portraits.mjs', 'portrait-credits.html', 'return-atlas-wordmark.png']:
            shutil.copy2(Path(config['previewAssets']) / filename, preview / filename)
        run(['node', HERE / 'build-return-atlas.mjs', preview, as_of], env=env)
        run(['node', '--test', HERE / 'tests/return-atlas.test.mjs'], env=env)
        manifest_path = Path('src/data/return-atlas-release.json')
        old_manifest = read_json(checkout / manifest_path)
        new_manifest = read_json(candidate / 'release' / manifest_path)
        old = read_json(checkout / 'public' / old_manifest['indexUrl'].lstrip('/'))
        new = read_json(candidate / 'release/public' / new_manifest['indexUrl'].lstrip('/'))
        changed = validate_transition(old, new, as_of)
        # Detect score/event edits even when the numeric return remains unchanged.
        enrichments = {}
        for player in old['players']:
            old_details = read_json(checkout / 'public' / old_manifest['detailsBase'].lstrip('/') / (player['id'] + '.json'))
            new_details = read_json(candidate / 'release/public' / new_manifest['detailsBase'].lstrip('/') / (player['id'] + '.json'))
            for enrichment in validate_descriptions(old_details, new_details):
                enrichments[enrichment['matchId']] = enrichment
        changed = changed or bool(enrichments)
        status['scoreDetailEnrichments'] = list(enrichments.values())
        challenger_pointer = Path('src/data/challenger-atlas-release.json')
        challenger_new = None
        challenger_changed = False
        if (checkout / challenger_pointer).exists():
            from build_challenger_returns import build as build_challenger
            build_challenger(candidate / 'oncourt', cache, candidate / 'release', as_of)
            challenger_old = read_json(checkout / challenger_pointer)
            challenger_new = read_json(candidate / 'release' / challenger_pointer)
            if challenger_old['version'] != challenger_new['version']:
                from build_challenger_returns import validate_preserved
                validate_preserved(read_json(checkout / 'public' / challenger_old['indexUrl'].lstrip('/')),
                                   read_json(candidate / 'release/public' / challenger_new['indexUrl'].lstrip('/')))
                challenger_changed = True
            status['challenger'] = {k:challenger_new[k] for k in ('version','matches','through')}
        historical_prices = [cache / f'valuebetennis-{year}.csv' for year in range(2021, current_year + 1)]
        matchup_old, matchup_new, matchup_changed = prepare_matchup(checkout, candidate, new_manifest, as_of, historical_prices,
            schedule=source.parent / f'pinnacle-odds-{as_of}.csv')
        status.update(matchupVersion=matchup_new['version'], matchupMatches=matchup_new['matches'], matchupChanged=matchup_changed)
        h2h_audit = read_json(candidate / 'matchup-private/matchday-supplement-audit.json')
        status['matchdayH2H'] = {k: h2h_audit.get(k) for k in ('checkedAt', 'savedSchedule', 'scheduleState', 'scheduleRows', 'pairs', 'matches', 'unresolved', 'postMatchChecks')}
        portrait_audit = read_json(candidate / 'matchup-private/matchday-portrait-audit.json')
        portrait_changed = bool(portrait_audit.get('changed'))
        status['matchdayPortraits'] = portrait_audit
        status.pop('error', None)
        status.pop('failedAt', None)
        status.update(checkedAt=datetime.now(timezone.utc).isoformat(), matches=new_manifest['matches'],
                      through=new_manifest['through'], newMatches=new_manifest['matches'] - old_manifest['matches'])
        if dry_run:
            status.update(status='validated-dry-run', changed=changed or matchup_changed or portrait_changed or challenger_changed)
            save()
            return status
        stage_paths = []
        if challenger_changed:
            for rel in (challenger_pointer, Path('public/return-atlas/challenger-release.json'),
                        Path('public') / challenger_new['indexUrl'].lstrip('/')):
                (checkout / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(candidate / 'release' / rel, checkout / rel)
                stage_paths.append(rel)
        if portrait_changed:
            portrait_path = Path(CATALOGUE)
            (checkout / portrait_path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidate / 'release' / portrait_path, checkout / portrait_path)
            stage_paths.append(portrait_path)
        if matchup_changed:
            matchup_path = Path('public') / matchup_new['indexUrl'].lstrip('/').rsplit('/', 1)[0]
            matchup_pointer = Path('src/data/tennis-matchup-release.json')
            shutil.copytree(candidate / 'release' / matchup_path, checkout / matchup_path, dirs_exist_ok=True)
            shutil.copy2(candidate / 'release' / matchup_pointer, checkout / matchup_pointer)
            stage_paths.extend([matchup_path, matchup_pointer])
            data_root = (checkout / 'public/tennis-matchup/data').resolve()
            versions = [p.name for p in data_root.iterdir() if p.is_dir() and re.fullmatch(r'\d{8}-[a-f0-9]{12}', p.name)]
            for version in obsolete_versions(versions, matchup_new['version'], matchup_old['version'], live_version('tennis-matchup')):
                target = (data_root / version).resolve()
                if target.parent != data_root:
                    raise RuntimeError('Matchup cleanup escaped data directory')
                run(['git', 'rm', '-r', '--', target.relative_to(checkout.resolve())], checkout)
        if changed:
            data_path = Path('public') / new_manifest['indexUrl'].lstrip('/').rsplit('/', 1)[0]
            shutil.copytree(candidate / 'release' / data_path, checkout / data_path, dirs_exist_ok=True)
            shutil.copy2(candidate / 'release' / manifest_path, checkout / manifest_path)
            # Bound deployed static-file growth; history remains recoverable in Git.
            data_root = (checkout / 'public/return-atlas/data').resolve()
            versions = [p.name for p in data_root.iterdir() if p.is_dir() and re.fullmatch(r'\d{8}-[a-f0-9]{12}', p.name)]
            for version in obsolete_versions(versions, new_manifest['version'], old_manifest['version'], live_version()):
                target = (data_root / version).resolve()
                if target.parent != data_root:
                    raise RuntimeError('Archive cleanup escaped its dedicated data directory')
                run(['git', 'rm', '-r', '--', target.relative_to(checkout.resolve())], checkout)
            stage_paths.extend([data_path, manifest_path])
        else:
            new_manifest = old_manifest
        if stage_paths:
            # Both static archives share one validated commit and deployment.
            run(['git', 'add', '--', *stage_paths], checkout)
            run(['git', 'commit', '-m', f'data: refresh tennis research through {new_manifest["through"]}'], checkout)
            run(['git', 'push', 'origin', f'HEAD:{BRANCH}'], checkout, timeout=180)
        challenger_live = None
        if challenger_new:
            try:
                challenger_live = json.loads(fetch(SITE + '/return-atlas/challenger-release.json', timeout=15))['version']
            except (OSError, ValueError, KeyError):
                pass
        if (challenger_new and challenger_live != challenger_new['version']) or live_version() != new_manifest['version'] or live_version('tennis-matchup') != matchup_new['version'] or not catalogue_is_live(checkout, SITE, fetch):
            # Also recovers a previous successful commit whose push was interrupted.
            run(['git', 'push', 'origin', f'HEAD:{BRANCH}'], checkout, timeout=180)
            publish(checkout, new_manifest['version'], status, save)
        else:
            status.update(status='unchanged', publishedVersion=new_manifest['version'])
            save()
        return status
    except Exception as exc:
        status.update(status='failed', error=str(exc), errorType=type(exc).__name__,
                      failedAt=datetime.now(timezone.utc).isoformat())
        save()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    config = read_json(args.config)
    config['_path'] = str(Path(args.config).resolve())
    state = Path(config['stateDirectory'])
    state.mkdir(parents=True, exist_ok=True)
    # OS-owned lock releases even if Python crashes; no stale lock-file deadlock.
    import msvcrt
    with (state / 'refresh.lock').open('a+b') as lock:
        lock.seek(0)
        if not lock.read(1):
            lock.write(b'0'); lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            print('Return Atlas refresh already running')
            return
        result = refresh(config, args.dry_run)
        print(json.dumps({key: result.get(key) for key in ['status', 'through', 'matches', 'newMatches', 'publishedVersion']}))


if __name__ == '__main__':
    main()

