"""Put validated archive data on golden before an explicitly verified release."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time


GOLDEN = 'golden-with-speed-insights'
GOLDEN_REF = 'refs/heads/' + GOLDEN


def deploys_now():
    """Data jobs save their checked data to golden and leave the build to the 21:00 production deploy.

    Every build is paid for, and golden moves every few minutes, so daytime builds were often thrown away
    (24 Dec 2026). Set PUBLISHER_DEPLOYS_NOW=1 to build and promote from the job itself again."""
    return os.environ.get('PUBLISHER_DEPLOYS_NOW') == '1'


class GoldenAdvanced(RuntimeError):
    """The validated tree is stale and must be staged again."""


def request_publisher_ops_alert(run, checkout):
    """Request the hosted check without copying the ops bot credentials to the PC."""
    try:
        run(['gh', 'workflow', 'run', 'ops-alert-check.yml', '--repo',
             'simonreds76-gif/il-margine', '--ref', 'main'], checkout, timeout=30)
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        print('WARNING: Could not request Ops Alert Check. See the saved publication failure.',
              file=sys.stderr, flush=True)


def retry_golden_release(publish_once, status, save, alert_on_failure):
    """Retry the whole staging and deployment validation after a lost race."""
    for attempt in range(1, 4):
        status['publicationAttempt'] = attempt
        try:
            return publish_once()
        except GoldenAdvanced as error:
            if attempt == 3:
                status.update(status='failed', errorType='GoldenAdvanced',
                              error='Golden advanced during release on all 3 attempts.')
                save()
                alert_on_failure()
                raise GoldenAdvanced(status['error']) from error
            print(f'Golden advanced during release on attempt {attempt}/3. '
                  'Re-fetching golden and validating a fresh release.', flush=True)


def production_commit(deployment):
    meta = deployment.get('meta') or {}
    values = [meta.get(k) for k in ('githubCommitSha', 'gitCommitSha') if meta.get(k)]
    if (deployment.get('gitSource') or {}).get('sha'):
        values.append(deployment['gitSource']['sha'])
    if not values or any(not isinstance(s, str) or not re.fullmatch(r'[a-f0-9]{40}', s) for s in values):
        raise RuntimeError('Cannot establish the exact production commit')
    if len(set(values)) != 1:
        raise RuntimeError('Conflicting production commit metadata')
    return values[0]


def golden_head(run, root):
    fields = run(['git', 'ls-remote', '--exit-code', 'origin', GOLDEN_REF], root).split()
    if len(fields) != 2 or fields[1] != GOLDEN_REF or not re.fullmatch(r'[a-f0-9]{40}', fields[0]):
        raise RuntimeError('Cannot verify the remote golden commit')
    return fields[0]


def require_golden_head(run, root, sha):
    if golden_head(run, root) != sha:
        raise GoldenAdvanced('Golden advanced during release; stage and verify again')


# A dropped connection is worth another try; any other git error is real and stops at once.
NETWORK_DROPS = ('rpc failed', 'connection was reset', 'connection reset', 'early eof', 'unexpected disconnect',
                 'could not resolve host', 'timed out', 'operation timed out', 'remote end hung up')
FETCH_WAITS = (15, 45)


def fetch_golden(run, root, wait=time.sleep):
    """Fetch golden, retrying up to twice after a dropped connection (18 Dec: one reset cost a day's release)."""
    for attempt in range(len(FETCH_WAITS) + 1):
        try:
            return run(['git', 'fetch', '--no-tags', 'origin', GOLDEN_REF], root)
        except RuntimeError as error:
            dropped = any(marker in str(error).lower() for marker in NETWORK_DROPS)
            if not dropped or attempt == len(FETCH_WAITS):
                raise
            print(f'Golden fetch lost its connection (attempt {attempt + 1}/{len(FETCH_WAITS) + 1}); '
                  f'retrying in {FETCH_WAITS[attempt]}s.', flush=True)
            wait(FETCH_WAITS[attempt])


def golden_base(run, root, live_sha):
    fetch_golden(run, root)
    base = run(['git', 'rev-parse', 'FETCH_HEAD'], root).strip()
    require_golden_head(run, root, base)
    try:
        run(['git', 'merge-base', '--is-ancestor', live_sha, base], root)
    except (RuntimeError, subprocess.CalledProcessError):
        raise RuntimeError('Serving commit is outside golden. Run Live data to golden, verify its result, '
                           'and complete the golden cutover before automated publication') from None
    config = json.loads(run(['git', 'show', base + ':vercel.json'], root))
    rules = config.get('git', {}).get('deploymentEnabled')
    if rules is not False and not (isinstance(rules, dict) and rules.get(GOLDEN) is False
                                   and all(value is False for value in rules.values())):
        raise RuntimeError('Golden Git pushes must not deploy automatically')
    return base


def save_golden(run, root, base, sha):
    require_golden_head(run, root, base)
    if sha != base:
        run(['git', 'merge-base', '--is-ancestor', base, sha], root)
        # A concurrent writer's commit cannot be overwritten by this fast-forward-only push.
        try:
            run(['git', 'push', 'origin', sha + ':' + GOLDEN_REF], root)
        except (RuntimeError, subprocess.CalledProcessError) as error:
            remote = golden_head(run, root)
            if remote == sha:
                return  # Accepted despite the lost or failed push response.
            if remote != base:
                raise GoldenAdvanced('Golden advanced during release; stage and verify again') from error
            raise
    require_golden_head(run, root, sha)


def deployment_request(project, sha):
    if not re.fullmatch(r'[a-f0-9]{40}', sha):
        raise RuntimeError('Invalid golden deployment commit')
    return {'target': 'production', 'name': 'il-margine', 'project': project,
            'autoAssignCustomDomains': False,
            'gitSource': {'type': 'github', 'repoId': '1148849644', 'ref': GOLDEN, 'sha': sha}}


def verify_golden_deployment(deployment, sha):
    refs = [ref for ref in ((deployment.get('gitSource') or {}).get('ref'),
                           (deployment.get('meta') or {}).get('githubCommitRef')) if ref]
    if production_commit(deployment) != sha or not refs or any(ref not in (GOLDEN, GOLDEN_REF) for ref in refs):
        raise RuntimeError('Deployment does not identify the verified golden commit')


@contextmanager
def release_checkout(run, source, target, base):
    """Never clean a checkout that we did not create for this attempt."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.resolve().parent != target.parent.resolve():
        raise RuntimeError('Release checkout escaped its staging directory')
    created = not target.exists()
    if created:
        run(['git', 'worktree', 'add', '--detach', target, base], source)
    try:
        yield
    except Exception as error:
        if created:
            try:
                run(['git', 'worktree', 'remove', '--force', target], source)
            except (RuntimeError, subprocess.CalledProcessError):
                error.add_note(f'Could not clean failed publisher checkout: {target}')
        raise


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def football_paths(root):
    paths = set()
    def add_url(url, prefix):
        if not isinstance(url, str) or not url.startswith(prefix) or not url.endswith('.json'):
            raise RuntimeError('Invalid Atlas publication path')
        path = Path('public') / url.lstrip('/')
        if '..' in path.parts or '\\' in url or not (root / path).is_file():
            raise RuntimeError('Missing or unsafe Atlas publication file')
        paths.add(path)
        return read(root / path)
    for name, prefix in [('football-atlas-release.json','/football-atlas/'),('manager-atlas-release.json','/manager-atlas/')]:
        p = Path('src/data') / name; paths.add(p)
        add_url(read(root / p)['indexUrl'], prefix)
    board_path = Path('src/data/atlas-fixtures.json'); paths.add(board_path)
    board = read(root / board_path)
    add_url(board['evidenceUrl'], '/football-atlas/fixtures/')
    ext = Path('src/data/covered-leagues-release.json')
    if (root / ext).exists():
        paths.add(ext); data = read(root / ext)
        if data['baseBoardVersion'] != board['version']:
            raise RuntimeError('Extension does not match fixture board')
        add_url(data['historyUrl'], '/football-atlas/covered/')
        covered = add_url(data['boardUrl'], '/football-atlas/covered/')
        add_url(covered['evidenceUrl'], '/football-atlas/covered/')
    return sorted(paths)


def preserve_history(live, source):
    for name, rows_key in [('football-atlas-release.json','fixtures'),('manager-atlas-release.json','rows')]:
        def archive(root):
            manifest = read(root / 'src/data' / name)
            return read(root / 'public' / manifest['indexUrl'].lstrip('/'))
        old, new = archive(live), archive(source)
        # Append-only public histories: no result, price, assignment or indexed
        # identity may disappear/change when a publisher branch trails the site.
        encode = lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False)
        if not set(map(encode, old[rows_key])).issubset(set(map(encode, new[rows_key]))):
            raise RuntimeError('Current production history would change: ' + name)
        for key in ('teams', 'leagues', 'seasons', 'managers'):
            if key not in old:
                continue
            def identity(row):
                return row.get('id') if isinstance(row, dict) else row
            prior = list(map(identity, old[key])); candidate = list(map(identity, new[key]))
            if candidate[:len(prior)] != prior:
                raise RuntimeError('Current production identity ordering would change: ' + key)


def superseded_assets(source, target, base, run):
    """Package only retained releases. The live manifest and old deployment stay usable."""
    folders = ['public/football-atlas', 'public/manager-atlas']
    def tracked(root, rev):
        return set(run(['git','ls-tree','-r','--name-only',rev,'--',*folders],root).splitlines())
    live = tracked(target, base)
    keep = tracked(source, 'HEAD')
    def version(path):
        return json.loads(run(['git','show',base+':'+path],target))
    def protect(url):
        if not isinstance(url,str) or not url.startswith('/') or '..' in url or chr(92) in url:
            raise ValueError('Invalid current release asset')
        path = 'public'+url
        if path not in live:
            raise ValueError('Current release asset missing from git')
        keep.add(path)
        return path
    for name in ('football-atlas-release','manager-atlas-release'):
        protect(version('src/data/'+name+'.json')['indexUrl'])
    protect(version('src/data/atlas-fixtures.json')['evidenceUrl'])
    ext = 'src/data/covered-leagues-release.json'
    if run(['git','ls-tree','--name-only',base,'--',ext],target).strip():
        covered = version(ext)
        protect(covered['historyUrl'])
        board = protect(covered['boardUrl'])
        protect(version(board)['evidenceUrl'])
    pattern = r'public/(?:(?:football|manager)-atlas/index|football-atlas/fixtures/evidence|football-atlas/covered/(?:board|history|evidence))-[0-9a-f]{12}\.json'
    return sorted(name for name in live - keep if re.fullmatch(pattern,name))


def stage_football(source, state, deployment, run, *, validate, worktree_root=None):
    source, state = Path(source), Path(state)
    base = golden_base(run, source, production_commit(deployment))
    paths = football_paths(source)
    digest = hashlib.sha256(b'asset-retention-v2' + b''.join(p.as_posix().encode() + b'\0' + (source / p).read_bytes() for p in paths)).hexdigest()[:12]
    root = Path(worktree_root) if worktree_root else state / 'production-releases'
    target = root / f'{base[:12]}-{digest}'
    with release_checkout(run, source, target, base):
        if run(['git','status','--porcelain','--untracked-files=no'],target).strip():
            raise RuntimeError('Production release checkout is dirty')
        # Use independent sparse configuration, never mutate a shared checkout.
        if run(['git','config','--bool','--default','false','--get','core.sparseCheckout'],target).strip() == 'true':
            if run(['git','config','--bool','--default','false','--get','extensions.worktreeConfig'],source).strip() != 'true':
                raise RuntimeError('Independent worktree configuration required')
            run(['git','sparse-checkout','add','public'],target)
        preserve_history(target, source)
        retired = superseded_assets(source, target, base, run)
        if retired:
            run(['git','rm','--ignore-unmatch','--',*retired],target)
        for path in paths:
            destination = target / path
            if path.parts[0] == 'public' and destination.exists():
                if destination.read_bytes() != (source / path).read_bytes():
                    raise RuntimeError('Existing immutable Football Atlas asset changed')
            else:
                destination.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(source / path, destination)
        run(['git','add','--',*paths],target)
        changed = set(run(['git','diff','--name-only','--no-renames',base],target).splitlines())
        if not changed.issubset({p.as_posix() for p in paths} | set(retired)):
            raise RuntimeError('Unrelated file entered Football Atlas release')
        validate(target)
        if run(['git','diff','--cached','--name-only'],target).strip():
            run(['git','-c','user.name=Il Margine Publisher','-c','user.email=partners@ilmargine.bet',
                 'commit','-m','data: refresh validated football archives on golden'],target)
        sha = run(['git','rev-parse','HEAD'],target).strip()
        save_golden(run, target, base, sha)
        return target, GOLDEN, base, sha
