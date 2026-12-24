"""Air Control: right eleven, honest labels, no future results, and a loud failure when it runs dry. No network."""
import copy
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import air_control as ac

NOW = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
KO = datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc)
MODEL = json.loads(ac.MODEL.read_text())
HOME, AWAY = 18, 17                      # two clubs of match-odds-clubs.json
CLUBS = {"leagues": {"premier-league": {"id": 1, "clubs": {str(HOME): {"name": "Home", "club": "h"}, str(AWAY): {"name": "Away", "club": "a"}}}}}


def eleven(first):
    return list(range(first, first + 11))


def fixture(event, day, status="finished"):
    return dict(id=event, league_id=1, status=status, event_date=f"{day}T15:00:00+00:00", home_team_id=HOME, away_team_id=AWAY, replaced_by=None)


def line_ups():
    side = lambda first: dict(formation="4-4-2", substitutes=[], players=[dict(id=p, name=f"Player {p}", position="G" if p == first else "D" if p < first + 5 else "F") for p in eleven(first)])
    return dict(lineups=dict(home=side(100), away=side(200)))


def shot(player, home, body="head", kind="save", sit="corner"):
    return dict(player_id=player, home=home, body=body, type=kind, sit=sit, pos=dict(x=6.0, y=48.0, z=0), xg=0.1)


def documents(shots=None):
    shots = [shot(110, True), shot(110, True, kind="miss", sit="assisted"), shot(205, False, body="left-foot")] if shots is None else shots
    total = lambda home: dict(total_shots=sum(s["home"] is home for s in shots), corner_kicks=5, crosses=dict(total=20, value=5, pct=25))
    stats = dict(shotmap=shots, stats=dict(home=total(True), away=total(False)), average_positions=dict(home=[dict(player_id=102, y=10)], away=[]))
    people = [dict(player_id=p, team_id=HOME if p < 200 else AWAY, minutes_played=90, saves=0, aerial_won=3, aerial_lost=1) for p in eleven(100) + eleven(200)]
    return stats, dict(player_stats=people), line_ups()


class Store:
    def __init__(self, finished=(), upcoming=None):
        self.saved, self.bodies = {}, {}
        for event, day, docs in finished:
            self.saved.setdefault(f"match-evidence-v1/calendar/{day}.json", dict(fixtures=[]))["fixtures"].append(fixture(event, day))
            refs = {}
            for family, doc, status in zip(("stats", "player-stats", "lineups"), docs, ("available", "available", "confirmed")):
                self.bodies[f"{event}/{family}"] = doc
                refs[family] = dict(path=f"{event}/{family}", status=status)
            self.saved[f"match-evidence-v1/fixtures/{event}/current.json"] = dict(resources=refs)
        for event, stage, checked in upcoming or ():
            self.bodies[f"{event}/{stage}"] = line_ups()
            self.saved[f"match-evidence-v1/fixtures/{event}/current.json"] = dict(lineup_stages={stage: dict(path=f"{event}/{stage}", first_seen=checked.isoformat(), last_checked=checked.isoformat())})

    def get(self, path):
        return self.saved.get(path)

    def load(self, _, ref):
        return self.bodies[ref["path"]]


def feed(path, params):
    if "/players/" in path:
        return 200, dict(id=int(path.split("/")[-2]), height=188)
    return 200, dict(results=[dict(fixture(9, "2026-12-26", "upcoming"), event_date=KO.isoformat())], next=None)


def state():
    return dict(through="2026-12-01", matches=[], people={}, clubs={str(HOME): "Home", str(AWAY): "Away"})


def run(store, held=None, now=NOW):
    held = held or state()
    return (*ac.build(store, store.load, feed, CLUBS, held, MODEL, now), held)


FINISHED = [(event, day, documents()) for event, day in ((1, "2026-12-05"), (2, "2026-12-12"), (3, "2026-12-19"))]


class Matches(unittest.TestCase):
    def test_a_finished_match_becomes_one_row_with_its_headers(self):
        row = ac.compact(fixture(1, "2026-12-05"), *documents())
        scorer = next(p for p in row["p"] if p[ac.PID] == 110)
        self.assertEqual(scorer[ac.HEAD:ac.LOST + 1], [2, 1, 3, 1])
        self.assertEqual(row["t"][0], [5, 20, 5, 2, 1])
        self.assertEqual([s[1] for s in row["s"]], [110, 110])

    def test_a_header_cleared_off_the_line_is_on_target(self):
        row = ac.compact(fixture(1, "2026-12-05"), *documents([shot(110, True, kind="blocked-off-line"), shot(110, True, kind="block")]))
        self.assertEqual(next(p for p in row["p"] if p[ac.PID] == 110)[ac.HEAD:ac.ON + 1], [2, 1])

    def test_rows_read_under_an_older_rule_are_read_again(self):
        old = ac.pack(dict(through="2026-12-21", matches=[dict(id=5, d="2026-12-20")], people={"7": dict(n="Kept", cm=190)}, clubs={}))
        fresh = ac.load_state(type("Held", (), {"get": lambda self, _: old})())
        self.assertEqual((fresh["through"], fresh["rules"], fresh["people"]["7"]["cm"]), ("2026-11-22", ac.RULES, 190))
        kept = ac.load_state(type("Held", (), {"get": lambda self, _: ac.pack(dict(fresh, through="2026-12-21"))})())
        self.assertEqual(kept["through"], "2026-12-21")

    def test_exact_chances_for_the_private_record_match_the_page(self):
        exact, store = [], Store(FINISHED)
        board, _ = ac.build(store, store.load, feed, CLUBS, state(), MODEL, NOW, exact)
        shown = {p["n"]: p["on"] for s in board["matches"][0]["sides"] for p in s["players"] if p.get("on")}
        self.assertEqual({p["n"]: round(p["p"], 3) for p in exact[0]["players"]}, shown)
        self.assertEqual(len(exact[0]["names"]), 22)

    def test_shots_that_do_not_add_up_are_refused(self):
        stats, people, sheets = documents()
        stats["stats"]["home"]["total_shots"] = 9
        with self.assertRaises(ValueError):
            ac.compact(fixture(1, "2026-12-05"), stats, people, sheets)

    def test_own_goals_are_not_headed_shots(self):
        shots = [shot(110, True), dict(shot(205, True), gtype="own")]
        stats, people, sheets = documents(shots)
        stats["stats"]["home"]["total_shots"] = 1
        self.assertEqual(ac.compact(fixture(1, "2026-12-05"), stats, people, sheets)["t"][0][3], 1)

    def test_each_match_is_read_once(self):
        store = Store(FINISHED)
        _, first, held = run(store)
        _, second, _ = run(store, held)
        self.assertEqual((first["added"], second["added"], len(held["matches"])), (3, 0, 3))


    def test_a_match_already_in_the_starting_data_is_not_counted_twice(self):
        held = state()
        held["matches"] = [dict(ac.compact(fixture(1, "2026-12-05"), *documents()), id="o77")]
        _, report, _ = run(Store(FINISHED), held)
        self.assertEqual((report["added"], len(held["matches"])), (2, 3))


class Board(unittest.TestCase):
    def test_expected_line_up_is_used_and_labelled(self):
        board, report, _ = run(Store(FINISHED, [(9, "predicted", NOW - timedelta(hours=1))]))
        match, = board["matches"]
        self.assertEqual((match["status"], match["sides"][0]["club"], len(match["sides"][0]["players"])), ("expected", "Home", 11))
        self.assertIsNone(ac.failed(board, report))

    def test_an_early_confirmed_flag_is_only_expected(self):
        early = run(Store(FINISHED, [(9, "confirmed", NOW - timedelta(minutes=5))]))[0]["matches"][0]
        late_now = KO - timedelta(minutes=50)
        late = run(Store(FINISHED, [(9, "confirmed", late_now)]), now=late_now)[0]["matches"][0]
        self.assertEqual((early["status"], late["status"]), ("expected", "confirmed"))

    def test_without_a_line_up_the_last_eleven_is_shown_and_named_as_such(self):
        board, report, _ = run(Store(FINISHED))
        self.assertEqual((board["matches"][0]["status"], board["matches"][0]["seen"], report["soon_without_line_up"]), ("last", None, 1))

    def test_an_old_line_up_is_not_used(self):
        self.assertEqual(run(Store(FINISHED, [(9, "predicted", NOW - timedelta(hours=31))]))[0]["matches"][0]["status"], "last")

    def test_the_header_of_shots_leads_his_team_and_the_keeper_has_no_chance(self):
        home = run(Store(FINISHED))[0]["matches"][0]["sides"][0]
        best = max((p for p in home["players"] if p.get("c")), key=lambda p: p["c"])
        self.assertEqual(best["n"], "Player 110")
        self.assertGreater(best["c"], best["on"])
        self.assertNotIn("c", next(p for p in home["players"] if p["pos"] == "GK"))

    def test_a_player_with_little_history_gets_no_figure(self):
        home = run(Store(FINISHED[:1]))[0]["matches"][0]["sides"][0]
        self.assertTrue(all(p["c"] is None for p in home["players"] if p["pos"] != "GK"))

    def test_results_of_the_same_day_are_never_used(self):
        held = state()
        run(Store(FINISHED), held)
        history = ac.History(held["people"])
        for m in held["matches"]:
            history.add(m)
        today = ac.ordinal("2026-12-19")
        self.assertEqual(len(history.recent(110, today)), 2)
        self.assertEqual(len(history.recent(110, today + 1)), 3)

    def test_missing_heights_are_asked_once(self):
        store = Store(FINISHED)
        board, first, held = run(store)
        _, second, _ = run(store, held)
        self.assertEqual((first["heights_asked"], second["heights_asked"]), (22, 0))
        self.assertEqual(board["matches"][0]["sides"][0]["players"][0]["cm"], 188)


class Alarm(unittest.TestCase):
    def test_an_empty_board_is_a_failure(self):
        board, report, _ = run(Store())
        self.assertEqual(board["matches"], [])
        self.assertIn("none has an eleven", ac.failed(board, report))

    def test_no_line_ups_close_to_kick_off_is_a_failure(self):
        self.assertIn("no line-up", ac.failed(dict(matches=[1]), dict(leagues_failed=0, matches=8, soon_without_line_up=3, waiting=0, wrong=0)))

    def test_nothing_to_play_is_fine(self):
        self.assertIsNone(ac.failed(dict(matches=[]), dict(leagues_failed=0, matches=0, soon_without_line_up=0, waiting=0, wrong=0)))

    def test_hourly_and_every_quarter_hour_near_kick_off(self):
        at = lambda minutes, kickoff: dict(checkedAt=ac.stamp(NOW - timedelta(minutes=minutes)), matches=[dict(kickoff=ac.stamp(kickoff))])
        self.assertTrue(ac.due({}, NOW))
        self.assertFalse(ac.due(at(20, NOW + timedelta(hours=9)), NOW))
        self.assertTrue(ac.due(at(15, NOW + timedelta(minutes=60)), NOW))


class Files(unittest.TestCase):
    def test_state_survives_saving_and_the_seed_reads(self):
        class Empty:
            def get(self, _):
                return None
        seed = ac.load_state(Empty())
        self.assertGreater(len(seed["matches"]), 1000)
        saved = ac.pack(copy.deepcopy(seed))
        held = type("Held", (), {"get": lambda self, _: saved})()
        self.assertEqual(ac.load_state(held)["through"], seed["through"])

    def test_the_private_supplier_is_not_named(self):
        for path in (Path(ac.__file__), ac.MODEL):
            self.assertNotIn("zzoiro", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
