"""Checks for the offline StatsHub comparison. The fixture rows use shadow CSV types."""
import unittest

from fable_checks.statshub_book_audit import summarize, verify


def quote(key, **fields):
    return dict(dict(key=key, source="statshub", book="Bet365", market="shots",
                     fixture="14", fixture_check="ok", before="", after="IMP-1",
                     old_value="", value="0", reason="joined", old_reason="absent-from-sheet"),
                **fields)


class BookAudit(unittest.TestCase):
    def test_separate_denominators_and_zero_result(self):
        audit = summarize([quote("1", before="IMP-1", old_value="0"), quote("2"),
                           quote("3", value="", reason="missing-player-stat"),
                           quote("4", after="", value="", reason="ambiguous-sheet-name")])
        total = audit["shots"]["all"]["total"]
        self.assertEqual(total["before"]["quote_to_id"], 0.25)
        self.assertEqual(total["before"]["id_to_result"], 1)
        self.assertEqual(total["after"]["quote_to_id"], 0.75)
        self.assertEqual(total["after"]["id_to_result"], 0.666667)
        self.assertEqual(total["after"]["with_result"], 2)
        self.assertEqual(total["after"]["result_pairs"], 1)
        self.assertEqual(total["after"]["unresolved"], {"ambiguous-sheet-name": 1})
        self.assertEqual(total["after"]["missing_results"], {"missing-player-stat": 1})

    def test_excluded_sheet_keeps_identity_only_and_empty_denominators(self):
        audit = summarize([quote("1", value="", fixture_check="shot-team-totals-differ",
                                 reason="shot-team-totals-differ")])
        full = audit["shots"]["all"]["books"]["Bet365"]
        self.assertIsNone(full["before"]["id_to_result"])
        self.assertEqual(full["after"]["id_to_result"], 0)
        passed = audit["shots"]["accepted"]["books"]["Bet365"]
        self.assertEqual(passed["quotes"], 0)
        self.assertIsNone(passed["after"]["quote_to_id"])

    def test_shots_define_roster_separate_from_extra_books_and_direct_prices(self):
        audit = summarize([quote("1", book="bet365"), quote("2", market="tackles"),
                           quote("3", book="Other", market="shots_on_target"),
                           quote("4", source="moviodds_bet365"), quote("5", book="Kambi")])
        self.assertEqual(audit["shots"]["all"]["total"]["quotes"], 2)
        books = audit["roster"]["all"]["books"]
        self.assertEqual(set(books), {"Bet365", "Kambi"})
        self.assertEqual(books["Bet365"]["quotes"], 2)
        self.assertEqual(audit["roster"]["all"]["total"]["after"]["result_pairs"], 1)
        self.assertEqual(audit["all_books"]["all"]["total"]["quotes"], 4)
        self.assertEqual(audit["extra_books"], ["Other"])

    def test_reject_duplicate_or_unverified_results_and_changed_grades(self):
        for rows in ([quote("1"), quote("1")], [quote("1", after="")],
                     [quote("1", fixture_check="held-sheet")], [quote("1", fixture="")],
                     [quote("1", before="IMP-1", old_value="2")],
                     [quote("1", book="")], [quote("1", source="moviodds_bet365")]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                summarize(rows)

    def test_expose_identity_losses_and_switches(self):
        audit = summarize([quote("1", before="IMP-2"),
                           quote("2", before="IMP-1", old_value="1", after="", value="")])
        total = audit["shots"]["all"]["total"]
        self.assertEqual(total["lost_ids"], 1)
        self.assertEqual(total["reassigned"], 1)
        self.assertEqual(total["lost_results"], 1)

    def test_missing_or_mismatched_control_fails_the_recount(self):
        audit = summarize([quote("1")])
        old = dict(quotes=1, with_id=0, with_result=0)
        new = dict(quotes=1, with_id=1, with_result=1)
        controls = [dict(group=group, before=old, after=new)
                    for group in (["statshub"], ["statshub", "Bet365"])]
        verify(audit, controls)
        with self.assertRaises(ValueError):
            verify(audit, controls[:1])
        controls[1]["after"] = dict(new, with_result=0)
        with self.assertRaises(ValueError):
            verify(audit, controls)
