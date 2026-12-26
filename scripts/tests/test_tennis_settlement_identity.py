import importlib.util
import sys
import unittest
from datetime import date
from pathlib import Path

SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))
spec=importlib.util.spec_from_file_location('identity_settler', SCRIPTS/'settle-strict-signals.py')
m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)

class SettlementIdentityTests(unittest.TestCase):
    def game(self,day,tour='10',score='6-4 6-4'):
        return dict(winner_id=1,loser_id=2,date=date(2026,7,day),tour_id=tour,round_id='4',result=score)

    def choose(self,games,**kw):
        return m.choose_match_for_signal(date(2026,7,27),{1},{2},games,as_of=date(2026,8,1),**kw)

    def test_older_meeting_cannot_settle_later_signal(self):
        self.assertEqual(self.choose([self.game(21)])[0],'no_match')

    def test_rescheduled_match_is_valid(self):
        self.assertEqual(self.choose([self.game(28)],tour_id='10')[0],'ok')

    def test_wrong_tournament_rejected(self):
        self.assertEqual(self.choose([self.game(27,'11')],tour_id='10')[0],'no_match')

    def test_ambiguous_meetings_not_nearest_guess(self):
        self.assertEqual(self.choose([self.game(27),self.game(27,'11')])[0],'ambiguous')

    def test_future_result_not_used(self):
        result=m.choose_match_for_signal(date(2026,7,27),{1},{2},[self.game(28)],as_of=date(2026,7,27))
        self.assertEqual(result[0],'no_match')

    def test_duplicate_export_not_ambiguous(self):
        self.assertEqual(self.choose([self.game(27),self.game(27)])[0],'ok')

    def test_retirement_ml_one_set_rule(self):
        self.assertTrue(m.incomplete_void_reason('3-2 RET',False))
        self.assertFalse(m.incomplete_void_reason('6-4 0-1 RET',False))
        self.assertFalse(m.incomplete_void_reason('6-7(4) 1-0 RET',False))
        self.assertTrue(m.incomplete_void_reason('5-5 RET',False))

    def test_retirement_handicap_and_walkover_void(self):
        self.assertTrue(m.incomplete_void_reason('6-4 2-0 RET',True))
        self.assertTrue(m.incomplete_void_reason('W/O',False))

    def test_resettle_clears_old_outcome_not_quote(self):
        row={'bet_outcome':'WIN','winner_id':'1','match_date':'2026-07-21','pin_odds1':'2.4','player1_id':'1'}
        m.clear_settlement(row)
        self.assertEqual(row['bet_outcome'],'')
        self.assertEqual(row['match_date'],'')
        self.assertEqual(row['pin_odds1'],'2.4')
        self.assertEqual(row['player1_id'],'1')

    def test_dedupe_keeps_side_and_first_price(self):
        rows=[{'date':'2026-07-27','player1':'A','player2':'B','side':'P1','pin_odds1':'2.4'},
              {'date':'2026-07-27','player1':'A','player2':'B','side':'P1','pin_odds1':'2.8'},
              {'date':'2026-07-27','player1':'A','player2':'B','side':'P2','pin_odds1':'2.8'}]
        actual,removed=m.dedupe_rows_by_lane(rows)
        self.assertEqual(len(actual),2)
        self.assertEqual(actual[0]['pin_odds1'],'2.4')
        self.assertEqual(removed,1)

if __name__=='__main__':unittest.main()
