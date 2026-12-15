"""Verify news attempts in source order and add independently checked match context."""
import json
import re

import requests

from football_feed_consumers import fixture_teams
from penalty_match_reports import MatchReports, checked_summary, matches_team, squad_and_changes
from penalty_news_pitch import pitch_context
from penalty_weekly import LEAGUES, UK, align_takers, clock, normalized, participants, read_feed, require, review_outcomes, saved_match, saved_matches, verified_incidents
from soccer_data_feed import Pending, dt, opaque


MATCH_REPORT_OUTCOMES = {"scored": {"scored"}, "saved": {"saved", "missed"},
                         "missed": {"missed"}, "woodwork": {"hit woodwork", "missed"}}


def load_listed(root, league):
    prefix = "" if league == "serie-a" else league + "-"
    path = root / f"{prefix}penalty-duty-live-review.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))["rows"]
    except (FileNotFoundError, KeyError, ValueError):
        return []


def roster_matches(squad, name):
    # A listed name can have a quoted alias, e.g. Antonio "Toni" Martínez.
    alias = re.fullmatch(r'[^"]*"([^"]+)"(.*)', name)
    keys = {normalized(name)}
    if alias:
        keys.add(normalized(" ".join(alias.groups())))
    people = [(p["id"], normalized(p["name"])) for p in squad["starters"] + squad["subs"]]
    exact = [pid for pid, full in people if full in keys]
    if exact:
        return exact
    # Commentary sometimes clips a full surname. Require a unique, multiword prefix.
    return [pid for pid, full in people
            if any(" " in key and full.startswith(key + " ") for key in keys)]


def listed_context(rows, date, sides, side, player, lineup, moves, instant):
    opponent = "away" if side == "home" else "home"
    orders = {tuple(row.get(slot + "_pre_match") or "" for slot in ("primary", "secondary", "tertiary"))
              for row in rows if row.get("date") == date and row.get("actual_taker")
              and normalized(row["actual_taker"]) == player
              and matches_team(row.get("team") or "", sides[side]["team"])
              and matches_team(row.get("opponent") or "", sides[opponent]["team"])}
    if len(orders) != 1:
        return None
    order, = orders
    squad = lineup[side + "Team"]
    active = {p["id"] for p in squad["starters"]}
    same_minute = set()
    for move in sorted(moves, key=lambda m: (m["time"], m["overloadTime"])):
        when = (move["time"], move["overloadTime"])
        if move["isHome"] != (side == "home") or when > instant:
            continue
        if move["type"] == "Substitution":
            incoming, outgoing = [p["id"] for p in move["swap"]]
            active.discard(outgoing)
            active.add(incoming)
            if when == instant:
                same_minute.update((incoming, outgoing))
        else:
            active.discard(move["playerId"])
            if when == instant:
                same_minute.add(move["playerId"])
    descriptions = []
    for name in filter(None, order):
        ids = roster_matches(squad, name)
        status = ("pitch status unverified" if len(ids) > 1 or any(pid in same_minute for pid in ids)
                  else "on the pitch" if set(ids) & active else "off the pitch")
        descriptions.append(f"{name} ({status})")
    return "At the time of the penalty, the pre-match listed takers were " + ", ".join(descriptions) + "." if descriptions else None


def award_context(report, attempt, sides, side, lineup):
    commentary = report.get("commentary") or []
    sequences = [row.get("sequence") for row in commentary]
    if not all(type(seq) is int for seq in sequences) or len(set(sequences)) != len(sequences):
        return None
    commentary = sorted(commentary, key=lambda row: row["sequence"])
    moment = clock(attempt["clock"]["displayValue"])
    anchors = [i for i, row in enumerate(commentary) if row.get("text") == attempt.get("text")
               and row.get("time", {}).get("displayValue") == attempt["clock"]["displayValue"]]
    if len(anchors) != 1:
        return None
    preceding_kicks = {row.get("text") for row in report["keyEvents"] if row["type"]["text"].startswith("Penalty - ")}
    awards, draws = [], []
    for row in reversed(commentary[:anchors[0]]):
        label = row.get("time", {}).get("displayValue")
        if not label:
            continue
        when = clock(label)
        text = row.get("text", "")
        if (text in preceding_kicks or when > moment or (when[0] <= 45) != (moment[0] <= 45)
                or sum(moment) - sum(when) > 6):
            break
        award = re.fullmatch(r"Penalty conceded by (.+?) \((.+?)\) (after a foul|with a handball) in the penalty area\.", text)
        draw = re.fullmatch(r"Penalty (.+?)\. (.+?) draws a foul in the penalty area\.", text)
        if award:
            awards.append((award.groups(), when, row["sequence"]))
        if draw:
            draws.append((draw.groups(), when, row["sequence"]))
    if len(awards) != 1:
        return None
    (defender, defender_club, kind), at, seq = awards[0]
    opposite = "away" if side == "home" else "home"
    if (not matches_team(defender_club, sides[opposite]["team"])
            or len(roster_matches(lineup[opposite + "Team"], defender)) != 1):
        return None
    incident = {"concededBy": defender, "method": "match_commentary_crosscheck", "evidenceIds": [str(seq)]}
    if kind == "with a handball" and not draws:
        return incident | {"type": "handball", "wonBy": None, "sentence": f"The penalty was awarded for a handball by {defender}."}
    if kind == "after a foul" and len(draws) == 1:
        (club, winner), won_at, won_seq = draws[0]
        if (at == won_at and matches_team(club, sides[side]["team"])
                and len(roster_matches(lineup[side + "Team"], winner)) == 1):
            return incident | {"type": "foul", "wonBy": winner, "evidenceIds": [str(seq), str(won_seq)],
                               "sentence": f"{winner} won the penalty after a foul by {defender} inside the area."}
    return None


class NewsEvidence:
    def __init__(self, root, *, read=read_feed, private=None, saved=None, listed=None):
        self.matches = MatchReports({}, read)
        self.private = private if private is not None else self.archived_attempts
        self.saved = saved_matches(root / "pitchapi") if saved is None else saved
        self.listed = {league: load_listed(root, league) for league in LEAGUES} if listed is None else listed

    def archived_attempts(self, league, event):
        return self.matches.archive_incidents(league, event, precise=True)

    def attempts(self, league, fixture):
        kickoff = dt(fixture["utc_date"])
        score = fixture["score"]
        require(fixture["status"] == "finished" and not score.get("went_to_extra_time") and not score.get("went_to_penalties")
                and all(type(score.get(s)) is int for s in ("home", "away")), "Regulation score unavailable")
        day = kickoff.astimezone(UK).strftime("%Y%m%d")
        try:
            matched = []
            for _, _, when, event in self.matches.board(league, day):
                sides = participants(event["competitions"][0])
                if when == kickoff and all(matches_team(name, sides[side]["team"]) for side, name in
                                            zip(("home", "away"), fixture_teams(fixture))):
                    matched.append((event, sides))
            require(len(matched) == 1, "Fixture missing or ambiguous in the match report")
            (event, sides), = matched
            require(event["status"]["type"]["completed"] is True
                    and all(str(score[side]) == sides[side]["score"] for side in sides), "Final scores disagree")
            verified, source = verified_incidents(league, event, self.saved, self.private, precise=True)
            report, sides, crosscheck = checked_summary(league, event, self.matches.read)
        except requests.RequestException as exc:
            raise Pending("Match report cross-check unavailable") from exc
        verified = align_takers(verified, crosscheck, lambda result: "scored" if result == "scored" else "missed")
        require(review_outcomes(verified) == crosscheck, "Penalty reports disagree")
        if not verified:
            return [], source
        try:
            lineup, moves = squad_and_changes(report, sides)
        except (KeyError, ValueError, TypeError):
            lineup, moves = None, []
        results = []
        saved = saved_match(league, event, self.saved)
        for (side, player, minute, added, outcome), count in sorted(verified.items()):
            selected = [row for row in report["keyEvents"] if row.get("shootout") is not True
                        and row["type"]["text"].lower().startswith("penalty - ")
                        and row["type"]["text"].lower().removeprefix("penalty - ") in MATCH_REPORT_OUTCOMES[outcome]
                        and row["team"]["id"] == sides[side]["team"]["id"]
                        and clock(row["clock"]["displayValue"]) == (minute, added)
                        and [normalized(p["athlete"]["displayName"]) for p in row["participants"]] == [player]]
            require(count == len(selected) == 1, "Ambiguous penalty identity or outcome")
            attempt, = selected
            athlete, = [p["athlete"] for p in attempt["participants"]]
            incident, listed = None, None
            if lineup:
                try:
                    incident = award_context(report, attempt, sides, side, lineup)
                    listed = listed_context(self.listed.get(league, []), kickoff.date().isoformat(), sides, side, player, lineup, moves, (minute, added))
                except (KeyError, ValueError, TypeError):
                    pass  # The independently verified attempt can publish with partial context.
            results.append({"id": opaque("penalty", side, player, minute, added),
                            "player_name": athlete["displayName"], "team_id": fixture[side + "_team"]["id"],
                            "label": str(minute) + (f"+{added}" if added else ""), "outcome": outcome,
                            "incident": incident, "listed": listed,
                            "context": pitch_context(saved, side, player, minute, added, outcome)})
        return results, source
