"""Exercise the GitHub Actions capture step with simulated provider failures."""

import os
from pathlib import Path
import subprocess
from textwrap import dedent
import unittest


WORKFLOW = (
    Path(__file__).resolve().parents[2]
    / ".github/workflows/football-counts-vnext-shadow.yml"
)


class CapturePairedMarketsTest(unittest.TestCase):
    def run_capture_step(self, *, daily=False, team_error="", keeper_error=""):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        step = workflow.split("      - name: Capture paired market prices\n", 1)[1]
        step = step.split("\n      - name:", 1)[0]
        capture = dedent(step.split("        run: |\n", 1)[1])
        stub = """
python() {
  if [[ "$1" == "$PROVIDER_ALLOWANCE_RUN" ]]; then
    shift
  fi
  printf 'ran %s\\n' "$*"
  case "$1" in
    scripts/team-shots-scrape-odds.py)
      if [[ -n "$TEAM_ERROR" ]]; then
        echo "HTTP $TEAM_ERROR"
        return 1
      fi
      ;;
    scripts/goalkeeper-saves-capture.py)
      if [[ -n "$KEEPER_ERROR" ]]; then
        echo "HTTP $KEEPER_ERROR"
        return 1
      fi
      ;;
  esac
}
"""
        return subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", stub + capture],
            env={
                **os.environ,
                "DAILY": str(daily).lower(),
                "ODDS_API_KEY": "test-key",
                "PROVIDER_ALLOWANCE_RUN": "meter.py",
                "TEAM_ERROR": team_error,
                "KEEPER_ERROR": keeper_error,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_workflow_can_continue(self, result, mode):
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn(
            f"ran scripts/goalkeeper-saves-capture.py --bookmakers Bet365,Kambi "
            f"--days-ahead 2 --max-events 30 --kickoff-within-minutes 1440 --capture-mode {mode}",
            output,
        )
        self.assertIn("ran scripts/goalkeeper-saves-shadow.py", output)
        self.assertIn("ran scripts/pinnacle-scrape-corners.py", output)

    def test_team_shots_rate_limit_still_runs_goalkeeper_capture_and_shadow(self):
        result = self.run_capture_step(team_error="429")
        self.assert_workflow_can_continue(result, "close")
        self.assertIn("::warning::Team Shots price capture failed", result.stdout)
        self.assertIn("GK Saves v1 capture completed", result.stdout)

    def test_other_provider_error_still_runs_daily_keeper_capture(self):
        result = self.run_capture_step(daily=True, team_error="502")
        self.assert_workflow_can_continue(result, "publication")
        self.assertIn("::warning::Team Shots price capture failed", result.stdout)
        self.assertIn("ran scripts/football-count-market-coverage.py", result.stdout)

    def test_exhausted_allowance_still_attempts_keepers_and_runs_shadow(self):
        result = self.run_capture_step(team_error="429", keeper_error="429")
        self.assert_workflow_can_continue(result, "close")
        self.assertIn("::warning::GK Saves v1 capture failed", result.stdout)

    def test_successful_capture_still_archives_team_shots(self):
        result = self.run_capture_step()
        self.assert_workflow_can_continue(result, "close")
        self.assertIn("ran scripts/team-shots-odds-archive.py", result.stdout)
        self.assertNotIn("::warning::", result.stdout)


if __name__ == "__main__":
    unittest.main()
