import importlib.util
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("settle_retired_count_models", SCRIPTS / "settle-retired-count-models.py")
R = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = R
spec.loader.exec_module(R)

NOW = datetime(2026, 12, 8, 8, 15, tzinfo=timezone.utc)


def row(days_from_now, result="pending"):
    return {"pick_id": f"p{days_from_now}{result}", "kickoff_utc": (NOW + timedelta(days=days_from_now)).isoformat(), "result": result}


class Retired(unittest.TestCase):
    def test_the_close_out_never_runs_a_step_that_registers_selections(self):
        commands = " ".join(part for step in R.STEPS for part in step)
        for publisher in ("team_xg_context.py", "team-shots-opponent-shadow.py", "publish-football-vnext-shadow.py", "run-football-vnext-shadow.py"):
            self.assertNotIn(publisher, commands)
        self.assertIn("settle-football-research-lanes.py", commands)
        self.assertIn("team-shots-v4-shadow-clv.csv", commands)
        self.assertIn("corners-v3-shadow-clv.csv", commands)

    def test_a_record_is_due_while_a_recent_or_future_selection_is_unsettled(self):
        self.assertTrue(R.still_due([row(-2), row(-40, "won")], NOW))
        self.assertTrue(R.still_due([row(3)], NOW))

    def test_a_record_with_only_settled_or_long_stuck_selections_is_finished(self):
        self.assertFalse(R.still_due([row(-2, "won"), row(-1, "lost"), row(-1, "void"), row(-37)], NOW))
        self.assertFalse(R.still_due([], NOW))

    def test_the_opponent_record_is_followed_and_settled_without_adding_a_row(self):
        ledger = [row(-1), row(-3, "won")]
        calls = []

        def track(rows, odds, config):
            calls.append(len(rows))
            return [dict(item, result="lost") if item["result"] == "pending" else dict(item) for item in rows], 1, {}

        out = R.close_out_opponent(ledger, [], {"allowed_leagues": []}, track=track)
        self.assertEqual(calls, [2])
        self.assertEqual([item["pick_id"] for item in out], [item["pick_id"] for item in ledger])
        self.assertEqual(out[0]["result"], "lost")


if __name__ == "__main__":
    unittest.main()
