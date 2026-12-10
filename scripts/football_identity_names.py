"""Read spelling text from the existing tables. Never execute code from the data checkout."""
import ast
from collections import defaultdict
import json
from pathlib import Path
import re

from football_identity_review import fingerprint
from football_team_names import football_form_team_key
from player_name_matching import fold_name_text


LEAGUES = {"epl": ("england", "premier league"), "la-liga": ("spain", "la liga"),
           "serie-a": ("italy", "serie a"), "bundesliga": ("germany", "bundesliga"),
           "ligue-1": ("france", "ligue 1")}


def folded(text):
    return " ".join(re.findall(r"[^\W_]+", fold_name_text(text).casefold()))


def valid_text(value):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 160
            and any(c.isalpha() for c in value) and not re.search(r"[/\\:@\n\r]", value))


def literal_table(path, name):
    if path.is_file():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(isinstance(t, ast.Name) and t.id == name for t in targets):
                    yield from ast.literal_eval(node.value).items()
                    return
        raise ValueError("Missing expected spelling table")


def read_optional(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def tables(root):
    """Yield (scope, alias, canonical, source). Only spelling fields cross this boundary."""
    local = Path(__file__).parent
    for path, symbol, source in (
        (root/"scripts/football_team_names.py", "FORM_TEAM_ALIASES", "form"),
        (root/"scripts/settlement_utils.py", "TEAM_ALIASES", "settlement"),
        (root/"scripts/goalscorer-model.py", "TEAM_ALIASES", "goalscorer"),
        (local/"hosted_match_consumers.py", "aliases", "archive-names"),
        (local/"football_feed_consumers.py", "ALIASES", "fixture-names"),
    ):
        for alias, name in literal_table(path, symbol):
            yield None, alias, name, source
    for key, name in read_optional(root/"src/lib/penalty-club-aliases.json").items():
        scope, alias = key.split("|", 1)
        yield scope, alias, name, "penalty-names"
    for scope, data in read_optional(root/"src/data/club-badges.json").get("leagues", {}).items():
        for name, entry in data["teams"].items():
            for alias in entry.get("aliases", []):
                yield scope, alias, name, "club-display"
    for entry in read_optional(root/"src/data/european-club-badges.json").get("teams", []):
        for alias in entry["aliases"]:
            yield None, alias, entry["name"], "european-display"
    path = root/"src/lib/team-logos.ts"
    if path.is_file():
        block = re.search(r"\bconst TEAM_LOGO_ALIASES\b[^\n]*?= \{(.*?)\n\};", path.read_text(encoding="utf-8"), re.S)
        if not block:
            raise ValueError("Missing site spelling list")
        for alias, name in re.findall(r'^\s*"([^"]+)":\s*"([^"]+)"', block[1], re.M):
            yield None, alias.replace("-", " "), name.replace("-", " "), "site-names"
    path = root/"src/lib/football-club-names.ts"
    if path.is_file():
        for alias, name in re.findall(r'replace\(/\\b(\w+)\\b/gi,\s*"([^"]+)"\)', path.read_text(encoding="utf-8")):
            yield None, alias, name, "site-corrections"


def club_keys(name):
    return {key for key in (folded(name).replace(" ", ""), folded(football_form_team_key(name)).replace(" ", "")) if key}


class ClubNames:
    def __init__(self, clubs, leagues, root, listings=None, blocked=()):
        self.index = defaultdict(set)
        scopes = {v: k for k, v in LEAGUES.items()}
        # The registry keeps every league list. Its flat club record can instead name the last cup
        # that listed that club, so it cannot establish sole league membership.
        listed = defaultdict(set)
        available = set()
        for league in leagues.values():
            scope = scopes.get((folded(league.get("country")), folded(league.get("name"))))
            entry = (listings or {}).get(str(league.get("ids", {}).get("feed")))
            if scope and entry is not None:
                available.add(scope)
                for team in entry["clubs"]:
                    listed[team["id"]].add(scope)
        club_scopes = {}
        for cid, row in clubs.items():
            league = leagues.get(row.get("current_league"), {})
            scope = scopes.get((folded(league.get("country")), folded(league.get("name"))))
            memberships = set(listed.get(row["ids"].get("feed"), ()))
            if scope and scope not in available:
                memberships.add(scope)
            club_scopes[cid] = set() if row.get("national") else memberships
            for name in [row.get("name"), row.get("short_name")] + [s["text"] for s in row.get("spellings", [])
                    if s.get("status") in {"confirmed", "probable"} and s.get("managed_by") not in {"pitchapi", "bet365"}]:
                if valid_text(name):
                    for key in club_keys(name):
                        self.index[None, key].add(cid)
                        for membership in club_scopes[cid]:
                            self.index[membership, key].add(cid)
        self.pending = []
        self.spellings = defaultdict(set)
        rows = [(scope, alias, name, src) for scope, alias, name, src in tables(root)
                if valid_text(alias) and valid_text(name)]
        # Derive each association from native anchors, independent of table iteration order.
        additions = defaultdict(set)
        for scope, alias, name, src in rows:
            targets = self.find(scope, name) | self.find(scope, alias)
            if len(targets) != 1:
                self.pending.append((scope, src, alias, name, targets))
                continue
            cid, = targets
            if blocked and any(fingerprint(cid, "spelling", src, value, None) in blocked for value in (alias, name)):
                continue
            for text in (name, alias):
                self.spellings[cid].add((text, src))
                for key in club_keys(text):
                    additions[None, key].add(cid)
                    for membership in club_scopes[cid]:
                        additions[membership, key].add(cid)
        for key, targets in additions.items():
            self.index[key].update(targets)

    def find(self, scope, text):
        return set().union(*(self.index.get((scope, key), ()) for key in club_keys(text)))
