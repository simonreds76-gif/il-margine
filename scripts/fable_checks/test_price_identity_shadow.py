"""Offline contracts for the price-to-ID audit. No external files or network."""
import unittest

from fable_checks.price_identity_shadow import Accounts, Index, result_for, unique_observations
from football_identity_review import fingerprint


def person(native, name, club="H", sid=None):
    return dict(name=name, status="confirmed", ids={"feed": native, "statshub": sid},
                clubs=[dict(club=club, status="confirmed", **{"from": "2026-01-01"})], spellings=[])


def quote(**changes):
    row = dict(kind="price", source="statshub", book="Bet365", name="Enzo Fernandez",
               scope="epl", source_event="S", source_player="8", club_text="Home",
               kickoff="2026-12-11T12:00:00Z", captured_at="2026-12-11T11:10:00Z",
               capture_kind="fixture", market="shots", line=1.5, side="over",
               decimal_odds=2.2, offset_minutes=-50)
    return {**row, **changes}


class Prices(unittest.TestCase):
    def setUp(self):
        self.people = {"P": person(7, "Enzo Fernández", sid="8"), "Q": person(9, "Alex", "A")}
        self.sheet = {"H": [(7, "Enzo F.")], "A": [(9, "Alex")]}

    def choose(self, row=None, **changes):
        data = dict(source="statshub", source_id="8", name="Enzo Fernandez",
                    club="H", kickoff=quote()["kickoff"], player=None, reason="absent-from-sheet")
        idx = Index(self.people, changes.pop("blocked", set()))
        return idx.match({**data, **changes}, self.sheet if row is None else row)

    def test_scoped_source_id_and_map_name_after_unique_verified_sheet(self):
        self.assertEqual(self.choose()[:2], ("P", "H"))
        self.assertIsNone(self.choose(club="A")[0])
        self.assertIsNone(self.choose(name="Alex")[0])
        self.assertIsNone(self.choose(row={"H": [(2,"Other")], "A": [(9,"Alex")]})[0])

    def test_dispute_collision_and_same_name_on_both_sides_stay_unlinked(self):
        for field in [fingerprint("P","id","statshub","8"),
                      fingerprint("P","spelling","statshub","Enzo Fernandez","H")]:
            self.assertIsNone(self.choose(blocked={field})[0])
        self.people["Q"]["ids"]["statshub"] = "8"
        self.assertIsNone(self.choose()[0])
        self.people["Q"]["ids"]["statshub"] = "9"
        self.people["Q"]["name"] = "Enzo Fernandez"
        self.assertIsNone(self.choose()[0])
        self.assertIsNone(self.choose(reason="held-sheet")[0])

    def test_club_spells_and_source_ids_do_not_cross_sources_or_transfers(self):
        self.people["P"]["clubs"][0]["to"] = "2026-12-10"
        self.assertIsNone(self.choose()[0])
        self.people["P"]["clubs"][0].pop("to")
        self.people["P"]["spellings"] = [dict(text="Enzo Junior", source="statshub",
            status="probable", club="H", first_seen="2026-12-10")]
        self.assertIsNone(self.choose(source="moviodds_bet365", name="Enzo Junior",source_id=None)[0])
        self.assertIsNone(self.choose(source_id="999")[0])

    def test_no_reassignment_or_future_alias(self):
        self.people["P"]["spellings"] = [dict(text="E Fernandez", source="bet365", status="probable",
                                              club="H", first_seen="2026-12-12")]
        self.assertIsNone(self.choose(name="E Fernandez",source="moviodds_bet365",source_id=None)[0])
        self.people["P"]["spellings"][0]["first_seen"]="2026-12-10"
        self.assertEqual(self.choose(name="E Fernandez",source="moviodds_bet365",source_id=None)[0],"P")
        self.assertIsNone(self.choose(player="Q",linked_club="A",reason="verified-sheet",status="probable")[0])

    def test_merge_survivors_only_and_never_a_held_or_cyclic_identity(self):
        self.people["old"] = {**person(20, "Other", sid="8"), "merged_into":"P"}
        self.people["P"]["ids"].pop("statshub")
        self.assertEqual(self.choose()[0],"P")
        self.people["P"]["merged_into"]="old"
        self.assertIsNone(self.choose()[0])

    def test_contract_side_line_poll_time_and_source_survive_deduplication(self):
        q=quote()
        raw=[q,q,quote(side="under"),quote(line=2.5),quote(captured_at="2026-12-11T11:11:00Z"),
             quote(source="moviodds_bet365",price_ts="2026-12-11T07:00:00Z"),
             quote(source="oddsdirect_bet365"),quote(offset_minutes=0,captured_at=q["kickoff"])]
        rows, counts=unique_observations(raw)
        self.assertEqual((len(rows),counts["duplicates"],counts["late"]),(6,1,1))
        rows,counts=unique_observations([q,quote(decimal_odds=3.0)])
        self.assertEqual((len(rows),counts["conflicts"]),(0,1))

    def test_player_result_needs_exact_match_side_minutes_and_agreeing_market(self):
        f=dict(native_club=5,started=False,minutes=24,shots=0)
        self.assertEqual(result_for(f,5,"shots","agree"),(0,"joined"))
        for bad,team,status in [(f,4,"agree"),(f,5,"differ"),({**f,"minutes":0},5,"agree"),({},5,"agree")]:
            self.assertIsNone(result_for(bad,team,"shots",status)[0])

    def test_quote_and_player_fixture_denominators_are_distinct(self):
        stats=Accounts()
        for key,pid,value in [("first","P",0),("first","P",0),("second","Q",None),("third",None,None)]:
            stats.add(key,pid,value)
        r=stats.report()
        self.assertEqual((r["quotes"],r["with_id"],r["with_result"]),(4,3,2))
        self.assertEqual((r["player_fixtures"],r["identified_player_fixtures"]),(3,2))
        self.assertEqual((r["quote_to_id"],r["id_to_result"]),(0.75,0.666667))
        self.assertIsNone(Accounts().report()["id_to_result"])

    def test_comma_reversal_is_exact_and_does_not_allow_partial_names(self):
        self.assertEqual(self.choose(name="Fernandez, Enzo")[0], "P")
        for text in ("Fernandez", "E Fernandez", "Enzo, Fernandez", "Enzo, X, Fernandez"):
            self.assertIsNone(self.choose(name=text)[0])

    def test_ambiguous_promoted_source_ids_are_held(self):
        from fable_checks.price_identity_shadow import quarantine
        names = [dict(source="statshub", source_id="8", name="A"),
                 dict(source="statshub", source_id="8", name="B")]
        proposals = {0:("P","H","map-name-sheet"), 1:("Q","H","map-name-sheet")}
        quarantine(dict(enumerate(names)), proposals)
        self.assertEqual({v[0] for v in proposals.values()}, {None})

    def test_result_exclusion_is_reported_without_inflating_name_gains(self):
        from fable_checks.price_identity_shadow import report
        import tempfile
        from pathlib import Path
        q = dict(quote(),key="q",price=2.2,fixture="F",stated_club="H",fixture_check="shot-team-totals-differ",
                 before=None,after="P",rule="map-name-sheet",old_value=None,value=None,
                 old_reason="shot-team-totals-differ",reason="shot-team-totals-differ")
        with tempfile.TemporaryDirectory() as folder:
            audit=report([q],Path(folder))
            self.assertEqual(audit["changed_quotes"],{"id_only_excluded":1})
            self.assertEqual(audit["coverage"][0]["after"]["with_result"],0)
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                report([q, q],Path(folder))

    def test_conflicting_ticks_do_not_count_as_duplicates(self):
        rows, counts = unique_observations([quote(),quote(decimal_odds=3.0),quote(side="under"),quote(side="under")])
        self.assertEqual((len(rows),counts["conflict_rows"],counts["duplicates"]),(1,2,1))

    def test_verified_coverage_uses_canonical_fixture_id_once_across_books(self):
        from fable_checks.price_identity_shadow import report
        import tempfile
        from pathlib import Path
        q = dict(quote(), key="q", fixture="F", stated_club="H", fixture_check="ok",
                 before=None, after="P", rule="map-name-sheet", old_value=None, value=0,
                 old_reason="absent-from-sheet", reason="joined", price=2.2)
        with tempfile.TemporaryDirectory() as folder:
            audit=report([q, dict(q, key="q2", book="Kambi", source_player=None)],Path(folder))
            self.assertEqual(audit["accepted_fixtures"]["after"]["with_result"],2)
            self.assertEqual(audit["canonical_result_players"],{"before":0,"after":1,"added":1,"lost":0})
            self.assertIsNone(audit["bet365_agreement"]["total"]["agreement_rate"])

    def test_duplicate_native_identity_on_opposing_side_is_not_new_evidence(self):
        self.assertIsNone(self.choose({"H":[(7,"Enzo F.")],"A":[(7,"Enzo F.") ]})[0])
