"""Only goalkeeper saves signals go to Telegram (11 Dec 2026). Shots and Corners Fable 5.2 keep tracking privately,
and the Bet365 keeper check messages are not sent."""
from pathlib import Path

FLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/football-counts-vnext-shadow.yml").read_text("utf-8")


def test_shots_and_corners_are_tracked_but_not_sent():
    assert "team-shots-fable-shadow.py --notify" not in FLOW
    assert "corners-fable-shadow.py --notify" not in FLOW
    assert "python scripts/team-shots-fable-shadow.py" in FLOW
    assert "python scripts/corners-fable-shadow.py" in FLOW


def test_bet365_keeper_check_messages_are_not_sent():
    assert "gk-bet365-followup.py" not in FLOW


def test_goalkeeper_signals_still_go_out():
    assert "goalkeeper-saves-alerts.py --send" in FLOW
    assert "gk-saves-fable-shadow.py --notify" in FLOW
