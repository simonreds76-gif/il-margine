"""Bounded enrichment and private header capture in the existing football publisher."""
from datetime import datetime, timezone
import argparse
import json
from aerial_data import ROOT, utc, read, save, build, validate, public_bytes
from aerial_heights import recover as recover_heights

def refresh(root=ROOT, now=None, online=False, force=False):
    """Build from saved evidence. A stale calendar must retain its original timestamp."""
    now = now or datetime.now(timezone.utc)
    data = root/'data/aerial'
    calendar = read(data/'calendar.json.gz')
    health = read(data/'health.json', {})
    verified = read(root/'.football-feed/air-calendar.json')
    if verified and utc(verified['observed_at']) > utc(calendar['observed_at']):
        calendar = verified
    # Run on every existing publication cycle, independently of the fortnightly
    # roster rotation. Exact-ID profiles prioritise newly announced starters.
    # Missing data/one blocked source must not suppress the rest of the board.
    try:
        height_health = recover_heights(root, calendar, now, None, online=False)
        health['height_recovery'] = {k:height_health[k] for k in
            ('generated_at','missing','upcoming_missing','attempted','recovered','requests_today')}
    except Exception as exc:
        health['height_recovery_error'] = dict(at=now.isoformat(),error=str(exc))
        print(f'::warning::Height recovery unavailable: {exc}')
    payload = build(root, now, calendar=calendar)
    save(root/'public/fair-odds-lab/aerial.json', payload)
    health.update(last_build_at=now.isoformat(), fixtures=len(payload['fixtures']),
        usable_lineups=sum(f['state'] in ('expected','confirmed') for f in payload['fixtures']),
        missing_heights=sum(p['height_cm'] is None for f in payload['fixtures'] for t in f['teams'] for p in t['players']),
        exclusions=payload['exclusions'], history_through=payload['history_through'])
    save(data/'health.json', health)
    # Identity coverage is advisory and offline; never gate the existing board.
    try:
        from football_identity import refresh_health
        identity = refresh_health(root)
        if identity.get('status') == 'error':
            print('::warning::Football identity audit failed: ' + identity['error'])
    except Exception as exc:
        print(f'::warning::Football identity audit unavailable: {exc}')
    return payload

def publish(client, root=ROOT, now=None):
    now = now or datetime.now(timezone.utc)
    data = root/'data/aerial'
    try:
        payload = refresh(root, now)
        validate(payload, now)
        try:
            from skyline_paper import run as skyline_run
            from skyline_store import restore as skyline_restore, persist as skyline_persist
            from paddy_headed import capture as paddy_capture
            from moviodds_prices import refresh_headed
            skyline_restore(root)
            paddy_capture(root, payload, now=now)
            headed_health=refresh_headed(root,payload)
            print('Skyline headed-price capture: '+json.dumps(headed_health))
            skyline_report = skyline_run(root, now=datetime.now(timezone.utc), capture=True)
            skyline_persist(root, skyline_report)
        except Exception as exc:
            failed=read(data/'skyline/report.json',{})
            if failed:
                failed.update(status='FAILED', last_error_at=now.isoformat(), last_error=type(exc).__name__)
                save(data/'skyline/report.json',failed)
            save(data/'skyline/health.json', {'status':'FAILED','generated_at':now.isoformat(),'error':type(exc).__name__})
            print(f'::warning::Skyline paper capture failed: {type(exc).__name__}')
        body = public_bytes(payload)
        # One atomic object contains data and its version; never a partially updated board.
        client.put('fair-odds-lab/aerial.json', body, access='public', content_type='application/json',
                   overwrite=True, cache_control_max_age=60)
        health = read(data/'health.json', {})
        health.update(last_publish_at=now.isoformat(), published_version=payload['version'], last_error=None)
        save(data/'health.json', health)
        print(f'Aerial published: {len(payload["fixtures"])} upcoming fixtures, {health["usable_lineups"]} usable lineups')
    except Exception as exc:
        health = read(data/'health.json', {})
        health.update(last_error=str(exc), failed_at=now.isoformat())
        save(data/'health.json', health)
        # Other football publishing must complete independently; failures remain visible in CI.
        print(f'::warning::Aerial refresh failed; last public snapshot retained: {exc}')
        return False
    return True

if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--offline', action='store_true'); parser.add_argument('--force',action='store_true')
    args = parser.parse_args()
    result = refresh(online=not args.offline,force=args.force)
    print(json.dumps({k:result[k] for k in ('version','generated_at','history_through','history_matches')}))
    print('Upcoming fixtures:',len(result['fixtures']))

