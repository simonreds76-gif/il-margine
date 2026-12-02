from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
import requests

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from penalty_weekly import LEAGUES, primary_review, reconcile

DAY='20261129'
def event(kind,ident,scored=False):
    return {'id':ident,'type':{'text':kind},'scoringPlay':scored,'team':{'id':'2'},
            'participants':[{'athlete':{'displayName':'A Taker'}}],'clock':{'displayValue':"90'+4'"}}

class Weekly(unittest.TestCase):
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
    def save(self,rows):
        self.config['epl']['output_json'].write_text(json.dumps({'rows':rows,'league':'epl'}))
    def read(self,l,path,params):
        if path=='scoreboard':
            return {'leagues':[{'slug':LEAGUES[l]}],'events':[self.e] if l=='epl' else []}
        return {'header':{'id':'1','league':{'slug':LEAGUES[l]},'competitions':[self.comp]},'keyEvents':self.events}
    def audit(self,known=None):
        return reconcile(self.config,[DAY],known or {},self.read,datetime(2026,12,1,tzinfo=timezone.utc))
    def test_existing_miss_verified_with_full_clock(self):
        self.assertEqual(self.audit(),(1,1,0,[]))
    def test_missing_new_penalty_is_reported_without_writes(self):
        self.save([]);before=self.config['epl']['output_json'].read_bytes()
        with self.assertRaisesRegex(ValueError,'Penalty discrepancy'):self.audit()
        self.assertEqual(self.config['epl']['output_json'].read_bytes(),before)
    def test_outcome_and_added_time_are_verified(self):
        for k,v in [('event_result','scored'),('on_pitch_proof',{'added_time':3})]:
            row=json.loads(json.dumps(self.row));row['event_evidence'][0][k]=v;self.save([row])
            with self.assertRaisesRegex(ValueError,'Penalty discrepancy'):self.audit()
    def test_truncated_timeline_rejected(self):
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
        self.assertEqual(reconcile(self.config,[DAY],{},read,now),(1,1,0,['epl Brighton at Bournemouth']))
        live['status']=comp['status']={'type':{'state':'post','completed':True,'name':'STATUS_FULL_TIME'}}
        self.assertEqual(reconcile(self.config,[DAY],{},read,now),(2,1,0,[]))

    def test_deferred_match_cannot_hide_existing_finished_incident(self):
        self.e['status']=self.comp['status']={'type':{'state':'in','completed':False,'name':'STATUS_SECOND_HALF'}}
        now=datetime(2026,11,29,15,tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError,'Saved incident on unfinished fixture'):
            reconcile(self.config,[DAY],{},self.read,now)

    def test_postponed_fixture_is_not_counted_as_scheduled(self):
        self.e['status']=self.comp['status']={'type':{'state':'pre','completed':False,'name':'STATUS_POSTPONED'}}
        with self.assertRaisesRegex(ValueError,'Unverified fixture status'):
            reconcile(self.config,[DAY],{},self.read,datetime(2026,11,29,12,tzinfo=timezone.utc))
    def test_primary_denial_checked_once_and_nothing_written(self):
        response=requests.Response();response.status_code=401
        src=Mock(side_effect=requests.HTTPError(response=response))
        rev=SimpleNamespace(_fetch_json=src,MATCHES_URL='calendar',_write_csv=Mock(),_write_json=Mock())
        def build(l,d,h):
            return rev._fetch_json('calendar',{'date':d[0]})
        rev.build_live_review_rows=build
        self.assertFalse(primary_review(rev,[DAY],False));src.assert_called_once();rev._write_json.assert_not_called()
        self.assertIs(rev._fetch_json,src)
    def test_calendars_shared_and_partial_league_not_published(self):
        src=Mock(return_value={'leagues':[{'id':47,'matches':[]}]});rev=SimpleNamespace(_fetch_json=src,MATCHES_URL='calendar',_write_json=Mock())
        def build(l,d,h):
            rev._fetch_json('calendar',{'date':d[0]});h.update(complete=l!='ligue-1',errors=[]);return []
        rev.build_live_review_rows=build
        self.assertFalse(primary_review(rev,[DAY],False));src.assert_called_once();rev._write_json.assert_not_called()

    def test_empty_global_calendar_triggers_crosscheck(self):
        rev=Mock(MATCHES_URL='calendar')
        rev._fetch_json.return_value={'leagues':[]}
        rev.build_live_review_rows.side_effect=lambda league,dates,health: rev._fetch_json('calendar',{'date':dates[0]})
        self.assertFalse(primary_review(rev,[DAY],False))
        rev._write_json.assert_not_called()

    def test_verify_only_never_publishes_complete_primary_evidence(self):
        rev=Mock()
        def complete(league,dates,health):
            health.update(complete=True,errors=[])
            return []
        rev.build_live_review_rows.side_effect=complete
        self.assertTrue(primary_review(rev,[DAY],True))
        self.assertEqual(rev.build_live_review_rows.call_count,len(LEAGUES))
        rev._write_csv.assert_not_called()
        rev._write_json.assert_not_called()

if __name__=='__main__':unittest.main()
