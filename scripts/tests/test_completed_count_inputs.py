from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import check_completed_count_inputs as job


class CompletedInputsTests(unittest.TestCase):
    def test_saved_club_names_require_exact_source_id_and_home_score(self):
        fixture = {"date":"2026-10-25", "league":"epl","event_id":"401878766",
                   "home_team":"Hull City","home_id":"306","home_goals":1,
                   "away_team":"Brentford","away_id":"337","away_goals":1}
        self.assertEqual(job.model_names(dict(fixture, home_id="wrong"))["home_team"], "Hull City")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/"team-match-base.csv").write_text(
                "date,league,team,venue,home_team,away_team,goals_for,goals_against\n"
                "2026-10-25,epl,Hull,home,Hull,Brentford,1,1\n", encoding="utf8")
            get = Mock(side_effect=AssertionError("Unexpected detail request"))
            for score, expected in [(1, "VERIFIED"), (2, "UNVERIFIED")]:
                raw = dict(fixture, home_goals=score)
                checked = {"leagues":{"epl":{"status":"VERIFIED","completed":[raw,deepcopy(raw)]}}}
                with patch.object(job.reports, "check", return_value=checked):
                    result = job.refresh(folder, datetime.now(timezone.utc), get)
                block = result["leagues"]["epl"]
                self.assertEqual(block["status"], expected)
                if score == 1:
                    self.assertEqual([f["home_team"] for f in block["completed"]], ["Hull"])
                saved = json.loads((folder/"count-input-completed-check.json").read_text())
                self.assertEqual(saved,result)
            get.assert_not_called()
