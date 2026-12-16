import csv
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tennis_provisional_performance import provisional_summary

class ProvisionalEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);(self.root/'data/backtest').mkdir(parents=True)
        self.now=datetime(2026,10,1,tzinfo=timezone.utc)
    def row(self,**kw):
        return dict(dict(date='2026-09-28',match_date='2026-09-29',player1='One',player2='Two',selected_side='P1',side='P1',tour_id='1',selected_odds='2.5',side_flip='1',surface='Hard',model_market_gap_pp='8',policy_profiles='strict',data_coverage_tag='HIGH',settlement_status='settled',settlement_version='2',bet_outcome='WIN',captured_at='2026-09-28T08:00:00Z'),**kw)
    def save(self,rows,name='tennis-model-market-gap-archive.csv'):
        with (self.root/'data/backtest'/name).open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=sorted(set().union(*(r.keys() for r in rows))));w.writeheader();w.writerows(rows)
    def test_first_quote_retained_and_rescheduling_deduplicated(self):
        a=self.row();b={**a,'date':'2026-09-29','captured_at':'2026-09-29T08:00:00Z','selected_odds':'4'}
        self.save([b,a]);r=provisional_summary(self.root,self.now)['provisional_hard']
        self.assertEqual((r['settled'],r['pnl_units'],r['roi_pct']),(1,.75,150))
    def test_shared_pick_excluded_but_opposite_side_retained(self):
        a=self.row();self.save([a,{**a,'selected_side':'P2','side':'P2','bet_outcome':'LOSS'}]);self.save([a],'strict-signals-archive.csv')
        r=provisional_summary(self.root,self.now)['provisional_hard']
        self.assertEqual((r['settled'],r['losses'],r['overlap_excluded']),(1,1,1))
    def test_void_unverified_and_post_result_capture_do_not_inflate_roi(self):
        base=self.row();rows=[base,{**base,'player1':'Three','bet_outcome':'VOID'},
            {**base,'player1':'Four','settlement_version':'1'},
            {**base,'player1':'Five','captured_at':'2026-09-30T08:00:00Z'}]
        self.save(rows);r=provisional_summary(self.root,self.now)['provisional_hard']
        self.assertEqual((r['settled'],r['void'],r['overdue'],r['excluded']),(1,1,1,1))
    def test_expansion_separate_and_today_is_pending(self):
        a=self.row();a.update(side_flip='0',replacement_cohorts='strict_gap_10_20_same_side',replacement_forward_eligible='1',settlement_status='pending',date='2026-10-01',match_date='',bet_outcome='')
        self.save([a]);r=provisional_summary(self.root,self.now)
        self.assertEqual(r['provisional_hard']['settled'],0)
        self.assertEqual(r['provisional_expansion']['recent_pending'],1)
        self.assertIsNone(r['provisional_expansion']['roi_pct'])

if __name__=='__main__':unittest.main()
