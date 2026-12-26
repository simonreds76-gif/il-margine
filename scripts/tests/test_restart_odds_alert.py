"""No network. When the ops chat hears about Bet365 throw-in, goal kick and free kick odds."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import restart_odds_alert as alert

NOW = datetime(2026, 12, 26, 8, tzinfo=timezone.utc)
PL = "England Premier League"
ALL = ["free_kicks", "goal_kicks", "throw_ins"]


def stamp(at):
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def match(number, kickoff_in, read_before, markets):
    """A match read once, `read_before` hours before a kick-off that is `kickoff_in` hours from now."""
    ko = NOW + timedelta(hours=kickoff_in)
    return {f"{number}@{stamp(ko)}": {stamp(ko - timedelta(hours=read_before)): markets}}


def index(*matches, league=PL):
    out = {}
    for m in matches:
        out.update(m)
    return {league: out}


def listed(number, kickoff_in, league=PL):
    return {str(number): dict(competition=league, kickoff=stamp(NOW + timedelta(hours=kickoff_in)), captures=[])}


class DecideTests(unittest.TestCase):
    def decide(self, seen, fixtures=None, state=None):
        return alert.decide(seen, fixtures or {}, state or {}, NOW)

    def test_silent_while_the_markets_are_saved(self):
        texts, state = self.decide(index(*(match(i, 4, 6, ALL) for i in range(3))))
        self.assertEqual(texts, [])
        self.assertEqual(self.decide(index(*(match(i, 4, 6, ALL) for i in range(3))), state=state)[0], [])

    def test_matches_whose_markets_have_not_opened_yet_are_not_a_gap(self):
        self.assertEqual(self.decide(index(*(match(i, 90, 95, []) for i in range(10))))[0], [])

    def test_one_message_when_three_matches_in_a_row_have_none(self):
        seen = index(match(1, -48, 5, ALL), *(match(i, 4, 6, []) for i in (2, 3, 4)))
        texts, state = self.decide(seen)
        self.assertEqual(len(texts), 1)
        for word in ("throw-in", "goal kick", "free kick", "last 3 Premier League matches"):
            self.assertIn(word, texts[0])
        self.assertEqual(self.decide(seen, state=state)[0], [])

    def test_two_matches_are_not_enough(self):
        self.assertEqual(self.decide(index(match(1, -48, 5, ALL), match(2, 4, 6, []), match(3, 4, 6, [])))[0], [])

    def test_only_the_market_that_went_missing_is_named(self):
        texts, _ = self.decide(index(*(match(i, 4, 6, ["free_kicks", "goal_kicks"]) for i in range(3))))
        self.assertIn("throw-in", texts[0])
        self.assertNotIn("goal kick", texts[0])

    def test_matches_never_read_count_as_gaps_only_on_the_day(self):
        soon = {**listed(1, 5), **listed(2, 5), **listed(3, 6)}
        self.assertEqual(len(self.decide({PL: {}}, soon)[0]), 1)
        self.assertEqual(self.decide({PL: {}}, {**listed(1, 40), **listed(2, 40), **listed(3, 40)})[0], [])

    def test_says_once_when_they_are_back(self):
        _, state = self.decide(index(*(match(i, 4, 6, []) for i in range(3))))
        back = index(*(match(i, 4, 6, []) for i in range(3)), match(9, 5, 3, ALL))
        texts, state = self.decide(back, state=state)
        self.assertEqual(len(texts), 1)
        self.assertIn("back", texts[0])
        self.assertEqual(self.decide(back, state=state)[0], [])

    def test_a_new_league_is_told_once_and_known_leagues_never(self):
        seen = {**index(match(1, 4, 6, ALL)), **index(match(2, 4, 6, ALL), league="England EFL Cup"),
                **index(match(3, 80, 6, ["throw_ins"]), league="UEFA Champions League"),
                **index(match(4, 80, 6, []), league="Italy Serie A")}
        texts, state = self.decide(seen)
        self.assertEqual(len(texts), 1)
        self.assertIn("UEFA Champions League", texts[0])
        self.assertEqual(self.decide(seen, state=state)[0], [])


class RunTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        (self.out / "state").mkdir()
        (self.out / "state/restart-observations.json").write_text(json.dumps(index(*(match(i, 4, 6, []) for i in range(3)))))

    def test_a_message_that_did_not_go_out_is_tried_again(self):
        sent = []
        alert.run(self.out, lambda text: False, NOW)
        alert.run(self.out, lambda text: sent.append(text) or True, NOW)
        alert.run(self.out, lambda text: sent.append(text) or True, NOW)
        self.assertEqual(len(sent), 1)

    def test_nothing_saved_yet_is_quiet(self):
        (self.out / "state/restart-observations.json").unlink()
        alert.run(self.out, lambda text: self.fail(text), NOW)

    def test_the_capture_job_runs_it_before_the_private_copy_is_saved(self):
        text = (Path(__file__).resolve().parents[2] / ".github/workflows/oddsdirect-bet365-capture.yml").read_text("utf-8")
        self.assertIn("scripts/restart_odds_alert.py\n", text.split("- uses: actions/setup-python")[0])
        self.assertLess(text.index("python scripts/oddsdirect_capture.py"), text.index("python scripts/restart_odds_alert.py"))
        self.assertLess(text.index("python scripts/restart_odds_alert.py"), text.index("name: Save the private copy"))
        step = text.split("name: Tell the ops chat")[1].split("- name:")[0]
        self.assertIn("continue-on-error: true", step)      # it must never turn a good capture red


if __name__ == "__main__":
    unittest.main()
