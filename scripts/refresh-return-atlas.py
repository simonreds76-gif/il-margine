"""Once-daily local archive refresh. Publish only validated, changed static data.

Runs after the existing OnCourt morning refresh; no web request triggers this job.
Machine configuration contains paths and public project IDs, never credentials.
"""
import argparse
import csv
import io
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.error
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
from matchup_refresh import load_snapshot, validate as validate_matchup
from tennis_score_integrity import score_detail_enrichment


from opening_odds_refresh import refresh as refresh_opening_odds
from wta_returns_publication import refresh as refresh_wta_returns
from vercel_publisher_auth import PublicationAuthRequired, prepare_environment
import challenger_publication as challenger
from atlas_production_release import (
    GOLDEN, deployment_request, deploys_now, golden_base, production_commit, require_golden_head,
    release_checkout, request_publisher_ops_alert, retry_golden_release, save_golden,
    verify_golden_deployment,
)
from tournament_returns_refresh import (DATA as TOURNAMENT_RETURNS, prepare as prepare_tournament_returns,
    expected_version as tournament_returns_version, page_version as tournament_returns_page_version,
    is_live as tournament_returns_is_live, validate as validate_tournament_returns)


def publication_auth_args(args, env):
    """Renew once under the credential lock; keep CLI arguments/quote passthrough intact."""
    metadata = {}
    env.update(prepare_environment(args[0], env, metadata=metadata))
    if metadata.get('renewed'):
        print('ATLAS_PUBLICATION_ACCESS_RENEWED ' + json.dumps(metadata), flush=True)
    # Linked project IDs do not populate currentTeam for CLI promotion when
    # a saved OAuth token is supplied through the child environment. Pin the
    # account explicitly for API/promotion calls. Curl has a CLI parser exception.
    arguments = list(args)
    option_end = arguments.index('--') if '--' in arguments else len(arguments)
    scopes = []
    for i, value in enumerate(arguments[1:option_end], 1):
        if value in ('--scope', '-S'):
            if i + 1 >= option_end:
                raise RuntimeError('Missing Vercel publication scope')
            scopes.append(str(arguments[i + 1]))
        elif str(value).startswith('--scope='):
            scopes.append(str(value).split('=', 1)[1])
    if any(scope != TEAM for scope in scopes):
        raise RuntimeError('Vercel publication scope mismatch; no command launched')
    if 'curl' in arguments[1:option_end]:
        # Vercel 54.4.1 forwards global flags to the system curl executable.
        # Bind its existing linked-project lookup through the documented env
        # instead; candidate team/project identity is checked before this call.
        if scopes:
            raise RuntimeError('Use project environment for Vercel curl scope')
        env.update(VERCEL_ORG_ID=TEAM, VERCEL_PROJECT_ID=PROJECT)
        return arguments
    return arguments if scopes else [arguments[0], '--scope', TEAM, *arguments[1:]]


def run(args, cwd=None, env=None, timeout=600):
    is_vercel = Path(str(args[0])).name.lower() in ('vercel', 'vercel.cmd', 'vercel.exe')
    if is_vercel:
        # Scheduled publication must never open an interactive device-login flow.
        env = {**(os.environ if env is None else env), 'CI': '1', 'VERCEL_TELEMETRY_DISABLED': '1'}
        args = publication_auth_args(args, env)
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
        detail = result.stderr[-1800:]
        if is_vercel and env.get('VERCEL_TOKEN'):
            detail = detail.replace(env['VERCEL_TOKEN'], '[redacted]')
        raise RuntimeError(f'{Path(str(args[0])).name} failed ({result.returncode}): {detail}')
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


def season_file(cache, year, get=None):
    """Save one season of the odds source. True when it holds matches.

    In early January the new season does not exist at the source yet (its public files run about a week behind).
    Then an empty file with the usual columns stands in and the source is asked again the next day. That is allowed
    only while we have never held a match of that season; a page or any other error still stops the job.
    """
    target = Path(cache) / f'valuebetennis-{year}.csv'
    held = target.exists() and len(target.read_text(encoding='utf-8-sig').splitlines()) > 1
    try:
        data = (get or fetch)(f'https://www.valuebetennis.com/datasets/valuebetennis-matchs-{year}.csv')
    except urllib.error.HTTPError as exc:
        if exc.code != 404 or held:
            raise
        data = None
    earlier = Path(cache) / f'valuebetennis-{year - 1}.csv'
    if not held and earlier.exists():
        with earlier.open(encoding='utf-8-sig') as stream:
            columns = stream.readline().strip()
        if data is None or data.decode('utf-8-sig').strip() == columns:
            target.write_text(columns + '\n', encoding='utf-8')
            return False
    if data is None:
        raise RuntimeError(f'Odds season {year} is not published and no earlier season is saved')
    source_csv(data, year)
    temporary = target.with_suffix('.tmp')
    temporary.write_bytes(data)
    temporary.replace(target)
    return True


def live_version(route='return-atlas', *, timeout=60):
    if route == 'challenger':
        try:
            return challenger.public_version(lambda path: fetch(SITE + path, timeout=timeout))
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError('Public Challenger release is incomplete') from exc
    if route == 'tournament-returns':
        return tournament_returns_page_version(fetch(SITE + '/tennis-matchday', timeout=timeout).decode('utf-8'))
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


def validate_live_history(live, source):
    """Compare against actual production too, not merely an older data branch."""
    if (live / challenger.POINTER).exists():
        _, existing = challenger.read_release(live)
        _, incoming = challenger.read_release(source)
        challenger.validate_preserved(existing, incoming)
    if (live / TOURNAMENT_RETURNS).exists():
        validate_tournament_returns(read_json(live / TOURNAMENT_RETURNS), read_json(source / TOURNAMENT_RETURNS))
    old_manifest = read_json(live / 'src/data/return-atlas-release.json')
    new_manifest = read_json(source / 'src/data/return-atlas-release.json')
    old = read_json(live / 'public' / old_manifest['indexUrl'].lstrip('/'))
    new = read_json(source / 'public' / new_manifest['indexUrl'].lstrip('/'))
    validate_transition(old, new, date.today().isoformat())
    for player in old['players']:
        validate_descriptions(
            read_json(live / 'public' / old_manifest['detailsBase'].lstrip('/') / (player['id'] + '.json')),
            read_json(source / 'public' / new_manifest['detailsBase'].lstrip('/') / (player['id'] + '.json')))
    validate_matchup(load_snapshot(live, read_json(live / 'src/data/tennis-matchup-release.json')),
                     load_snapshot(source, read_json(source / 'src/data/tennis-matchup-release.json')))


def data_release_paths(source):
    paths = []
    for route, pointer in [('return-atlas', 'return-atlas-release.json'),
                           ('tennis-matchup', 'tennis-matchup-release.json')]:
        manifest = read_json(source / 'src/data' / pointer)
        version = manifest['version']
        if not re.fullmatch(r'\d{8}-[a-f0-9]{12}', version):
            raise RuntimeError('Invalid archive version; publication stopped')
        expected = f'/{route}/data/{version}/index.json'
        if manifest['indexUrl'] != expected:
            raise RuntimeError('Archive URL is outside its version directory')
        paths += [Path('src/data') / pointer, Path('public') / route / 'data' / version]
    if (source / challenger.POINTER).exists():
        manifest, _ = challenger.read_release(source)
        paths.extend([challenger.POINTER, challenger.PUBLIC_POINTER, challenger.index_path(manifest)])
    if (source / 'public/tennis-matchday/context.json').exists():
        paths.append(Path('public/tennis-matchday/context.json'))
    if (source / CATALOGUE).exists():
        paths.append(Path(CATALOGUE))
    if (source / TOURNAMENT_RETURNS).exists():
        tournament_returns_version(source)
        paths.append(TOURNAMENT_RETURNS)
    return paths


def validate_release_diff(base_sha, checkout, allowed):
    names = run(['git', 'diff', '--name-only', '--no-renames', base_sha, 'HEAD'], checkout).splitlines()
    allowed = [p.as_posix() for p in allowed]
    if any(not any(name == p or name.startswith(p + '/') for p in allowed) for name in names):
        raise RuntimeError('Candidate includes unrelated changes; production preserved')
    return names


def trim_release_archives(checkout, production_versions, production_archives=None):
    """Bound only the staged release; keep current/live snapshots and Git history."""
    removed = []
    for route, pointer in [('return-atlas', 'return-atlas-release.json'),
                           ('tennis-matchup', 'tennis-matchup-release.json')]:
        root = (checkout / 'public' / route / 'data').resolve()
        if root != checkout.resolve() / 'public' / route / 'data':
            raise RuntimeError('Archive retention root escaped the release checkout')
        current = read_json(checkout / 'src/data' / pointer)['version']
        prior = production_versions[route]
        protected = {current, prior}
        present = [p.name for p in root.iterdir() if p.is_dir()
                   and re.fullmatch(r'\d{8}-[a-f0-9]{12}', p.name)]
        if not protected.issubset(present):
            raise RuntimeError('Current or production archive missing; retention stopped')
        versions = set(present) | set((production_archives or {}).get(route, []))
        for version in obsolete_versions(versions, current, prior, prior):
            target = (root / version).resolve()
            if target.parent != root:
                raise RuntimeError('Archive retention target escaped its version directory')
            relative = target.relative_to(checkout.resolve())
            # These immutable copies remain recoverable in the production parent
            # and old deployments. Never touch runtime/source data or Vercel builds.
            if target.exists():
                run(['git', 'rm', '-r', '--', relative], checkout)
            removed.append(relative)
    return removed


def check_static_budget(checkout):
    """Run the existing exact compression/size calculation before a cloud build."""
    script = checkout / 'scripts/compress-matchup-output.mjs'
    if not script.is_file():
        raise RuntimeError('Static-output preflight unavailable; publication stopped')
    env = dict(os.environ, VERCEL='0')  # read-only even on a CI host
    result = run(['node', script], checkout, env=env, timeout=240)
    marker = '[matchup-storage] '
    reports = [line[len(marker):] for line in result.splitlines() if line.startswith(marker)]
    if len(reports) != 1:
        raise RuntimeError('Static-output preflight report missing or ambiguous')
    report = json.loads(reports[0])
    # The cloud prebuild additionally generates small manager/crest thumbnails.
    # Leave 10 MB for those assets; retain the unchanged final 150 MB build guard.
    reserve = 10_000_000
    if report['publicBytes'] + reserve > report['maxPublicBytes']:
        raise RuntimeError('Static output plus generated-asset reserve exceeds budget')
    print('ATLAS_STATIC_OUTPUT_PREFLIGHT ' + result.strip(), flush=True)


def stage_on_production(source, state, deployment, *, worktree_root=None):
    live_sha = production_commit(deployment)
    sha = golden_base(run, source, live_sha)
    paths = data_release_paths(source)
    versions = [read_json(source / p)['version'] for p in paths if p.as_posix().startswith('src/data/')]
    context_path=source/'public/tennis-matchday/context.json'
    if context_path.exists(): versions.append(hashlib.sha256(context_path.read_bytes()).hexdigest())
    if release_fingerprint(source):
        versions.append(release_fingerprint(source))
    identity = hashlib.sha256(('retention-v1|' + '|'.join(versions)).encode()).hexdigest()[:12]
    destination = Path(worktree_root or 'D:/IlMargine/worktrees/return-atlas-publication') / (sha[:12] + '-' + identity)
    with release_checkout(run, source, destination, sha):
        if run(['git', 'status', '--porcelain', '--untracked-files=no'], destination).strip():
            raise RuntimeError('Data publication worktree needs recovery; preserving existing files')
        # New worktrees inherit the publisher's sparse selection. The cloud checkout
        # has ALL public assets, so a partial local tree understates its build size.
        if run(['git', 'config', '--bool', '--default', 'false', '--get',
                'core.sparseCheckout'], destination).strip() == 'true':
            if run(['git', 'config', '--bool', '--default', 'false', '--get',
                    'extensions.worktreeConfig'], destination).strip() != 'true':
                raise RuntimeError('Release sparse settings are not isolated; publication stopped')
            run(['git', 'sparse-checkout', 'add', 'public'], destination)
        validate_live_history(destination, source)
        production_versions, production_archives = {}, {}
        for route, pointer in [('return-atlas', 'return-atlas-release.json'),
                               ('tennis-matchup', 'tennis-matchup-release.json')]:
            # Keep the currently served archive available until the alias is promoted.
            production_versions[route] = json.loads(run(
                ['git', 'show', f'{live_sha}:src/data/{pointer}'], destination))['version']
            production_archives[route] = run(
                ['git', 'ls-tree', '-d', '--name-only', f'{sha}:public/{route}/data'],
                destination).splitlines()
        prior_challenger = None
        if (destination / challenger.POINTER).exists():
            live_pointer = f'{live_sha}:{challenger.POINTER.as_posix()}'
            # This publisher can introduce Challenger to golden before it is served.
            if run(['git', 'ls-tree', '--name-only', live_sha, '--', challenger.POINTER], destination).strip():
                prior_challenger = challenger.index_path(json.loads(run(['git', 'show', live_pointer], destination)))
        for relative in paths:
            origin, target = source / relative, destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if origin.is_dir():
                if target.exists():
                    existing = {p.relative_to(target): p.read_bytes() for p in target.rglob('*') if p.is_file()}
                    candidate = {p.relative_to(origin): p.read_bytes() for p in origin.rglob('*') if p.is_file()}
                    if existing != candidate:
                        raise RuntimeError('Immutable archive version changed; publication stopped')
                else:
                    shutil.copytree(origin, target)
            else:
                # Write with a fresh mtime so Git notices a same-size pointer update.
                shutil.copyfile(origin, target)
        removed = trim_release_archives(destination, production_versions, production_archives)
        if (source / challenger.POINTER).exists():
            # Published URLs are immutable. Keep the current and previous index in the
            # release; older generated copies remain in Git and their original deployments.
            current_index = challenger.index_path(read_json(source / challenger.POINTER))
            for asset in (destination / current_index.parent).glob('*.json'):
                relative = asset.relative_to(destination)
                if re.fullmatch(r'[a-f0-9]{14}', asset.stem) and relative not in (prior_challenger, current_index):
                    run(['git', 'rm', '--', relative], destination)
                    removed.append(relative)
        opening_paths, opening_report = refresh_opening_odds(
            run, destination, Path(state) / 'source-cache', date.today().isoformat())
        print('ATLAS_OPENING_ODDS ' + json.dumps(opening_report), flush=True)
        paths += opening_paths
        wta_paths, wta_removed, wta_report = refresh_wta_returns(
            run, destination, Path(state), live_sha, date.today().isoformat())
        print('ATLAS_WTA_RETURNS ' + json.dumps(wta_report), flush=True)
        paths += wta_paths
        removed += wta_removed
        check_static_budget(destination)
        run(['git', 'add', '--', *paths], destination)
        if run(['git', 'diff', '--cached', '--name-only'], destination).strip():
            run(['git', 'commit', '-m', 'data: refresh validated tennis archives on golden'], destination)
        validate_release_diff(sha, destination, [*paths, *removed])
        candidate_sha = run(['git', 'rev-parse', 'HEAD'], destination).strip()
        save_golden(run, destination, sha, candidate_sha)
        return destination, GOLDEN, sha, candidate_sha


def validate_deployment_identity(deployment, *, expected_sha=None, expected_id=None):
    owners = [deployment.get('ownerId'), (deployment.get('team') or {}).get('id')]
    owners = [owner for owner in owners if owner]
    if not owners or any(owner != TEAM for owner in owners) or deployment.get('projectId') != PROJECT:
        raise RuntimeError('Vercel deployment project/team mismatch; publication stopped')
    if deployment.get('target') != 'production':
        raise RuntimeError('Candidate is not built for production; publication stopped')
    if expected_id and deployment.get('id') != expected_id:
        raise RuntimeError('Vercel deployment ID mismatch; publication stopped')
    if expected_sha:
        verify_golden_deployment(deployment, expected_sha)


def context_is_live(checkout):
    path=checkout/'public/tennis-matchday/context.json'
    if not path.exists():return True
    try:return json.loads(fetch(SITE+'/tennis-matchday/context.json'))==read_json(path)
    except Exception:return False


def publish(checkout, version, status, save):
    return retry_golden_release(
        lambda: publish_once(checkout, version, status, save), status, save,
        lambda: request_publisher_ops_alert(run, checkout),
    )


def verify_candidate_portraits(checkout, vercel, url):
    # Bound the HTTP transfer and the CLI's separate deployment-protection lookup.
    command = [
        vercel, 'curl', '/tennis-matchup/portraits.json', '--deployment', url, '--',
        '--fail', '--silent', '--show-error', '--connect-timeout', '5', '--max-time', '12',
        '--retry', '1', '--retry-delay', '1', '--retry-max-time', '15',
    ]
    started = time.monotonic()
    for attempt in (1, 2):
        try:
            portraits = run(command, checkout, timeout=35)
            break
        except subprocess.TimeoutExpired as problem:
            if attempt == 2:
                raise RuntimeError('Candidate portraits verification timed out after two attempts') from problem
            print('Candidate portraits request timed out; retrying the same deployment.', flush=True)
            time.sleep(1)
    if json.loads(portraits) != read_json(checkout / CATALOGUE):
        raise RuntimeError('Candidate portraits failed catalogue validation')
    print(f'Candidate portraits verified in {time.monotonic() - started:.1f}s.', flush=True)


def publish_once(checkout, version, status, save):
    # Authenticated curl requires an explicitly linked project even with --deployment.
    # Public IDs only; CLI credentials stay in the user's existing secure store.
    (checkout / '.vercel').mkdir(exist_ok=True)
    write_json(checkout / '.vercel/project.json', {'projectId': PROJECT, 'orgId': TEAM, 'projectName': 'il-margine'})
    vercel = shutil.which('vercel.cmd') or shutil.which('vercel')
    if not vercel:
        raise RuntimeError('Vercel CLI unavailable')
    prior_alias = json.loads(run([vercel, 'api', f'/v4/aliases/ilmargine.bet?teamId={TEAM}', '--raw'], checkout))['deploymentId']
    production = json.loads(run([vercel, 'api', f'/v13/deployments/{prior_alias}?teamId={TEAM}', '--raw'], checkout))
    validate_deployment_identity(production, expected_id=prior_alias)
    checkout, release_branch, base, sha = stage_on_production(checkout, status['stateDirectory'], production)
    (checkout / '.vercel').mkdir(exist_ok=True)
    write_json(checkout / '.vercel/project.json', {'projectId': PROJECT, 'orgId': TEAM, 'projectName': 'il-margine'})
    reusable = status.get('releaseBranch') == GOLDEN and status.get('deploymentSha') == sha
    status.update(productionBaseSha=production_commit(production), goldenBaseSha=base, releaseBranch=release_branch)
    if not deploys_now():
        # publishedVersion and publicVerification keep describing what the site serves until the 21:00 deploy.
        status.update(status='saved', savedVersion=version, releaseSha=sha, savedAt=datetime.now(timezone.utc).isoformat())
        save()
        print('Checked archives saved to golden; the 21:00 deploy publishes them', flush=True)
        return
    require_golden_head(run, checkout, sha)
    if reusable and status.get('deploymentId'):
        deployment_id = status['deploymentId']
    else:
        request_path = Path(status['stateDirectory']) / 'deployment-request.json'
        write_json(request_path, deployment_request(PROJECT, sha))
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
    validate_deployment_identity(deployment, expected_sha=sha, expected_id=deployment_id)
    url = 'https://' + deployment['url']
    page = run([vercel, 'curl', '/return-atlas', '--deployment', url, '--', '--fail', '--silent'], checkout, timeout=120)
    if version not in page or re.search(r'<meta[^>]+name="robots"[^>]+content="[^"]*noindex', page, re.I):
        # Vercel protection adds noindex as a HEADER; page metadata itself must stay indexable.
        raise RuntimeError('Candidate page failed version/indexability validation')
    candidate_index = run([vercel, 'curl', f'/return-atlas/data/{version}/index.json', '--deployment', url,
                           '--', '--fail', '--silent'], checkout, timeout=120)
    if not json.loads(candidate_index).get('matches'):
        raise RuntimeError('Candidate archive unavailable')
    challenger_manifest, _ = challenger.read_release(checkout)
    def candidate_public_bytes(path):
        return run([vercel, 'curl', path, '--deployment', url, '--', '--fail', '--silent'],
                   checkout, timeout=120).encode('utf-8')
    if challenger.public_version(candidate_public_bytes) != challenger_manifest['version']:
        raise RuntimeError('Candidate Challenger version differs from validated release')
    matchup = read_json(checkout / 'src/data/tennis-matchup-release.json')
    page = run([vercel, 'curl', '/tennis-matchup', '--deployment', url, '--', '--fail', '--silent'], checkout, timeout=120)
    manifest = run([vercel, 'curl', matchup['indexUrl'], '--deployment', url, '--', '--fail', '--silent'], checkout, timeout=120)
    if matchup['version'] not in page or json.loads(manifest).get('totalMatches') != matchup['matches']:
        raise RuntimeError('Candidate Matchup Lab failed snapshot validation')
    if release_fingerprint(checkout):
        verify_candidate_portraits(checkout, vercel, url)
    context_path=checkout/'public/tennis-matchday/context.json'
    if context_path.exists():
        context_response=run([vercel,'curl','/tennis-matchday/context.json','--deployment',url,'--','--fail','--silent'],checkout,timeout=120)
        if json.loads(context_response)!=read_json(context_path):
            raise RuntimeError('Candidate Matchday context differs from validated snapshot')
    returns_version = tournament_returns_version(checkout)
    if returns_version:
        returns_page = run([vercel, 'curl', '/tennis-matchday', '--deployment', url, '--', '--fail', '--silent'], checkout, timeout=120)
        if tournament_returns_page_version(returns_page) != returns_version:
            raise RuntimeError('Candidate tournament returns differ from validated snapshot')
    current_alias = json.loads(run([vercel, 'api', f'/v4/aliases/ilmargine.bet?teamId={TEAM}', '--raw'], checkout))['deploymentId']
    if current_alias != prior_alias:
        raise RuntimeError('Production changed during build; refusing to replace a newer release')
    require_golden_head(run, checkout, sha)
    run([vercel, 'promote', url, '--yes'], checkout, timeout=180)
    expected = {'return-atlas': version, 'tennis-matchup': matchup['version']}
    expected['challenger'] = challenger_manifest['version']
    if returns_version:
        expected['tournament-returns'] = returns_version
    status.update(status='verifying', deploymentUrl=url, expectedPublicVersions=expected)
    save()
    verification = wait_for_live_versions(expected)
    for photo_attempt in range(7):
        if catalogue_is_live(checkout, SITE, fetch):
            break
        if photo_attempt == 6:
            raise RuntimeError('Public photo catalogue has not reached the tested release')
        time.sleep(10)
    if context_path.exists():
        expected_context=read_json(context_path)
        for attempt in range(7):
            try: live_context=json.loads(fetch(SITE+'/tennis-matchday/context.json'))
            except Exception: live_context=None
            if live_context==expected_context: break
            if attempt==6:raise RuntimeError('Public Matchday context has not reached the tested release')
            time.sleep(10)
        status['matchdayContextPublished']={'version':expected_context['version'],'sourceUpdatedAt':expected_context['sourceUpdatedAt'],
            'resultsThrough':expected_context['results']['through'],'verifiedAt':datetime.now(timezone.utc).isoformat()}
    status['publicVerification'] = {**verification, 'verifiedAt': datetime.now(timezone.utc).isoformat()}
    status.update(status='published', publishedVersion=version, publishedAt=datetime.now(timezone.utc).isoformat(), deploymentUrl=url)
    save()


def record_live_receipts(status, state, checkout, challenger_manifest, recovered, captures, capture_hash, fingerprint, save):
    if status['status'] == 'saved':
        return  # Not on the site yet, so there is nothing seen live to receipt.
    # The candidate's content hash was verified on the live domain above.
    # Record the exact recovered fixture fingerprint for this scheduled run.
    eligible = sum(y['archive_completed_main_draw_matches'] for y in challenger_manifest['coverage'].values())
    status['challengerPublished'] = {**status['challenger'], 'verifiedAt': datetime.now(timezone.utc).isoformat(),
        'eligible': eligible, 'unpriced': eligible-challenger_manifest['matches'], 'verifiedRecovery':len(recovered),
        'verifiedPrematchCaptures':len(captures), 'verifiedPrematchCaptureHash':capture_hash,
        'verifiedRecoveryHash':fingerprint, 'refreshStartedAt':status['startedAt'],
        'tennisRunId':os.environ.get('TENNIS_RUNTIME_RUN_ID')}
    receipts = state / 'challenger-coverage'
    receipts.mkdir(exist_ok=True)
    stamp = datetime.fromisoformat(status['startedAt']).strftime('%Y-%m-%dT%H%M%SZ')
    receipt_path = receipts / (stamp+'.json')
    write_json(receipt_path, status['challengerPublished'])
    if read_json(receipt_path) != status['challengerPublished']:
        raise RuntimeError('Saved Challenger verification does not match the published archive')
    save()
    if tournament_returns_version(checkout):
        status['tournamentReturnsPublished'] = {'version': tournament_returns_version(checkout), 'verifiedAt': datetime.now(timezone.utc).isoformat()}
        save()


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
        run(['git', 'pull', '--ff-only', 'origin', BRANCH], checkout, timeout=180)
        run(['git', 'sparse-checkout', 'add', 'public/tennis-matchup', 'public/tennis-matchday', 'config'], checkout)
        as_of = date.today().isoformat()
        current_year = date.today().year
        cache = state / 'source-cache'
        cache.mkdir(exist_ok=True)
        for year in range(2021, current_year + 1):
            target = cache / f'valuebetennis-{year}.csv'
            stamp = cache / f'{year}-checked.txt'
            if target.exists() and (year < current_year or (stamp.exists() and stamp.read_text() == as_of)):
                continue
            if season_file(cache, year):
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
        # Additional context inputs are optional for the independent archives.
        # Remove only stale copies in this dedicated candidate directory when
        # absent; context validation will retain the last public view.
        for name in ('today_atp.csv','extraction-status.json'):
            extra=source/name; copied=candidate/'oncourt'/name
            if copied.exists():copied.unlink()
            if extra.exists():
                try:shutil.copy2(extra,copied)
                except OSError:pass
        # The source can re-stamp old matches by a day; the builder keeps our published dates.
        published_atlas = read_json(checkout / 'src/data/return-atlas-release.json')
        env = dict(os.environ, RETURN_ATLAS_CONFIG=config['_path'], RETURN_ATLAS_CANDIDATE=str(candidate),
                   RETURN_ATLAS_AS_OF=as_of, RETURN_ATLAS_OUTPUT_ROOT=str(candidate / 'release'),
                   RETURN_ATLAS_PUBLISHED=str(checkout / 'public' / published_atlas['indexUrl'].lstrip('/')))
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
        held = read_json(candidate / 'data/audit.json')
        status['publishedDatesKept'] = len(held.get('publishedDatesKept', []))
        status['publishedPricesKept'] = len(held.get('publishedPricesKept', []))
        # Detect score/event edits even when the numeric return remains unchanged.
        enrichments = {}
        for player in old['players']:
            old_details = read_json(checkout / 'public' / old_manifest['detailsBase'].lstrip('/') / (player['id'] + '.json'))
            new_details = read_json(candidate / 'release/public' / new_manifest['detailsBase'].lstrip('/') / (player['id'] + '.json'))
            for enrichment in validate_descriptions(old_details, new_details):
                enrichments[enrichment['matchId']] = enrichment
        changed = changed or bool(enrichments)
        status['scoreDetailEnrichments'] = list(enrichments.values())
        challenger_manifest, challenger_changed = challenger.prepare(checkout, candidate, cache, as_of)
        from build_challenger_returns import checked_captures, checked_recovery, fixture_records
        _, checked_archive = challenger.read_release(candidate / 'release')
        records = fixture_records(checked_archive)
        recovered, fingerprint = checked_recovery(records)
        captures, capture_hash = checked_captures(records)
        del checked_archive
        status['challenger'] = {k: challenger_manifest[k] for k in ('version', 'matches', 'through', 'players')}
        status['challenger'].update(changed=challenger_changed, checkedAt=datetime.now(timezone.utc).isoformat())
        historical_prices = [cache / f'valuebetennis-{year}.csv' for year in range(2021, current_year + 1)]
        matchup_old, matchup_new, matchup_changed = prepare_matchup(checkout, candidate, new_manifest, as_of, historical_prices,
            schedule=source.parent / f'pinnacle-odds-{as_of}.csv')
        status.update(matchupVersion=matchup_new['version'], matchupMatches=matchup_new['matches'], matchupChanged=matchup_changed)
        h2h_audit = read_json(candidate / 'matchup-private/matchday-supplement-audit.json')
        status['matchdayH2H'] = {k: h2h_audit.get(k) for k in ('checkedAt', 'savedSchedule', 'scheduleState', 'scheduleRows', 'pairs', 'matches', 'unresolved', 'postMatchChecks')}
        portrait_audit = read_json(candidate / 'matchup-private/matchday-portrait-audit.json')
        portrait_changed = bool(portrait_audit.get('changed'))
        status['matchdayPortraits'] = portrait_audit
        context_relative=Path('public/tennis-matchday/context.json')
        context_candidate=candidate/'release'/context_relative
        context_changed=context_candidate.exists() and (not (checkout/context_relative).exists() or (checkout/context_relative).read_bytes()!=context_candidate.read_bytes())
        status['matchdayContext']=read_json(candidate/'matchup-private/matchday-context-audit.json')
        returns_report = prepare_tournament_returns(checkout, candidate)
        status['tournamentReturns'] = returns_report
        returns_changed = returns_report['changed']
        status.pop('error', None)
        status.pop('errorType', None)
        status.pop('failedAt', None)
        status.update(checkedAt=datetime.now(timezone.utc).isoformat(), matches=new_manifest['matches'],
                      through=new_manifest['through'], newMatches=new_manifest['matches'] - old_manifest['matches'])
        if dry_run:
            status.update(status='validated-dry-run', changed=changed or matchup_changed or portrait_changed or context_changed or returns_changed or challenger_changed)
            save()
            return status
        stage_paths = []
        if challenger_changed:
            for relative in (challenger.POINTER, challenger.PUBLIC_POINTER, challenger.index_path(challenger_manifest)):
                (checkout / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(candidate / 'release' / relative, checkout / relative)
                stage_paths.append(relative)
        if returns_changed:
            shutil.copy2(candidate / 'release' / TOURNAMENT_RETURNS, checkout / TOURNAMENT_RETURNS)
            stage_paths.append(TOURNAMENT_RETURNS)
        if context_changed:
            (checkout/context_relative).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(context_candidate,checkout/context_relative)
            stage_paths.append(context_relative)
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
        try:
            challenger_live = live_version('challenger')
        except (OSError, RuntimeError):
            challenger_live = None
        if challenger_live != challenger_manifest['version'] or live_version() != new_manifest['version'] or live_version('tennis-matchup') != matchup_new['version'] or not catalogue_is_live(checkout, SITE, fetch) or not context_is_live(checkout) or not tournament_returns_is_live(checkout, SITE, fetch):
            # Also recovers a previous successful commit whose push was interrupted.
            run(['git', 'push', 'origin', f'HEAD:{BRANCH}'], checkout, timeout=180)
            publish(checkout, new_manifest['version'], status, save)
        else:
            status.update(status='unchanged', publishedVersion=new_manifest['version'])
            save()
        record_live_receipts(status, state, checkout, challenger_manifest, recovered, captures, capture_hash, fingerprint, save)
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

