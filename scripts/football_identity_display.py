"""Project the private queue onto names on the saved Lab and signal boards."""

from collections import defaultdict
import csv
import json
import re

from football_identity_names import folded, valid_text
from football_identity_review import fingerprint, is_open, kickoff


SIGNAL_FILES = (
    "data/goalkeeper-saves/gk-saves-v1-shadow-signals.csv",
    "data/goalkeeper-saves/gk-saves-v1-candidates.csv",
    "data/goalkeeper-saves/gk-saves-v1-provisional.csv",
    "data/goalkeeper-saves/gk-saves-fable-shadow.csv",
    "data/goalkeeper-saves/gk-saves-fable-candidates.csv",
    "data/assist-value/assist-value-shadow-board.csv",
    "data/assist-value/assist-value-shadow-signals.csv",
)
PLAYER_KINDS = {"bet365-player", "statshub-player", "prop-player", "club-conflict", "missing-player-id"}
PITCH_KINDS = {"pitchapi-player", "pitchapi-log-bridge", "pitchapi-old-log-collision"}
PLACEHOLDERS = {"goalkeeper", "home goalkeeper", "away goalkeeper", "unknown", "tbc", "pending"}


def board_name(value):
    if not valid_text(value):
        return None
    name = folded(value)
    if name not in PLACEHOLDERS and not re.fullmatch(r"(?:no|shirt|number) \d+", name):
        return name


def club_lookup(clubs):
    aliases = defaultdict(set)
    for cid, club in clubs.items():
        if club.get("status") in {"resolved", "merged", "review", "rejected"} or club.get("merged_into"):
            continue
        aliases[folded(cid)].add(cid)
        for name in [club.get("name"), *(s.get("text") for s in club.get("spellings", [])
                                         if s.get("status") == "confirmed")]:
            if name:
                aliases[folded(name)].add(cid)

    def key(name):
        name = folded(name) if name else None
        if name in aliases:
            values = aliases[name]
            return next(iter(values)) if len(values) == 1 else None
        return name

    return key


def saved_signals(root):
    """Read presentation records only; market history and raw capture files stay outside the index."""
    for name in SIGNAL_FILES:
        path = root / name
        if path.is_file():
            with path.open(encoding="utf-8-sig", newline="") as stream:
                yield from csv.DictReader(stream)
    monitor = root / "data/goalscorer/goalscorer-monitor-snapshot.json"
    if monitor.is_file():
        yield from json.loads(monitor.read_bytes())["live_bets"]


def displayed_players(lab, signals, club_key):
    visible = defaultdict(set)

    def add(at, club, opponent, value):
        at, club, name = kickoff(at), club_key(club), board_name(value)
        if at and club and name:
            visible[at, club, name].add(club_key(opponent))

    for item in lab["fixtures"]:
        teams = item["teams"]
        if len(teams) != 2:
            continue
        for team, opponent in (teams, teams[::-1]):
            names = [player.get("name") for player in team["players"]] + team.get("substitutes", [])
            for name in names:
                add(item["kickoffUtc"], team["name"], opponent["name"], name)

    for signal in signals:
        team = signal.get("team") or signal.get("role_team")
        home, away = signal.get("home_team"), signal.get("away_team")
        other = signal.get("opponent") or (away if club_key(team) == club_key(home) else home)
        add(signal.get("kickoff_at") or signal.get("kickoff_utc") or signal.get("kickoff"),
            team, other, signal.get("goalkeeper") or signal.get("player_name") or signal.get("player"))
    return visible


def sheet_players(pitch):
    players = defaultdict(set)
    for game in pitch.get("fixtures", []):
        start = kickoff(game.get("time_utc"))
        for side, other in (("home", "away"), ("away", "home")):
            sheet = game.get(side) or {}
            for player in sheet.get("starters", []) + sheet.get("subs", []):
                if start and player.get("id"):
                    players[str(player["id"])].add((start, game.get(f"{side}_team"), game.get(f"{other}_team"),
                                                    player.get("name")))
    return players


def review_names(key, row, sheets, starts):
    kind = row["kind"]
    if kind in PITCH_KINDS:
        ids = row.get("claimants", []) if kind == "pitchapi-old-log-collision" else [key.partition("/")[2]]
        for player in ids:
            yield from (entry for entry in sheets.get(str(player), ()) if entry[0] in starts)
        return
    if kind == "spot-check":
        link = row["link"]
        if link.get("entity") != "player":
            return
        club, other, name = link.get("club_id") or link.get("club"), None, link.get("spelling") or link.get("name")
    elif kind in PLAYER_KINDS:
        side = row.get("side")
        opponent = {"home": "away", "away": "home"}.get(side)
        club, other = row.get("club") or row.get(side), row.get(opponent)
        name = row.get("text") or row.get("player_name") or row.get("name")
    else:
        return
    for start in starts:
        yield start, club, other, name


def displayed_report(report, review, lab, clubs, pitch, signals=()):
    """Count people per club, holding on to the kickoff times of their visible decisions."""
    club_key = club_lookup(clubs)
    visible = displayed_players(lab, signals, club_key)
    sheets = sheet_players(pitch)
    scheduled, labels = defaultdict(set), {}
    for key, row in review.items():
        if not is_open(row):
            continue
        times = report["scheduled"].get(fingerprint(key))
        if not times:
            continue
        starts = {value for t in times if (value := kickoff(t))}
        for at, team, opponent, text in review_names(key, row, sheets, starts):
            club, name = club_key(team), board_name(text)
            opponents = visible.get((at, club, name))
            if opponents and (not opponent or club_key(opponent) in opponents):
                person = fingerprint("displayed-player", club, name)
                scheduled[person].add(at.isoformat())
                labels.setdefault(person, f"{text} ({(clubs.get(club) or {}).get('name') or team})")
    return dict(report, scheduled={key: sorted(times) for key, times in scheduled.items()}, names=labels)
