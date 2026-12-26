"""Durable step receipts for tennis orchestration; never prices or settles bets."""
from __future__ import annotations
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import signal
import socket
import uuid
from datetime import datetime, timedelta, timezone

ROOT = Path(__file__).resolve().parents[1]
REL = Path('data/tennis-input-health/runtime/steps')
DEFAULT_TIMEOUT = 1800
PROCESS_RUN = uuid.uuid4().hex
OWNER_HOST = hashlib.sha256(socket.gethostname().casefold().encode()).hexdigest()[:16]

def utc():
    return datetime.now(timezone.utc)

def stamp(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))

def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding='utf-8')
    os.replace(tmp, path)

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}

def parent_token(env=None):
    raw = (os.environ if env is None else env).get('TENNIS_RUNTIME_PARENT_TOKEN')
    if not raw:
        return None
    token = json.loads(base64.b64decode(raw))
    # Malformed inherited budgets must fail visibly, never disable the limit.
    stamp(token['deadline'])
    if not token.get('attempt_id') or not token.get('step_id'):
        raise ValueError('Invalid parent runtime token')
    return token


def child_timeout(timeout, *, env=None, now=None):
    parent = parent_token(env)
    if not parent:
        return timeout
    remaining = (stamp(parent['deadline']) - (now or utc())).total_seconds() - 15
    return max(0, min(timeout, remaining))


def process_birth(pid):
    """Stable process identity, no command line or environment access.

    None means definitely gone; inspection errors must not imply a dead owner.
    The creation value prevents a recycled PID from hiding an interrupted run.
    """
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        api = ctypes.WinDLL('kernel32', use_last_error=True)
        api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        api.OpenProcess.restype = wintypes.HANDLE
        api.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        api.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = api.OpenProcess(0x1000, False, int(pid))
        if not handle:
            error = ctypes.get_last_error()
            if error == 87:
                return None
            raise OSError(error, 'Cannot inspect runtime owner')
        try:
            code = wintypes.DWORD()
            times = [wintypes.FILETIME() for _ in range(4)]
            if not api.GetExitCodeProcess(handle, ctypes.byref(code)):
                raise ctypes.WinError(ctypes.get_last_error())
            if code.value != 259:
                return None
            if not api.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
                raise ctypes.WinError(ctypes.get_last_error())
            return str((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime)
        finally:
            api.CloseHandle(handle)
    path = Path('/proc') / str(pid) / 'stat'
    try:
        return path.read_text().rsplit(')', 1)[1].split()[19]
    except FileNotFoundError:
        if Path('/proc').exists():
            return None
        raise OSError('Process identity unavailable on this host')


def owner_interrupted(row):
    if row.get('status') != 'RUNNING' or not row.get('owner_birth') or row.get('owner_host') != OWNER_HOST:
        return False
    try:
        return process_birth(row['owner_pid']) != row['owner_birth']
    except (OSError, KeyError, ValueError):
        # Keep the existing deadline check when the OS cannot verify identity.
        return False


def begin(root, label, script, timeout, *, now=None, run_id=None, owner_pid=None):
    now = now or utc()
    timeout = timeout or DEFAULT_TIMEOUT
    identity = hashlib.sha256((script + '\n' + label).encode()).hexdigest()[:24]
    path = root / REL / (identity + '.json')
    old = read(path)
    data = dict(step_id=identity, attempt_id=uuid.uuid4().hex, label=label, script=script,
                run_id=run_id or os.environ.get('TENNIS_RUNTIME_RUN_ID') or PROCESS_RUN,
                observer_id=PROCESS_RUN,
                status='RUNNING', started_at=now.isoformat(),
                deadline=(now + timedelta(seconds=timeout)).isoformat(), timeout_seconds=timeout,
                last_success_at=old.get('last_success_at'),
                unresolved_failure=old.get('unresolved_failure'))
    pid = os.getpid() if owner_pid is None else owner_pid
    try:
        birth = process_birth(pid) if pid > 0 else None
        if birth is not None:
            data.update(owner_pid=pid, owner_birth=birth, owner_host=OWNER_HOST)
    except OSError:
        pass
    # Retain interrupted/failed evidence before a retry replaces the step view.
    if old.get('attempt_id') and (old.get('status') != 'OK' or old.get('unresolved_failure')):
        atomic(root / REL.parent / 'attempts' / (identity + '-' + old['attempt_id'] + '.json'), old)
    parent = parent_token()
    if parent:
        data.update(parent_attempt_id=parent['attempt_id'], parent_step_id=parent['step_id'])
    atomic(path, data)
    return data

def finish(root, token, exit_code, *, now=None):
    now = now or utc()
    path = root / REL / (token['step_id'] + '.json')
    data = read(path)
    if data.get('attempt_id') != token['attempt_id']:
        raise RuntimeError('A newer step attempt exists; refusing to overwrite its health')
    duration = max(0, (now - stamp(data['started_at'])).total_seconds())
    data.update(status='OK' if exit_code == 0 else 'TIMED_OUT' if exit_code == 124 else 'FAILED',
                exit_code=exit_code, finished_at=now.isoformat(), duration_seconds=round(duration, 3),
                near_budget=duration >= .8 * data['timeout_seconds'])
    if exit_code == 0:
        data.update(last_success_at=now.isoformat(), unresolved_failure=None)
    else:
        data['unresolved_failure'] = dict(status=data['status'], failed_at=now.isoformat(),
                                          exit_code=exit_code)
    atomic(path, data)
    if exit_code != 0:
        # The process tree has already stopped. Close only this exact attempt's
        # unfinished descendants; never touch siblings or a newer retry.
        for child_path in sorted((root / REL).glob('*.json')):
            child = read(child_path)
            if child.get('parent_attempt_id') == token['attempt_id'] and child.get('status') == 'RUNNING':
                child['interrupted_by_parent'] = token['attempt_id']
                atomic(child_path, child)
                finish(root, child, 124, now=now)
    return data

def observed_run(cmd, *, root, label, timeout=None, minimum_start_seconds=0, **kwargs):
    """Keep subprocess semantics; record before launch and on every exit path."""
    script = next((Path(str(x)).name for x in cmd if str(x).endswith(('.py', '.ps1'))), Path(str(cmd[0])).name)
    timeout = child_timeout(timeout or DEFAULT_TIMEOUT, env=kwargs.get('env'))
    token = begin(root, label, script, max(timeout, .001))
    code = 1
    try:
        if timeout <= 0 or timeout < minimum_start_seconds:
            token['not_started_reason'] = 'INSUFFICIENT_REMAINING_BUDGET'
            atomic(root / REL / (token['step_id'] + '.json'), token)
            raise subprocess.TimeoutExpired(cmd, timeout)
        child_env = dict(os.environ if kwargs.get('env') is None else kwargs['env'])
        child_env['TENNIS_RUNTIME_PARENT_TOKEN'] = base64.b64encode(json.dumps(token).encode()).decode()
        kwargs['env'] = child_env
        if kwargs.pop('capture_output', False):
            kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if os.name != 'nt':
            kwargs['start_new_session'] = True
        else:
            kwargs['creationflags'] = kwargs.get('creationflags', 0) | subprocess.CREATE_NEW_PROCESS_GROUP
        with subprocess.Popen(cmd, **kwargs) as process:
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                # Terminate descendants too: orphaned writers must not outlive
                # a timed-out model and modify files behind the next refresh.
                if os.name == 'nt':
                    try:
                        process.send_signal(signal.CTRL_BREAK_EVENT)
                        process.communicate(timeout=2)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                    if process.poll() is None:
                        try:
                            subprocess.run(['taskkill.exe','/PID',str(process.pid),'/T','/F'],
                                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
                        finally:
                            if process.poll() is None:process.kill()
                else:
                    try:os.killpg(process.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                process.communicate(timeout=10)
                raise
            code = process.returncode
            return subprocess.CompletedProcess(cmd,code,stdout,stderr)
    except subprocess.TimeoutExpired:
        code = 124
        raise
    finally:
        finish(root, token, code)

def summary(root=ROOT, *, now=None, run_id=None, observer_id=None):
    now = now or utc()
    from tennis_host_interruption import boot_time, interrupted
    boot = boot_time()
    steps, issues, near, research_issues, source_issues, archived_steps = [], [], [], [], [], []
    from tennis_step_scope import research_only, retired_source, retired_research, diagnostic_recovery, off_season_pause, same_job_done_later
    for path in sorted((root / REL).glob('*.json')):
        try:
            row = read(path)
            if run_id and row.get('run_id') != run_id:
                continue
            # A child's completion gate inspects only steps it observed. Its
            # running parent's unresolved previous failure remains visible to
            # Ops, but cannot poison a successful retry's exit code forever.
            if observer_id and row.get('observer_id') != observer_id:
                continue
            state = row['status']
            if state not in {'OK','FAILED','TIMED_OUT','RUNNING'}:
                raise ValueError('Unknown receipt state')
            if interrupted(row, boot, now):
                state = 'HOST_RESTART_INTERRUPTED'
            elif owner_interrupted(row):
                state = 'PROCESS_INTERRUPTED'
            elif state == 'RUNNING' and now > stamp(row['deadline']) + timedelta(seconds=30):
                state = 'DEADLINE_EXCEEDED'
            item = {k: row.get(k) for k in ('step_id','label','script','run_id','started_at','deadline',
                    'finished_at','duration_seconds','timeout_seconds','last_success_at')}
            item['status'] = state
            recovered = (diagnostic_recovery(root / REL, row, now) or off_season_pause(root, row, now)
                         or same_job_done_later(root, root / REL, row, now))
            if recovered:
                archived_steps.append(dict(item, **recovered))
                continue
            if retired_research(item) and state != 'RUNNING':
                archived_steps.append(dict(item, lifecycle='RETIRED', retired_on=retired_research(item)))
                continue
            steps.append(item)
            if state in {'FAILED','TIMED_OUT','DEADLINE_EXCEEDED','HOST_RESTART_INTERRUPTED','PROCESS_INTERRUPTED'} or row.get('unresolved_failure'):
                item = dict(item, issue=state if state != 'RUNNING' else 'RETRYING_AFTER_FAILURE')
                (research_issues if research_only(item) else source_issues if retired_source(item) else issues).append(item)
            if row.get('near_budget'):
                near.append(item)
        except (ValueError, OSError, KeyError, TypeError):
            issues.append(dict(step_id=path.stem, label='Unreadable tennis step receipt', issue='HEALTH_READ_FAILED'))
    return dict(schema_version=1, generated_at=now.isoformat(),
                state='DEGRADED' if issues or research_issues or source_issues else 'RUNNING' if any(s['status']=='RUNNING' for s in steps)
                else 'OK' if steps else 'NOT_YET_OBSERVED',
                step_count=len(steps), issues=issues, message=failure_message(issues),
                publication_issues=[row for row in issues if publication_issue(row)], research_issues=research_issues, source_issues=source_issues, near_budget=near, steps=steps, archived_steps=archived_steps)

def publication_issue(step):
    return (step.get('script'), step.get('label')) == (
        'refresh-return-atlas.py', 'Return Atlas automatic publication')


def failure_message(issues):
    if not issues:
        return ''
    only_publication = all(publication_issue(row) for row in issues)
    title = ('Return Atlas publication incomplete.' if only_publication
             else 'Tennis refresh incomplete.')
    details = [f"{row.get('label', 'Unknown step')}: {row.get('issue', 'FAILED')}; "
               f"last success {row.get('last_success_at') or 'not yet observed'}" for row in issues[:8]]
    if len(issues) > 8:
        details.append(f"and {len(issues) - 8} more: " + ', '.join(str(row.get('label', 'Unknown step')) for row in issues[8:]))
    action = ('The public archive retains its last validated data. Retry publication only; '
              'do not rerun prices or betting alerts.' if only_publication else
              'Check the named stages before using their outputs. Existing records are unchanged.')
    return '\n'.join([title, *details, action])


def overlay_feed_health(feed, runtime):
    result = dict(feed)
    if runtime.get('source_issues'):
        result['source_issues'] = runtime['source_issues']
    if runtime.get('research_issues'):
        result['research_issues'] = runtime['research_issues']
    publication = [row for row in runtime['issues'] if publication_issue(row)]
    operational = [row for row in runtime['issues'] if not publication_issue(row)]
    if publication:
        result['publication_issues'] = publication
    if operational:
        result.update(state='RUNTIME_STEP_FAILED', structural_error=True,
                      runtime_issues=operational, underlying_feed_state=feed.get('state'))
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=ROOT)
    sub=p.add_subparsers(dest='action',required=True)
    b=sub.add_parser('begin');b.add_argument('--label64',required=True);b.add_argument('--script',required=True)
    b.add_argument('--timeout',type=int,default=DEFAULT_TIMEOUT)
    b.add_argument('--owner-pid',type=int,default=0)  # Wrapper must pass its PID; Windows venv has a short-lived launcher.
    e=sub.add_parser('finish');e.add_argument('--token',required=True);e.add_argument('--exit-code',type=int,required=True)
    s=sub.add_parser('check');s.add_argument('--run-id');s.add_argument('--json',action='store_true')
    a=p.parse_args()
    if a.action=='begin':
        token=begin(a.root,base64.b64decode(a.label64).decode(),a.script,a.timeout,owner_pid=a.owner_pid)
        print(base64.b64encode(json.dumps(token).encode()).decode());return 0
    if a.action=='finish':
        finish(a.root,json.loads(base64.b64decode(a.token)),a.exit_code);return 0
    result=summary(a.root,run_id=a.run_id)
    if a.json:print(json.dumps(result))
    else:
        if result['message']:
            print(result['message'])
        for issue in result['research_issues']:
            print(f"Research only: {issue['label']}: {issue['issue']}; price capture remains independent")
        for issue in result['source_issues']:
            print(f"Inactive source: {issue['label']}: {issue['issue']}; retained history, no automatic browser retry")
    return 1 if result['issues'] else 0

if __name__=='__main__':
    raise SystemExit(main())
