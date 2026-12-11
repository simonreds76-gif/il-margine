import tempfile
from contextlib import closing
import unittest
from pathlib import Path
import sqlite3

from fable_forward import append, choose_observations, history_before, reconcile_tackles, supports_primary, with_theo
from fable_forward_inputs import prop_observations, value_observations


FIXTURE = {"id": "8", "tournamentId": 7, "home": "Arsenal", "away": "Real Madrid",
           "start": 1796846400}
COLUMNS = ["eventId", "playerId", "playerName", "teamName", "statType", "line", "oddsType", "books"]
AT = "2026-12-09T19:30:00Z"


class ForwardInputs(unittest.TestCase):
    def test_fixture_prices_keep_book_side_and_actual_offset(self):
        doc = dict(fixture=FIXTURE, at=AT, offsetMinutes=60, source="StatsHub prop screener", status="done", columns=COLUMNS,
                   rows=[[8, 12, "Arda GÃ¼ler", "Real Madrid", "totalTackle", 1.5, "over", {"Bet365": 1.90}],
                         [8, 12, "Arda GÃ¼ler", "Real Madrid", "totalTackle", 1.5, "under", {"Bet365": 2.0}]])
        rows = list(prop_observations(doc, "fixture"))
        self.assertEqual([(r["scope"], r["market"], r["side"], r["book"], r["decimal_odds"]) for r in rows],
                         [("champions-league","tackles","over","Bet365",1.9),("champions-league","tackles","under","Bet365",2.0)])
        self.assertEqual(rows[0]["offset_minutes"], -30)
        self.assertEqual(rows[0]["scheduled_offset_minutes"], 60)
        doc["rows"][0][0] = 9
        with self.assertRaisesRegex(ValueError, "fixture"):
            list(prop_observations(doc, "fixture"))

    def test_value_markets_keep_both_sides_and_selected_theo_horizon(self):
        rec = dict(k="12_shots_1.5_8", pid=12, mid=8, ko=FIXTURE["start"], comp=7, player="Arda GÃ¼ler",
                   team="Real Madrid", home="Arsenal", away="Real Madrid", market="shots", line=1.5, at=AT,
                   books=[["Bet365",2.4,1.7,False]],
                   models=[dict(name="player-shots-model3",fo=2.1,fu=1.92,w={"S":[0.8,2.2]})],
                   scan=dict(fair=2.2,model="player-shots-model3",h="short",edge=9.090909))
        rows = list(value_observations(dict(at="2026-12-09T20:08:00Z", rows=[rec])))
        self.assertEqual([(r["side"],r["decimal_odds"]) for r in rows if r["kind"]=="price"],
                         [("over",2.4),("under",1.7)])
        self.assertTrue(all(r["captured_at"]==AT for r in rows))
        selected = [r for r in rows if r["kind"]=="theo" and r["theo_selected"]]
        self.assertEqual([(r["side"],r["decimal_odds"]) for r in rows if r["kind"]=="theo" and r["theo_horizon"]=="short"], [("over",2.2)])
        self.assertEqual([(r["side"],r["decimal_odds"],r["theo_horizon"]) for r in selected],
                         [("over",2.2,"short")])

    def test_sweep_completion_is_conservative_and_ambiguous_prices_are_quarantined(self):
        base = dict(at=AT, source="statshub prop screener (logged-in website)", columns=COLUMNS,
                    fixtures=[FIXTURE],rows=[[8,12,"GÃ¼ler","Real Madrid","shots",1.5,"over",{"Bet365":2.4}]])
        one, = prop_observations(base, "sweep")
        later, = prop_observations(dict(base,at="2026-12-09T20:00:00Z"), "sweep")
        two = dict(one, decimal_odds=2.5)
        valid, conflicts, late = choose_observations([one,one,two,later])
        self.assertFalse(valid)
        self.assertEqual(len(conflicts),1)
        self.assertEqual(len(late),1)

    def test_primary_accepts_verified_sheet_and_holds_dated_registry(self):
        self.assertTrue(supports_primary("confirmed","verified-sheet"))
        self.assertTrue(supports_primary("probable","verified-sheet"))
        self.assertFalse(supports_primary("probable","dated-registry"))
        self.assertFalse(supports_primary("probable","repeated-near-match"))
        self.assertFalse(supports_primary("review","verified-sheet"))

    def test_tackles_reconcile_both_team_totals_and_hold_missing_or_duplicate_rows(self):
        rows = [{"event_id":1,"player_id":2,"team_id":3,"total_tackle":1},
                {"event_id":1,"player_id":4,"team_id":5,"total_tackle":2}]
        self.assertEqual(reconcile_tackles(1,(3,5),rows,{"home":{"total_tackles":1},"away":{"total_tackles":2}}),"agree")
        self.assertEqual(reconcile_tackles(1,(3,5),rows,{"home":{"total_tackles":1},"away":{"total_tackles":3}}),"differ")
        self.assertEqual(reconcile_tackles(1,(3,5),rows+[rows[0]],{"home":{"total_tackles":2},"away":{"total_tackles":2}}),"unavailable")

    def test_t50_flags_both_actual_times_and_never_substitutes_descriptive_theo(self):
        row = dict(key="p", fixture="8", player_identity_id="IMP-000001", market="shots", line=1.5, side="over",
                   kind="price", book="Bet365", price=2.4, capture_label="T-50", capture_kind="fixture",
                   captured_at="2026-12-09T19:10:00Z",offset_minutes=-50)
        daily = dict(row, key="t", kind="theo", book="Theo", price=2.2, capture_kind="value-bets",
                     capture_label="daily-value-bets", captured_at="2026-12-09T18:00:00Z", offset_minutes=-120,
                     theo_selected=True,theo_schema=2)
        qualified = dict(daily,key="tp",capture_kind="value-fixture",capture_label="T-50",
                         captured_at="2026-12-09T19:13:00Z",offset_minutes=-47)
        a,=with_theo([row,daily])
        self.assertEqual(a["t50_status"],"theo-missing")
        self.assertIsNone(a["theo_t50_fair_odds"])
        self.assertEqual(a["theo_descriptive_at"],daily["captured_at"])
        stale,=with_theo([row,dict(daily,theo_schema=1)])
        self.assertIsNone(stale["theo_descriptive_at"])
        b,=with_theo([row,daily,qualified])
        self.assertEqual(b["t50_status"],"eligible")
        self.assertEqual((b["bet365_t50_captured_at"],b["theo_t50_captured_at"]),(row["captured_at"],qualified["captured_at"]))
        c,=with_theo([row,dict(qualified,offset_minutes=-38,captured_at="2026-12-09T19:22:00Z")])
        self.assertEqual(c["t50_status"],"theo-outside")

    def test_start_history_requires_both_three_hours_and_evidence_present(self):
        old=dict(date="2026-12-08",kickoff="2026-12-08T19:00:00Z",available_at="2026-12-08T22:03:00Z",
                 minutes=83,started=True,stat_value=2)
        late_identity=dict(old,available_at="2026-12-09T19:31:00Z")
        too_recent=dict(old,kickoff="2026-12-09T18:00:00Z",available_at="2026-12-09T19:20:00Z")
        self.assertEqual(history_before([old,late_identity,too_recent],AT),[old])

    def test_append_only_retry_and_outcome_conflict_cannot_overwrite(self):
        with tempfile.TemporaryDirectory() as work:
            with closing(sqlite3.connect(Path(work)/"forward.sqlite3")) as db:
                row = {"key":"q","date":"2026-12-09","fixture":"101","kind":"price","book":"Bet365",
                       "market":"shots","side":"over","line":1.5,"price":2.4,"captured_at":AT,
                       "player_identity_id":"IMP-000001","native_player":42,"native_club":5,
                       "outcome_value":2,"offset_minutes":-30}
                self.assertEqual(append(db,[row]),(1,0))
                self.assertEqual(append(db,[row]),(0,0))
                self.assertEqual(append(db,[dict(row,outcome_value=3)]),(0,1))
                self.assertEqual(db.execute("select outcome_value from observations").fetchone(),(2,))


if __name__ == "__main__":
    unittest.main()
