"""Incremental completed-match penalty review, independent of goalscorer tiers.

Uses the existing evidence and editorial rules. No hierarchy/model changes.
At most three daily listings and sixteen due matches, including durable backlog.
Overnight scans still reconcile delayed corrections across the wider window.
"""
from collections import Counter
import copy
import argparse
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
import re
from pathlib import Path
import sys



def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def evidence_ids(row):
    return {str(e['match_id']) for e in row.get('event_evidence', []) if e.get('match_id')}


def merge_rows(old, fresh, replaced, earliest, retain=()):
    kept = [r for r in old if (r.get('date','') >= earliest or evidence_ids(r).intersection(retain)) and not evidence_ids(r).intersection(replaced)]
    return sorted(kept + fresh, key=lambda r:(r.get('date',''),r.get('match',''),r.get('actual_taker','')), reverse=True)


MATCH_PROOF_VERSION = 5
# Match report team/player IDs, kept separate from the legacy formatter's IDs.
# Every taker whose name in our orders is spelled differently in the report, or is
# close enough to a team-mate's to be confused when he is out of the squad.
REPORT_PLAYER_IDS = {
    ('306', 'oli mcburnie'): '193010', ('306', 'oliver mcburnie'): '193010',  # Hull
    ('349', 'eli junior kroupi'): '361809',  # Bournemouth: Junior Kroupi
    ('363', 'joao pedro'): '284960',  # Chelsea
    ('368', 'james garner'): '276220',  # Everton
    ('85', 'hugo gonzalez'): '324811',  # Celta
    ('87', 'andres martin'): '3141',  # Racing Santander
    ('97', 'raul garcia de haro'): '296163',  # Osasuna: Raúl García
    ('99', 'chupe'): '388602',  # Malaga: Chupete
    ('99', 'eneko jauregi'): '270610',  # Malaga: Eneko Jauregui
    ('101', 'pedro diaz'): '264078',  # Rayo
    ('243', 'peque fernandez'): '347359',  # Sevilla: Peque
    ('1068', 'alexander sorloth'): '188230',  # Atlético
    ('2922', 'juanmi'): '143643',  # Getafe
    ('273', 'aiyegun tosin'): '258100',  # Lorient: Tosin Aiyegun
    ('110', 'lautaro martinez'): '219713',  # Inter
    ('2925', 'alessandro deiola'): '186437',  # Cagliari
    ('268', 'kevin diks'): '206863',  # Mönchengladbach
}


class SquadPlayerIds(dict):
    """(report team, taker) -> player ID, read from that club's own squad list.

    Exact name first, then the same words in another order, then one full name
    inside the other. Two candidates or a single shared word give no ID, and the
    existing name check decides. REPORT_PLAYER_IDS holds spellings this cannot join.
    """
    league = None

    def __init__(self, known, plain, read=None):
        super().__init__(known)
        self.read, self.plain, self.squads = read, plain, {}

    def squad(self, team_id):
        if team_id not in self.squads:
            try:
                if self.read is None:
                    from penalty_weekly import read_feed
                    self.read = read_feed
                roster = self.read(self.league, 'teams/'+team_id+'/roster', {})['athletes']
                self.squads[team_id] = [(str(p['id']), self.plain(p['displayName'])) for p in roster]
            except Exception as exc:
                print('::warning::Squad list unavailable for report team '+team_id+' ('+type(exc).__name__+')')
                self.squads[team_id] = []
        return self.squads[team_id]

    def get(self, key, default=None):
        if key in self:
            return self[key]
        team_id, name = key
        words = set(name.split())
        for same in (lambda n: n == name, lambda n: set(n.split()) == words,
                     lambda n: min(len(words), len(set(n.split()))) >= 2
                     and (words < set(n.split()) or words > set(n.split()))):
            found = {i for i, n in self.squad(team_id) if same(n)}
            if found:
                return found.pop() if len(found) == 1 else default
        return default


# These are disagreements in one completed fixture. Missing calendars, failed
# reads, unrecognised schemas and publishing errors retain their own failure path.
EVIDENCE_REASONS = {
    'penalty_event_shotmap_disagreement', 'shotmap_score_disagreement',
    'unresolved_player_timeline', 'incomplete_penalty_identity', 'penalty_parse_coverage_mismatch',
}


def record_dispute(fixture, reason, now):
    prior = fixture.get('evidence_case') or {}
    same = prior.get('reason') == reason
    attempts = prior['attempts']+1 if same else 1
    hours = (1,2,4,6)[min(attempts-1,3)]
    fixture['evidence_case'] = dict(reason=reason, first_observed=prior['first_observed'] if same else now.isoformat(),
                                    attempts=attempts, last_observed=now.isoformat())
    if same and prior.get('escalated_at'):
        fixture['evidence_case']['escalated_at'] = prior['escalated_at']
    if not same:
        print('::warning::Penalty evidence needs review for '+fixture['match']['home']['name']+' vs '+fixture['match']['away']['name']+' ('+reason+')')
    return timedelta(hours=hours)


def shared_evidence_reasons(cases):
    # Holds already alarmed do not count again, or one new match fails every poll.
    fresh=Counter(f['reason'] for f in cases if not (f.get('evidence_case') or {}).get('escalated_at'))
    return sorted(reason for reason,count in fresh.items() if count>=3)


def coverage_failure(health):
    if health['failed_discovery_days']:
        return 'Penalty fixture discovery incomplete'
    if health.get('operational_stalled',health['stalled']):
        return 'Penalty processing stalled'
    if health.get('shared_evidence_errors'):
        return 'Recurring penalty evidence problem across fixtures: '+', '.join(health['shared_evidence_errors'])
    held=health.get('evidence_held_long_new',health.get('evidence_held_long'))
    if held:
        return 'Penalty evidence held over 48 hours: '+'; '.join(held)
    return None


def select_due(fixtures, now, limit=16):
    """Never let repeatedly failing older games monopolise the bounded batch."""
    def ready(fixture):
        status = fixture['match']['status']
        kickoff = datetime.fromisoformat(status['utcTime'].replace('Z', '+00:00'))
        return kickoff <= now and (status.get('finished') is True or kickoff <= now - timedelta(hours=3))

    due=[(mid,f) for mid,f in fixtures.items() if f['state'] not in {'verified','excluded'}
         and ready(f)
         and (not f.get('next_attempt') or datetime.fromisoformat(f['next_attempt']) <= now
              or (f.get('reason') in {'penalty_event_shotmap_disagreement','unresolved_player_timeline'}
                  and f.get('proof_version',1) < MATCH_PROOF_VERSION))]
    return sorted(due,key=lambda item:(item[1].get('last_attempt',''),item[1]['match']['status']['utcTime'],item[0]))[:limit]


def same_goal(event, shot, match):
    """Verify a goal using independently recorded scorer, team and full clock."""
    side = event.get('isHome')
    player = event.get('playerId') or (event.get('player') or {}).get('id')
    return (isinstance(side, bool) and player is not None
            and event.get('type') == 'Goal' and shot.get('eventType') == 'Goal'
            and shot.get('period') != 'PenaltyShootout' and not shot.get('isOwnGoal')
            and shot.get('teamId') == match['home' if side else 'away']['id']
            and shot.get('playerId') == player and event.get('time') is not None
            and shot.get('min') == event['time']
            and (shot.get('minAdded') or 0) == (event.get('overloadTime') or 0))


def reconciles_reused_goal_link(event, events, shots, penalties, match):
    # Some timelines reuse the scorer's earlier goal link. Both actual goals
    # must be identified independently before the incorrect link can be ignored.
    if event.get('goalDescriptionKey') != 'penalty':
        return False
    link_id = str(event['shotmapEvent']['id'])
    original = [s for s in shots if str(s.get('id')) == link_id]
    if len(original) != 1 or same_goal(event, original[0], match):
        return False
    correct = [s for s in penalties if same_goal(event, s, match)]
    if len(correct) != 1 or str(correct[0]['id']) == link_id:
        return False
    old = original[0]
    if (old.get('playerId'),old.get('teamId')) != (correct[0]['playerId'],correct[0]['teamId']):
        return False
    owners = [e for e in events if e is not event and not e.get('isPenaltyShootoutEvent')
              and str((e.get('shotmapEvent') or {}).get('id')) == link_id
              and same_goal(e, old, match)]
    return len(owners) == 1


def validate_payload(payload, fixture):
    v=payload.get('props',{}).get('pageProps',{})
    g=v.get('general') or {};h=(v.get('header') or {}).get('status') or {};c=v.get('content') or {}
    m=fixture['match']
    if str(g.get('matchId')) != str(m['id']):raise ValueError('match_identity_mismatch')
    if g.get('parentLeagueId',g.get('leagueId')) != fixture['league_id']:raise ValueError('competition_identity_mismatch')
    if [g.get(k+'Team',{}).get('id') for k in ('home','away')] != [m[k]['id'] for k in ('home','away')]:raise ValueError('participant_identity_mismatch')
    if not all(g.get(k+'Team',{}).get('name') for k in ('home','away')) or not g.get('matchTimeUTCDate'):raise ValueError('missing_match_metadata')
    reason=str((h.get('reason') or {}).get('long','')).lower()
    if h.get('cancelled') or 'postpon' in reason or 'cancel' in reason:raise ValueError('match_postponed_or_cancelled')
    if g.get('finished') is not True or h.get('finished') is not True or h.get('cancelled') or h.get('awarded'):raise ValueError('match_not_confirmed_complete')
    shots=(c.get('shotmap') or {}).get('shots')
    if not isinstance(shots,list) or not shots:raise ValueError('empty_or_missing_shotmap')
    teams={m['home']['id'],m['away']['id']}
    if any(shot.get('teamId') not in teams for shot in shots):raise ValueError('unrecognized_shot_team')
    score=re.fullmatch(r'\s*(\d+)\s*-\s*(\d+)\s*',str(h.get('scoreStr','')))
    # Own goals also contribute to the total, regardless of shot team attribution.
    goals=sum(s.get('eventType')=='Goal' for s in shots if s.get('period')!='PenaltyShootout')
    if not score or goals != sum(map(int,score.groups())):raise ValueError('shotmap_score_disagreement')
    feed=(c.get('matchFacts') or {}).get('events') or {}
    if feed.get('ongoing') is not False or not isinstance(feed.get('events'),list):raise ValueError('incomplete_event_timeline')
    penalties=[shot for shot in shots if str(shot.get('situation','')).lower()=='penalty' and str(shot.get('period','')).lower()!='penaltyshootout']
    if any(not shot.get('id') or not shot.get('playerId') or not (shot.get('fullName') or shot.get('playerName')) for shot in penalties):raise ValueError('incomplete_penalty_identity')
    ids={str(shot['id']) for shot in penalties}
    for event in feed['events']:
        if event.get('isPenaltyShootoutEvent'):continue
        linked=event.get('shotmapEvent') or {}
        is_pen=(linked.get('situation')=='Penalty' or str(event.get('goalDescriptionKey','')).lower() in {'penalty','penalty_missed','missed_penalty'}
                or str(event.get('type','')).lower() in {'missedpenalty','penaltymissed'})
        if not is_pen:continue
        if linked.get('id'):
            link_id = str(linked['id'])
            goals = [s for s in penalties if str(s['id']) == link_id]
            if len(goals) == 1 and (event.get('type') != 'Goal' or same_goal(event, goals[0], m)):
                continue
            if not reconciles_reused_goal_link(event, feed['events'], shots, penalties, m):
                raise ValueError('penalty_event_shotmap_disagreement')
        else:
            # FotMob's MissedPenalty events omit shotmapEvent. Join only an
            # unambiguous exact player, side and minute, never by display name.
            player=event.get('playerId') or (event.get('player') or {}).get('id')
            side=event.get('isHome')
            team=m['home']['id'] if side is True else m['away']['id'] if side is False else None
            matches=[s for s in penalties if s.get('playerId')==player and s.get('teamId')==team
                     and str(s.get('min'))==str(event.get('time'))
                     and (s.get('minAdded') or 0)==(event.get('overloadTime') or 0)]
            if len(matches)!=1:raise ValueError('penalty_event_shotmap_disagreement')
    return ids


def run(root, now=None, reports=None):
    now=now or datetime.now(timezone.utc);root=Path(root)
    sys.path.insert(0,str(root/'scripts'))
    review=load('hot_penalty_evidence',root/'scripts/goalscorer-live-penalty-review.py')
    alerts=load('hot_penalty_alerts',root/'scripts/club-penalty-review-alert.py')
    path=root/'data/goalscorer/penalty-hot-capture-state.json'
    state=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    # Legacy checked IDs are not evidence of the stricter complete-match contract.
    fixtures=state.setdefault('fixtures',{});state['schema_version']=2
    discovery=state.setdefault('discovery',{})
    today=now.strftime('%Y%m%d');yesterday=(now-timedelta(days=1)).strftime('%Y%m%d')
    dates=[yesterday,today]
    # Calendar gaps survive even a prolonged scheduler outage.
    if state.get('updated_at'):
        cursor=datetime.fromisoformat(state['updated_at']).date()
        while cursor <= now.date():
            discovery.setdefault(cursor.strftime('%Y%m%d'),{'ok':False,'reason':'not_discovered','checked_at':''})
            cursor+=timedelta(days=1)
    outstanding=sorted((d for d,v in discovery.items() if not v.get('ok') and d not in dates),key=lambda d:(discovery[d].get('checked_at',''),d))
    older=[(now-timedelta(days=i)).strftime('%Y%m%d') for i in range(8,1,-1)]
    # Give an unresolved legacy identity one calendar replay per day while
    # retaining the same three-date read budget and priority for discovery gaps.
    unresolved_dates = sorted({f['date'].replace('-','') for f in fixtures.values()
        if f.get('state') == 'pending' and f.get('reason') == 'Fixture missing or ambiguous on its scheduled date'
        and not f.get('report_key')})
    identity_dates = [d for d in unresolved_dates if d not in dates and discovery.get(d,{}).get('identity_review_day') != now.date().isoformat()]
    extra=(outstanding or identity_dates or [d for d in older if d not in discovery] or sorted(older,key=lambda d:discovery[d].get('checked_at','')))[:1]
    dates+=extra
    if reports is None:
        from penalty_match_reports import MatchReports
        from penalty_weekly import saved_matches
        reports = MatchReports(review.LEAGUE_CONFIGS, saved=saved_matches(root/'data/goalscorer/pitchapi'))
    # The row builder is retained for editorial classification only. It receives local data.
    def offline(*args, **kwargs):
        raise RuntimeError('Unexpected external lookup in penalty evidence formatter')
    review._fetch_json = review._fetch_text = review._fetch_match_payload = offline
    review.PENALTY_PLAYER_IDENTITIES = {}
    review.PENALTY_TEAM_PLAYER_IDENTITIES = SquadPlayerIds(REPORT_PLAYER_IDS, lambda name: review._event_name(name))
    by_id={v['league_id']:k for k,v in review.LEAGUE_CONFIGS.items()}
    for date in dates:
        try:
            day=reports.calendar(date,fixtures)
            if not isinstance(day.get('leagues'),list):raise ValueError('invalid_daily_listing')
            discovered=0;listing_errors=list(day.get('errors', []));seen=set()
            for league in day['leagues']:
                lid=league.get('primaryId',league.get('id'))
                if lid not in by_id:continue
                matches=league.get('matches')
                if not isinstance(matches,list):
                    listing_errors.append('missing_league_matches:'+str(lid));continue
                for m in matches:
                    try:
                        status=m.get('status') or {}
                        if not m.get('id') or not status.get('utcTime') or not all((m.get(k) or {}).get('id') for k in ('home','away')):raise ValueError('incomplete_fixture_listing')
                        kickoff=datetime.fromisoformat(status['utcTime'].replace('Z','+00:00'))
                        if kickoff.tzinfo is None:raise ValueError('missing_fixture_timezone')
                        mid=str(m['id']);old=fixtures.get(mid,{})
                        stub={k:copy.deepcopy(m[k]) for k in ('id','home','away','status')}
                        changed=old and (any(old['match'][k]['id']!=stub[k]['id'] for k in ('home','away')) or datetime.fromisoformat(old['match']['status']['utcTime'].replace('Z','+00:00'))!=kickoff)
                        entry={**old,'league':by_id[lid],'league_id':lid,'match':stub,'date':status['utcTime'][:10]}
                        if m.get('report_key'):
                            entry['report_key'] = m['report_key']
                        entry.setdefault('state','pending');entry.setdefault('first_seen',now.isoformat());entry.setdefault('pending_since',now.isoformat())
                        if changed:
                            entry.pop('evidence_case',None)
                            entry.update(state='pending',reason='fixture_changed',pending_since=now.isoformat(),next_attempt='')
                        if status.get('awarded') and status.get('started') is False:entry.update(state='excluded',reason='awarded_without_play')
                        elif status.get('awarded'):entry.update(state='pending',reason='awarded_match_requires_review')
                        elif status.get('cancelled') and entry['state']!='deferred':entry.update(state='deferred',reason='awaiting_rearranged_fixture',next_attempt=(now+timedelta(hours=24)).isoformat())
                        fixtures[mid]=entry;discovered+=1;seen.add(mid)
                        for old_id in m.get('verified_duplicate_ids', []):
                            fixtures[old_id].update(state='excluded',reason='duplicate_fixture',duplicate_of=mid)
                    except Exception as exc:
                        listing_errors.append(str(exc) if isinstance(exc,ValueError) else type(exc).__name__)
            if listing_errors:raise ValueError('incomplete_listing:'+','.join(sorted(set(listing_errors))))
            known=set(discovery.get(date,{}).get('match_ids',[]))
            missing=known-seen
            for mid in missing:
                if mid in fixtures and fixtures[mid]['state']=='verified':
                    fixtures[mid].update(state='reverify',reason='absent_from_listing',next_attempt='')
            # Missing IDs remain individually tracked and fetched by ID. A moved
            # fixture must not leave a calendar date permanently failing.
            discovery[date]={'ok':True,'checked_at':now.isoformat(),'expected':discovered,'match_ids':sorted(known|seen),'missing_known_ids':sorted(missing)}
            if date in unresolved_dates:
                discovery[date]['identity_review_day'] = now.date().isoformat()
        except Exception as exc:
            discovery[date]={**discovery.get(date,{}),'ok':False,'checked_at':now.isoformat(),'reason':str(exc) if isinstance(exc,ValueError) else type(exc).__name__}
    for f in fixtures.values():
        if f['state']=='verified' and f['date'] >= (now-timedelta(days=8)).date().isoformat() and datetime.fromisoformat(f['verified_at']) <= now-timedelta(hours=24):
            f.update(state='reverify',reason='daily_reconciliation',next_attempt='')
    chosen=select_due(fixtures,now)
    failures=[]
    earliest=(now-timedelta(days=8)).date().isoformat()
    for mid,f in chosen:
        f.update(last_attempt=now.isoformat(),attempts=f.get('attempts',0)+1,proof_version=MATCH_PROOF_VERSION)
        try:
            config=review.LEAGUE_CONFIGS[f['league']];out=config['output_json']
            old=json.loads(out.read_text(encoding='utf-8')) if out.exists() else {'rows':[]}
            previous = [r for r in old['rows'] if mid in evidence_ids(r)]
            confirmed_rows = previous if all(alerts.has_reliable_pitch_context(r) for r in previous) else []
            shots, payload = reports.evidence(f, confirmed_rows)
            preserve = shots is None
            expected = ({str(e['source_event_id']) for r in previous for e in r['event_evidence']} if preserve else
                        {str(shot['id']) for shot in shots})
            health = {'complete': True, 'matches_checked': 1}
            fresh = previous if preserve else []
            if previous and not preserve and not shots:
                raise ValueError('Previously saved penalty evidence differs from the completed match')
            if shots:
                m = copy.deepcopy(f['match'])
                m['status'].update(started=True,finished=True)
                day = {'leagues':[{'id':f['league_id'],'matches':[m]}]}
                review._fetch_json = lambda url, params: day if url == review.MATCHES_URL else offline()
                review._fetch_match_payload = lambda ident: payload if str(ident) == mid else offline()
                review.PENALTY_TEAM_PLAYER_IDENTITIES.league = f['league']
                fresh = review.build_live_review_rows(f['league'],[f['date'].replace('-','')],health)
                if not health.get('complete') or health.get('matches_checked') != 1:
                    raise ValueError('incomplete_match_processing')
                if any(not alerts.has_reliable_pitch_context(row) for row in fresh):
                    raise ValueError('unresolved_player_timeline')
                for row in fresh:
                    row['review_source'] = 'verified_match_report'
                    for item in row['event_evidence']:
                        if f.get('penalty_source'):
                            item['penalty_source'] = f['penalty_source']
                        item['id'] = '|'.join(('review', f['league'], mid, str(item['source_event_id'])))
                        item['source_url'] = ''
            emitted={str(e.get('source_event_id')) for r in fresh for e in r.get('event_evidence',[])}
            if expected!=emitted:raise ValueError('penalty_parse_coverage_mismatch')
        except Exception as exc:
            reason=str(exc) if isinstance(exc,ValueError) else type(exc).__name__
            if f['state']!='pending':f['pending_since']=now.isoformat()
            deferred=reason=='match_postponed_or_cancelled'
            delay=timedelta(hours=24 if deferred else 1)
            if reason in EVIDENCE_REASONS:
                delay=record_dispute(f,reason,now)
            f.update(state='deferred' if deferred else 'pending',reason=reason,next_attempt=(now+delay).isoformat())
            failures.append({'match_id':mid,'reason':reason})
        else:
            rows=merge_rows(old['rows'],fresh,{mid},earliest,{k for k,v in fixtures.items() if v['state'] in {'pending','reverify','deferred'}})
            review._write_csv(config['output_csv'],rows)
            review._write_json(out,{**old,'schema_version':1,'league':f['league'],'generated_at':now.isoformat(),'row_count':len(rows),'rows':rows,'hot_source_health':health})
            f.pop('evidence_case',None)
            f.update(state='verified',reason='penalties_verified' if expected else 'verified_no_penalty',verified_at=now.isoformat(),penalty_count=len(expected),next_attempt='')
        finally:
            review._fetch_match_payload=review._fetch_json=offline
    pending=[f for f in fixtures.values() if f['state']=='pending']
    overdue=[f for f in pending if datetime.fromisoformat(f['match']['status']['utcTime'].replace('Z','+00:00')) < now-timedelta(hours=24)]
    stalled=[f for f in overdue if datetime.fromisoformat(f.get('pending_since',f['first_seen'])) < now-timedelta(hours=24)]
    cases=[f for f in pending if f.get('reason') in EVIDENCE_REASONS]
    shared=shared_evidence_reasons(cases)
    # Retries cannot clear a hold caused by our own matching rules. Two days on, say so.
    label=lambda f:f['date']+' '+f['match']['home']['name']+' vs '+f['match']['away']['name']+' ('+f['reason']+')'
    long_cases=[f for f in cases if (f.get('evidence_case') or {}).get('first_observed')
                and datetime.fromisoformat(f['evidence_case']['first_observed']) < now-timedelta(hours=48)]
    held_long=sorted(label(f) for f in long_cases)
    # Alarm once per hold: later polls keep it visible on the Monitor without failing every run.
    held_long_new=sorted(label(f) for f in long_cases if not f['evidence_case'].get('escalated_at'))
    for f in long_cases+[f for f in cases if f['reason'] in shared and f.get('evidence_case')]:
        f['evidence_case'].setdefault('escalated_at',now.isoformat())
    state.update(updated_at=now.isoformat(),checked={mid:f['verified_at'][:10] for mid,f in fixtures.items() if f['state']=='verified'},
        checked_this_run=len(chosen),errors=failures,coverage={'expected':sum(not f.get('duplicate_of') for f in fixtures.values()),'linked_duplicate_ids':sum(bool(f.get('duplicate_of')) for f in fixtures.values()),'verified':sum(f['state']=='verified' for f in fixtures.values()),'pending':len(pending),'reverify':sum(f['state']=='reverify' for f in fixtures.values()),'deferred':sum(f['state']=='deferred' for f in fixtures.values()),'overdue':len(overdue),'stalled':len(stalled),'evidence_review':len(cases),
        'operational_stalled':sum(f.get('reason') not in EVIDENCE_REASONS for f in stalled),'shared_evidence_errors':shared,'evidence_held_long':held_long,'evidence_held_long_new':held_long_new,'excluded':sum(f['state']=='excluded' and not f.get('duplicate_of') for f in fixtures.values()),'failed_discovery_days':[d for d,v in discovery.items() if not v['ok']]})
    path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');tmp.replace(path)
    print('Penalty coverage: '+json.dumps(state['coverage'])+'; processed '+str(len(chosen)))
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf-8') as summary:
            summary.write('## Penalty match coverage\n'+json.dumps(state['coverage'])+'\n')
            if cases:
                summary.write('\n### Fixtures awaiting evidence\n')
                for case in cases:
                    summary.write('- '+case['date']+' '+case['match']['home']['name']+' vs '+case['match']['away']['name']+' · '+case['reason']+' · next check '+case['next_attempt']+'\n')
            for f in (f for f in overdue if f.get('reason') not in EVIDENCE_REASONS):summary.write('- '+f['date']+' '+f['match']['home']['name']+' vs '+f['match']['away']['name']+': '+f.get('reason','awaiting check')+'\n')
    issue=coverage_failure(state['coverage'])
    if issue:print('::warning::'+issue)
    return state


def notify(root, dry_run=False):
    root=Path(root)
    sys.path.insert(0,str(root/'scripts'))
    alerts=load('hot_penalty_notify',root/'scripts/club-penalty-review-alert.py')
    state_path=root/alerts.DEFAULT_ALERT_STATE
    if state_path.exists():
        saved=json.loads(state_path.read_text(encoding='utf-8'))
        if not isinstance(saved.get('items'),dict):
            raise ValueError('Invalid delivery history; no alerts sent')
    state=alerts.load_alert_state(state_path)
    reviews=alerts.load_reviews()
    # From installation onward, being in yesterday's queue is NOT proof that
    # Telegram received it. The durable delivery ledger and Admin decisions win.
    previous=[r for r in alerts.previous_rows(alerts.REVIEW_FILES,'HEAD') if r.get('date','') < '2026-10-25']
    current=alerts.current_rows(alerts.REVIEW_FILES)
    ledger_path=root/'data/goalscorer/penalty-hot-capture-state.json'
    if ledger_path.exists():
        tracked=json.loads(ledger_path.read_text(encoding='utf8'))['fixtures']
        held={mid for mid,f in tracked.items() if f['state']!='verified'}
        current=[r for r in current if not evidence_ids(r).intersection(held)]
    rows=alerts.new_actionable_rows(current,previous,alerts.priority_hierarchy_teams(),set(state['items']),reviews)
    token=os.environ.get('OPS_ALERT_TELEGRAM_BOT_TOKEN','')
    chat=os.environ.get('OPS_ALERT_TELEGRAM_CHAT_ID','')
    if rows and not dry_run and (not token or not chat):
        raise ValueError('Penalty alert credentials missing; delivery remains pending')
    for start in range(0,len(rows),4):
        batch=rows[start:start+4]
        message=alerts.build_message(batch,os.environ.get('PENALTY_REVIEW_URL',alerts.DEFAULT_REVIEW_URL))
        if dry_run:
            print(message)
        else:
            alerts.send_telegram(message,token,chat)
            alerts.write_alert_state(state_path,state,batch)
            state=alerts.load_alert_state(state_path)
    print(f'Penalty review notification: {len(rows)} new actionable ticket(s), dry_run={dry_run}.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--notify',action='store_true')
    parser.add_argument('--check-health',action='store_true')
    parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args()
    root=os.environ.get('PENALTY_RUNTIME_ROOT',os.getcwd())
    if args.check_health:
        health=json.loads((Path(root)/'data/goalscorer/penalty-hot-capture-state.json').read_text(encoding='utf-8'))['coverage']
        issue=coverage_failure(health)
        if issue:raise SystemExit(issue+'; inspect the saved queue and workflow summary')
    elif args.notify:notify(root,args.dry_run)
    else:run(root)
