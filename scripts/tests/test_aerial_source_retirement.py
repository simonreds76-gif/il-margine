"""Exercise the actual publication refresh even when the old calendar is overdue."""
import importlib.util
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

scripts = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(scripts))
spec = importlib.util.spec_from_file_location("refresh_aerial", scripts / "refresh-aerial.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class RetirementTests(unittest.TestCase):
    def test_old_calendar_cannot_trigger_network_even_if_forced(self):
        now = datetime.now(timezone.utc)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            saved = {"observed_at": (now-timedelta(days=5)).isoformat(), "fixtures":[]}
            module.save(root/"data/aerial/calendar.json.gz",saved)
            with patch("socket.getaddrinfo",side_effect=AssertionError("Unexpected supplier access")), patch.object(
                    module,"recover_heights",return_value={}) as heights, patch.object(
                    module,"build",side_effect=ValueError("stale")) as build:
                with self.assertRaisesRegex(ValueError,"stale"):
                    module.refresh(root,now,online=True,force=True)
                self.assertFalse(heights.call_args.kwargs["online"])
                self.assertEqual(build.call_args.kwargs["calendar"],saved)
