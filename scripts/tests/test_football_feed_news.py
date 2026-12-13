import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from football_feed_news import capture
from penalty_weekly import LEAGUES


CASES = (
    ("la-liga", "Levante", "Alavés", "13:00", (3, 3), "Toni Martínez",
     [(64, 0, "Marc Santos", None), (90, 12, "Mathew Ryan", "Toni Martínez")],
     ["Lucas Boyé", 'Antonio "Toni" Martínez', "Mariano Díaz"]),
    ("la-liga", "Málaga", "Barcelona", "17:30", (0, 6), "Raphinha",
     [(45, 4, "Alfonso Herrero", "Karim Adeyemi")],
     ["Raphinha", "Lamine Yamal", "Anthony Gordon"]),
    ("ligue-1", "Brest", "Troyes", "19:45", (0, 1), "Kandet Diawara",
     [(90, 10, "Bradley Locko", "Antoine Mille")],
     ["Renaud Ripart", "Antoine Mille", "Mouhamed Diop"]),
)


def fixture_and_sources(case, outcome="scored"):
    league, home, away, kick, score, taker, incidents, ranks = case
    utc = f"2026-12-12T{kick}Z"
    status = {"type": {"name": "STATUS_FULL_TIME", "state": "post", "completed": True}}
    sides = [{"homeAway": side, "team": {"id": letter, "displayName": name, "name": name}, "score": str(total)}
             for side, letter, name, total in zip(("home", "away"), ("h", "a"), (home, away), score)]
    comp = {"id": league + kick, "date": utc, "status": status, "competitors": sides}
    event = {"id": comp["id"], "date": utc, "status": status, "competitions": [comp]}
    fixture = {"id": league + kick, "utc_date": utc, "status": "finished", "shotmap_available": False,
               "score": dict(zip(("home", "away"), score)),
               "home_team": {"id": "h", "name": home}, "away_team": {"id": "a", "name": away}}
    rosters = []
    home_players = list(dict.fromkeys("Marc Santos Gavilán" if defender == "Marc Santos" else defender
                                     for _, _, defender, _ in incidents))
    away_players = list(dict.fromkeys([taker, *[winner for _, _, _, winner in incidents if winner]]))
    if away == "Troyes":
        away_players.append("Mouhamed Diop")
    if away == "Alavés":
        away_players.append("Mariano Díaz")
    if away == "Barcelona":
        away_players.append("Anthony Gordon")
    for side, players in zip(sides, (home_players, away_players)):
        pid = side["team"]["id"]
        persons = [*players, *(f"{pid} starter {n}" for n in range(11 - len(players))), "Lucas Boyé" if pid == "a" else "Bench"]
        rosters.append({"homeAway": side["homeAway"], "team": side["team"], "roster": [
            {"athlete": {"id": f"{pid}{i}", "displayName": name}, "starter": i < 11,
             "subbedIn": False, "subbedOut": False} for i, name in enumerate(persons)
        ]})
    shots, commentary = [], []
    events = [{"id": "kick", "type": {"text": "Kickoff"}}]
    for i, (minute, added, defender, winner) in enumerate(incidents, 1):
        display = f"{minute}'" + (f"+{added}'" if added else "")
        award = f"{minute - 1}'" if not added else f"{minute}'+{added - 1}'"
        foul = "after a foul" if winner else "with a handball"
        commentary.append({"time": {"displayValue": award},
                           "text": f"Penalty conceded by {defender} ({home}) {foul} in the penalty area."})
        if winner:
            commentary.append({"time": {"displayValue": award},
                               "text": f"Penalty {away}. {winner} draws a foul in the penalty area."})
        event_type = "Penalty - Scored" if outcome == "scored" else "Penalty - Saved"
        text = f"{taker} takes penalty {i}."
        commentary.append({"time": {"displayValue": display}, "text": text})
        events.append({"id": f"p{i}", "type": {"text": event_type}, "clock": {"displayValue": display}, "text": text,
                       "team": {"id": "a"}, "scoringPlay": outcome == "scored",
                       "participants": [{"athlete": {"id": "a0", "displayName": taker}}]})
        shots.append({"ev": "Goal" if outcome == "scored" else "AttemptSaved", "sit": "Penalty",
                      "p": "a0", "team": "a", "min": minute, "add": added})
    missing_goals = sum(score) - sum(s["ev"] == "Goal" for s in shots)
    events.extend({"id": f"g{i}", "type": {"text": "Goal"}, "scoringPlay": True} for i in range(missing_goals))
    events.append({"id": "end", "type": {"text": "End Regular Time"}})
    summary = {"header": {"id": event["id"], "league": {"slug": LEAGUES[league]}, "competitions": [comp]},
               "keyEvents": events, "rosters": rosters, "commentary": [dict(c, sequence=i) for i, c in enumerate(commentary)],
               "boxscore": {"teams": [{"team": t["team"], "statistics": [{"name": "penaltyKickShots",
                           "displayValue": str(len(shots) if t["homeAway"] == "away" else 0)}]} for t in sides]}}
    saved = {"id": comp["id"], "status": "finished", "time_utc": utc,
             "players": [{"id": "a0", "name": taker, "team": "a"}],
             "home": {"name": home, "id": "h", "score": score[0]}, "away": {"name": away, "id": "a", "score": score[1]},
             "shots": [*shots, *({"ev": "Goal"} for _ in range(missing_goals))]}
    review = {"date": "2026-12-12", "team": away, "opponent": home, "actual_taker": taker} | {
        slot + "_pre_match": player for slot, player in zip(("primary", "secondary", "tertiary"), ranks)}
    return league, fixture, event, summary, saved, review


class NewsSourceTest(unittest.TestCase):
    def run_capture(self, cases=CASES, *, saved=True, archive=None, outcome="scored", corrupt=None):
        # Project only public match facts into the local test, as the source payloads are private.
        from penalty_news_evidence import NewsEvidence

        inputs = [fixture_and_sources(case, outcome) for case in cases]
        if corrupt:
            corrupt(inputs[0])
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        args = SimpleNamespace(output=root/"news.json", checkpoint=root/"checkpoint.json", evidence_dir=root/"evidence",
                               end_date="2026-12-13", days=2, mode="post-match")
        logo_map = {"leagues": {league: {"teams": {name: {"fotmob_team_id": name}
                      for l, fixture, *_ in inputs if l == league
                      for name in (fixture["home_team"]["name"], fixture["away_team"]["name"])}} for league in LEAGUES}}
        legacy = SimpleNamespace(ROOT=root, slug=lambda name: name.lower().replace(" ", "-"),
                                 read=lambda path, fallback: logo_map if path.name == "team-logo-map.json" else
                                 json.loads(path.read_text()) if path.exists() else fallback,
                                 atomic_write=lambda path, value: path.write_text(json.dumps(value)),
                                 public_packet=lambda previous, articles, *_: {"articles": articles})
        feed = Mock(used=0)
        feed.calendar.side_effect = lambda league: ([f for l, f, *_ in inputs if l == league], None)
        feed.store.get.return_value = {}
        feed.clock.return_value = datetime(2026, 12, 13, tzinfo=timezone.utc)

        def report(league, endpoint, params):
            if endpoint == "scoreboard":
                return {"leagues": [{"slug": LEAGUES[league]}], "events": [e for l, _, e, *_ in inputs if l == league]}
            return next(r for l, _, e, r, *_ in inputs if l == league and e["id"] == params["event"])

        evidence = NewsEvidence(root, read=report, private=archive, saved={
            l: [match for actual, _, _, _, match, _ in inputs if actual == l] for l in LEAGUES} if saved else {},
            listed={l: [review for actual, *_, review in inputs if actual == l] for l in LEAGUES})
        result = capture(legacy, args, feed, evidence=evidence)
        feed.read.assert_not_called()
        return result, legacy.read(args.output, {"articles": []})["articles"], json.loads(args.checkpoint.read_text())

    def test_three_held_matches_produce_four_full_articles(self):
        fallback = Mock(side_effect=AssertionError("saved source should be sufficient"))
        report, articles, checkpoint = self.run_capture(archive=fallback)
        self.assertEqual((report["matchesChecked"], report["added"], report["waitingForFinalData"]), (3, 4, []))
        self.assertEqual({item["penaltySource"] for item in checkpoint["matches"].values()}, {"pitchapi"})
        by_attempt = {(article["player"], article["minute"]): article for article in articles}
        self.assertEqual(len({article["id"] for article in articles}), 4)
        for _, _, _, _, _, taker, attempts, _ in CASES:
            for minute, added, defender, winner in attempts:
                article = by_attempt[taker, str(minute) + (f"+{added}" if added else "")]
                self.assertEqual((article["outcome"], article["incident"]["wonBy"], article["incident"]["concededBy"]),
                                 ("scored", winner, defender))
                self.assertTrue(any("on the pitch" in s for s in article["paragraphs"]))
        self.assertIn("Lucas Boyé (off the pitch)", " ".join(by_attempt["Toni Martínez", "64"]["paragraphs"]))
        self.assertIn('Antonio "Toni" Martínez (on the pitch)', " ".join(by_attempt["Toni Martínez", "64"]["paragraphs"]))
        self.assertIn("Lamine Yamal (off the pitch)", " ".join(by_attempt["Raphinha", "45+4"]["paragraphs"]))
        fallback.assert_not_called()

    def test_verified_archive_is_second_and_espn_cannot_create_an_attempt(self):
        fixture = CASES[1:2]
        source = Mock(return_value=Counter({("away", "raphinha", 45, 4, "saved"): 1}))
        report, articles, checkpoint = self.run_capture(fixture, saved=False, archive=source, outcome="saved")
        self.assertEqual((report["added"], articles[0]["outcome"]), (1, "saved"))
        self.assertEqual(next(iter(checkpoint["matches"].values()))["penaltySource"], "private_feed")
        report, articles, _ = self.run_capture(fixture, saved=False, archive=Mock(return_value=None))
        self.assertEqual((report["matchesChecked"], articles), (0, []))
        self.assertIn("No verified penalty source", report["waitingForFinalData"][0]["reason"])

    def test_disagreement_keeps_fixture_held(self):
        def wrong_minute(inputs):
            inputs[4]["shots"][0]["add"] = 3

        fallback = Mock()
        report, articles, _ = self.run_capture(CASES[1:2], archive=fallback, corrupt=wrong_minute)
        self.assertEqual((report["matchesChecked"], articles), (0, []))
        self.assertIn("disagree", report["waitingForFinalData"][0]["reason"])
        fallback.assert_not_called()

    def test_incomplete_commentary_keeps_verified_attempt_without_guessing(self):
        def wrong_foul(inputs):
            inputs[3]["commentary"][1]["text"] = "Penalty Barcelona. Somebody Else draws a foul in the penalty area."

        report, articles, _ = self.run_capture(CASES[1:2], corrupt=wrong_foul)
        self.assertEqual(report["added"], 1)
        self.assertIsNone(articles[0]["incident"])

    def test_ambiguous_roster_name_is_omitted_from_commentary(self):
        def ambiguous_defender(inputs):
            inputs[3]["rosters"][0]["roster"][3]["athlete"]["displayName"] = "Marc Santos Rodriguez"

        report, articles, _ = self.run_capture(CASES[:1], corrupt=ambiguous_defender)
        self.assertEqual(report["added"], 2)
        article = next(article for article in articles if article["minute"] == "64")
        self.assertIsNone(article["incident"])


if __name__ == "__main__":
    unittest.main()


def enrich_barcelona(inputs, outcome="scored"):
    """Give the saved Málaga v Barcelona match its full shots, player stats and line-ups."""
    saved = inputs[4]
    pen = next(s for s in saved["shots"] if s.get("sit") == "Penalty")
    goals = [{"ev": "Goal", "sit": "RegularPlay", "p": "a0", "team": "a", "min": m, "own": False} for m in (10, 30)]
    later = [{"ev": "Goal", "sit": "RegularPlay", "p": "a9", "team": "a", "min": m, "own": False} for m in (60, 70, 80)]
    if outcome != "scored":
        later.append({"ev": "Goal", "sit": "RegularPlay", "p": "a9", "team": "a", "min": 85, "own": False})
    saved["shots"] = [*goals, pen, *later, {"ev": "Miss", "sit": "RegularPlay", "p": "a0", "team": "a", "min": 20, "own": False}]
    saved["players"] = [{"id": "a0", "name": "Raphinha", "team": "a",
                         "s": {"minutes_played": 90, "goals": 2 if outcome == "scored" else 1, "total_shots": 4,
                               "ShotsOnTarget": 3, "chances_created": 1}},
                        {"id": "a9", "name": "Ferran Torres", "team": "a", "s": {"minutes_played": 90}},
                        {"id": "h1", "name": "Carlos López", "team": "h", "s": {"minutes_played": 90}}]
    saved["lineups"] = {"home": {"confirmed": True, "starters": [{"id": "h1", "name": "Carlos López", "pos": 11}], "subs": []},
                        "away": {"confirmed": True, "starters": [{"id": "a0", "name": "Raphinha", "pos": 4}], "subs": []}}


class ArticleDepthTest(NewsSourceTest):
    def test_scored_article_reads_like_the_full_reports(self):
        _, articles, _ = self.run_capture((CASES[1],), corrupt=enrich_barcelona)
        article, = articles
        self.assertEqual(article["paragraphs"][0],
                         "Raphinha converted a penalty in added time (45+4 minutes) of Barcelona’s 6–0 win over Málaga.")
        text = " ".join(article["paragraphs"])
        self.assertIn("Karim Adeyemi won the penalty after a foul by Alfonso Herrero inside the area.", text)
        self.assertIn("The goal extended the lead at 3–0.", text)
        self.assertIn("Raphinha finished with 2 goals and 4 shots, including 3 on target, in 90 minutes.", text)
        self.assertEqual(article["stats"], {"minutes": 90, "goals": 2, "shots": 4, "onTarget": 3, "chances": 1})
        self.assertEqual(article["moment"], {"before": [0, 2], "after": [0, 3]})

    def test_saved_penalty_names_the_keeper(self):
        _, articles, _ = self.run_capture((CASES[1],), outcome="saved",
                                          corrupt=lambda item: enrich_barcelona(item, "saved"))
        article, = articles
        self.assertEqual(article["keeper"], "Carlos López")
        self.assertIn("Carlos López kept out the spot kick.", " ".join(article["paragraphs"]))
        self.assertTrue(article["paragraphs"][0].startswith("Raphinha had a penalty saved in added time (45+4 minutes)"))

    def test_without_full_saved_detail_the_article_keeps_the_verified_facts_only(self):
        _, articles, _ = self.run_capture((CASES[1],))
        article, = articles
        self.assertEqual(article["paragraphs"][0],
                         "Raphinha converted a penalty in added time (45+4 minutes) of Barcelona’s 6–0 win over Málaga.")
        self.assertIsNone(article["moment"])
        self.assertNotIn("finished with", " ".join(article["paragraphs"]))
