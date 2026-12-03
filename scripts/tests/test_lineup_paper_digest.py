from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from lineup_paper_digest import MARKETS, weekly_text


class WeeklyComparison(unittest.TestCase):
    def test_undefined_is_distinct_from_break_even(self):
        arm=dict(brier=.2,roi=0,settled_units=2)
        row=dict(paired_contracts=3,scored_matches=2,base=arm,candidate=dict(arm,roi=None,settled_units=0))
        metrics={key+"_first":row for key,_ in MARKETS}
        raw=dict(at="2026-12-03T12:00:00Z",metrics=metrics,
                 periods=dict(last_week=dict(start="2026-11-26",end_exclusive="2026-12-03",metrics=metrics)))
        result=weekly_text(raw,datetime(2026,12,5,tzinfo=timezone.utc))
        self.assertIn("stale snapshot",result)
        self.assertIn("ROI +0.0% → pending (2/0 settled)",result)
        self.assertIn("26 Nov–02 Dec",result)
        self.assertIn("/admin/models#family-lineup-paper",result)
        self.assertEqual(result.count("Football lineup paper comparison"),1)
        row.update(scored_matches=0,base=dict(arm,settled_units=0))
        self.assertIn("awaiting results · 3 paired lines to date",weekly_text(raw,datetime(2026,12,3,15,tzinfo=timezone.utc)))
