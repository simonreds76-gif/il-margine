"""Goalkeeper saves signals go to Telegram, and from 30 Dec 2026 Shots Fable 5.2 as paper while it is in profit (its own
script decides). Corners Fable 5.2 keeps tracking privately, and the Bet365 keeper check messages are not sent."""
from pathlib import Path

FLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/football-counts-vnext-shadow.yml").read_text("utf-8")


def test_shots_are_sent_once_and_only_after_the_record_is_saved():
    assert FLOW.count("team-shots-fable-shadow.py --notify") == 1
    assert FLOW.index("bash scripts/ci-safe-push.sh golden-with-speed-insights") < FLOW.index("team-shots-fable-shadow.py --notify")


def test_corners_are_tracked_but_not_sent():
    assert "corners-fable-shadow.py --notify" not in FLOW
    assert "python scripts/team-shots-fable-shadow.py" in FLOW
    assert "python scripts/corners-fable-shadow.py" in FLOW


def test_bet365_keeper_check_messages_are_not_sent():
    assert "gk-bet365-followup.py" not in FLOW


def test_goalkeeper_signals_still_go_out():
    assert "goalkeeper-saves-alerts.py --send" in FLOW
    assert "gk-saves-fable-shadow.py --notify" in FLOW
