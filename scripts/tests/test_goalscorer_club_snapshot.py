import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"scripts"))
from run_scorer_club_snapshot import offer_prices

NOW = datetime(2026, 12, 10, 22, 0, tzinfo=timezone.utc)


class ScorerClubSnapshot(unittest.TestCase):
    def test_receipt_counts_scoped_names_and_lists_unresolved_names(self):
        scorer = Mock()
        identity = object()
        scorer.load_run_map.return_value = (identity, None)
        matcher = scorer.ClubComparison.return_value
        matcher.names = {("epl","Fulham"):"C1", ("epl","Brentford"):"C2", ("ligue-1","Le Havre AC"):None}
        matcher.counts = {"confirmed": 4, "legacy_fallback": 2}
        scorer.add_prices.return_value = {"fixtures_matched": 1, "prices": 2}
        paths = [Path(name) for name in ("prices.json","golden","map.json.gz")]
        receipt = offer_prices(scorer, *paths, NOW)
        scorer.ClubComparison.assert_called_once_with(identity)
        scorer.add_prices.assert_called_once_with(paths[0], root=paths[1], now=NOW, club_matcher=matcher)
        self.assertEqual(receipt["club_names"],
                         {"matched":2,"attempted":3,"legacy_fallback":["Le Havre AC"]})
        self.assertEqual(receipt["club_comparisons"],{"confirmed":4,"legacy_fallback":2})

    def test_missing_snapshot_uses_the_legacy_run_with_a_warning(self):
        scorer = Mock()
        scorer.load_run_map.return_value = (None, "missing")
        scorer.add_prices.return_value = {"fixtures_matched": 1}
        with patch("builtins.print") as log:
            receipt = offer_prices(scorer, Path("prices"), Path("golden"), Path("missing"), NOW)
        scorer.add_prices.assert_called_once_with(Path("prices"), root=Path("golden"), now=NOW, club_matcher=None)
        self.assertEqual(receipt, {"fixtures_matched": 1, "club_matcher": "legacy"})
        self.assertIn("snapshot missing", log.call_args.args[0])

    def test_both_scorer_jobs_prepare_the_private_map_before_the_runner(self):
        for workflow in ("goalscorer-hot-live.yml","goalscorer-expected-refresh.yml"):
            with self.subTest(workflow=workflow):
                content = (ROOT/".github/workflows"/workflow).read_text(encoding="utf-8")
                self.assertIn("/scripts/run_scorer_club_snapshot.py",content)
                block=content.split("path: .bet365-scorers",1)[1].split("      - name:",1)[0]
                for file in ("/identity/clubs.json","/identity/leagues.json","/identity/review-report.json",
                             "/registry/state.json","/prices/oddsdirect-bet365/state/scorers.json"):
                    self.assertIn(file,block)
                self.assertLess(content.index("--clubs-only"),content.index("rm -rf .bet365-scorers"))
                self.assertGreater(content.index("python .football-feed/scripts/run_scorer_club_snapshot.py"),
                                   content.index("rm -rf .bet365-scorers"))
