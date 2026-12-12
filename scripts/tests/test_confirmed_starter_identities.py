"""Reproduce the confirmed-XI aliases observed on 12 December."""
import gzip
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fair_odds_board as board


class ConfirmedStarterIdentities(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "data/goalscorer"
        self.data.mkdir(parents=True)
        self.samples = json.loads((Path(__file__).parent / "fixtures/confirmed-xi-identities-20261212.json")
                                  .read_text(encoding="utf-8"))["fixtures"]
        clubs = {"IMC-00001": "Liverpool", "IMC-00199": "Ipswich Town"}
        players = {}
        for player, name, club in (
            ("IMP-000283", "Alisson", "IMC-00001"),
            ("IMP-000284", "Joe Gomez", "IMC-00001"),
            ("IMP-000369", "Florentino Luís", "IMC-00199"),
            ("IMP-005413", "Abdul Fatawu Issahaku", "IMC-00199"),
            ("IMP-999999", "Virgil van Dijk", "IMC-00001"),
        ):
            players[player] = dict(name=name, status="confirmed",
                                   clubs=[dict(club=club, status="confirmed", **{"from": "2026-11-21"})])
        players["IMP-000284"]["spellings"] = [
            dict(text="Joseph Gomez", status="probable", source="pitchapi", club="IMC-00001")]
        players["IMP-000284"]["ids"] = {"pitchapi": {"value": "p_207PS8", "status": "probable"}}
        identity_path = self.root / "data/identity/map.json.gz"
        identity_path.parent.mkdir()
        with gzip.open(identity_path, "wt", encoding="utf-8") as out:
            json.dump(dict(version=1, players=players, leagues={},
                           clubs={k: dict(name=v, status="confirmed") for k, v in clubs.items()}), out)

    def build(self):
        # The confirmed private read supplied the alias pairs. Reuse the
        # already-matching PitchAPI names for the other starters in this replay.
        feed = []
        for row in self.samples:
            pitch = row["pitch"]
            entry = {key: pitch[key] for key in ("league", "home_team", "away_team", "time_utc")}
            for side in ("home", "away"):
                aliases = row["verified_feed_short_names"] if side == "home" else {}
                names = [aliases.get(player["name"], player["name"]) for player in pitch[side]["starters"]]
                entry[side] = dict(confirmed=True, type="confirmed", starters=[dict(name=n) for n in names])
            feed.append(entry)
        self.write_files(feed)
        return self.render()

    def write_files(self, feed):
        for filename, items in {
            "epl-confirmed-lineups.json": [f["board"] for f in self.samples],
            "pitchapi-upcoming-lineups.json": [f["pitch"] for f in self.samples],
            "feed-event-lineups.json": feed,
        }.items():
            (self.data / filename).write_text(json.dumps({"fixtures": items}), encoding="utf-8")

    def render(self):
        logs = io.StringIO()
        with redirect_stdout(logs):
            payload = board.build_board(self.root, datetime(2026, 12, 12, 14, 51, tzinfo=timezone.utc))
        verdicts = {f["teams"][0]["name"]: f["lineupStatus"] for f in payload["fixtures"]}
        return verdicts, logs.getvalue()

    def test_short_names_and_mapped_aliases_confirm_both_fixtures(self):
        verdicts, logs = self.build()
        self.assertEqual(verdicts, {"Ipswich Town": "confirmed", "Liverpool": "confirmed"})
        self.assertNotIn("Confirmed XI disagreement for", logs)

    def test_a_different_mapped_starter_still_counts_as_one_disagreement(self):
        self.build()
        path = self.data / "pitchapi-upcoming-lineups.json"
        pitch = json.loads(path.read_text(encoding="utf-8"))
        liverpool = next(f for f in pitch["fixtures"] if f["home_team"] == "Liverpool")
        next(p for p in liverpool["home"]["starters"] if p["name"] == "Joseph Gomez").update(
            id="unknown", name="Virgil van Dijk")
        path.write_text(json.dumps(pitch), encoding="utf-8")
        verdicts, logs = self.render()
        self.assertEqual(verdicts["Liverpool"], "expected")
        self.assertEqual(logs.count("differ by 1 starters"), 2)


if __name__ == "__main__":
    unittest.main()
