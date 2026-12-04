import unittest
from datetime import timedelta

from penalty_scan_clock import board_slot, decision, due_slot, lineup_covered, lineup_reason, recovery_mode, reason, timestamp


class PenaltyClockTests(unittest.TestCase):
    def at(self, hhmm):
        return timestamp("2026-11-28T" + hhmm + ":00Z")

    def run_record(self, start, finish, status="completed", title="Goalscorer Hot Live Poll", conclusion="success"):
        return {"event": "workflow_dispatch", "created_at": self.at(start).isoformat(),
                "updated_at": self.at(finish).isoformat(), "status": status,
                "conclusion": conclusion, "display_title": title}

    def result(self, now, saved, runs, **coverage):
        now = self.at(now)
        ledger = {"updated_at": self.at(saved).isoformat(), "coverage": {"stalled": 0, "failed_discovery_days": [], **coverage}}
        return decision(due_slot(now), now, ledger, runs)

    def test_real_saturday_gap_and_recovered_scan(self):
        morning = self.run_record("10:30", "10:31")
        evening = self.run_record("18:13", "18:15")
        for check in ["10:52", "11:22", "12:22", "16:52", "17:52"]:
            self.assertEqual(self.result(check, "10:30", [morning]), "recover")
        self.assertEqual(self.result("18:22", "18:14", [evening, morning]), "already covered")
        self.assertEqual(self.result("18:52", "18:14", [evening, morning]), "recover")

    def test_green_job_without_current_evidence_and_failure_after_write(self):
        self.assertEqual(self.result("17:22", "10:30", [self.run_record("17:12", "17:13")]), "recover")
        failed = self.run_record("17:12", "17:13", conclusion="failure")
        self.assertEqual(self.result("17:22", "17:12", [failed]), "recover")
        self.assertEqual(self.result("17:22", "17:12", [self.run_record("17:12", "17:13")], stalled=1), "recover")

    def test_evidence_review_does_not_repeat_a_completed_scan(self):
        receipt = [self.run_record("17:12", "17:13")]
        coverage = dict(stalled=1, operational_stalled=0, evidence_review=1)
        self.assertEqual(self.result("17:22","17:12",receipt,**coverage),"already covered")
        self.assertEqual(self.result("17:22","17:12",[],**coverage),"recover")
        self.assertEqual(self.result("17:22","17:12",receipt,**coverage,shared_evidence_errors=["unresolved_player_timeline"]),"recover")
        self.assertEqual(self.result("17:22","17:12",receipt,**coverage,failed_discovery_days=["20261128"]),"recover")

    def test_worker_overlap_and_bounded_retry(self):
        slot = due_slot(self.at("17:22"))
        active = self.run_record("17:15", "17:16", "in_progress", conclusion=None)
        self.assertEqual(self.result("17:22", "10:30", [active]), "worker active")
        failed = self.run_record("17:15", "17:18", title=reason(slot), conclusion="failure")
        self.assertEqual(self.result("17:22", "10:30", [failed]), "recover")
        self.assertEqual(self.result("17:22", "10:30", [failed, failed]), "recovery already attempted")

    def test_penalty_only_cannot_cover_lineups_and_later_penalty_failure_does_not_repeat_pricing(self):
        slot = self.at("20:10")
        now = self.at("20:23")
        ledger = {"updated_at":self.at("20:18").isoformat(), "coverage":{"stalled":0,"failed_discovery_days":[]}}
        penalty = self.run_record("20:16","20:19",title=reason(slot))
        self.assertEqual(recovery_mode(slot, now, ledger, [penalty], lambda _: self.fail()), "lineups")
        partial = dict(self.run_record("20:14","20:20",conclusion="failure"), id=12)
        steps = [{"name":n, "conclusion":"success", "started_at":self.at("20:17").isoformat()} for n in
                 ["Run hosted hot live poll", "Upload Fair Odds Lab artifacts to Vercel Blob"]]
        jobs = [{"name":"live-poll","steps":steps}]
        self.assertIsNone(recovery_mode(slot, now, ledger, [penalty,partial], lambda _: jobs))
        self.assertEqual(recovery_mode(slot, now, ledger, [partial], lambda _: jobs), "penalties")
        steps[1]["conclusion"] = "skipped"
        self.assertFalse(lineup_covered(slot,[partial],lambda _: jobs))

    def test_archive_alone_is_insufficient_and_lineup_retries_are_bounded(self):
        slot, now = self.at("20:10"), self.at("20:23")
        ledger = {"updated_at":self.at("20:18").isoformat(), "coverage":{"stalled":0,"failed_discovery_days":[]}}
        run = dict(self.run_record("20:12","20:18",title=lineup_reason(slot)),id=12)
        archive = lambda _: [{"name":"match-evidence / archive","steps":[]}]
        self.assertEqual(recovery_mode(slot,now,ledger,[run],archive),"lineups")
        self.assertIsNone(recovery_mode(slot,now,ledger,[run,run],archive))
        self.assertIsNone(recovery_mode(slot,now,ledger,[dict(run,status="queued")],archive))

    def test_morning_refresh_uses_its_own_publication_and_never_dispatches_penalties(self):
        slot = self.at("06:45")
        self.assertIsNone(board_slot(self.at("07:04")))
        self.assertEqual(board_slot(self.at("07:05")), slot)
        self.assertEqual(board_slot(self.at("10:15")), self.at("10:10"))
        run = dict(self.run_record("06:54","07:01"),id=103)
        steps = [{"name":name, "conclusion":"success", "started_at":self.at("06:57").isoformat()}
                 for name in ["Refresh expected lineups + public/shadow board", "Upload Fair Odds Lab artifacts to Vercel Blob"]]
        self.assertIsNone(recovery_mode(slot,self.at("07:22"),{},[run],lambda _: [{"name":"refresh","steps":steps}]))
        self.assertEqual(recovery_mode(slot,self.at("07:22"),{},[],lambda _: []),"lineups")

    def test_window_boundaries(self):
        self.assertIsNone(due_slot(self.at("10:14")))
        self.assertEqual(due_slot(self.at("10:15")), self.at("10:10"))
        self.assertEqual(due_slot(self.at("22:52")), self.at("22:40"))
        self.assertEqual(due_slot(self.at("23:07")), self.at("22:40"))
        self.assertIsNone(due_slot(self.at("23:25")))
