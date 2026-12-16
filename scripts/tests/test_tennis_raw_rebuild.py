import copy
import csv
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
import numpy as np
if Path(__file__).parent.name=='tests':sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import tennis_raw_rebuild as model


def match(key, day, winner='a', loser='b', available=None):
    return dict(key=key, date=day, available=available or day+timedelta(days=1),
                w=winner, l=loser, wn=winner, ln=loser, surface='Hard', lane='ATP',
                tour='Example', round='F', bo5=False, ws=[60,36,26,12,5,2],
                ls=[60,36,22,10,3,3], wr=10, lr=30, minutes=90, source='test')


class CausalFeatures(unittest.TestCase):
    def test_missing_source_match_numbers_still_produce_unique_fixture_keys(self):
        a=match('tml:event:',date(2025,1,1));a['source']='TML'
        b=dict(a,w='c',l='d');c=dict(a,round='SF')
        self.assertEqual(len({model.fixture_key(x) for x in [a,b,c]}),3)

    def test_fresh_tml_merges_once_and_excludes_doubles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tml=root/'tml';current=root/'current';prices=root/'prices'
            def write(path,rows,fields=None):
                path.parent.mkdir(parents=True,exist_ok=True)
                with path.open('w',newline='',encoding='utf8') as f:
                    writer=csv.DictWriter(f,fieldnames=fields or list(rows[0]));writer.writeheader();writer.writerows(rows)
            row=dict(tourney_date='20260101',tourney_id='t',match_num='1',tourney_level='250',
                     score='6-4 6-4',round='F',surface='Hard',tourney_name='Example',best_of='3',
                     winner_name='Adam One',loser_name='Ben Two',winner_id='BAD',loser_id='BAD',
                     winner_ioc='GBR',loser_ioc='GBR',winner_age='26',loser_age='26',winner_rank='10',loser_rank='20')
            write(current/'2026.csv',[row])
            roster=[dict(id='1',name='Adam One',country='GBR',birthdate='2000-01-01'),
                    dict(id='2',name='Ben Two',country='GBR',birthdate='2000-01-01'),
                    dict(id='3',name='Adam One/Ben Two',country='GBR',birthdate='')]
            oc=root/'data/oncourt';write(oc/'players_atp.csv',roster)
            write(oc/'tours_atp.csv',[dict(id='t',name='Example',rank='2',court_id='1')])
            write(oc/'courts.csv',[dict(id='1',name='Hard')])
            game=dict(winner_id='1',loser_id='2',tour_id='t',round_id='12',result='6-4 6-4',date='2026-01-04')
            write(oc/'games_atp.csv',[game,dict(game,winner_id='3',round_id='13')])
            write(oc/'stat_atp.csv',[],['winner_id','loser_id','tour_id','round_id'])
            for lane in ['atp','challenger']:write(prices/f'ml-real-scored-{lane}.csv',[],['publication_timing_quality'])
            matches,_,audit,_=model.load_matches(root,tml,prices,current)
            self.assertEqual(len(matches),1)
            self.assertEqual(audit['tml_2026_oncourt_overlap'],1)
            self.assertEqual(audit['oncourt_non_singles_or_missing_player'],1)
            self.assertEqual(matches[0]['date'],date(2026,1,4))
            self.assertEqual(matches[0]['wr'],10)
            # Contradictory overlapping scores quarantine the match, not duplicate it.
            write(oc/'games_atp.csv',[dict(game,result='6-0 6-0')])
            self.assertEqual(len(model.load_matches(root,tml,prices,current)[0]),0)

    def test_name_extension_needs_country_age_and_unique_match(self):
        profiles={'munar':dict(name='jaume munar',tokens={'jaume','munar'},country='ESP',years={1997})}
        player=dict(name='Jaume Antoni Munar Clar',country='ESP',birthdate='1997-05-05')
        self.assertEqual(model.match_player(player,profiles),'munar')
        self.assertIsNone(model.match_player(dict(player,birthdate='1980-01-01'),profiles))
        self.assertIsNone(model.match_player(dict(player,country='ARG'),profiles))
        profiles['other']=profiles['munar'].copy()
        self.assertIsNone(model.match_player(player,profiles))

    def test_canonical_identity_does_not_depend_on_unreliable_numeric_ids(self):
        self.assertEqual(model.person_key('Sebastián Báez','ARG'),model.person_key('Sebastian Baez','ARG'))
        self.assertNotEqual(model.person_key('Alex Barrena','ARG'),model.person_key('Alex Barrena','ESP'))

    def test_current_outcome_does_not_change_current_forecast(self):
        rows=[match('warmup',date(2024,1,1)),match('target',date(2024,1,10))]
        first=model.build_features(copy.deepcopy(rows))[-1]
        rows[-1]['w'],rows[-1]['l']='b','a'
        second=model.build_features(copy.deepcopy(rows))[-1]
        np.testing.assert_allclose(first['x'],second['x'])
        self.assertNotEqual(first['y'],second['y'])

    def test_future_outcome_and_stats_do_not_change_past_features(self):
        rows=[match('a',date(2024,1,1)),match('b',date(2024,1,10)),match('c',date(2024,2,1))]
        first=model.build_features(copy.deepcopy(rows))
        rows[-1].update(w='b',l='a',ws=[500,300,290,180,80,1])
        second=model.build_features(copy.deepcopy(rows))
        np.testing.assert_array_equal([r['x'] for r in first[:2]],[r['x'] for r in second[:2]])

    def test_event_results_embargoed_and_available_day_excluded(self):
        rows=[match('a',date(2024,1,1),available=date(2024,1,16)),
              match('b',date(2024,1,8)),match('c',date(2024,1,9)),match('d',date(2024,1,17))]
        result=model.build_features(rows)
        self.assertEqual(result[1]['x'][0],0)
        self.assertEqual(result[2]['x'][0],0)
        self.assertGreater(result[3]['x'][0],0)
        for r in result:self.assertLess(r['last_input_available'],r['asof'].isoformat())

    def test_entry_date_precedes_fixture_date(self):
        rows=[match('a',date(2024,1,10)),match('b',date(2024,1,15))]
        rows[-1]['asof']=date(2024,1,9)
        result=model.build_features(rows)
        self.assertEqual(result[0]['key'],'b')
        self.assertEqual(result[0]['x'][0],0)

    def test_winner_odds_swap_and_settlement(self):
        row=match('a',date(2024,1,1),winner='z',loser='a')
        row.update(odds_wl=[3.,1.5],close_wl=[2.8,1.6],clv_eligible=True)
        feature=model.build_features([row])[0]
        self.assertEqual(feature['odds'],[1.5,3.])
        metrics,picks=model.evaluate([feature],np.array([.6]))
        self.assertEqual(metrics['wins'],1)
        self.assertEqual(metrics['pnl'],2.)
        self.assertEqual(picks[0]['side'],1)

    def test_fit_is_player_order_symmetric(self):
        rows=[{'x':[1.,.2],'y':1},{'x':[-.3,1.],'y':0},{'x':[.5,-1.],'y':0}]
        fitted=model.train_model(rows,[0,1])
        reverse=[dict(r,x=[-v for v in r['x']]) for r in rows]
        np.testing.assert_allclose(model.predict(fitted,rows)+model.predict(fitted,reverse),1)

    def test_bad_stats_and_stale_rank(self):
        self.assertIsNone(model.rowstats({'w_svpt':'20','w_1stIn':'30','w_1stWon':'20','w_2ndWon':'2','w_ace':'2','w_df':'2'},'w'))
        rows=[match('a',date(2024,1,1)),match('b',date(2024,5,1))]
        self.assertEqual(model.build_features(rows)[-1]['x'][2],0)


if __name__=='__main__':unittest.main()
