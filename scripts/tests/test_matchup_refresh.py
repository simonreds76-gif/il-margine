import sys
import unittest
from copy import deepcopy
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from matchup_refresh import stable_davis_cup_names, validate

class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.data = {'players':[{'id':'a'},{'id':'b'}], 'portraits':{}, 'countries':[],
                     'matches':[{'id':'m','date':'2026-09-20','p1':0,'p2':1,'o1':2,'o2':2,
                                 'stats1':{'aces':[3,60]},'stats2':None}]}
    def test_extra_results_are_retained_and_priced_without_rewriting_outcomes(self):
        old=deepcopy(self.data)
        old['results']=[dict(id='old',date='2016-01-01',p1=0,p2=1,winner=0,o1=None,o2=None,score='6-4 6-4',event='Test',surface='clay',competition='Challenger')]
        new=deepcopy(old);new['results'][0].update(o1=2,o2=2)
        self.assertTrue(validate(old,new))
        new['results'][0]['winner']=1
        with self.assertRaises(ValueError):validate(old,new)
        new=deepcopy(old);new['results']=[]
        with self.assertRaises(ValueError):validate(old,new)

    def test_date_only_does_not_deploy(self):
        new=deepcopy(self.data);new['asOf']='2026-09-27'
        self.assertFalse(validate(self.data,new))

    def test_team_tally_updates_keep_published_singles_intact(self):
        base = 'Davis Cup, World Group, QF, GBR-GER'
        row = dict(id='oc-27851-14177-22326-13', date='2026-11-26', p1=0, p2=1,
                   winner=0, score='6-3 3-6 6-2', event=base, surface='indoor-hard',
                   competition='Team competition', o1=1.9, o2=2.0)
        for old_name in (base, base + ' 1-0'):
            old = dict(self.data, results=[dict(row, event=old_name)])
            new = deepcopy(old)
            new['results'][0]['event'] = base + ' 2-1'
            self.assertEqual(stable_davis_cup_names(old['results'], new['results']), 1)
            self.assertEqual(old['results'], new['results'])
            self.assertFalse(validate(old, new))
            for field, value in [('event', base.replace('GER', 'ESP') + ' 2-1'),
                                 ('event', base.replace('QF', 'SF') + ' 2-1'),
                                 ('score', '6-3 6-2'), ('winner', 1), ('o1', 1.7)]:
                different = deepcopy(new)
                different['results'][0].update(event=base + ' 2-1')
                different['results'][0][field] = value
                stable_davis_cup_names(old['results'], different['results'])
                with self.assertRaises(ValueError):
                    validate(old, different)
        rows = [dict(row, event=base + ' 2-1'), dict(row, event='Rome 2-1')]
        self.assertEqual(stable_davis_cup_names([], rows), 1)
        self.assertEqual([r['event'] for r in rows], [base, 'Rome 2-1'])
    def test_tiebreak_enrichment_in_priced_and_extra_history(self):
        for lane in ['matches', 'results']:
            old = deepcopy(self.data)
            old[lane] = [dict(id='score',date='2026-09-20',p1=0,p2=1,winner=0,
                o1=2,o2=2,score='6-7 6-1 6-3',event='Test',surface='clay',competition='ATP')]
            new = deepcopy(old)
            new[lane][0]['score'] = '6-7(6) 6-1 6-3'
            self.assertTrue(validate(old,new))
            for score in ['7-6 6-1 6-3', '6-7 6-2 6-3', '6-7 6-1 6-3 RET']:
                new[lane][0]['score'] = score
                with self.assertRaises(ValueError): validate(old,new)
    def test_missing_statistics_can_be_filled(self):
        new=deepcopy(self.data);new['matches'][0]['stats2']={'aces':[4,70]}
        self.assertTrue(validate(self.data,new))
    def test_edits_or_loss_of_existing_statistics_fail(self):
        for value in [None,{'aces':[4,60]}]:
            new=deepcopy(self.data);new['matches'][0]['stats1']=value
            with self.assertRaises(ValueError):validate(self.data,new)
    def test_missing_match_or_repriced_result_fails(self):
        new=deepcopy(self.data);new['matches']=[]
        with self.assertRaises(ValueError):validate(self.data,new)
        new=deepcopy(self.data);new['matches'][0]['o1']=3
        with self.assertRaises(ValueError):validate(self.data,new)
    def test_player_reindexing_keeps_identity(self):
        new=deepcopy(self.data);new['players'].reverse();new['matches'][0].update(p1=1,p2=0)
        self.assertTrue(validate(self.data,new)) # manifest changed, outcomes did not

if __name__=='__main__':unittest.main()
