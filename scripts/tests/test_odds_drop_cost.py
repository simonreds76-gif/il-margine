import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_odds_drop import EVENT, T, desk, entry, quote


class ScanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "cache.db"
        self.db = desk.connect(self.path)
        self.addCleanup(lambda: self.db.close())
        self.slate = {
            "football": [
                EVENT,
                dict(EVENT, id="evt_b", league={"id": "other", "name": "Other"}),
            ],
            "basketball": [dict(EVENT, id="evt_c", sport="basketball")],
        }
        self.open = {"evt_a", "evt_c"}
        self.seen = []
        self.listings = []
        self.errors = set()
        self.prices = {}

    def scan(self, t):
        def discover(db, sport, poll, day):
            self.listings.append(sport)
            desk.reserve(db, t, True, "events")
            return self.slate[sport]

        def batch(db, path, body):
            desk.reserve(db, t, True, path)
            data = []
            for eid in body["event_ids"]:
                self.seen.append(eid)
                if eid in self.errors:
                    continue
                data.append(
                    entry(
                        t,
                        *([quote(t, self.prices.get(eid, 2))] if eid in self.open else []),
                        event=eid,
                    )
                )
            return {"data": data}

        self.seen.clear()
        with (
            patch.object(desk.time, "time", return_value=t),
            patch.dict(desk.os.environ, INFERSPORTS_API_KEY="test"),
            patch.object(desk, "discover", side_effect=discover),
            patch.object(desk, "request", side_effect=batch),
        ):
            desk.sweep(self.db, None)
        return desk.board(self.db, "football", t)

    def test_night_sweep_touches_basketball_only(self):
        t = T
        with (
            patch.object(desk.time, "time", return_value=t),
            patch.dict(desk.os.environ, INFERSPORTS_API_KEY="test"),
            patch.object(desk, "discover", side_effect=lambda db, sport, poll, day: (self.listings.append(sport), desk.reserve(db, t, True, "events"), self.slate[sport])[2]),
            patch.object(desk, "request", side_effect=lambda db, path, body: (self.seen.extend(body["event_ids"]), desk.reserve(db, t, True, path), {"data": []})[2]),
        ):
            desk.sweep(self.db, None, sports=("basketball",))
        self.assertEqual(self.listings, ["basketball"])
        self.assertEqual(self.seen, ["evt_c"])
        self.assertEqual(
            [tuple(r) for r in self.db.execute("select sport from sweeps")], [("basketball",)]
        )

    def test_restore_reuses_both_slates_without_inventing_receipts(self):
        self.assertEqual(4, self.scan(T)["run"]["calls"])
        self.db.close()
        self.db = desk.connect(self.path)
        b = self.scan(T + 120)
        self.assertEqual(2, b["run"]["calls"])
        self.assertCountEqual(["evt_a", "evt_c"], self.seen)
        self.assertEqual(2, len(b["leagues"]))
        h = b["health"]
        self.assertEqual(
            (2, 1, 1, 0), (h["scheduled"], h["fixtures"], h["deferred"], h["unpolled"])
        )
        self.assertEqual(
            T,
            self.db.execute(
                "select max(received) from health where event='evt_b'"
            ).fetchone()[0],
        )

    def test_refresh_both_sports_and_promote_priced_immediately(self):
        self.scan(T)
        self.slate["basketball"].append(dict(EVENT, id="evt_d", sport="basketball"))
        self.scan(T + 780)
        self.assertEqual(2, len(self.listings))
        self.open.add("evt_b")
        self.scan(T + 900)
        self.assertCountEqual(["evt_a", "evt_b", "evt_c", "evt_d"], self.seen)
        self.assertEqual(4, len(self.listings))
        self.scan(T + 1020)
        self.assertCountEqual(["evt_a", "evt_b", "evt_c"], self.seen)

    def test_failed_entry_does_not_slow_down(self):
        self.errors.add("evt_b")
        self.scan(T)
        self.scan(T + 120)
        self.assertIn("evt_b", self.seen)

    def test_kickoff_and_closed_are_rechecked(self):
        self.slate["football"][0] = dict(EVENT, scheduled_at=desk.iso(T + 100))
        self.scan(T)
        self.db.execute("insert into closed values('basketball','evt_c')")
        self.scan(T + 120)
        self.assertEqual([], self.seen)

    def test_utc_rollover_forces_discovery(self):
        midnight = (T // desk.DAY) * desk.DAY
        self.scan(midnight - 100)
        self.scan(midnight + 20)
        self.assertEqual(4, len(self.listings))

    def test_batches_removed_for_unpriced_only(self):
        self.slate["football"].extend(dict(EVENT, id=f"evt_{i}") for i in range(40))
        self.assertEqual(6, self.scan(T)["run"]["calls"])
        self.assertEqual(2, self.scan(T + 180)["run"]["calls"])
        self.assertEqual(6, self.scan(T + 910)["run"]["calls"])

    def test_temporary_loss_of_open_market_stays_fast(self):
        self.scan(T)
        self.open.clear()
        self.scan(T + 120)
        self.scan(T + 240)
        self.assertCountEqual(["evt_a", "evt_c"], self.seen)

    def test_empty_batch_item_does_not_need_a_quote_clock(self):
        block = entry(T)
        block["odds"].pop("as_of")
        block["odds"]["stale"] = True
        desk.ingest(self.db, [EVENT], {"data": [block]}, T, T)
        self.assertFalse(desk.due_fixtures(self.db, "football", T + 120, [EVENT]))
        self.assertTrue(
            desk.due_fixtures(
                self.db,
                "football",
                T + 240,
                [dict(EVENT, scheduled_at=desk.iso(T + 300))],
            )
        )

    def test_refresh_failure_does_not_extend_cache(self):
        self.scan(T)
        with (
            patch.object(desk, "discover", side_effect=desk.Stop("incomplete")),
            self.assertRaises(desk.Stop),
        ):
            desk.upcoming(self.db, "football", T + 900, None)
        with patch.object(desk, "discover", return_value=[]) as discover:
            self.assertFalse(desk.upcoming(self.db, "football", T + 901, None))
            discover.assert_called_once()


class KickoffPriority(unittest.TestCase):
    """Matches far from kick-off are checked every five minutes, not every scan."""

    scan = ScanTests.scan

    def setUp(self):
        ScanTests.setUp(self)
        far = desk.iso(T + 8 * 3600)
        self.slate = {
            "football": [EVENT, dict(EVENT, id="evt_far", scheduled_at=far)],
            "basketball": [dict(EVENT, id="evt_c", sport="basketball", scheduled_at=far)],
        }
        self.open = {"evt_a", "evt_far", "evt_c"}

    def far_moves(self, t):
        return [m for m in desk.board(self.db, "football", t)["moves"] if m["event"] == "evt_far"]

    def test_near_every_scan_far_every_five_minutes(self):
        self.scan(T)
        self.assertCountEqual(["evt_a", "evt_far", "evt_c"], self.seen)
        for t in (T + 90, T + 180):
            h = self.scan(t)["health"]
            self.assertCountEqual(["evt_a"], self.seen)
            self.assertEqual(0, h["unpolled"])
        self.scan(T + 300)
        self.assertCountEqual(["evt_a", "evt_far", "evt_c"], self.seen)

    def test_a_far_drop_across_planned_skips_is_caught(self):
        self.scan(T)
        self.scan(T + 90)
        self.scan(T + 180)
        self.prices["evt_far"] = 1.8
        self.scan(T + 300)
        (move,) = self.far_moves(T + 300)
        self.assertEqual(("2", "1.8"), (move["old"], move["new"]))

    def test_an_unplanned_gap_still_breaks_continuity(self):
        self.scan(T)
        with self.db:
            # A scan that stopped before it listed this fixture.
            self.db.execute("INSERT INTO sweeps VALUES(?,?)", (T + 120, "football"))
        self.prices["evt_far"] = 1.8
        self.scan(T + 300)
        self.assertEqual([], self.far_moves(T + 300))

    def test_a_long_stop_still_breaks_continuity(self):
        self.scan(T)
        self.prices["evt_far"] = 1.8
        self.scan(T + 1200)
        self.assertEqual([], self.far_moves(T + 1200))

    def test_near_matches_can_be_scanned_every_minute(self):
        self.assertEqual(45, desk.interval_for(1, True))
