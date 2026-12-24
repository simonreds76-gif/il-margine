"""Nightly production deploy of golden-with-speed-insights, with no Claude involved.

Replaces the hand-approved 21:00 UK deploy. Steps, each one a hard stop:
1. Read the commit ilmargine.bet serves. Same as golden HEAD: nothing to do.
2. The live commit must be an ancestor of golden HEAD, or we could roll back something
   another job published: stop and alert.
3. Build golden HEAD as a production build without promotion; wait for READY.
4. Check the main public pages on the new build.
5. Read the live commit again: if a job promoted something newer meanwhile, do not promote.
6. Promote, then confirm ilmargine.bet serves the new build.
The result goes to the private ops Telegram.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parents[1]
TEAM = 'team_UgA9caW5xCBxDyssrOuTQz7S'
PROJECT = 'prj_OnvAAAzkpLa5N9uZI3Iy2mwEj6IL'
REPO_ID = '1148849644'
BRANCH = 'golden-with-speed-insights'
DOMAIN = 'ilmargine.bet'
API = 'https://api.vercel.com'
# Public pages that must answer on the new build before it goes live.
# The archive pages are here because their data jobs only save to golden and no longer build the site (24 Dec 2026).
ROUTES = ('/', '/penalty-takers', '/penalty-news', '/tennis-tips', '/player-props', '/fair-odds-lab',
          '/football-atlas', '/football-atlas/fixtures', '/manager-atlas', '/return-atlas', '/tennis-matchup', '/tennis-matchday')
BUILD_WAIT_SECONDS = 30 * 60
PROMOTE_WAIT_SECONDS = 180
DEPLOY_WORDS = 'deploy now'  # what Simone must have said for a start by hand outside 21:xx UK
LONDON_HOUR = 21  # 21:00 UK in winter and summer; the triggers fire at 20:00 and 21:00 UTC


class Stop(RuntimeError):
    """A safety check failed: nothing was promoted."""


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def is_ancestor(older, newer):
    return subprocess.run(['git', 'merge-base', '--is-ancestor', older, newer], cwd=ROOT,
                          capture_output=True).returncode == 0


def merges_between(older, newer, limit=15):
    lines = git('log', '--first-parent', '--format=%h %s', f'{older}..{newer}').splitlines()
    return len(lines), lines[:limit]


class Vercel:
    def __init__(self, token, session=None, sleep=time.sleep):
        self.token, self.http, self.sleep = token, session or requests.Session(), sleep

    def call(self, method, path, body=None):
        for attempt in range(3):
            try:
                response = self.http.request(method, API + path, params={'teamId': TEAM}, json=body, timeout=30,
                                             headers={'Authorization': 'Bearer ' + self.token})
            except requests.RequestException as error:
                failure = type(error).__name__
            else:
                if response.status_code < 400:
                    return response.json() if response.content else {}
                failure = f'HTTP {response.status_code}'
                if response.status_code not in (429, 500, 502, 503, 504):
                    break
            self.sleep(5 * (attempt + 1))
        # Never print the response body or headers: they can carry credentials.
        raise Stop(f'Vercel {method} {path.split("?")[0]} failed: {failure}')

    def live(self):
        deployment = self.call('GET', f'/v13/deployments/{self.call("GET", f"/v4/aliases/{DOMAIN}")["deploymentId"]}')
        sha = deployment.get('meta', {}).get('githubCommitSha')
        if not sha:
            raise Stop('Cannot read which commit ilmargine.bet serves')
        return deployment['id'], sha

    def build(self, sha):
        return self.call('POST', '/v13/deployments', {
            'name': 'il-margine', 'project': PROJECT, 'target': 'production', 'autoAssignCustomDomains': False,
            'gitSource': {'type': 'github', 'repoId': REPO_ID, 'ref': BRANCH, 'sha': sha}})

    def wait_ready(self, deployment_id, clock=time.monotonic):
        deadline = clock() + BUILD_WAIT_SECONDS
        while clock() < deadline:
            state = self.call('GET', f'/v13/deployments/{deployment_id}')
            if state.get('readyState') == 'READY':
                return state
            if state.get('readyState') in ('ERROR', 'CANCELED'):
                raise Stop(f'The build ended {state["readyState"]}; ilmargine.bet unchanged')
            self.sleep(20)
        raise Stop('The build did not finish in 30 minutes; ilmargine.bet unchanged')

    def promote(self, deployment_id, clock=time.monotonic):
        self.call('POST', f'/v10/projects/{PROJECT}/promote/{deployment_id}')
        deadline = clock() + PROMOTE_WAIT_SECONDS
        while clock() < deadline:
            if self.call('GET', f'/v4/aliases/{DOMAIN}')['deploymentId'] == deployment_id:
                return
            self.sleep(5)
        raise Stop('Promotion was sent but ilmargine.bet does not serve the new build yet; check it')


def page(url):
    """Fetch a page of a (protected) deployment through the Vercel CLI, as the news job does."""
    vercel = shutil.which('vercel') or shutil.which('vercel.cmd')
    if not vercel:
        raise Stop('Vercel CLI not installed')
    result = subprocess.run([vercel, 'curl', url, '--', '--fail', '--silent', '--show-error'], cwd=ROOT,
                            capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise Stop(f'{url.split("/", 3)[-1] or "/"} did not answer 200 on the new build')
    return result.stdout


def check_pages(base, fetch=page):
    for route in ROUTES:
        html = fetch(base + route)
        if '</html>' not in html.lower() or len(html) < 2000:
            raise Stop(f'{route} on the new build returned an incomplete page')
        if re.search(r'<meta[^>]+name="robots"[^>]+content="[^"]*noindex', html, re.I):
            raise Stop(f'{route} on the new build is marked noindex')


def deploy(vercel, head, fetch=page, ancestor=is_ancestor):
    """Returns a result dict. Raises Stop when a safety check fails (nothing promoted)."""
    live_id, live_sha = vercel.live()
    if live_sha == head:
        return dict(status='nothing_new', live=live_sha)
    if not ancestor(live_sha, head):
        raise Stop(f'ilmargine.bet serves {live_sha[:8]}, which is not in golden; not deploying over it')
    build = vercel.build(head)
    ready = vercel.wait_ready(build['id'])
    check_pages('https://' + ready['url'], fetch)
    now_id, now_sha = vercel.live()
    if now_id != live_id and not ancestor(now_sha, head):
        return dict(status='held', live=now_sha, built=head,
                    reason='another job promoted a newer build during ours; left for the next run')
    vercel.promote(build['id'])
    return dict(status='deployed', previous=live_sha, live=head, deployment=build['id'], url=ready['url'])


def telegram(text):
    token, chat = os.environ.get('OPS_ALERT_TELEGRAM_BOT_TOKEN'), os.environ.get('OPS_ALERT_TELEGRAM_CHAT_ID')
    if not token or not chat:
        print('::warning::Ops Telegram not configured; report printed only')
        return
    try:
        requests.post(f'https://api.telegram.org/bot{token}/sendMessage', timeout=20,
                      json={'chat_id': chat, 'text': text, 'disable_web_page_preview': True})
    except requests.RequestException as error:
        print(f'::warning::Ops Telegram delivery failed: {type(error).__name__}')


def message(result, head):
    if result['status'] == 'nothing_new':
        return f'Nightly deploy: nothing new, ilmargine.bet already serves {head[:8]}.'
    if result['status'] == 'held':
        return f'Nightly deploy held: {result["reason"]} (live {result["live"][:8]}, built {head[:8]}).'
    count, lines = merges_between(result['previous'], head)
    listing = '\n'.join('- ' + line for line in lines) + (f'\n- and {count - len(lines)} more' if count > len(lines) else '')
    return (f'Nightly deploy done: ilmargine.bet now serves {head[:8]} (was {result["previous"][:8]}). '
            f'{count} change(s):\n{listing}')


def in_window(now=None):
    """True during 21:xx London time, so the 20:00 and 21:00 UTC triggers make one deploy a night, all year."""
    now = now or datetime.now(ZoneInfo('Europe/London'))
    return now.astimezone(ZoneInfo('Europe/London')).hour == LONDON_HOUR


def may_deploy_by_hand():
    """Each build is paid for, so a start by hand waits for 21:00 unless Simone's exact words are typed in."""
    return in_window() or (os.environ.get('DEPLOY_WORD') or '').strip().lower() == DEPLOY_WORDS


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true', help='read only: report what would deploy')
    parser.add_argument('--any-time', action='store_true', help='skip the 21:00 UK window check (manual runs)')
    args = parser.parse_args()
    if not args.any_time and not args.dry_run and not in_window():
        print('Outside the 21:00 UK window; nothing to do')
        return
    if args.any_time and not args.dry_run and not may_deploy_by_hand():
        # A quiet end, not a failure: nothing is broken, so no failure email and no triage run.
        reason = (f'a chat or job tried to deploy in the day without "{DEPLOY_WORDS}", so nothing was built. '
                  'Merged work goes live at 21:00 UK.')
        print(f'::warning::Refused: {reason}')
        telegram(f'Deploy refused: {reason}')
        print(json.dumps(dict(status='refused', reason=reason)))
        return
    token = os.environ.get('VERCEL_TOKEN')
    if not token:
        raise SystemExit('VERCEL_TOKEN is not set')
    git('fetch', '--no-tags', 'origin', BRANCH)
    head = git('rev-parse', 'FETCH_HEAD')
    vercel = Vercel(token)
    try:
        if args.dry_run:
            live_id, live_sha = vercel.live()
            ok = live_sha == head or is_ancestor(live_sha, head)
            print(json.dumps(dict(status='dry_run', live=live_sha, head=head, safe_to_deploy=ok)))
            return
        result = deploy(vercel, head)
    except Stop as stop:
        telegram(f'Nightly deploy STOPPED, nothing promoted: {stop}')
        raise SystemExit(f'Stopped: {stop}')
    print(json.dumps(result))
    telegram(message(result, head))
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as summary:
            summary.write('## Nightly production deploy\n\n' + message(result, head) + '\n')


if __name__ == '__main__':
    sys.exit(main())
