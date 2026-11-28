import copy
import importlib
import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import goalkeeper_quote_integrity as integrity
import moviodds_gk_verification as gk
import moviodds_prices as prices
from goalkeeper_alert_prices import listed_keeper_sides


class RegionalKeeperOdds(unittest.TestCase):
    def setUp(self):
        fixture = json.loads((SCRIPTS/'tests/fixtures/moviodds-gk-atomic.json').read_text())
        self.uk = fixture['board']
        self.au = copy.deepcopy(self.uk)
        self.au.pop('site', None)  # documented default region
        self.now = datetime.fromisoformat('2026-11-06T17:16:20+00:00')
        self.detail = {k:{**v,'source':'cache'} for k,v in fixture['live'].items()}
        for match in self.au['matches']:
            match['group_status']['177703']['polled_at'] = (self.now-timedelta(seconds=2)).isoformat()
        self.targets = [dict(id=m['id'], home=m['home'],away=m['away'],date=m['kickoff_utc'],
                             league={'slug':prices.LEAGUES[m['league']]}) for m in self.uk['matches']]

    def verify(self):
        with patch.object(prices,'download_response',side_effect=lambda url,params,get:self.detail[params['fi']]), \
                patch.object(prices,'download',return_value=self.au) as fetch:
            data, receipt, raw = gk.verify_board(self.uk,self.targets,now=self.now,use_regional=True)
        fetch.assert_called_once_with('soccer',None,groups=['177703'],site='com.au')
        return data,receipt,raw

    def test_price_requires_three_observations_and_full_proof(self):
        data,receipt,_ = self.verify()
        self.assertGreater(receipt['verified_quotes'], 0)
        self.assertEqual(receipt['requests'], 3)
        events,_ = prices.normalize(data,'soccer',self.now,targets=self.targets)
        self.assertTrue(events)
        for m in data['matches']:
            for q in m['quotes']:
                if 'quote_verification' not in q:
                    continue
                proof = json.loads(q['quote_verification'])
                self.assertEqual(proof['comparison_site'],'com.au')
                row = dict(event_id=m['id'],player=q['line'],side='over',line=q['handicap'],
                           odds_decimal=q['odds_dec'],captured_at=m['group_status']['177703']['polled_at'],
                           quote_verification=proof)
                self.assertTrue(integrity.verified_quote(row))
                self.assertFalse(integrity.verified_quote({**row,'odds_decimal':float(q['odds_dec'])+.1}))
                # The earlier incident incorrectly moved the 4+ price to 3+.
                self.assertFalse(q['line']=='Filip Stankovic' and q['handicap']=='2.5')

    def test_unusable_region_cannot_confirm_uk(self):
        for change in ('same_site','same_poll','stale','kickoff','home','in_play','suspended','duplicate'):
            with self.subTest(change=change):
                self.setUp()
                for orig,other in zip(self.uk['matches'],self.au['matches']):
                    if change=='same_site': self.au['site']='com'
                    if change=='same_poll': other['group_status']=orig['group_status']
                    if change=='stale': other['group_status']['177703']['stale']=True
                    if change in ('home','kickoff'): other['home' if change=='home' else 'kickoff_utc']='wrong'
                    if change in ('in_play','suspended'): other[change]=True
                if change=='duplicate': self.au['matches'] *= 2
                self.assertEqual(self.verify()[1]['verified_quotes'],0)

    def test_priced_selection_id_cannot_migrate_across_thresholds_or_regions(self):
        data,_,_ = self.verify()
        fixture=next(m for m in data['matches'] if any('quote_verification' in q for q in m['quotes']))
        verified=next(q for q in fixture['quotes'] if 'quote_verification' in q)
        def retained():
            m=next(m for m in self.verify()[0]['matches'] if m['id']==fixture['id'])
            return any(q['sel_id']==verified['sel_id'] for q in m['quotes'])
        other=next(m for m in self.au['matches'] if m['id']==fixture['id'])
        q=next(q for q in other['quotes'] if q['sel_id']==verified['sel_id'])
        original=copy.deepcopy(q)
        q.update(odds_dec=19,odds_frac='18/1')
        self.assertFalse(retained())
        q.update(original)
        q.update(handicap='11.5',side='12+')
        self.assertFalse(retained())

    def test_named_keeper_requires_unique_roster_side_and_respects_team_sheet(self):
        match = self.uk['matches'][0]
        mapped = self.verify()[0]['matches'][0]
        q = next(q for q in mapped['quotes'] if 'quote_verification' in q)
        row = dict(event_id=str(match['id']), player=q['line'], side='over', line=q['handicap'],
                   odds_decimal=q['odds_dec'], captured_at=mapped['group_status']['177703']['polled_at'],
                   quote_verification=q['quote_verification'], bookmaker='Bet365',league='serie-a',
                   kickoff_at=match['kickoff_utc'], match_date=match['kickoff_utc'][:10],
                   home_team=match['home'],away_team=match['away'])
        calendar = dict(observed_at=self.now.isoformat(),fixtures=[dict(home=match['home'],away=match['away'],
                        date=match['kickoff_utc'],home_id='1',away_id='2')])
        roster = {n:dict(name=n,id=i,team_id=i,role_group='keepers',club_observed_at=self.now.isoformat(),
                         club_source_sha256='hash') for n,i in [('Filip Stankovic','1'),('Maduka Okoye','2')]}
        sources=({'raw':self.uk},calendar,roster)
        sides=listed_keeper_sides([row],sources,self.now)
        self.assertEqual(sides,{(row['event_id'],'Filip Stankovic'):'home',(row['event_id'],'Maduka Okoye'):'away'})
        shadow=importlib.import_module('goalkeeper-saves-shadow')
        def candidate(index):
            with patch.object(shadow,'build_features',return_value=(None,['history_lt_6'])):
                return shadow.build_candidates([row],{}, {},index,self.now.isoformat(),listed_sides=sides)[0]
        self.assertEqual(candidate({})['lineup_status'],'predicted_starter')
        key=(row['match_date'],shadow.football_form_team_key(match['home']),shadow.football_form_team_key(match['away']))
        self.assertNotEqual(candidate({key:{'lineup_type':'confirmed'}})['lineup_status'],'predicted_starter')
        match['quotes'].append({**match['quotes'][0],'line':'Other keeper'})
        self.assertEqual(listed_keeper_sides([row],sources,self.now),{})
        roster['Other keeper']={**roster['Maduka Okoye'],'id':'3','name':'Other keeper'}
        self.assertEqual(listed_keeper_sides([row],sources,self.now),{(row['event_id'],'Filip Stankovic'):'home'})
        roster['Filip Stankovic']['club_observed_at']=(self.now-timedelta(days=95)).isoformat()
        self.assertEqual(listed_keeper_sides([row],sources,self.now),{})
