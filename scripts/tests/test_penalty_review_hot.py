from pathlib import Path
import sys
import unicodedata
import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from penalty_review_hot import merge_rows,notify,select_due,validate_payload,run
from penalty_review_hot import MATCH_PROOF_VERSION, REPORT_PLAYER_IDS, SquadPlayerIds, record_dispute, coverage_failure, shared_evidence_reasons
from datetime import datetime,timezone,timedelta
import copy,json,tempfile,contextlib,io

def plain(name):
    return ''.join(c for c in unicodedata.normalize('NFKD',name.casefold()) if not unicodedata.combining(c))

def row(mid,date='2026-10-25'):
    return {'date':date,'actual_taker':'Player','event_evidence':[{'match_id':str(mid)}]}

class HotPenaltyTests(unittest.TestCase):
    def test_retains_other_matches_and_replaces_exact_fixture(self):
        old=[row(1),row(2)];fresh=[{**row(2),'actual_taker':'Correct player'}]
        result=merge_rows(old,fresh,{'2'},'2026-10-17')
        self.assertEqual(len(result),2);self.assertIn(row(1),result);self.assertIn(fresh[0],result)
    def test_failed_fixture_keeps_prior_evidence(self):
        self.assertEqual(merge_rows([row(1)],[],set(),'2026-10-17'),[row(1)])
    def test_verified_no_penalty_removes_stale_fixture(self):
        self.assertEqual(merge_rows([row(1)],[],{'1'},'2026-10-17'),[])
    def test_prunes_only_expired_window(self):
        self.assertEqual(merge_rows([row(1,'2026-10-01'),row(2)],[],set(),'2026-10-17'),[row(2)])
    def test_existing_undelivered_recent_rows_are_retried(self):
        older=row(1,'2026-10-24');recent=row(2)
        a=SimpleNamespace(DEFAULT_ALERT_STATE=Path('state.json'),REVIEW_FILES=[],
            load_alert_state=Mock(return_value={'items':{'already_sent':{}}}),load_reviews=Mock(return_value={'tickets':{}}),
            previous_rows=Mock(return_value=[older,recent]),current_rows=Mock(return_value=[older,recent]),
            priority_hierarchy_teams=Mock(return_value={}),new_actionable_rows=Mock(return_value=[]))
        with patch('penalty_review_hot.load',return_value=a),patch.object(Path,'exists',return_value=False):
            notify(Path('/isolated'),dry_run=True)
        args=a.new_actionable_rows.call_args.args
        self.assertEqual(args[1],[older]);self.assertEqual(args[3],{'already_sent'});a.load_reviews.assert_called_once()


def fixture(mid=1, kickoff='2026-10-25T12:00:00Z'):
    return {'state':'pending','league':'test','league_id':55,'date':kickoff[:10],
            'first_seen':'2026-10-25T12:00:00+00:00',
            'match':{'id':mid,'home':{'id':10,'name':'Home'},'away':{'id':20,'name':'Away'},
                     'status':{'utcTime':kickoff,'finished':True}}}

def payload(mid=1):
    return {'props':{'pageProps':{
        'general':{'matchId':mid,'parentLeagueId':55,'homeTeam':{'id':10,'name':'Home'},
                   'awayTeam':{'id':20,'name':'Away'},'matchTimeUTCDate':'2026-10-25T12:00:00Z','finished':True},
        'header':{'status':{'finished':True,'scoreStr':'0 - 0'}},
        'content':{'shotmap':{'shots':[{'id':1,'teamId':10,'eventType':'Miss','situation':'RegularPlay'}]},
                   'matchFacts':{'events':{'ongoing':False,'events':[]}}}}}}

class CoverageTests(unittest.TestCase):
    def test_own_goal_is_counted_in_complete_score(self):
        p=payload();v=p['props']['pageProps'];v['header']['status']['scoreStr']='0 - 1';v['content']['shotmap']['shots'][0].update(eventType='Goal',isOwnGoal=True)
        self.assertEqual(validate_payload(p,fixture()),set())
    def test_verified_scoreless_match(self):
        self.assertEqual(validate_payload(payload(),fixture()),set())
    def test_incomplete_data_never_means_no_penalty(self):
        for field,value,reason in [
            ('shots',[],'empty_or_missing_shotmap'),('score','1 - 0','shotmap_score_disagreement'),
            ('name','','missing_match_metadata'),('team',30,'unrecognized_shot_team'),
            ('id',2,'match_identity_mismatch'),('ongoing',True,'incomplete_event_timeline')]:
            with self.subTest(field=field):
                p=payload();v=p['props']['pageProps']
                if field=='shots':v['content']['shotmap']['shots']=value
                elif field=='score':v['header']['status']['scoreStr']=value
                elif field=='name':v['general']['homeTeam']['name']=value
                elif field=='team':v['content']['shotmap']['shots'][0]['teamId']=value
                elif field=='id':v['general']['matchId']=value
                else:v['content']['matchFacts']['events']['ongoing']=value
                with self.assertRaisesRegex(ValueError,reason):validate_payload(p,fixture())
    def test_timeline_penalty_missing_from_shots_rejected(self):
        p=payload();p['props']['pageProps']['content']['matchFacts']['events']['events']=[{'goalDescriptionKey':'penalty','shotmapEvent':{'id':99}}]
        with self.assertRaisesRegex(ValueError,'penalty_event_shotmap_disagreement'):validate_payload(p,fixture())
    def test_saved_penalty_without_link_uses_exact_player_side_and_minute(self):
        p=payload();v=p['props']['pageProps']
        v['content']['shotmap']['shots'][0].update(situation='Penalty',playerId=7,fullName='Player',min=68)
        e={'type':'MissedPenalty','player':{'id':7},'isHome':True,'time':68}
        v['content']['matchFacts']['events']['events']=[e]
        self.assertEqual(validate_payload(p,fixture()),{'1'})
        e['isHome']=False
        with self.assertRaisesRegex(ValueError,'penalty_event_shotmap_disagreement'):validate_payload(p,fixture())
    def test_same_scorer_reused_goal_link_requires_both_exact_clocks(self):
        p=payload();v=p['props']['pageProps'];v['header']['status']['scoreStr']='0 - 2'
        first=dict(id=12,teamId=20,playerId=7,fullName='Away player',eventType='Goal',
                   situation='RegularPlay',period='SecondHalf',min=90,minAdded=5)
        penalty=dict(first,id=19,situation='Penalty',minAdded=12)
        shots=v['content']['shotmap']['shots']=[first,penalty]
        earlier=dict(type='Goal',playerId=7,isHome=False,time=90,overloadTime=5,shotmapEvent=first)
        later=dict(earlier,overloadTime=12,goalDescriptionKey='penalty')
        events=v['content']['matchFacts']['events']['events']=[earlier,later]
        self.assertEqual(validate_payload(p,fixture()),{'19'})
        for change in [dict(overloadTime=11),dict(playerId=8),dict(isHome=True),dict(shotmapEvent={'id':81})]:
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'penalty_event_shotmap_disagreement'):
                events[1]=dict(later,**change)
                validate_payload(p,fixture())
        events[:]=[later]
        with self.assertRaisesRegex(ValueError,'penalty_event_shotmap_disagreement'):validate_payload(p,fixture())
        events[:]=[earlier,later];shots.append(dict(penalty,id=20))
        v['header']['status']['scoreStr']='0 - 3'
        with self.assertRaisesRegex(ValueError,'penalty_event_shotmap_disagreement'):validate_payload(p,fixture())

    def test_penalty_requires_identity(self):
        p=payload();shot=p['props']['pageProps']['content']['shotmap']['shots'][0];shot['situation']='Penalty'
        with self.assertRaisesRegex(ValueError,'incomplete_penalty_identity'):validate_payload(p,fixture())
        shot.update(playerId=7,fullName='Player')
        self.assertEqual(validate_payload(p,fixture()),{'1'})
    def test_shootout_does_not_create_league_penalty(self):
        p=payload();v=p['props']['pageProps'];v['content']['shotmap']['shots'][0].update(situation='Penalty',period='PenaltyShootout')
        v['content']['matchFacts']['events']['events']=[{'isPenaltyShootoutEvent':True,'goalDescriptionKey':'penalty'}]
        self.assertEqual(validate_payload(p,fixture()),set())
    def test_failures_cannot_starve_new_matches(self):
        now=datetime(2026,10,25,20,tzinfo=timezone.utc)
        fs={str(i):{**fixture(i),'last_attempt':now.isoformat()} for i in range(16)}
        fs['new']=fixture(99)
        self.assertEqual(select_due(fs,now)[0][0],'new')
    def test_old_pending_fixture_does_not_age_out(self):
        now=datetime(2026,10,25,20,tzinfo=timezone.utc)
        self.assertEqual(select_due({'1':fixture(1,'2026-09-01T12:00:00Z')},now)[0][0],'1')
    def test_confirmed_full_time_is_due_before_three_hours(self):
        now = datetime(2026,11,28,19,40,tzinfo=timezone.utc)
        final = fixture(1, '2026-11-28T17:30:00Z')
        live = fixture(2, '2026-11-28T17:30:00Z')
        live['match']['status']['finished'] = False
        self.assertEqual([mid for mid, _ in select_due({'final': final, 'live': live}, now)], ['final'])

    def test_upgraded_proof_retries_only_affected_failures_once(self):
        now=datetime(2026,10,25,20,tzinfo=timezone.utc)
        f={**fixture(1),'next_attempt':(now+timedelta(hours=1)).isoformat()}
        blocked=dict(f,reason='unresolved_player_timeline')
        unrelated=dict(f,reason='TimeoutError')
        retried=dict(blocked,proof_version=MATCH_PROOF_VERSION)
        self.assertEqual([mid for mid,_ in select_due({'new':blocked,'other':unrelated,'retried':retried},now)],['new'])

    def test_retry_backoff_and_future_matches(self):
        now=datetime(2026,10,25,20,tzinfo=timezone.utc)
        fs={'1':{**fixture(),'next_attempt':(now+timedelta(minutes=30)).isoformat()},'2':fixture(2,'2026-10-26T12:00:00Z')}
        self.assertEqual(select_due(fs,now),[])
    def test_unresolved_evidence_retained_beyond_display_window(self):
        old=row(1,'2026-09-01')
        self.assertEqual(merge_rows([old],[],set(),'2026-10-17',{'1'}),[old])
    def scenario(self, mode):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
            root=Path(tmp);d=root/'data/goalscorer';d.mkdir(parents=True)
            statepath=d/'penalty-hot-capture-state.json';out=d/'review.json'
            old=row(1);out.write_text(json.dumps({'rows':[old]}),encoding='utf-8')
            f=fixture(1,'2026-09-01T12:00:00Z');f['first_seen']='2026-09-01T12:00:00+00:00'
            statepath.write_text(json.dumps({'fixtures':{'1':f},'discovery':{}}),encoding='utf-8')
            if mode=='reverify':
                fs={str(i):{**fixture(i,'2026-10-24T12:00:00Z'),'state':'verified','verified_at':'2026-10-24T19:00:00+00:00','first_seen':'2026-10-23T12:00:00+00:00'} for i in range(1,18)}
                statepath.write_text(json.dumps({'fixtures':fs,'discovery':{}}),encoding='utf-8')
            p=payload();p['props']['pageProps']['general']['matchTimeUTCDate']=f['match']['status']['utcTime']
            if mode in ('mixed','shared'):
                fs={str(i):dict(f,match=dict(f['match'],id=i)) for i in range(1,5)}
                statepath.write_text(json.dumps({'fixtures':fs,'discovery':{}}),encoding='utf8')
            if mode=='empty':p['props']['pageProps']['content']['shotmap']['shots']=[]
            if mode in ('stuck','stuck_again'):
                f.update(reason='unresolved_player_timeline',evidence_case={'reason':'unresolved_player_timeline',
                    'first_observed':'2026-10-22T12:00:00+00:00','attempts':4,'last_observed':'2026-10-25T12:00:00+00:00'})
                if mode=='stuck_again':f['evidence_case']['escalated_at']='2026-10-25T12:00:00+00:00'
                statepath.write_text(json.dumps({'fixtures':{'1':f},'discovery':{}}),encoding='utf-8')
            if mode in ('unknown','stuck','stuck_again'):p['props']['pageProps']['content']['shotmap']['shots'][0].update(situation='Penalty',playerId=7,fullName='Player')
            if mode in ('good', 'outage', 'malformed','reverify','equivalent_time'):
                out.write_text('{"rows":[]}',encoding='utf8')
            def build(league,dates,health):
                health.update(complete=True,matches_checked=1)
                return [{**row(1),'event_evidence':[{'match_id':'1','source_event_id':'1'}]}] if mode in ('unknown','stuck','stuck_again') else []
            fetch=Mock(return_value={'leagues':[]})
            if mode in ('mixed','shared'):
                def fetch_mixed(url,params):
                    if 'matchId' not in params:
                        return {'leagues':[]}
                    mid=params['matchId']
                    detail=copy.deepcopy(p['props']['pageProps'])
                    detail['general']['matchId']=mid
                    if mid <= (3 if mode=='shared' else 1):
                        detail['header']['status']['scoreStr']='2 - 0'
                    return detail
                fetch.side_effect=fetch_mixed
            if mode=='equivalent_time':
                f=fixture(1,'2026-10-25T12:00:00+00:00');f.update(state='verified',verified_at='2026-10-25T19:30:00+00:00')
                statepath.write_text(json.dumps({'fixtures':{'1':f},'discovery':{}}),encoding='utf-8')
                fetch.return_value={'leagues':[{'id':55,'matches':[fixture(1,'2026-10-25T12:00:00.000Z')['match']]}]}
            if mode=='outage':fetch.side_effect=TimeoutError()
            if mode=='postponed':p['props']['pageProps']['header']['status'].update(cancelled=True,finished=False)
            if mode=='moved':
                statepath.write_text(json.dumps({'fixtures':{'1':{**f,'state':'verified','verified_at':'2026-10-24T20:00:00+00:00'}},'discovery':{'20261025':{'ok':True,'expected':1,'match_ids':['1']}}}),encoding='utf-8')
                p['props']['pageProps']['general']['matchTimeUTCDate']='2026-11-01T12:00:00Z'
                p['props']['pageProps']['general']['finished']=False
            if mode=='malformed':fetch.return_value={'leagues':[{'id':55,'matches':[{},fixture(2)['match']]}]}
            review=SimpleNamespace(MATCHES_URL='daily',LEAGUE_CONFIGS={'test':{'league_id':55,'output_json':out,'output_csv':d/'review.csv'}},
                _fetch_json=fetch,_fetch_match_payload=Mock(return_value=p),build_live_review_rows=build,
                _write_csv=Mock(),_write_json=lambda path,obj:path.write_text(json.dumps(obj),encoding='utf-8'))
            alerts=SimpleNamespace(has_reliable_pitch_context=lambda r:False)
            with patch('penalty_review_hot.load',side_effect=[review,alerts]), patch.dict('os.environ',{'GITHUB_STEP_SUMMARY':''}), contextlib.redirect_stdout(io.StringIO()):
                def evidence(fixture_row, previous=()):
                    mid = int(fixture_row['match']['id'])
                    body = p
                    if mode in ('mixed','shared'):
                        body = {'props':{'pageProps':fetch('detail',{'matchId':mid})}}
                    if mode == 'moved':
                        fixture_row['date'] = '2026-11-01'
                        fixture_row['match']['status']['utcTime'] = '2026-11-01T12:00:00Z'
                    ids = validate_payload(body, fixture_row)
                    return [{'id':i} for i in ids], body
                source = SimpleNamespace(calendar=lambda day, known:fetch('daily',{'date':day}), evidence=evidence)
                result=run(root,datetime(2026,10,25,20,tzinfo=timezone.utc),source)
            return result,json.loads(out.read_text(encoding='utf-8'))
    def test_equivalent_kickoff_formats_do_not_reopen_verified_match(self):
        state,_=self.scenario('equivalent_time')
        self.assertEqual(state['fixtures']['1']['state'],'verified')
        self.assertEqual(state['checked_this_run'],0)
    def test_reconciliation_overflow_is_not_a_false_stalled_alarm(self):
        state,_=self.scenario('reverify')
        self.assertEqual(state['coverage']['stalled'],0)
        self.assertEqual(state['coverage']['reverify'],1)
    def test_moved_fixture_does_not_permanently_fail_calendar_day(self):
        state,_=self.scenario('moved')
        self.assertEqual(state['coverage']['failed_discovery_days'],[])
        self.assertEqual(state['fixtures']['1']['date'],'2026-11-01')
        self.assertEqual(state['coverage']['stalled'],0)
    def test_postponed_fixture_is_deferred_not_dropped(self):
        state,_=self.scenario('postponed')
        self.assertEqual(state['fixtures']['1']['state'],'deferred')
        self.assertEqual(state['coverage']['stalled'],0)
        self.assertNotIn('1',state['checked'])
    def test_bad_listing_row_does_not_hide_following_fixture(self):
        state,_=self.scenario('malformed')
        self.assertIn('2',state['fixtures'])
        self.assertEqual(len(state['coverage']['failed_discovery_days']),3)
    def test_empty_match_retains_saved_evidence_and_pending_status(self):
        state,queue=self.scenario('empty')
        self.assertEqual(queue['rows'],[row(1)])
        self.assertEqual(state['fixtures']['1']['reason'],'empty_or_missing_shotmap')
        self.assertEqual(state['checked'],{})
    def test_backlog_recovers_after_calendar_window(self):
        state,_=self.scenario('good')
        self.assertEqual(state['fixtures']['1']['state'],'verified')
    def test_listing_outage_does_not_block_known_backlog(self):
        state,_=self.scenario('outage')
        self.assertEqual(len(state['coverage']['failed_discovery_days']),3)
        self.assertEqual(state['fixtures']['1']['state'],'verified')
    def test_uncertain_player_timeline_remains_pending_and_visible(self):
        state,queue=self.scenario('unknown')
        self.assertEqual(state['fixtures']['1']['reason'],'unresolved_player_timeline')
        self.assertEqual(state['coverage']['stalled'],1)
        self.assertEqual(queue['rows'],[row(1)])
        self.assertEqual(state['coverage']['evidence_review'],1)
        self.assertEqual(state['coverage']['operational_stalled'],0)
        self.assertIsNone(coverage_failure(state['coverage']))

    def test_evidence_held_over_two_days_raises_the_health_alarm(self):
        # Osasuna and Atlético, 6 Dec: a deterministic hold was retried for days without any alarm.
        state,_=self.scenario('stuck')
        self.assertEqual(state['coverage']['evidence_held_long'],['2026-09-01 Home vs Away (unresolved_player_timeline)'])
        self.assertIn('held over 48 hours',coverage_failure(state['coverage']))
        self.assertIn('Home vs Away',coverage_failure(state['coverage']))
        fresh,_=self.scenario('unknown')
        self.assertEqual(fresh['coverage']['evidence_held_long'],[])
        self.assertTrue(state['fixtures']['1']['evidence_case'].get('escalated_at'))

    def test_a_long_hold_alarms_once_then_stays_visible_without_failing_every_poll(self):
        # Lorient v Lille, 16 Dec: one known hold failed every poll and woke a new triage each time.
        state,_=self.scenario('stuck_again')
        self.assertEqual(state['coverage']['evidence_held_long'],['2026-09-01 Home vs Away (unresolved_player_timeline)'])
        self.assertEqual(state['coverage']['evidence_held_long_new'],[])
        self.assertIsNone(coverage_failure(state['coverage']))

    def test_old_holds_already_alarmed_do_not_make_one_new_hold_a_shared_problem(self):
        # 30 Dec: two holds flagged days before plus one new one failed every poll of the evening.
        cases=[{'reason':'unresolved_player_timeline','evidence_case':{'escalated_at':'2026-12-16T10:24:55+00:00'}}]*2
        new=[{'reason':'unresolved_player_timeline','evidence_case':{}}]
        self.assertEqual(shared_evidence_reasons(cases+new),[])
        self.assertEqual(shared_evidence_reasons(cases+new*3),['unresolved_player_timeline'])

    def test_every_registered_taker_has_a_report_team_and_player_number(self):
        for (team_id,name),player_id in REPORT_PLAYER_IDS.items():
            with self.subTest(name=name):
                self.assertTrue(team_id.isdigit() and player_id.isdigit())
                self.assertEqual(name,name.lower().strip());self.assertTrue(name.isascii())
        # The three names that held a match, each by its own number and never by a similar name.
        self.assertEqual(REPORT_PLAYER_IDS['349','eli junior kroupi'],'361809')
        self.assertEqual(REPORT_PLAYER_IDS['273','aiyegun tosin'],'258100')
        self.assertEqual(REPORT_PLAYER_IDS['2922','juanmi'],'143643')

    def test_any_ranked_taker_gets_his_number_from_his_own_clubs_squad(self):
        # A new taker must not need a hand-made entry: Kroupi, Aiyegun and García did.
        squads={'349':[('361809','Junior Kroupi'),('1','Justin Kluivert')],'273':[('258100','Tosin Aiyegun')],
                '9':[('5','Juan Cruz'),('6','Juan Cruz Meza'),('7','Raúl')],'8':[('3','Luis García López'),('4','Luis García Pérez')]}
        read=Mock(side_effect=lambda league,path,params:{'athletes':[{'id':i,'displayName':n} for i,n in squads[path.split('/')[1]]]})
        ids=SquadPlayerIds({('99','chupe'):'388602'},plain,read)
        ids.league='epl'
        self.assertEqual(ids.get(('349','eli junior kroupi')),'361809')
        self.assertEqual(ids.get(('273','aiyegun tosin')),'258100')
        self.assertEqual(ids.get(('349','justin kluivert')),'1')
        self.assertEqual(ids.get(('99','chupe')),'388602')
        self.assertEqual(ids.get(('9','juan cruz')),'5')           # exact name beats a longer one
        self.assertIsNone(ids.get(('9','raul garcia')))            # one shared word is not enough
        self.assertIsNone(ids.get(('8','luis garcia')))            # two candidates: never guess
        self.assertEqual(read.call_count,4)                        # each squad is read once

    def test_an_unreadable_squad_falls_back_to_the_name_check(self):
        ids=SquadPlayerIds({},plain,Mock(side_effect=TimeoutError()))
        ids.league='epl'
        self.assertIsNone(ids.get(('349','eli junior kroupi')))

    def test_dispute_preserves_the_review_and_other_fixtures_finish(self):
        for mode,disputes in [('mixed',1),('shared',3)]:
            with self.subTest(mode=mode):
                state,queue=self.scenario(mode)
                self.assertEqual(state['coverage']['verified'],4-disputes)
                self.assertEqual(state['coverage']['evidence_review'],disputes)
                self.assertEqual(state['fixtures']['4']['state'],'verified')
                self.assertEqual(queue['rows'],[row(1)])
                self.assertEqual(bool(coverage_failure(state['coverage'])),disputes==3)
                # The next poll sees the same holds as already alarmed.
                held=[f for f in state['fixtures'].values() if f['state']=='pending']
                self.assertEqual(shared_evidence_reasons(held),[])
                self.assertEqual(all(f['evidence_case'].get('escalated_at') for f in held),disputes==3)

    def test_dispute_retries_are_bounded_and_keep_the_original_time(self):
        now=datetime(2026,11,30,20,tzinfo=timezone.utc)
        f=fixture()
        warnings=io.StringIO()
        with contextlib.redirect_stdout(warnings):
            for hours in [1,2,4,6,6]:
                delay=record_dispute(f,'unresolved_player_timeline',now)
                self.assertEqual(delay,timedelta(hours=hours))
                now+=delay
        self.assertEqual(warnings.getvalue().count('::warning::'),1)
        self.assertEqual(f['evidence_case']['first_observed'],'2026-11-30T20:00:00+00:00')
        self.assertEqual(f['evidence_case']['attempts'],5)

    def test_disputed_old_row_is_held_and_unrelated_verified_row_can_alert(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/'data/goalscorer/penalty-hot-capture-state.json'
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({'fixtures':{'1':{'state':'pending'},'2':{'state':'verified'}}}),encoding='utf8')
            alerts=SimpleNamespace(DEFAULT_ALERT_STATE=Path('state.json'),REVIEW_FILES=[],
                load_alert_state=Mock(return_value={'items':{}}),load_reviews=Mock(return_value={}),
                previous_rows=Mock(return_value=[]),current_rows=Mock(return_value=[row(1),row(2)]),
                priority_hierarchy_teams=Mock(return_value={}),new_actionable_rows=Mock(return_value=[]))
            with patch('penalty_review_hot.load',return_value=alerts):
                notify(root,dry_run=True)
            self.assertEqual(alerts.new_actionable_rows.call_args.args[0],[row(2)])


if __name__=='__main__': unittest.main()
