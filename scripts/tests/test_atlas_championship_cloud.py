import copy
import json
from datetime import datetime,timezone,timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import atlas_championship_weekly as p
import atlas_championship_cloud as cloud
from atlas_championship_state import read

class ChampionshipCloudTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f=Path(__file__).parent/'fixtures/championship'
        cls.config=read(p.REGISTRY)['championship']
        cls.calendar=read(f/'calendar.json')
        cls.rows=p.calendar(cls.calendar,cls.config,datetime(2026,10,25,12,tzinfo=timezone.utc))
        cls.row=next(r for r in cls.rows if r['home']=='Charlton Athletic')
        cls.fixtures=read(f/'fixtures.json')
        cls.fixture=p.match_provider(cls.row,cls.fixtures,cls.config)
        cls.day=read(f/'day.json');cls.history=read(f/'history.json')
        cls.bootstrap=read(p.ROOT/'data/football-atlas/extensions/championship-bootstrap.json')
    def test_exact_result_and_price(self):
        self.assertEqual(p.verify_result(self.row,self.day,self.config),5836889)
        self.assertEqual(p.price(self.row,self.fixture,self.history)['odds'],[3.52,3.52,2.15])
    def test_wrong_country(self):
        day=copy.deepcopy(self.day)
        for l in day['leagues']:l['ccode']='SCO'
        with self.assertRaises(ValueError):p.verify_result(self.row,day,self.config)
    def test_wrong_score(self):
        with self.assertRaises(ValueError):p.verify_result({**self.row,'hg':4},self.day,self.config)
    def test_wrong_participant(self):
        with self.assertRaises(ValueError):p.match_provider(self.row,[{**self.fixture,'participant1Id':123456}],self.config)
    def test_rescheduled_not_priced(self):
        f={**self.fixture,'trueStartTime':(p.dt(self.fixture['startTime'])+timedelta(hours=24)).isoformat()}
        with self.assertRaisesRegex(ValueError,'reschedule'):p.price(self.row,f,self.history)
    def test_original_prices_immutable(self):
        old=copy.deepcopy(self.bootstrap['rows'][0]);new={**old,'odds':[9,8,7]}
        rows,conflicts=p.merge([old],[new]);self.assertEqual(rows,[old]);self.assertFalse(conflicts)
    def test_result_correction_held(self):
        old=copy.deepcopy(self.bootstrap['rows'][0]);new={**old,'hg':99}
        rows,conflicts=p.merge([old],[new]);self.assertEqual(rows,[old]);self.assertEqual(len(conflicts),1)
    def test_bootstrap_contains_only_independent_forward_data(self):
        self.assertEqual(len(cloud.check(self.bootstrap)['rows']),12)
        bad=copy.deepcopy(self.bootstrap);bad['rows'][0]['date']='2025-10-01'
        with self.assertRaises(ValueError):cloud.check(bad)
        bad=copy.deepcopy(self.bootstrap);bad['seedSha256']='private'
        with self.assertRaises(ValueError):cloud.check(bad)
    def test_checkpoint_failed_read_does_not_bootstrap(self):
        store=object.__new__(cloud.Store)
        with patch.object(store,'request',side_effect=ValueError('offline')):
            with self.assertRaises(ValueError):store.get()
    def test_checkpoint_concurrent_change_rejected(self):
        store=object.__new__(cloud.Store)
        with patch.object(store,'request',return_value=[]) as call:
            with self.assertRaisesRegex(ValueError,'Concurrent'):store.put(self.bootstrap,{'updated_at':'old','payload':{}})
            self.assertEqual(call.call_args.kwargs['params']['updated_at'],'eq.old')
    def test_checkpoint_verified_readback(self):
        store=object.__new__(cloud.Store)
        reordered=json.loads(json.dumps(self.bootstrap,sort_keys=True))
        with patch.object(store,'request',return_value=[{}]),patch.object(store,'get',return_value={'payload':reordered}):
            self.assertEqual(store.put(self.bootstrap,None),'verified')
    def test_checkpoint_unchanged_no_write(self):
        store=object.__new__(cloud.Store)
        with patch.object(store,'request') as call:
            self.assertEqual(store.put(self.bootstrap,{'payload':self.bootstrap}),'unchanged');call.assert_not_called()
    def test_quota_reserve(self):
        api=object.__new__(p.FreeCapture);api.config=self.config
        with patch.object(api,'get',return_value={'subscriptions':[{'is_active':True,'sport_ids':[10],'price':0,'request_limit':250,'request_count':215}]}):
            with self.assertRaisesRegex(ValueError,'reserve'):api.account()

    def account(self,*subs):
        import tempfile
        api=object.__new__(p.FreeCapture);api.config=self.config
        with tempfile.TemporaryDirectory() as d:
            api.cache=Path(d)
            with patch.object(api,'get',return_value={'subscriptions':list(subs)}):api.account()
            return json.loads((Path(d)/'quota.json').read_text())
    def test_a_paid_plan_covers_football_too(self):
        '''22 Dec 2026: the plan was upgraded for a month and the job stopped, because it only accepted a free one.'''
        paid={'is_active':True,'sport_ids':[10,12],'price':77,'request_limit':5000,'request_count':800,'auto_renew':False}
        free={'is_active':True,'sport_ids':[10],'price':0,'request_limit':250,'request_count':215,'auto_renew':False}
        self.assertEqual(self.account(paid)['request_limit'],5000)
        self.assertEqual(self.account(free,paid)['request_limit'],5000)
        self.assertEqual(self.account({**free,'request_count':10})['request_limit'],250)
    def test_a_plan_without_pinnacle_uses_the_uk_book_alone(self):
        import tempfile
        api=object.__new__(p.FreeCapture);api.config=self.config;api.histories=0;asked=[]
        def get(url,params=None,provider=False):
            asked.append(params['bookmakers']);refused='pinnacle' in params['bookmakers']
            api.journal.append({'at':p.datetime.now(p.UTC).isoformat(),'source':url,'params':params,'status':403 if refused else 200})
            if refused:raise ValueError('source_http_403')
            return {'fixtureId':params['fixtureId']}
        with tempfile.TemporaryDirectory() as d,patch.object(api,'get',side_effect=get):
            api.cache=Path(d)
            old=[{'at':p.datetime.now(p.UTC).isoformat(),'source':'x/historical-odds','params':{'fixtureId':'id1'},'status':403}]*2
            api.journal=list(old)
            for i in ('id1','id2'):
                f={'fixtureId':i,'startTime':'2026-12-19T15:00:00Z','trueStartTime':None,'updatedAt':'u','participant1Name':'a','participant2Name':'b','participant1Id':1,'participant2Id':2}
                self.assertEqual(api.history(f)['fixtureId'],i)
            self.assertEqual(asked,['pinnacle,bet365','bet365','bet365'])
    def test_no_active_football_plan_stops(self):
        for sub in ({'is_active':False,'sport_ids':[10],'request_limit':250,'request_count':0},{'is_active':True,'sport_ids':[12],'request_limit':250,'request_count':0}):
            with self.assertRaisesRegex(ValueError,'No active football plan'):self.account(sub)
    def second(self,**changes):
        '''goaloo's saved calendar and a football-data.org answer for the same finished matches.'''
        rows=[r for games in self.calendar['ScheduleList']['sub_87'].values() for r in games if r[2]==-1]
        matches=[]
        for r in rows:
            h,a=map(int,r[6].split('-'))
            m={'id':900000+r[0],'status':'FINISHED','utcDate':(datetime.fromisoformat(r[3])-timedelta(hours=8)).strftime('%Y-%m-%dT%H:%M:%SZ'),
               'homeTeam':{'id':5000+r[4]},'awayTeam':{'id':5000+r[5]},'score':{'fullTime':{'home':h,'away':a}}}
            if 'champ-goaloo-'+str(r[0])==self.row['id']:m={**m,**changes}
            matches.append(m)
        with patch.object(p.weekly.legacy.overlay_module(),'map_teams',return_value={5000+t[0]:t[0] for t in self.calendar['TeamInfo']}):
            return p.second_results(self.calendar,matches)
    def test_football_data_confirms_a_result(self):
        '''The old results feed was switched off and no match after 22 Nov 2026 could pass.'''
        number=int(self.row['id'].removeprefix('champ-goaloo-'))
        self.assertEqual(p.confirm_result(self.row,self.second()[self.row['id']]),900000+number)
    def test_a_result_the_two_sources_disagree_on_is_held(self):
        for changes,why in (({'score':{'fullTime':{'home':9,'away':9}}},'score_conflict'),({'utcDate':'2026-10-01T12:00:00Z'},'kickoff_conflict'),({'status':'AWARDED'},'not_played'),({'status':'POSTPONED'},'not_played')):
            with self.assertRaisesRegex(ValueError,why):p.confirm_result(self.row,self.second(**changes)[self.row['id']])
        with self.assertRaisesRegex(ValueError,'evidence_missing'):p.confirm_result(self.row,None)
    def test_football_data_alone_is_not_two_sources(self):
        own,m=self.second()[self.row['id']]
        with self.assertRaisesRegex(ValueError,'waiting_for_goaloo'):p.confirm_result(self.row,([*own[:2],0,*own[3:]],m))
    def test_own_words_come_before_the_updated_calendar(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(p.goaloo_words(None,'2026-2027',d));self.assertIsNone(p.goaloo_words(None,'2026-2027',None))
            (Path(d)/'2026-2027').mkdir();(Path(d)/'2026-2027/s37_en.json').write_text(json.dumps({'savedAt':'x','payload':{'a':1}}))
            self.assertEqual(p.goaloo_words(None,'2026-2027',d),{'a':1});self.assertEqual(p.goaloo_words({'b':2},'2026-2027',d),{'b':2})
    def test_catch_up_lists_fixtures_in_parts_and_stops_at_the_cap(self):
        import tempfile
        api=object.__new__(p.FreeCapture);api.config=self.config;api.listings=0;asked=[]
        def get(url,params=None,provider=False):
            asked.append((params['from'][:10],params['to'][:10]));return [{'fixtureId':params['from'][:10]},{'fixtureId':'same'}]
        with tempfile.TemporaryDirectory() as d,patch.object(api,'get',side_effect=get),patch.object(api,'account'):
            api.cache=Path(d);api.listing('2026-11-24','2026-12-24')
            self.assertEqual(asked,[('2026-11-24','2026-12-07'),('2026-12-08','2026-12-21'),('2026-12-22','2026-12-24')])
            self.assertEqual(len(read(Path(d)/'fixtures-current.json')),4)
            with self.assertRaisesRegex(ValueError,'cap'):api.listing('2026-12-24','2026-12-24')
    def test_a_listing_window_without_games_is_empty_not_a_failure(self):
        # 24 Dec 2026: the price feed answers 404 FIXTURE_NOT_FOUND for a window with no games.
        import tempfile,types
        class Answer:
            def __init__(self,status,body):self.status_code=status;self.content=json.dumps(body).encode()
        def fake_get(url,params=None,**k):
            if params['from'].startswith('2026-12-24'):return Answer(404,{'error':{'code':'FIXTURE_NOT_FOUND','message':'none'}})
            return Answer(200,[{'fixtureId':'a'}])
        api=object.__new__(p.FreeCapture);api.config=self.config;api.listings=0;api.last=0;api.key='k';api.journal=[]
        api.requests=types.SimpleNamespace(get=fake_get,RequestException=OSError)
        with tempfile.TemporaryDirectory() as d,patch.object(api,'account'),patch.object(p.time,'sleep'):
            api.cache=Path(d);api.listing('2026-12-10','2026-12-24')
            self.assertEqual(read(Path(d)/'fixtures-current.json'),[{'fixtureId':'a'}])
        api.listings=0
        def other_404(url,params=None,**k):return Answer(404,{'error':{'code':'NOT_FOUND'}})
        api.requests=types.SimpleNamespace(get=other_404,RequestException=OSError)
        with tempfile.TemporaryDirectory() as d,patch.object(api,'account'),patch.object(p.time,'sleep'):
            api.cache=Path(d)
            with self.assertRaisesRegex(ValueError,'source_http_404'):api.listing('2026-12-24','2026-12-24')
    def test_checkpoint_accepts_both_second_sources_only(self):
        good=copy.deepcopy(self.bootstrap);good['rows'][0]['provenance']='goaloo+football-data+oddspapi';cloud.check(good)
        good['rows'][0]['provenance']='football-data+oddspapi'
        with self.assertRaises(ValueError):cloud.check(good)

if __name__=='__main__':unittest.main()
