"""Confirmed club identities for previously unresolved settlement names."""
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from functools import cache
import json
import os
from pathlib import Path
import re
import unicodedata

import requests

from settlement_utils import LEAGUE_CODES, ROOT, normalize_team_name, resolve_fixture_result

STORE = "https://nuqcgzbagxtbxlqrhtvc.supabase.co"
SNAPSHOT = "/storage/v1/object/authenticated/statshub-daily-private/football-evidence-v1/identity/hosted-clubs.json"


def name_key(name):
    # Same normalization as the private snapshot publisher.
    letters = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", letters.lower())


class SettlementClubMatches:
    def __init__(self, fixtures_by_league, lookup):
        self.lookup = lookup
        self.by_day = defaultdict(list)
        self.counts = Counter()
        self.fallbacks = set()
        for league, fixtures in fixtures_by_league.items():
            for key, fixture in fixtures.items():
                self.by_day[league, key.split("|", 1)[0]].append(fixture)

    @cache
    def confirmed(self, league, name):
        return self.lookup(league, name)

    def fallback(self, name):
        if name and name not in self.fallbacks:
            self.fallbacks.add(name)
            print("legacy-fallback: " + " ".join(name.split()))

    def compare(self, league, left, right, normalize=normalize_team_name):
        if not (left and right):
            return False, False
        first, second = self.confirmed(league, left), self.confirmed(league, right)
        if first and second:
            return first == second, True
        for name, identity in ((left, first), (right, second)):
            if not identity:
                self.fallback(name)
        normalized = normalize(left)
        return bool(normalized and normalized == normalize(right)), False

    def fixture(self, league, day, home, away):
        if league not in LEAGUE_CODES:
            return None
        first, second = self.confirmed(league, home), self.confirmed(league, away)
        if not (first or second):
            self.fallback(home)
            self.fallback(away)
            return None
        if first and first == second:
            return None
        candidates = []
        for row in self.by_day.get((league, day.isoformat()), ()):
            if not row.get("source") or row.get("conflicting_counts"):
                continue
            home_ok, home_confirmed = self.compare(league, home, row.get("home_team"))
            away_ok, away_confirmed = self.compare(league, away, row.get("away_team"))
            if home_ok and away_ok:
                candidates.append((row, home_confirmed or away_confirmed))
        if len(candidates) == 1 and candidates[0][1]:
            self.counts["new_fixtures"] += 1
            return candidates[0][0]
        return None

    def report(self):
        print(f"Settlement club map: {self.counts['new_fixtures']} newly matched fixture rows, "
              f"{self.counts['new_team_sides']} newly matched team sides, "
              f"{len(self.fallbacks)} legacy fallback names")


def resolve_pending_fixture(results, day, home, away, *, league="", club_matches=None):
    existing = resolve_fixture_result(results, day, home, away)
    if existing is not None or club_matches is None:
        return existing
    return club_matches.fixture(league, day, home, away)


def team_side(team, home, away, *, league="", club_matches=None, normalize=normalize_team_name):
    raw_sides = (("home", home), ("away", away))
    name = normalize(team)
    for side, candidate in raw_sides:
        if name and name == normalize(candidate):
            return side
    if not club_matches or league not in LEAGUE_CODES:
        return None
    matches = [side for side, candidate in raw_sides
               if club_matches.compare(league, team, candidate, normalize) == (True, True)]
    if len(matches) == 1:
        club_matches.counts["new_team_sides"] += 1
        return matches[0]
    return None


def private_credentials(root):
    keys = ("NEXT_PUBLIC_SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY")
    settings = {}
    path = root / ".env.local"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, _, value = line.partition("=")
            if key.strip() in keys:
                settings[key.strip()] = value.strip().strip('"').strip("'")
    return [os.environ.get(key) or settings.get(key, "") for key in keys]


def checked_names(snapshot, now):
    day = date.fromisoformat(snapshot["as_of"])
    names = snapshot["clubs"]
    if (type(snapshot["version"]) is not int or snapshot["version"] != 1 or
            day.isoformat() != snapshot["as_of"] or
            not 0 <= (now.astimezone(timezone.utc).date() - day).days <= 1 or
            not isinstance(names, dict) or not names):
        raise ValueError("Invalid or stale settlement club snapshot")
    for league, aliases in names.items():
        if league not in LEAGUE_CODES or not isinstance(aliases, dict) or not aliases or any(
                not key or name_key(key) != key or not re.fullmatch(r"IMC-[0-9]{5}", value)
                for key, value in aliases.items()):
            raise ValueError("Invalid settlement club names")
    return names


def prepared_lookup(identity):
    from shots_fable_identity_shadow import ScopedClubComparison

    scopes = ScopedClubComparison(identity, normalize_team_name).scopes

    def lookup(league, name):
        scope = scopes.get(league)
        match = identity.lookup_public(dict(scope, name=name)) if scope else None
        return match["id"] if match else None

    return lookup


def scoped_snapshot_fixtures(snapshots, root):
    by_league = {}
    for snapshot in snapshots:
        payload = json.loads((root / snapshot).read_text(encoding="utf-8"))
        for league, data in (payload.get("leagues") or {}).items():
            fixtures = by_league.setdefault(league, {})
            for key, row in (data.get("fixtures") or {}).items():
                fixtures.setdefault(key, row)
    return by_league


def load_settlement_clubs(payload, *, root=ROOT, now=None):
    snapshots = payload.get("snapshot_paths")
    if not snapshots:
        return None
    now = now or datetime.now(timezone.utc)
    path = os.environ.get("FOOTBALL_CLUB_MAP_FILE")
    if path:
        from shots_fable_identity_shadow import load_run_map

        identity, _ = load_run_map(Path(path), now)
        if identity is not None:
            try:
                return SettlementClubMatches(scoped_snapshot_fixtures(snapshots, root), prepared_lookup(identity))
            except (OSError, TypeError, AttributeError, ValueError, KeyError):
                pass
    try:
        base, key = private_credentials(root)
        if base.rstrip("/") == STORE and key:
            response = requests.get(STORE + SNAPSHOT, headers={
                "apikey": key, "Authorization": "Bearer " + key,
            }, allow_redirects=False, timeout=10)
            if response.status_code == 200:
                names = checked_names(response.json(), now)
                fixtures = scoped_snapshot_fixtures(snapshots, root)
                return SettlementClubMatches(fixtures, lambda league, name: names.get(league, {}).get(name_key(name)))
    except (OSError, TypeError, ValueError, KeyError, requests.RequestException):
        pass
    print("::warning::Settlement club snapshot unavailable or stale. Using the legacy matcher.")
    return None
