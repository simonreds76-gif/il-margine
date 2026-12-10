"""Compare Fable's team matcher with the identity map on saved inputs."""

import argparse
import csv
import json
import zlib
from collections import Counter, defaultdict
from datetime import date, timezone
from pathlib import Path

import shots_fable
from identity_map import IdentityMap

COUNTRIES = {"epl": "England", "serie-a": "Italy", "la-liga": "Spain",
             "bundesliga": "Germany", "ligue-1": "France"}
MODES = ("confirmed-only", "live")


class Matchers:
    def __init__(self, identity, names_by_league, *, roster_source="pitchapi"):
        self.identity = identity
        self.scopes = {}
        self.rosters = {}
        for name, league in shots_fable.COMPETITIONS.items():
            country = COUNTRIES[league]
            result = identity.lookup_public({"kind": "leagues", "name": name, "country": country})
            if not result:
                continue
            scope = {"kind": "clubs", "league": result["id"], "country": country}
            self.scopes[league] = scope
            for mode in MODES:
                roster = defaultdict(list)
                for team_id, team_name in names_by_league.get(league, {}).items():
                    selector = ({"source": roster_source, "source_id": team_id}
                                if roster_source else {"name": team_name})
                    club = identity.lookup(dict(scope, mode=mode, **selector))
                    if club:
                        roster[club["id"]].append(team_id)
                self.rosters[league, mode] = roster

    def team_id(self, league, name, *, mode="confirmed-only"):
        scope = self.scopes.get(league)
        if not scope or mode not in MODES:
            return None
        club = self.identity.lookup(dict(scope, name=name, mode=mode))
        ids = self.rosters[league, mode].get(club["id"], ()) if club else ()
        return ids[0] if len(ids) == 1 else None


def load_run_map(snapshot, now):
    """Return a valid current private map and a safe fallback reason."""
    if snapshot is None:
        return None, "missing"
    try:
        identity = IdentityMap.load(snapshot)
        raw_day = identity.data["as_of"]
        day = date.fromisoformat(raw_day)
        if day.isoformat() != raw_day or not identity.data["clubs"] or not identity.data["leagues"]:
            raise ValueError("Invalid club snapshot")
        age = (now.astimezone(timezone.utc).date() - day).days
        if 0 <= age <= 1:
            return identity, None
        return None, "stale or future-dated"
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError, TypeError, AttributeError, KeyError, EOFError, zlib.error):
        return None, "unreadable or invalid"


class ScopedClubComparison:
    def __init__(self, identity, legacy):
        self.identity = identity
        self.legacy = legacy
        self.scopes = {}
        self.names = {}
        self.counts = Counter()
        for name, league in shots_fable.COMPETITIONS.items():
            country = COUNTRIES[league]
            match = identity.lookup_public({"kind": "leagues", "name": name, "country": country})
            if match:
                self.scopes[league] = {"kind": "clubs", "league": match["id"], "country": country}

    def resolve(self, league, name):
        key = league, name
        if key not in self.names:
            scope = self.scopes.get(league)
            match = self.identity.lookup_public(dict(scope, name=name)) if scope else None
            self.names[key] = match["id"] if match else None
            if not match:
                print("legacy-fallback: " + " ".join(name.split()))
        return self.names[key]

    def __call__(self, league, ours, theirs):
        if not all(isinstance(name, str) and name.strip() for name in (ours, theirs)):
            return False
        first, second = self.resolve(league, ours), self.resolve(league, theirs)
        if first and second:
            self.counts["confirmed"] += 1
            return first == second
        self.counts["legacy_fallback"] += 1
        return self.legacy(ours, theirs)


class RunMatcher:
    """Select the name resolver once per scan and count distinct lookups."""

    def __init__(self, names_by_league, now, snapshot=None, *, label="Shots Fable",
                 roster_source="pitchapi", fallback=None):
        self.fallback = fallback or (
            lambda league, name: shots_fable.team_id(name, names_by_league.get(league, {}))
        )
        self.results = {}
        self.legacy_fallbacks = 0
        self.matchers = None
        identity, problem = load_run_map(snapshot, now)
        if identity is not None:
            try:
                self.matchers = Matchers(identity, names_by_league, roster_source=roster_source)
            except (TypeError, AttributeError, KeyError, ValueError):
                problem = "unreadable or invalid"
        if self.matchers is None:
            print(f"::warning::{label} club snapshot {problem}. Using the legacy matcher for this run.")

    def __call__(self, league, name):
        key = league, name
        if key not in self.results:
            if self.matchers is None:
                found = self.fallback(league, name)
            else:
                found = self.matchers.team_id(league, name)
                if found is None:
                    found = self.fallback(league, name)
                    self.legacy_fallbacks += 1
                    print("legacy-fallback: " + " ".join(str(name or "").split()))
            self.results[key] = found
        return self.results[key]

    def counts(self):
        return {"source": "confirmed-only" if self.matchers is not None else "legacy",
                "matched": sum(value is not None for value in self.results.values()),
                "lookups": len(self.results), "legacy_fallbacks": self.legacy_fallbacks}


def match_inputs(rows, *, team_shots):
    fields = ("home_team", "away_team", "team") if team_shots else ("home_team", "away_team")
    for row in rows:
        league = shots_fable.COMPETITIONS.get(row.get("competition"))
        market = row.get("market")
        if not league:
            continue
        if team_shots:
            if market != "TEAM_SHOTS":
                continue
        elif market != "MATCH_ODDS" and (
            market != "MATCH_GOALS" or row.get("line") not in ("2.5", "2.50")
        ):
            continue
        for field in fields:
            if row.get(field):
                yield league, row[field]


def compare(identity, names_by_league, inputs):
    matchers = Matchers(identity, names_by_league)
    counts = {mode: Counter() for mode in MODES}
    differences = []
    for (league, name), occurrences in sorted(inputs.items()):
        previous = shots_fable.team_id(name, names_by_league.get(league, {}))
        for mode in MODES:
            mapped = matchers.team_id(league, name, mode=mode)
            if mapped == previous:
                counts[mode]["same_match" if mapped else "both_unmatched"] += 1
                continue
            status = "lost" if mapped is None else "gained" if previous is None else "different_team"
            counts[mode][status] += 1
            differences.append({"league": league, "name": name, "occurrences": occurrences,
                                "mode": mode, "legacy": previous, "identity_map": mapped})
    return counts, differences


def replay(root, identity):
    data = root / "data"
    history = data / "goalscorer/pitchapi"
    names_by_league = {}
    for league in shots_fable.LEAGUES:
        matches = shots_fable.load_league(history, league)
        if not matches:
            raise ValueError(f"No saved match history for {league}")
        names_by_league[league] = {
            match[side]["tid"]: match[side]["name"] for match in matches for side in ("home", "away")
        }
    inputs = Counter()
    form = data / "football-form"
    for file, team_shots in (
        (data / "team-shots/team-shots-odds-history.csv", True),
        (form / "football-1x2-odds-history.csv", False),
        (form / "football-goals-odds-history.csv", False),
    ):
        with file.open(encoding="utf-8-sig", newline="") as handle:
            saved = Counter(match_inputs(csv.DictReader(handle), team_shots=team_shots))
        if not saved:
            raise ValueError(f"No supported matching inputs in {file.name}")
        inputs.update(saved)
    counts, differences = compare(identity, names_by_league, inputs)
    return {"unique_inputs": len(inputs), "occurrences": sum(inputs.values()),
            "counts": counts, "differences": differences}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saved-data", type=Path, required=True, help="Checkout or copy of saved golden inputs")
    parser.add_argument("--map", type=Path, required=True, help="Local identity map pack")
    args = parser.parse_args()
    print(json.dumps(replay(args.saved_data, IdentityMap.load(args.map)), indent=2, ensure_ascii=True))
