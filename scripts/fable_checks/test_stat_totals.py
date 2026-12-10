import unittest
from fable_dataset import compare_totals
class TeamTotals(unittest.TestCase):
    def test_both_sides_required(self):
        sums={1:(4,2),2:(8,6)}
        self.assertEqual(compare_totals(sums,[(1,4,2)]),"unavailable")
        self.assertEqual(compare_totals(sums,[(1,4,2),(2,8,6)]),"agree")
        self.assertEqual(compare_totals(sums,[(1,4,2),(2,6,6)]),"differ")
