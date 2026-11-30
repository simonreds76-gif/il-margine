import unittest
from datetime import timedelta

from penalty_scan_clock import decision, due_slot, reason, timestamp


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

    def test_window_boundaries(self):
        self.assertIsNone(due_slot(self.at("10:14")))
        self.assertEqual(due_slot(self.at("10:15")), self.at("10:10"))
        self.assertEqual(due_slot(self.at("22:52")), self.at("22:40"))
        self.assertEqual(due_slot(self.at("23:07")), self.at("22:40"))
        self.assertIsNone(due_slot(self.at("23:25")))
