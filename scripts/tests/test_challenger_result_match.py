from datetime import date
from pathlib import Path
import sys, unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from challenger_result_match import recover,score_agrees,edition_links
from build_challenger_returns import score, normal, checked_recovery


class ResultMatchingTests(unittest.TestCase):
    def test_can_finish_from_the_recorded_point_in_either_orientation(self):
        for text in ('6-4 5-2','4-6 2-5','6-4','', '6-4 6-2'):
            self.assertTrue(score_agrees(text,((6,4),(6,2))),text)
        for text in ('6-4 6-4','6-4 3-3','ret.','W/O','6-2 5-4','6-4 5-2 RET'):
            self.assertFalse(score_agrees(text,((6,4),(6,2))),text)
        self.assertFalse(score_agrees('6-3',((7,5),(6,0))))
        self.assertTrue(score_agrees('6-3 7-6(4',((6,3),(7,6))))

    def test_recovery_requires_a_unique_edition_and_fixture_within_four_days(self):
        v=dict(tournoi_id='X',score='6-4 4-3')
        found=[({'date':'2026-01-08'},{'id':'A'},((6,4),(6,4)))]
        day=date(2026,1,4)
        self.assertTrue(recover(v,found,day,{'X':'A'}))
        self.assertFalse(recover(v,found,day,{}))
        self.assertFalse(recover(v,found,day,{'X':'B'}))
        self.assertFalse(recover(v,found+found,day,{'X':'A'}))
        self.assertFalse(recover(v,found,date(2026,1,3),{'X':'A'}))

    def test_partial_score_cannot_self_verify_an_edition(self):
        raw={'tournoi_id':'X','tournoi':'test','tour':'4','joueur1_id':'1','joueur2_id':'2',
             'joueur1':'one','joueur2':'two','vainqueur_id':'1','date':'2026-01-06','score':'6-4 3-0'}
        lookup={('test','4','one','two'):[({'date':'2026-01-06'},{'id':'T'},((6,4),(6,0)))]}
        self.assertEqual(edition_links([raw],lookup,normal,score),{})
        self.assertEqual(edition_links([{**raw,'score':'4-6 0-6'}],lookup,normal,score),{'X':'T'})
        self.assertEqual(edition_links([{**raw,'score':'6-4 6-0','vainqueur_id':'2'}],lookup,normal,score),{})

    def test_reviewed_prices_cannot_be_substituted(self):
        with patch.object(Path,'read_bytes',return_value=b'{"ids":["ch-checked"],"sha256":"wrong"}'):
            with self.assertRaisesRegex(ValueError,'incomplete'):checked_recovery({})
            with self.assertRaisesRegex(ValueError,'changed'):checked_recovery({'ch-checked':['different odds']})
