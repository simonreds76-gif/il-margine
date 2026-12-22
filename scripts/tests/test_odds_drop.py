import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import odds_drop as desk

T = 1800000000
EVENT = {
    "sport": "football",
    "id": "evt_a",
    "league": {"name": "Premier League", "id": "lg_T9268DXK"},
    "home_team": {"name": "City"},
    "away_team": {"name": "United"},
    "scheduled_at": desk.iso(T + 3600),
    "status": "scheduled",
}


def quote(t, price=2, line=-0.25, book="crown", **extra):
    return dict(
        {
            "bookmaker": book,
            "market_type": "asian_handicap",
            "period": "full_time",
            "prices": {"home": price, "away": 2},
            "line": line,
            "status": "open",
            "as_of": desk.iso(t),
            "format": "decimal",
        },
        **extra,
    )


EVENT_KICKOFF = T + 3600


def entry(t, *rows, event="evt_a"):
    return {
        "event_id": event,
        "odds": {
            "event_id": event,
            "as_of": desk.iso(t),
            "stale": False,
            "odds": list(rows),
        },
    }


class TestDesk(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "desk.db"
        self.db = desk.connect(self.path)
        self.db.execute("PRAGMA synchronous=OFF")

    def tearDown(self):
        self.db.close()

    def poll(self, t, *rows, event=EVENT):
        desk.ingest(self.db, [event], {"data": [entry(t, *rows)]}, t, t)

    def moves(self):
        return desk.board(self.db, "football", T + 5000)["moves"]

    def test_same_line_unchanged_and_restart(self):
        self.poll(T, quote(T))
        self.poll(T + 90, quote(T + 90))
        self.assertEqual([], self.moves())
        self.poll(T + 180, quote(T + 180, 1.85))
        self.db.close()
        self.db = desk.connect(self.path)
        self.db.execute("PRAGMA synchronous=OFF")
        self.poll(T + 270, quote(T + 180, 1.85))
        (move,) = self.moves()
        self.assertEqual((7.5, "-0.25"), (move["drop"], move["line"]))
        self.poll(T + 360, quote(T + 360, 1.84))
        self.assertEqual(2, len(self.moves()))

    def test_alternate_line_is_no_shift(self):
        self.poll(T, quote(T))
        self.poll(T + 90, quote(T + 90, 1.7, -0.5))
        self.poll(T + 180, quote(T + 180, 1.6, -0.75))
        self.assertEqual([], self.moves())

    def test_explicit_main_only(self):
        self.poll(T, quote(T, is_main=True))
        self.poll(
            T + 90, quote(T + 90, 1.8, -0.5, is_main=True), quote(T + 90, is_main=False)
        )
        self.assertEqual(["shift"], [m["kind"] for m in self.moves()])

    def test_invalid_quotes_and_gap(self):
        self.poll(T, quote(T))
        for q in [
            quote(T - 1, 1.6),
            quote(T + 1, 1.6, status="suspended"),
            quote(T + 2, prices={"home": 1.1}),
            quote(T - 900, 1.7),
            quote(T + 3, 1.7, period="second_half"),
            quote(T + 4, 1.7, format="hong_kong"),
        ]:
            self.poll(T + 90, q)
        self.poll(T + 180)
        self.poll(T + 700, quote(T + 700, 1.8))
        self.assertEqual([], self.moves())

    def test_cutoffs(self):
        self.poll(T + 3500, quote(T + 3500))
        self.poll(T + 3600, quote(T + 3600, 1.8))
        self.poll(T + 3550, quote(T + 3550, 1.7), event=dict(EVENT, status="live"))
        self.assertEqual([], self.moves())

    def test_partial_batch(self):
        other = [dict(EVENT, id=e) for e in ["evt_b", "evt_c"]]
        self.poll(T, quote(T))
        desk.ingest(
            self.db,
            [EVENT] + other,
            {
                "data": [
                    {"event_id": "evt_b", "error": {}},
                    entry(T + 90, quote(T + 90, 1.8)),
                ]
            },
            T + 90,
            T + 90,
        )
        self.assertEqual(1, len(self.moves()))
        self.assertEqual(
            2,
            self.db.execute(
                "select count(*) from health where state='missing'"
            ).fetchone()[0],
        )

    def test_tie_and_confirmation(self):
        books = ["sbobet", "hkjc", "macau"]
        self.poll(T, *(quote(T, book=b) for b in books))
        self.poll(
            T + 90,
            *(quote(T + 90, 1.8, book=b) for b in books[:2]),
            quote(T, book=books[2]),
        )
        self.poll(T + 180, quote(T + 180, 1.8, book=books[2]))
        for m in self.moves():
            self.assertEqual(sorted(m["leaders"]), ["hkjc", "sbobet"])
            self.assertEqual(m["lag"], 90)
            self.assertEqual(len(m["books"]), 3)

    def test_fixture_match(self):
        row = {
            "home_team": "City",
            "away_team": "United",
            "competition": "Premier League",
            "kickoff_at": desk.iso(T + 3600),
            "event_id": "1",
        }
        self.assertEqual("1", desk.match(EVENT, [row]))
        for change in [
            {"home_team": "City Women"},
            {"away_team": "United U21"},
            {"competition": "Serie A"},
            {"kickoff_at": desk.iso(T + 1)},
        ]:
            self.assertIsNone(desk.match(EVENT, [dict(row, **change)]))
        self.assertIsNone(desk.match(EVENT, [row, dict(row, event_id="2")]))

    def test_shared_budget(self):
        for n in range(180):
            desk.reserve(self.db, T + n * 3, False)
        with self.assertRaises(desk.Stop):
            desk.reserve(self.db, T + 900, False)
        for n in range(48):
            desk.reserve(self.db, T + 800 + n, True)
        with self.assertRaises(desk.Stop):
            desk.reserve(self.db, T + 848, True)
        desk.reserve(self.db, T + 901, True)

    def test_pagination(self):
        with patch.object(
            desk,
            "request",
            side_effect=[
                {"data": [1], "page": {"next_cursor": "x"}},
                {"data": [2], "page": {}},
            ],
        ) as get:
            self.assertEqual(
                [1, 2], list(desk.pages(self.db, "events", sport="football"))
            )
            self.assertEqual(get.call_args.args[2]["cursor"], "x")

    def test_batch_filters_and_chunking(self):
        events = [dict(EVENT, id=f"evt_{i}") for i in range(21)]
        with (
            patch.dict(desk.os.environ, INFERSPORTS_API_KEY="unused"),
            patch.object(desk, "discover", side_effect=[events, []]),
            patch.object(desk, "request", return_value={}) as send,
        ):
            desk.sweep(self.db, None)
            self.assertEqual(
                [20, 1],
                [len(c.kwargs["body"]["event_ids"]) for c in send.call_args_list],
            )
            for call in send.call_args_list:
                self.assertEqual(call.args[1], "odds/batch")
                # No period filter: one call returns full time and half time.
                self.assertNotIn("period", call.kwargs["body"])
                self.assertEqual(
                    call.kwargs["body"]["bookmakers"], ",".join(desk.BOOKS)
                )
            with self.assertRaises(desk.Stop):
                desk.sweep(self.db, None)

    def test_retry_after_durable_and_no_overlap(self):
        with (
            desk.exclusive(self.path),
            self.assertRaises(desk.Stop),
            desk.exclusive(self.path),
        ):
            self.fail("lock should prevent overlap")
        with patch.object(desk.requests, "request") as send:
            send.return_value.headers = {"Retry-After": "120"}
            send.return_value.status_code = 429
            with self.assertRaises(desk.Stop):
                desk.request(self.db, "events")
        self.db.close()
        self.db = desk.connect(self.path)
        with self.assertRaises(desk.Stop):
            desk.reserve(self.db, desk.time.time() + 91, False)
        self.assertEqual(1, self.db.execute("select count(*) from calls").fetchone()[0])

    def test_live_flag_sticks_after_regression(self):
        self.poll(T, quote(T))
        x = entry(T + 90, quote(T + 90, 1.7))
        x["odds"]["status"] = "live"
        desk.ingest(self.db, [EVENT], {"data": [x]}, T + 90, T + 90)
        self.poll(T + 180, quote(T + 180, 1.6))
        self.assertEqual([], self.moves())

    def test_uk_only_after_exact_match(self):
        self.poll(
            T, quote(T, market_type="totals", line=2.75, prices={"over": 2, "under": 2})
        )
        self.poll(
            T + 90,
            quote(
                T + 90,
                market_type="totals",
                line=2.75,
                prices={"over": 1.85, "under": 2},
            ),
        )
        (move,) = self.moves()
        move["local_id"] = "abc"
        row = {
            "event_id": "abc",
            "market": "MATCH_GOALS",
            "side": "over",
            "line": "2.75",
            "captured_at": desk.iso(T + 120),
            "kickoff_at": EVENT["scheduled_at"],
            "bookmaker": "Bet365",
            "odds_decimal": "1.91",
            "snapshot_kind": "live_capture",
        }
        desk.compare(
            [move],
            [
                dict(row, line="2.5"),
                dict(row, side="under"),
                dict(row, captured_at=desk.iso(T)),
            ],
        )
        self.assertIsNone(move["uk"])
        desk.compare([move], [row])
        self.assertEqual(move["uk"]["price"], 1.91)
        move["sport"] = "basketball"
        desk.compare([move], [row])
        self.assertIsNone(move["uk"])

    def test_first_seen_context_never_creates_a_move(self):
        # Synthetic excerpt of the supplied historical comparison, not a current quote.
        q = quote(
            T,
            book="hkjc",
            market_type="1x2",
            line=None,
            prices={"home": 1.2, "draw": 6, "away": 13},
        )
        first = dict(q, prices=dict(q["prices"], away=13.5))
        del first["status"], first["as_of"]
        with patch.object(
            desk, "request", return_value={"event_id": "evt_a", "opening": [first]}
        ) as send:
            for _ in range(2):
                data = desk.spot(self.db, "evt_a", "football", opening=True)
                self.assertEqual(13.5, data["opening"][0]["prices"]["away"])
            self.assertEqual(send.call_count, 1)
        self.poll(T, q)
        self.assertEqual([], self.moves())

    def test_bad_clock_duplicate_and_stale_block(self):
        self.poll(T, quote(T))
        self.poll(T + 90, quote(T + 90, 1.6), quote(T + 90, 1.7))
        self.poll(T + 100, quote(T + 120, 1.5))
        x = entry(T + 120, quote(T + 120, 1.7))
        x["odds"]["stale"] = True
        desk.ingest(self.db, [EVENT], {"data": [x]}, T + 120, T + 120)
        self.assertEqual([], self.moves())

    def test_all_leagues_are_discovered_without_local_mapping(self):
        for sport in ("football", "basketball"):
            events = [
                dict(
                    EVENT,
                    id=f"evt_z{i}",
                    sport=sport,
                    league={"id": f"lg_new{i}", "name": name},
                )
                for i, name in enumerate(("Regional", "Women", "U19", "Reserve"))
            ]
            with patch.object(desk, "pages", return_value=events):
                found = desk.discover(self.db, sport, T, desk.iso(T)[:10])
            self.assertEqual([e["id"] for e in events], [e["id"] for e in found])
            self.assertTrue(all(not e.get("local_id") for e in found))

    def test_provider_flag_separate_from_old_row_and_snapshot(self):
        self.poll(T, quote(T - 360), quote(T, book="macau"))
        h = desk.board(self.db, "football", T)["health"]
        self.assertEqual(
            (0, 0, 1, 1), (h["flagged"], h["old_snapshot"], h["old_quote"], h["fresh"])
        )
        x = entry(T, quote(T))
        x["odds"]["stale"] = True
        desk.ingest(self.db, [EVENT], {"data": [x]}, T + 90, T + 90)
        self.assertEqual(
            1, desk.board(self.db, "football", T + 90)["health"]["flagged"]
        )
        self.poll(T + 400, quote(T + 400))
        x = entry(T, quote(T + 500))
        desk.ingest(self.db, [EVENT], {"data": [x]}, T + 500, T + 500)
        self.assertEqual(
            1, desk.board(self.db, "football", T + 500)["health"]["old_snapshot"]
        )

    def test_slate_includes_unpriced_and_missing_events(self):
        e2 = dict(EVENT, id="evt_b", league={"id": "lg_other", "name": "Regional"})
        with (
            patch.dict(desk.os.environ, INFERSPORTS_API_KEY="unused"),
            patch.object(desk, "discover", side_effect=[[EVENT, e2], []]),
            patch.object(desk, "request", return_value={"data": [entry(T, quote(T))]}),
            patch.object(desk.time, "time", return_value=T),
        ):
            desk.sweep(self.db, desk.iso(T)[:10])
        snapshot = desk.board(self.db, "football", T)
        self.assertEqual(2, len(snapshot["leagues"]))
        self.assertEqual(1, snapshot["health"]["priced"])
        self.assertEqual(1, snapshot["health"]["missing"])
        self.assertEqual(0, desk.board(self.db, "basketball", T)["health"]["fixtures"])

    def test_default_window_follows_both_utc_days_and_deduplicates(self):
        today = desk.iso(T)[:10]
        tomorrow = desk.iso(T + 86400)[:10]
        future = dict(EVENT, id="evt_future", scheduled_at=desk.iso(T + 86400))
        closed = dict(EVENT, id="evt_past", scheduled_at=desk.iso(T - 10))
        with (
            patch.object(
                desk, "pages", side_effect=[[EVENT, closed], [EVENT, future]]
            ) as scan,
            patch.object(desk, "captures", return_value=[]),
        ):
            found = desk.discover(self.db, "football", T, None)
        self.assertEqual([e["id"] for e in found], ["evt_a", "evt_future"])
        self.assertEqual(
            [c.kwargs["date"] for c in scan.call_args_list], [today, tomorrow]
        )
        self.assertTrue(
            all(
                c.kwargs["status"] == "scheduled" and "league" not in c.kwargs
                for c in scan.call_args_list
            )
        )

    def test_all_leagues_with_keyless_cutoff_reports_unpolled(self):
        other = dict(
            EVENT,
            id="evt_b",
            sport="basketball",
            league={"id": "lg_unmapped", "name": "Youth"},
        )
        with (
            patch.dict(desk.os.environ, INFERSPORTS_API_KEY=""),
            patch.object(
                desk,
                "discover",
                side_effect=[[EVENT, dict(EVENT, id="evt_c")], [other]],
            ),
            patch.object(
                desk,
                "spot",
                side_effect=[
                    entry(T, quote(T - 400))["odds"],
                    entry(T, quote(T), event="evt_b")["odds"],
                    desk.Stop("limit"),
                ],
            ),
            patch.object(desk.time, "time", return_value=T),
            self.assertRaises(desk.Stop),
        ):
            desk.sweep(self.db, None)
        football = desk.board(self.db, "football", T)
        basketball = desk.board(self.db, "basketball", T)
        h = football["health"]
        self.assertEqual(
            (2, 1, 1, 0), (h["scheduled"], h["unpolled"], h["priced"], h["fresh"])
        )
        self.assertEqual("lg_unmapped", basketball["leagues"][0]["league"])
        self.assertEqual(1, basketball["health"]["fresh"])

    def test_repeated_unchanged_open_quote_survives_old_clock_and_restart(self):
        for i in range(6):
            self.poll(T + i * 100, quote(T))
        self.assertEqual([], self.moves())
        self.assertEqual(
            2, self.db.execute("select count(*) from observations").fetchone()[0]
        )
        self.db.close()
        self.db = desk.connect(self.path)
        self.poll(T + 600, quote(T + 600, 1.85))
        self.assertEqual([7.5], [m["drop"] for m in self.moves()])

    def test_old_open_baseline_even_when_snapshot_clock_is_old(self):
        x = entry(T - 1800, quote(T - 2000))
        desk.ingest(self.db, [EVENT], {"data": [x]}, T, T)
        self.assertEqual([], self.moves())
        self.assertEqual(1, desk.board(self.db, "football", T)["health"]["retained"])
        self.poll(T + 100, quote(T + 99, 1.85))
        self.assertEqual([7.5], [m["drop"] for m in self.moves()])

    def test_gap_reappearance_is_baseline_even_at_identical_source_time(self):
        self.poll(T, quote(T))
        self.poll(T + 700, quote(T))
        self.poll(T + 800, quote(T + 799, 1.85))
        self.assertEqual([7.5], [m["drop"] for m in self.moves()])

    def test_age_does_not_turn_a_delayed_change_into_a_signal(self):
        self.poll(T, quote(T - 1900))
        self.poll(T + 100, quote(T - 900, 1.8))
        self.assertEqual([], self.moves())

    def test_stale_or_suspended_interruption_resets_baseline(self):
        self.poll(T, quote(T))
        self.poll(T + 90, quote(T + 90, status="suspended"))
        self.poll(T + 180, quote(T + 180, 1.7))
        x = entry(T + 270, quote(T + 270, 1.6))
        x["odds"]["stale"] = True
        desk.ingest(self.db, [EVENT], {"data": [x]}, T + 270, T + 270)
        self.poll(T + 360, quote(T + 360, 1.5))
        self.assertEqual([], self.moves())

    def test_equal_clock_different_price_is_not_a_confirmation(self):
        self.poll(T, quote(T))
        self.poll(T + 100, quote(T, 1.8))
        self.poll(T + 200, quote(T + 199, 1.7))
        self.assertEqual([], self.moves())

    def test_absent_line_cannot_refresh_an_old_baseline(self):
        self.poll(T, quote(T - 1200))
        self.poll(T + 90, quote(T + 90, line=-0.75))
        self.poll(T + 180, quote(T + 180, 1.6))
        self.assertEqual([], self.moves())

    def test_unpolled_sweep_breaks_continuity(self):
        self.poll(T, quote(T - 700))
        self.db.execute("insert into sweeps values(?,?)", (T + 100, "football"))
        self.poll(T + 200, quote(T + 190, 1.8))
        self.assertEqual([], self.moves())

    def test_new_change_after_large_timestamp_jump(self):
        self.poll(T, quote(T - 290))
        self.poll(T + 150, quote(T + 148, 1.9))
        self.assertEqual([5.0], [m["drop"] for m in self.moves()])

    def test_provider_timestamp_regression_cannot_renew(self):
        self.poll(T, quote(T - 700))
        self.poll(T + 100, quote(T - 800))
        self.poll(T + 200, quote(T + 199, 1.6))
        self.assertEqual([], self.moves())

    def test_receipt_gap_forces_baseline_without_intermediate_refresh(self):
        self.poll(T, quote(T - 20))
        self.poll(T + 301, quote(T + 300, 1.75))
        self.assertEqual([], self.moves())

    def test_unchanged_old_basketball_spread_can_refresh(self):
        event = dict(EVENT, sport="basketball", league={"id": "lg_nba", "name": "NBA"})
        for offset in [0, 100, 200, 300, 400]:
            self.poll(T + offset, quote(T - 900, line=-4.5), event=event)
        self.poll(T + 500, quote(T + 499, 1.88, line=-4.5), event=event)
        rows = desk.board(self.db, "basketball", T + 500)["moves"]
        self.assertEqual([6.0], [m["drop"] for m in rows])

    def test_discovery_failure_breaks_both_sports_across_restart(self):
        for sport in desk.MARKETS:
            self.poll(T, quote(T), event=dict(EVENT, sport=sport))
        with (
            patch.object(
                desk, "discover", side_effect=desk.Stop("discovery unavailable")
            ),
            patch.object(desk.time, "time", return_value=T + 120),
            self.assertRaises(desk.Stop),
        ):
            desk.sweep(self.db, None)
        self.db.close()
        self.db = desk.connect(self.path)
        for sport in desk.MARKETS:
            snap = desk.board(self.db, sport, T + 120)
            self.assertEqual("failed", snap["run"]["state"])
            self.assertIsNone(snap["health"]["at"])
            self.poll(T + 240, quote(T + 240, 1.85), event=dict(EVENT, sport=sport))
            self.assertFalse(desk.board(self.db, sport, T + 240)["moves"])

    def test_paced_continuity_requires_planned_consecutive_receipts(self):
        self.assertEqual(584, desk.interval_for(27, True))
        self.assertEqual(45, desk.interval_for(1, True))
        self.assertGreaterEqual(desk.interval_for(31, True) * 4000, 86400 * 31)
        self.poll(T, quote(T))
        with self.db:
            self.db.execute(
                "INSERT INTO runs VALUES(?,?,?,?)", (T, "complete", 27, T + 584)
            )
        self.poll(T + 584, quote(T + 584, 1.85))
        self.assertEqual(7.5, self.moves()[0]["drop"])
        with self.db:
            self.db.execute(
                "INSERT INTO runs VALUES(?,?,?,?)", (T + 584, "complete", 27, T + 1168)
            )
        self.poll(T + 1250, quote(T + 1250, 1.65))
        self.assertEqual(1, len(self.moves()))

    def test_schedule_survives_restart_and_includes_discovery(self):
        def scan(db, sport, poll, day):
            for _ in range(3):
                desk.reserve(db, T, True, "events")
            return [EVENT] if sport == "football" else []

        def batch(db, path, **kw):
            desk.reserve(db, T, True, path)
            return {"data": [entry(T, quote(T))]}

        with (
            patch.dict(desk.os.environ, INFERSPORTS_API_KEY="unused"),
            patch.object(desk, "discover", side_effect=scan),
            patch.object(desk, "request", side_effect=batch),
            patch.object(desk.time, "time", return_value=T),
        ):
            desk.sweep(self.db, None)
        self.db.close()
        self.db = desk.connect(self.path)
        run = desk.board(self.db, "football", T)["run"]
        self.assertEqual(
            ("complete", 7, T + 152), (run["state"], run["calls"], run["due"])
        )
        with (
            patch.object(desk.time, "time", return_value=T + 130),
            self.assertRaises(desk.Stop),
        ):
            desk.sweep(self.db, None)
        self.assertEqual(1, self.db.execute("SELECT count(*) FROM runs").fetchone()[0])

    def test_no_partial_batch_when_budget_insufficient(self):
        with self.db:
            self.db.executemany(
                "INSERT INTO calls VALUES(?,?,?)", [(T - 130, "events", 200)] * 4499
            )
        with (
            patch.dict(desk.os.environ, INFERSPORTS_API_KEY="unused"),
            patch.object(
                desk,
                "discover",
                side_effect=[[dict(EVENT, id=f"evt_{i}") for i in range(21)], []],
            ),
            patch.object(desk, "request") as send,
            patch.object(desk.time, "time", return_value=T),
            self.assertRaises(desk.Stop),
        ):
            desk.sweep(self.db, None)
        send.assert_not_called()
        self.assertEqual(21, desk.board(self.db, "football", T)["health"]["unpolled"])

    def test_provider_remaining_zero_defers_next_call_even_on_success(self):
        with (
            patch.object(desk.requests, "request") as send,
            patch.object(desk.time, "time", return_value=T),
            patch.dict(desk.os.environ, INFERSPORTS_API_KEY="unused"),
        ):
            send.return_value.status_code = 200
            send.return_value.headers = {
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": str(T + 3600),
            }
            send.return_value.json.return_value = {"data": []}
            self.assertEqual({"data": []}, desk.request(self.db, "events"))
            with self.assertRaises(desk.Stop):
                desk.reserve(self.db, T + 120, True)
            self.assertEqual(1, send.call_count)

    def test_planned_interval_accepts_change_since_last_receipt(self):
        self.poll(T, quote(T))
        with self.db:
            self.db.execute(
                "INSERT INTO runs VALUES(?,?,?,?)", (T, "complete", 27, T + 584)
            )
        self.poll(T + 584, quote(T + 150, 1.75))
        self.assertEqual([12.5], [m["drop"] for m in self.moves()])

    def test_failed_scan_between_two_paced_scans_breaks_continuity(self):
        self.poll(T, quote(T))
        with self.db:
            self.db.execute(
                "INSERT INTO runs VALUES(?,?,?,?)", (T, "complete", 27, T + 584)
            )
            self.db.execute("INSERT INTO sweeps VALUES(?,?)", (T + 420, "football"))
        self.poll(T + 584, quote(T + 580, 1.75))
        self.assertFalse(self.moves())

    def test_pacing_varies_with_all_league_slate(self):
        when = T
        attempts = []
        while when < T + desk.DAY * 2:
            cost = (8, 19, 26, 27, 32, 45, 70)[len(attempts) % 7]
            attempts.append((when, cost))
            self.assertLessEqual(
                sum(c for t, c in attempts if t > when - desk.DAY), desk.KEYED_CAP
            )
            when += desk.interval_for(cost, True)

    def test_pre_window_confirmation_context_excluded_from_board_counts(self):
        self.poll(T, quote(T), quote(T, book="sbobet"))
        self.poll(T + 90, quote(T + 90, 1.9), quote(T, book="sbobet"))
        self.poll(T + 180, quote(T + 90, 1.9), quote(T + 180, 1.85, book="sbobet"))
        board = desk.board(self.db, "football", T + 86400 + 120)
        self.assertEqual(["crown"], [m["book"] for m in board["leadIn"]])
        self.assertEqual(["sbobet"], [m["book"] for m in board["moves"]])
        self.assertEqual(["crown"], board["moves"][0]["leaders"])
        self.assertEqual(90, board["moves"][0]["lag"])
        self.assertFalse(desk.board(self.db, "basketball", T + 86400 + 120)["leadIn"])


class HalfTime(unittest.TestCase):
    def setUp(self):
        self.db = desk.connect(":memory:")
        self.addCleanup(self.db.close)

    def poll(self, t, *rows):
        desk.ingest(self.db, [EVENT], {"data": [entry(t, *rows)]}, t, t)

    def test_half_time_is_its_own_series_in_both_sports(self):
        for sport in desk.MARKETS:
            db = desk.connect(":memory:")
            self.addCleanup(db.close)
            e = dict(EVENT, sport=sport)
            ft = lambda t, p: quote(t, p)
            ht = lambda t, p: quote(t, p, period="half_time")
            desk.ingest(db, [e], {"data": [entry(T, ft(T, 2), ht(T, 2.5))]}, T, T)
            desk.ingest(db, [e], {"data": [entry(T + 90, ft(T, 2), ht(T + 60, 2.2))]}, T + 90, T + 90)
            (move,) = [m for m in desk.board(db, sport, T + 100)["moves"] if m["kind"] == "price" and m["side"] == "home"]
            self.assertEqual(("half_time", "2.5", "2.2"), (move["period"], move["old"], move["new"]))

    def test_a_half_time_line_never_moves_the_full_time_baseline(self):
        self.poll(T, quote(T, 2), quote(T, 1.5, period="half_time"))
        self.poll(T + 90, quote(T, 2), quote(T + 60, 1.4, period="half_time"))
        self.poll(T + 180, quote(T + 120, 1.8), quote(T + 60, 1.4, period="half_time"))
        moves = [m for m in desk.board(self.db, "football", T + 200)["moves"] if m["side"] == "home"]
        full = [m for m in moves if m["period"] == "full_time"]
        self.assertEqual([("2", "1.8")], [(m["old"], m["new"]) for m in full])

    def test_uk_comparison_is_full_time_only(self):
        rows = [
            {
                "market": "MATCH_ODDS",
                "bookmaker": "Bet365",
                "line": "",
                "odds_decimal": "1.9",
                "event_id": "loc",
                "side": "home",
                "captured_at": desk.iso(T + 50),
                "kickoff_at": desk.iso(EVENT_KICKOFF),
                "snapshot_kind": "live_capture",
            }
        ]
        base = dict(sport="football", kind="price", local_id="loc", market="1x2", line="", side="home", received=T, kickoff=EVENT_KICKOFF)
        full, half = dict(base, period="full_time"), dict(base, period="half_time")
        desk.compare([full, half], rows)
        self.assertEqual(1.9, full["uk"]["price"])
        self.assertIsNone(half["uk"])
