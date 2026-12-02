from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from penalty_match_reports import MatchReports
from penalty_weekly import LEAGUES
from soccer_data_feed import Pending


class PenaltyMatchReports(unittest.TestCase):
    def setUp(self):
        self.kick = '2026-12-02T19:30Z'
        status = {'type': {'name':'STATUS_FULL_TIME','state':'post','completed':True}}
        self.teams = [{'homeAway':side,'team':{'id':str(i),'name':side+' City','displayName':side+' City'},
                       'score':'1' if i==1 else '0'} for i,side in enumerate(('home','away'),1)]
        comp = {'id':'789','date':self.kick,'status':status,'competitors':self.teams}
        self.event = {'id':'789','date':self.kick,'status':status,'competitions':[comp]}
        self.goal = {'id':'22','type':{'text':'Penalty - Scored'},'clock':{'displayValue':"45'+10'"},
                     'participants':[{'athlete':{'id':'100','displayName':'A Player'}}],'team':{'id':'1'},'scoringPlay':True}
        events = [{'id':'1','type':{'text':'Kickoff'}},self.goal,{'id':'3','type':{'text':'End Regular Time'}}]
        stats = [{'team':t['team'],'statistics':[{'name':'penaltyKickShots','displayValue':t['score']}]} for t in self.teams]
        roster = [{'team':t['team'],'homeAway':t['homeAway'],'roster':[
            {'athlete':{'id':str(i),'displayName':'Name '+str(i)},'starter':i<11,'subbedOut':False,'subbedIn':False}
            for i in range(12)]} for t in self.teams]
        self.summary = {'header':{'id':'789','league':{'slug':'eng.1'},'competitions':[comp]},'keyEvents':events,
                        'boxscore':{'teams':stats},'rosters':roster}
        config={l:{'league_id':i} for i,l in enumerate(LEAGUES)}
        self.feed = Mock()
        self.feed.store.get.return_value=None
        f = {'id':'match_A','utc_date':self.kick,'status':'finished','shotmap_available':True,'score':{'home':1,'away':0},
             'home_team':{'id':'H','name':'home City'},'away_team':{'id':'A','name':'away City'}}
        self.feed.calendar.return_value=([f], self.kick)
        self.shot={'id':'S','team_id':'H','minute':45,'is_penalty':True,'situation':'penalty',
                   'player_id':'P','player_name':'A Player','result':'goal'}
        def shared(path):
            if path.endswith('/shotmap'):
                return {'body':{'data':[self.shot],'meta':{'is_final':True}}}
            self.assertTrue(path.endswith('/timeline'))
            return {'body':{'data':{'events':[{'type':'penalty_scored','period':'first_half','minute':45,'extra_time':10,
                                               'team':{'id':'H'},'player':{'id':'P'}}]}}}
        self.feed.read.side_effect=shared
        def read(l,path,params):
            if path=='scoreboard':
                return {'leagues':[{'slug':LEAGUES[l]}],'events':[self.event] if l=='epl' else []}
            self.assertEqual((l,path,params),('epl','summary',{'event':'789'}))
            return self.summary
        self.source=MatchReports(config,read,lambda:self.feed)
        self.fixture={'league':'epl','date':'2026-12-02','match':{'id':'761','status':{'utcTime':self.kick},
                       'home':{'id':71,'name':'home City'},'away':{'id':73,'name':'away City'}}}

    def test_reuses_existing_fixture_id_and_requires_both_reports(self):
        listed=self.source.calendar('20261202',{'761':self.fixture})
        matches=[m for league in listed['leagues'] for m in league['matches']]
        self.assertEqual([m['id'] for m in matches],['761'])
        shots, detail=self.source.evidence(self.fixture)
        self.assertEqual((shots[0]['minAdded'],shots[0]['eventType'],detail['props']['pageProps']['general']['matchId']),(10,'Goal',761))
        self.assertEqual(self.feed.read.call_count,2)

    def test_out_of_budget_retains_exact_observation(self):
        self.feed.calendar.side_effect=Pending('Daily allowance reserved')
        with self.assertRaisesRegex(ValueError,'Daily allowance'):self.source.evidence(self.fixture)
        self.assertEqual(self.fixture['observed_penalties'],[['home','a player',45,10,'scored']])

    def test_unmatched_player_and_disagreement_cannot_create_ticket(self):
        self.shot['player_name']='Different Player'
        with self.assertRaisesRegex(ValueError,'names disagree'):self.source.evidence(self.fixture)
        self.summary['boxscore']['teams'][0]['statistics'][0]['displayValue']='0'
        with self.assertRaisesRegex(ValueError,'differs'):self.source.evidence(self.fixture)

    def test_saved_confirmed_rows_preserved_and_rechecked(self):
        previous=[{'actual_taker':'A Player','penalties_attempted':1,'event_evidence':[{
            'finished':True,'penalty_kind':'in_match','team':'home City','taker':'A Player','minute':45,
            'event_date':'2026-12-02','on_pitch_proof':{'added_time':10},'event_result':'scored'}]}]
        self.assertEqual(self.source.evidence(self.fixture,previous),(None,None))
        self.feed.calendar.assert_not_called()
        previous[0]['event_evidence'][0]['on_pitch_proof']['added_time']=2
        with self.assertRaisesRegex(ValueError,'differs'):self.source.evidence(self.fixture,previous)

    def test_incomplete_timeline_and_different_result_stay_pending(self):
        del self.summary['keyEvents'][-1]
        with self.assertRaisesRegex(ValueError,'Incomplete match timeline'):self.source.evidence(self.fixture)
        self.feed.calendar.assert_not_called()
