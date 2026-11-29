import copy
import importlib
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from keeper_display import card_markets, add_display_markets
from goalkeeper_alert_prices import listed_keeper_sides
from goalkeeper_quote_integrity import current_quote_issue


class VisibleLadders(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,11,29,0,0,tzinfo=timezone.utc)
        self.target={'id':'71945442','home':'Udinese Calcio','away':'ACF Fiorentina',
                     'date':'2026-11-29T11:30:00Z'}
        self.card={'at':self.now.isoformat(),'fixture':'203560064','market':'Goalkeeper Saves',
                   'url':'https://www.bet365.com/#/AC/B1/C1/D8/E203560064/F3/I17/',
                     'title':'Udinese V Fiorentina','when':'29 Nov 11:30','teams':[
                    ['Udinese','Maduka Okoye',[['2+','1/8'],['3+','4/9'],['4+','11/10'],['5+','5/2']]],
                    ['Fiorentina','David De Gea',[['3+','1/2'],['4+','5/4']]]]}

    def test_original_display_to_scorer(self):
        cap=importlib.import_module('goalkeeper-saves-capture')
        market=card_markets(self.card,self.target,'203560064',self.now)
        rows=cap.extract_rows([{**self.target,'bookmakers':{'Bet365':[market]}}],{},
                              bookmaker_name='Bet365',captured_at=self.now.isoformat(),capture_mode='publication')
        self.assertEqual(len(rows),6)
        three,four=rows[1:3]
        self.assertEqual((three['line'],three['odds_decimal']),('2.5','1.4444'))
        self.assertEqual((four['line'],four['odds_decimal']),('3.5','2.1000'))
        self.assertFalse(current_quote_issue(three))
        for edit in ({'line':'3.5'},{'odds_decimal':'2.1000'},{'player':'David De Gea'},
                     {'event_id':'1'},{'kickoff_at':self.now.isoformat()},{'away_team':'Monza'},
                     {'captured_at':(self.now+timedelta(seconds=1)).isoformat()}):
            self.assertTrue(current_quote_issue({**three,**edit}))
        self.assertEqual(listed_keeper_sides(rows,({},{},{}),self.now)[('71945442','Maduka Okoye')],'home')

    def test_swapped_team_wrong_time_duplicates_and_stale(self):
        for edit in ({'teams':self.card['teams'][::-1]},{'title':'Roma V Monza'},{'when':'29 Nov 14:30'},
                     {'at':(self.now-timedelta(minutes=11)).isoformat()},{'market':'Tackles'}):
            with self.assertRaises(ValueError):
                card_markets({**self.card,**edit},self.target,'203560064',self.now)
        for cell in (['4+','5/4'],['6+','1/9'],['6+','8/1','9/1'],['6+','Suspended']):
            card=copy.deepcopy(self.card)
            card['teams'][0][2].append(cell)
            with self.assertRaises(ValueError):
                card_markets(card,self.target,'203560064',self.now)

    def test_two_market_tabs_cannot_be_substituted_in_alerts(self):
        from goalkeeper_alert_prices import format_prices, paired_prices
        market = card_markets(self.card, self.target, '203560064', self.now)
        for url in ('', self.card['url'].replace('/I17/', '/I99/')):
            with self.assertRaisesRegex(ValueError, 'unverified_player_stats_tab'):
                card_markets({**self.card, 'url':url}, self.target, '203560064', self.now)
        cap = importlib.import_module('goalkeeper-saves-capture')
        rows = cap.extract_rows([{**self.target, 'bookmakers':{'Bet365':[market]}}], {},
                                bookmaker_name='Bet365', captured_at=self.now.isoformat(), capture_mode='publication')
        offer = next(r for r in rows if r['player'] == 'David De Gea' and float(r['line']) == 3.5)
        offer = {**offer, 'goalkeeper':offer['player'], 'venue':'away'}
        other = {**offer, 'bookmaker':'Grosvenor', 'odds_decimal':'2.00', 'venue':'away',
                 'identity_basis':'bookmaker_team_side', 'contract_scope':'team_goalkeeper_away'}
        row = {**offer, 'goalkeeper':'David De Gea', 'venue':'away', 'fair_odds':'2.267'}
        fixture = {**self.target, 'home_id':'101', 'away_id':'102'}
        sources = ({}, {'observed_at':self.now.isoformat(), 'fixtures':[fixture]}, {})
        pair = paired_prices(row, [offer, other], self.now, sources)
        for rich in (True, False):
            message = format_prices({**row, 'display_prices':pair}, rich=rich)
            self.assertIn('Bet365 (Player Stats → Goalkeeper Saves) · David De Gea · 4+', message)
            self.assertIn('00:00:00 UTC', message)
        proof = json.loads(offer['quote_verification'])
        del proof['market_view']
        self.assertEqual(paired_prices(row, [{**offer, 'quote_verification':json.dumps(proof)}, other],
                                       self.now, sources), [])

    def test_named_away_card_is_authoritative(self):
        target={**self.target,'home':'AS Roma','away':'AC Monza','date':'2026-11-29T17:00:00Z'}
        card={**self.card,'title':'Roma V Monza','when':'29 Nov 17:00','teams':[
              ['Roma','Mile Svilar',[['3+','5/4'],['4+','10/3']]],
              ['Monza','Demba Thiam',[['3+','1/9'],['4+','1/3'],['5+','8/11']]]]}
        props=card_markets(card,target,'203560064',self.now)['odds']
        self.assertEqual((props[-1]['hdp'],props[-1]['over']),(4.5,1.7273))
        self.assertEqual(json.loads(props[-1]['quote_verification'])['venue'],'away')

    def test_withdrawn_contract_does_not_reserve_fixture_for_other_keeper(self):
        from tempfile import TemporaryDirectory
        alerts=importlib.import_module('goalkeeper-saves-alerts')
        shadow=importlib.import_module('goalkeeper-saves-shadow')
        old=dict(event_id='77',signal_id='77|maduka okoye|2.5|over',bookmaker='Bet365',goalkeeper='Maduka Okoye',
                 line='2.5',side='over',quote_verification='{"verification_kind":"regional_agreement"}')
        new=dict(event_id='77',bookmaker='Grosvenor',goalkeeper='David De Gea',line='3.5',side='over',
                 candidate_status='eligible_shadow',strongest_for_fixture='yes')
        item=dict(signal=old,status='sent',withdrawn_at=self.now.isoformat())
        self.assertFalse(alerts.prior_claim(new,{'old':item}))
        self.assertTrue(alerts.prior_claim(old,{'old':item}))
        self.assertTrue(alerts.prior_claim(new,{'old':{**item,'withdrawn_at':''}}))
        with TemporaryDirectory() as folder:
            path=Path(folder)/'signals.csv'
            shadow.write_csv(path,[old],shadow.SIGNAL_FIELDS)
            self.assertEqual(shadow.append_signals(path,[new],self.now.isoformat())[0],1)
            self.assertEqual(shadow.append_signals(path,[new],self.now.isoformat())[0],0)
