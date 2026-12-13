from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from penalty_weekly import LEAGUES, main, reconcile

DAY='20261129'
def event(kind,ident,scored=False):
    return {'id':ident,'type':{'text':kind},'scoringPlay':scored,'team':{'id':'2'},
            'participants':[{'athlete':{'displayName':'A Taker'}}],'clock':{'displayValue':"90'+4'"}}

class Base(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.config={}
        for l in LEAGUES:
            p=Path(self.folder.name)/l
            p.write_text(json.dumps({'league':l,'rows':[]}))
            self.config[l]={'output_json':p}
        self.events=[event('Kickoff','1'),event('Penalty - Missed','2'),event('End Regular Time','3')]
        self.comp={'id':'1','date':'2026-11-29T14:00Z','status':{'type':{'state':'post','completed':True}},
                   'competitors':[{'homeAway':s,'team':{'id':str(i),'name':s},'score':'0'} for i,s in enumerate(('home','away'),1)]}
        self.e={'id':'1','name':'away at home','date':self.comp['date'],'status':self.comp['status'],'competitions':[self.comp]}
        self.row={'date':'2026-11-29','actual_taker':'A Taker','penalties_attempted':1,'event_evidence':[
            {'match':'home vs away','team':'away','taker':'A Taker','event_date':'2026-11-29','minute':90,
             'on_pitch_proof':{'added_time':4},'finished':True,'penalty_kind':'in_match','event_result':'missed'}]}
        self.save([self.row])
    def private(self,league,match):
        return Counter({("away","a taker",90,4,"missed"):1}) if match["id"]=="1" else Counter()

    def save(self,rows):
        self.config['epl']['output_json'].write_text(json.dumps({'rows':rows,'league':'epl'}))
    def read(self,l,path,params):
        if path=='scoreboard':
            return {'leagues':[{'slug':LEAGUES[l]}],'events':[self.e] if l=='epl' else []}
        return {'header':{'id':'1','league':{'slug':LEAGUES[l]},'competitions':[self.comp]},'keyEvents':self.events}

class Weekly(Base):
    def audit(self,known=None):
        return reconcile(self.config,[DAY],known or {},self.read,datetime(2026,12,1,tzinfo=timezone.utc),private=self.private)
    def test_existing_miss_verified_with_full_clock(self):
        self.assertEqual(self.audit(),(1,1,0,[],[]))
    def test_missing_new_penalty_is_reported_without_writes(self):
        self.save([]);before=self.config['epl']['output_json'].read_bytes()
        with self.assertRaisesRegex(ValueError,'Penalty discrepancy'):self.audit()
        self.assertEqual(self.config['epl']['output_json'].read_bytes(),before)
    def test_outcome_and_added_time_are_verified(self):
        for k,v in [('event_result','scored'),('on_pitch_proof',{'added_time':3})]:
            row=json.loads(json.dumps(self.row));row['event_evidence'][0][k]=v;self.save([row])
            with self.assertRaisesRegex(ValueError,'Penalty discrepancy'):self.audit()
    def held(self,observed,state='pending',case=True):
        f={'date':'2026-11-29','league':'epl','state':state,'reason':'unresolved_player_timeline',
           'observed_penalties':observed,
           'match':{'status':{'finished':True,'utcTime':self.e['date']},'home':{'name':'home'},'away':{'name':'away'}}}
        if case:
            f['evidence_case']={'reason':'unresolved_player_timeline','first_observed':'2026-11-29T18:00:00+00:00','attempts':3}
        return {'9':f}
    def test_penalty_the_capture_is_holding_for_review_is_listed_not_failed(self):
        # Budimir and Grimaldo, 6 Dec: known and held by the capture, so the
        # rest of the evidence must still publish.
        self.save([])
        result=self.audit(self.held([['away','a taker',90,4,'missed']]))
        self.assertEqual(result[:4],(1,1,0,[]))
        self.assertEqual(len(result[4]),1)
        self.assertIn('away at home',result[4][0]);self.assertIn('unresolved_player_timeline',result[4][0])
    def test_a_hold_does_not_excuse_a_different_or_unheld_penalty(self):
        self.save([])
        for known in (self.held([['away','someone else',90,4,'missed']]),
                      self.held([['away','a taker',90,4,'missed']],state='verified'),
                      self.held([['away','a taker',90,4,'missed']],case=False)):
            with self.assertRaisesRegex(ValueError,'Penalty discrepancy'):self.audit(known)
    def test_truncated_timeline_rejected(self):
        self.save([])  # A discrepancy calls for a cross-check.
        self.events.pop()
        with self.assertRaisesRegex(ValueError,'Incomplete match timeline'):self.audit()
    def test_missing_known_fixture_rejected(self):
        known={'a':{'date':'2026-11-29','league':'epl','match':{'status':{'finished':True,'utcTime':self.e['date']},
               'home':{'name':'Unknown City'},'away':{'name':'away'}}}}
        with self.assertRaisesRegex(ValueError,'Missing or ambiguous saved fixture'):self.audit(known)
    def test_started_fixture_cannot_be_silently_dropped(self):
        self.e['status']=self.comp['status']={'type':{'state':'in','completed':False,'name':'STATUS_SECOND_HALF'}}
        with self.assertRaisesRegex(ValueError,'Unverified fixture status'):self.audit()

    def test_live_match_deferred_alongside_checked_final_then_verified_after_play(self):
        live=deepcopy(self.e)
        comp=live['competitions'][0]
        live['id']=comp['id']='2'
        live['name']='Brighton at Bournemouth'
        for side in comp['competitors']:
            side['team']['name']=side['team']['name']+' City'
        live['status']=comp['status']={'type':{'state':'in','completed':False,'name':'STATUS_SECOND_HALF'}}
        def read(league,path,params):
            if league=='epl' and path=='scoreboard':
                return {'leagues':[{'slug':LEAGUES[league]}],'events':[self.e,live]}
            if path=='summary' and params['event']=='2':
                self.assertTrue(live['status']['type']['completed'])
                return {'header':{'id':'2','league':{'slug':LEAGUES[league]},'competitions':[comp]},
                        'keyEvents':[event('Kickoff','1'),event('End Regular Time','2')]}
            return self.read(league,path,params)
        now=datetime(2026,11,29,15,30,tzinfo=timezone.utc)
        self.assertEqual(reconcile(self.config,[DAY],{},read,now,private=self.private),(1,1,0,['epl Brighton at Bournemouth'],[]))
        live['status']=comp['status']={'type':{'state':'post','completed':True,'name':'STATUS_FULL_TIME'}}
        self.assertEqual(reconcile(self.config,[DAY],{},read,now,private=self.private),(2,1,0,[],[]))

    def test_deferred_match_cannot_hide_existing_finished_incident(self):
        self.e['status']=self.comp['status']={'type':{'state':'in','completed':False,'name':'STATUS_SECOND_HALF'}}
        now=datetime(2026,11,29,15,tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError,'Saved incident on unfinished fixture'):
            reconcile(self.config,[DAY],{},self.read,now,private=self.private)

    def kicking_off(self):
        """A second fixture the feed still lists as scheduled although its kick-off time has come."""
        late=deepcopy(self.e)
        comp=late['competitions'][0]
        late['id']=comp['id']='2'
        late['name']='Cagliari at Fiorentina'
        for side in comp['competitors']:
            side['team']['name']=side['team']['name']+' City'
        late['status']=comp['status']={'type':{'state':'pre','completed':False,'name':'STATUS_SCHEDULED'}}
        def read(league,path,params):
            if league=='epl' and path=='scoreboard':
                return {'leagues':[{'slug':LEAGUES[league]}],'events':[self.e,late]}
            return self.read(league,path,params)
        return read
    def test_fixture_still_listed_as_scheduled_in_its_kick_off_minute_is_deferred_not_failed(self):
        # Seen 7 Dec 2026: the check ran 28 seconds after a 19:45 kick-off and stopped on that fixture.
        now=datetime(2026,11,29,14,0,40,tzinfo=timezone.utc)
        self.assertEqual(reconcile(self.config,[DAY],{},self.kicking_off(),now,private=self.private),(1,1,0,['epl Cagliari at Fiorentina'],[]))
    def test_fixture_still_listed_as_scheduled_hours_after_kick_off_is_not_excused(self):
        now=datetime(2026,11,29,18,30,tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError,'Unverified fixture status: Cagliari at Fiorentina'):
            reconcile(self.config,[DAY],{},self.kicking_off(),now,private=self.private)
    def test_postponed_fixture_is_not_counted_as_scheduled(self):
        self.e['status']=self.comp['status']={'type':{'state':'pre','completed':False,'name':'STATUS_POSTPONED'}}
        with self.assertRaisesRegex(ValueError,'Unverified fixture status'):
            reconcile(self.config,[DAY],{},self.read,datetime(2026,11,29,12,tzinfo=timezone.utc),private=self.private)
    def test_nightly_capture_is_before_audit_and_verify_only_skips_it(self):
        config = Path(__file__).resolve().parents[2] / ".github/workflows/club-penalty-weekly-evidence.yml"
        text = config.read_text(encoding="utf-8")
        capture = text.split("- name: Capture completed penalty evidence", 1)[1].split("- name:", 1)[0]
        self.assertIn("inputs.verify_only != true", capture)
        self.assertIn("penalty_review_hot.py", capture)
        self.assertLess(text.index("Capture completed penalty evidence"), text.index("Scan recent penalty events"))
        self.assertIn("git add -f data/goalscorer/penalty-hot-capture-state.json", text)

    def test_scheduled_entry_point_uses_match_reports_during_normal_and_verify_only_runs(self):
        folder=Path(self.folder.name)
        goals=folder/'data/goalscorer'
        goals.mkdir(parents=True)
        (goals/'penalty-hot-capture-state.json').write_text('{"fixtures":{}}')
        for verify in (False,True):
            output=folder/'output'
            output.write_text('')
            args=['weekly','--days-back','2'] + (['--verify-only'] if verify else [])
            with patch('sys.argv',args), patch('pathlib.Path.cwd',return_value=folder), \
                    patch.dict('os.environ',{'GITHUB_OUTPUT':str(output),'GITHUB_STEP_SUMMARY':''}), \
                    patch('penalty_weekly.reconcile',return_value=(2,0,0,[],[])) as audit:
                main()
            self.assertEqual(len(audit.call_args.args[1]),3)
            self.assertEqual(output.read_text().strip(),'publish='+str(not verify).lower())


class SavedMatches(Base):
    """The saved PitchAPI matches are read first; the old match report only for what they lack."""
    def setUp(self):
        super().setUp()
        self.asked=[]
        self.match={'id':'m_1','status':'finished','date':'2026-11-29','time_utc':'2026-11-29T14:00:00Z',
                    'home':{'id':'tH','name':'Home FC','score':0},'away':{'id':'tA','name':'Away','score':0},
                    'players':[{'id':'p1','name':'A Taker','team':'tA'},{'id':'p2','name':'Other Man','team':'tH'}],
                    'shots':[{'p':'p2','team':'tH','sit':'RegularPlay','ev':'Miss','min':12,'own':False},
                             {'p':'p1','team':'tA','sit':'Penalty','ev':'AttemptSaved','min':90,'add':4,'own':False}]}
    def read(self,l,path,params):
        self.asked.append(path)
        return super().read(l,path,params)
    def audit(self,known=None,saved=None):
        self.sources={}
        saved={'epl':[self.match]} if saved is None else saved
        return reconcile(self.config,[DAY],known or {},self.read,datetime(2026,12,1,tzinfo=timezone.utc),saved=saved,sources=self.sources,private=self.private)
    def test_a_penalty_the_saved_match_agrees_on_needs_no_match_report(self):
        self.assertEqual(self.audit(),(1,1,0,[],[]))
        self.assertNotIn('summary',self.asked)
        self.assertEqual(self.sources,{'pitchapi':1})
    def test_a_fixture_with_no_penalty_in_either_is_verified_from_the_saved_match(self):
        self.save([]);self.match['shots'].pop()
        self.events=[event('Kickoff','1'),event('End Regular Time','3')]
        self.assertEqual(self.audit(),(1,0,0,[],[]))
        self.assertNotIn('summary',self.asked)
    def test_a_match_not_saved_yet_falls_back_to_the_private_archive(self):
        self.assertEqual(self.audit(saved={}),(1,1,0,[],[]))
        self.assertNotIn('summary',self.asked)
        self.assertEqual(self.sources,{'private_feed':1})

    def test_espn_cannot_supply_the_only_penalty_evidence(self):
        self.private = lambda *_: None
        self.save([])
        checked, penalties, future, live, held = self.audit(saved={})
        self.assertEqual((checked, penalties, future, live), (0, 0, 0, []))
        self.assertIn('No verified penalty source', held[0])
        self.assertNotIn('summary', self.asked)

    def test_espn_cannot_override_a_complete_pitchapi_report(self):
        self.match['players'][0]['name']='A. Taker Jr'
        with self.assertRaisesRegex(ValueError,'reports disagree'):
            self.audit()
        self.assertIn('summary',self.asked)

    def test_the_wrong_outcome_in_the_saved_review_is_still_caught(self):
        row=json.loads(json.dumps(self.row));row['event_evidence'][0]['event_result']='scored';self.save([row])
        with self.assertRaisesRegex(ValueError,'Penalty discrepancy'):self.audit()
    def test_a_saved_match_that_cannot_be_trusted_is_not_used(self):
        for change in ({'time_utc':'2026-11-29T16:30:00Z'},                          # another kick-off
                       {'home':{'id':'tH','name':'Home FC','score':1}},             # another score
                       {'away':{'id':'tA','name':'Somewhere Else','score':0}},      # another club
                       {'shots':[]},                                                 # no shots saved
                       {'status':'live'}):
            self.asked=[]
            self.assertEqual(self.audit(saved={'epl':[dict(self.match,**change)]}),(1,1,0,[],[]),change)
            self.assertNotIn('summary',self.asked,change)
        scored=deepcopy(self.match);scored['shots'][0]['ev']='Goal'                  # a goal the score does not have
        self.assertEqual(self.audit(saved={'epl':[scored]}),(1,1,0,[],[]))
        self.assertEqual(self.sources,{'private_feed':1})
    def test_added_minutes_are_checked_when_the_saved_match_has_them(self):
        self.match['shots'][1]['add']=4                               # 90+4, as in the saved review
        self.assertEqual(self.audit(),(1,1,0,[],[]))
        self.assertEqual(self.sources,{'pitchapi':1})
        self.match['shots'][1]['add']=2                               # 90+2: the two differ, the old report decides
        with self.assertRaisesRegex(ValueError,'reports disagree'):
            self.audit()
    def test_saved_matches_are_read_from_month_files(self):
        import pitchapi_store as STORE
        from penalty_weekly import saved_matches
        folder=Path(self.folder.name)/'pitchapi'
        STORE.write(folder/'epl.json.gz',{'league':'epl'},{'m_1':self.match})
        found=saved_matches(folder)
        self.assertEqual([m['id'] for m in found['epl']],['m_1'])
        self.assertEqual(found['serie-a'],[])

if __name__=='__main__':unittest.main()
