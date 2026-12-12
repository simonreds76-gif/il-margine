from datetime import datetime, timezone
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_settlement_job as job


class ApprovedV1Keeper(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 12, 2, tzinfo=timezone.utc)
        self.start = datetime(2026, 12, 11, 19, 45, tzinfo=timezone.utc)
        self.pick = dict(venue="home", team="Udinese", home_team="Udinese", away_team="Frosinone",
                         contract_scope="named_player", bookmaker="Bet365", goalkeeper="Maduka Okoye")
        self.fact = {"keepers":{"home":{"name":"Maduka Okoye","saves":8,"source":"private-feed"}},
                     "home_saves":8,"count_sources":{"saves":"private-feed"}}

    def test_approved_named_keeper_and_team_keeper_use_the_right_contract(self):
        self.assertEqual(job.approved_keeper(self.pick,"serie-a",self.start,self.now,{},
                                            lambda *a:self.fact),(8,"private-feed"))
        team = dict(self.pick, contract_scope="team_goalkeeper_home", bookmaker="Grosvenor")
        self.assertEqual(job.approved_keeper(team,"serie-a",self.start,self.now,{},
                                            lambda *a:self.fact),(8,"private-feed"))

    def test_unapproved_missing_or_conflicting_keeper_remains_open(self):
        for fake in (None, {"keeper_pending":{"home":"approved keeper evidence disagrees"}},
                     {"keepers":{"home":{"name":"Maduka Okoye","saves":8,"source":"espn"}}}):
            with self.subTest(fake=fake), self.assertRaises(job.Pending):
                job.approved_keeper(self.pick,"serie-a",self.start,self.now,{},lambda *a:fake)
