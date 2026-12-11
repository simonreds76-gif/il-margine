"""GK scan keeps going when Odds-API.io fixture discovery fails (11 Dec 2026, 21:45 UK scan lost).

1. The failure message names the HTTP status (never the key or URL).
2. The scan falls back to the fixtures saved by the last good discovery, so Grosvenor and Bet365 keeper prices
   are still read and GK signals can still go out.
"""
import importlib.util
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import requests

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("gk_capture_fallback", SCRIPTS / "goalkeeper-saves-capture.py")
cap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cap)

NOW = datetime(2026, 12, 11, 21, 54, tzinfo=timezone.utc)


def http_error(code):
    response = Mock(status_code=code)
    return requests.HTTPError("https://api.example/events?apiKey=SECRET", response=response)


class Message(unittest.TestCase):
    def test_failure_names_the_status_but_never_the_key(self):
        text = str(cap.DiscoveryFailure(1, http_error(429)))
        self.assertIn("429", text)
        self.assertNotIn("SECRET", text)
        self.assertNotIn("http", text.casefold().replace("httperror", ""))


class Fallback(unittest.TestCase):
    previous = {"selected_events": [
        {"id": "71945480", "competition": "Italy - Serie A", "home": "US Lecce", "away": "Sassuolo Calcio",
         "kickoff_at": "2026-12-12T17:00:00Z"},
        {"id": "71945298", "competition": "Italy - Serie A", "home": "Como", "away": "Bologna",
         "kickoff_at": "2026-12-11T19:45:00Z"},
        {"id": "", "competition": "Italy - Serie A", "home": "X", "away": "Y", "kickoff_at": "2026-12-12T18:00:00Z"}]}

    def test_last_good_fixtures_that_have_not_started_come_back_in_the_discovery_shape(self):
        events = cap.fallback_events(self.previous, NOW)
        self.assertEqual([e["id"] for e in events], ["71945480"])
        self.assertEqual(events[0]["league"], "Italy - Serie A")
        self.assertEqual(events[0]["date"], "2026-12-12T17:00:00Z")
        selected = cap.supported_events(events, max_events=30, kickoff_within_minutes=1440, now=NOW)
        self.assertEqual([e["id"] for e in selected], ["71945480"])

    def test_nothing_saved_means_no_fallback(self):
        self.assertEqual(cap.fallback_events({}, NOW), [])


if __name__ == "__main__":
    unittest.main()
