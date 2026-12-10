"""Link spelling text from the saved private Bet365 scorer snapshot."""
from collections import defaultdict
from datetime import datetime, timezone
from difflib import get_close_matches
import gzip
from hashlib import sha256
import json
import re

from football_identity_review import disputed_keys, fingerprint
from football_identity_names import ClubNames, folded, valid_text
from football_pitchapi_map import PlayerIndex
from oddsdirect_capture import COMPETITIONS

SOURCE = "bet365"
REFERENCE = re.compile(r"[A-Za-z0-9._-]{1,64}")


def stamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Missing time zone on scorer snapshot")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def extend_range(bounds, first, last):
    return [min(bounds[0], first), max(bounds[1], last)] if bounds else [first, last]


def observe(archive, as_of, problems=None):
    """Keep dated names when the upcoming fixture list rotates. Copy only selected fields.

    A wrong file stops the run. A malformed fixture or name is skipped and listed in problems as
    (fixture reference, reason), so the rest of the snapshot and the saved evidence still count.
    """
    problems = [] if problems is None else problems
    path = archive / "identity/bet365-scorer-evidence.json.gz"
    fixtures = json.loads(gzip.decompress(path.read_bytes())) if path.exists() else {}
    source = json.loads((archive/"prices/oddsdirect-bet365/state/scorers.json").read_bytes())
    if (source.get("bookmaker"), source.get("source"), source.get("market")) != (
            "Bet365", "oddsdirect_bet365", "anytime_goalscorer") or not isinstance(source.get("fixtures"), list):
        raise ValueError("Unexpected scorer snapshot")
    for row in source["fixtures"]:
        ref = row.get("fixture_id") if isinstance(row, dict) else None
        if type(ref) not in (int, str) or not REFERENCE.fullmatch(str(ref)):
            problems.append(("unknown", "missing-reference"))
            continue
        ref = str(ref)
        try:
            seen, kickoff = stamp(row["captured_at"]), stamp(row["kickoff"])
        except (KeyError, TypeError, ValueError, AttributeError):
            problems.append((ref, "bad-time"))
            continue
        if seen[:10] > as_of:
            continue
        context = {"competition": row.get("competition"), "kickoff": kickoff,
                   "home": row.get("home"), "away": row.get("away")}
        if (not valid_text(context["competition"]) or not isinstance(row.get("players"), list) or any(
                not isinstance(context[s], str) or (context[s] != "" and not valid_text(context[s]))
                for s in ("home", "away"))):
            problems.append((ref, "bad-fixture"))
            continue
        game = fixtures.get(ref)
        if game is None:
            game = fixtures[ref] = dict(context, first_seen=seen, last_seen=seen, players={})
        elif any(game[k] != v for k, v in context.items()):
            if seen < game["last_seen"]:
                continue
            if seen == game["last_seen"]:
                problems.append((ref, "conflicting-fixture"))
                continue
            # The source corrected the teams or the date. Re-evaluate only names it actually
            # observed in the replacement fixture context.
            game = fixtures[ref] = dict(context, first_seen=seen, last_seen=seen, players={})
        game["first_seen"], game["last_seen"] = extend_range(
            [game["first_seen"], game["last_seen"]], seen, seen)
        for selection in row["players"]:
            text = selection.get("name") if isinstance(selection, dict) else None
            if not valid_text(text):
                problems.append((ref, "bad-name"))
                continue
            side = selection.get("team")
            if side not in ("home", "away"):
                side = "unknown"
            sides = game["players"].setdefault(text.strip(), {})
            sides[side] = extend_range(sides.get(side), seen, seen)
    return path, fixtures


class Spellings:
    def __init__(self, records):
        self.records = records
        self.active = {}
        for row in records.values():
            row["spellings"] = [s for s in row.get("spellings", [])
                                if not (s.get("managed_by") == SOURCE and s.get("automatic"))]

    def add(self, key, text, first, last, club=None):
        index = key, text, club
        previous = self.active.get(index)
        self.active[index] = extend_range(previous, first[:10], last[:10])

    def finish(self):
        for (key, text, club), (first, last) in sorted(self.active.items()):
            link = {"text": text, "source": SOURCE, "status": "probable", "automatic": True,
                    "managed_by": SOURCE, "first_seen": first, "last_seen": last,
                    "rule": "name-club-date" if club else "club-key-country-league"}
            if club:
                link["club"] = club
            self.records[key]["spellings"].append(link)


def review_key(kind, fixture, *fields):
    value = json.dumps([fixture, *fields], ensure_ascii=False).encode("utf-8")
    return kind + "/" + sha256(value).hexdigest()[:24]


def add_spellings(root, fixtures, people, clubs, leagues, listings, review, as_of, problems=()):
    player_names, club_names = Spellings(people), Spellings(clubs)
    blocked = disputed_keys(review)
    club_index = ClubNames(clubs, leagues, root, listings, blocked)
    players = PlayerIndex(people, clubs, {}, review)
    names_by_club = defaultdict(set)
    for club, name in players.by_name:
        names_by_club[club].add(name)
    open_keys = set()
    matches = []
    owners = defaultdict(set)

    touched = set()

    def hold(kind, ref, side, text, game, choices, reason, suggestions=(), club=None, scope=""):
        # A name or club spelling that recurs every week is one decision, so it is one item listing
        # its fixtures. Only fixture-level problems (no side, conflicting sides, no team) stay per fixture.
        if kind == "bet365-player" and club:
            key = review_key(kind, "club", club, folded(text))
        elif kind == "bet365-player" and reason == "unresolved-club" and game[side]:
            key = review_key(kind, "club-text", scope, folded(game[side]), folded(text))
        elif kind == "bet365-club" and text:
            key = review_key(kind, "club-text", scope, folded(text))
        else:
            key = review_key(kind, ref, side, text)
        open_keys.add(key)
        item = review.setdefault(key, {"status": "review"})
        if item.get("resolution") == "source-corrected":
            item.pop("resolution", None)
            item.pop("resolved_at", None)
            item["status"] = "review"
        if key not in touched:
            touched.add(key)
            item.update(fixtures=[], candidates=[], suggestions=[], reason=reason, kickoff="")
        item["fixtures"] = sorted(set(item["fixtures"]) | {ref})
        item["candidates"] = sorted(set(item["candidates"]) | set(choices))
        item["suggestions"] = (item["suggestions"] + [k for k in suggestions if k not in item["suggestions"]])[:3]
        if reason == "player-ambiguous":
            item["reason"] = reason
        if (game["kickoff"], ref) >= (item["kickoff"], item.get("fixture", "")):
            item.update(fixture=ref, side=side, text=text, kickoff=game["kickoff"], home=game["home"],
                        away=game["away"], competition=game["competition"])
        item.update(kind=kind, source=SOURCE, managed_by=SOURCE)

    for ref, game in sorted(fixtures.items()):
        scope = COMPETITIONS.get(game["competition"], "")
        sides = {}
        for side in ("home", "away"):
            candidates = club_index.find(scope, game[side])
            sides[side] = {key for key in candidates if clubs[key].get("status") == "confirmed"}
            if blocked and any(fingerprint(k, "spelling", SOURCE, game[side], None) in blocked for k in sides[side]):
                sides[side] = set()
        same_club = bool(sides["home"] & sides["away"])
        for side, choices in sides.items():
            if not same_club and len(choices) == 1:
                club_names.add(next(iter(choices)), game[side], game["first_seen"], game["last_seen"])
            else:
                hold("bet365-club", ref, side, game[side], game, choices, "club-ambiguous" if choices else "club-unmatched",
                     scope=scope)
        for text, reports in game["players"].items():
            known = set(reports) & {"home", "away"}
            for side, (first, last) in reports.items():
                if side == "unknown" and len(known) == 1 and last < reports[next(iter(known))][1]:
                    # A later explicitly sided observation settled the open question. Only its
                    # own date range can support a spelling on that club.
                    continue
                choices = set()
                suggestions = []
                club = None
                if len(known) > 1:
                    reason = "conflicting-sides"
                elif side == "unknown":
                    reason = "missing-side"
                elif same_club or len(sides[side]) != 1:
                    reason = "unresolved-club"
                else:
                    club, = sides[side]
                    choices = players.dated(club, game["kickoff"][:10], {folded(text)})
                    owners[club, folded(text)].update(choices)
                    if len(choices) == 1:
                        player, = choices
                        matches.append((ref, side, text, club, player, first, last))
                        continue
                    reason = "player-ambiguous" if choices else "no-dated-match"
                    if not choices:
                        # Review hints only. A similar spelling cannot create an automatic link.
                        for near in get_close_matches(folded(text), names_by_club[club], n=5, cutoff=0.8):
                            for key in sorted(players.dated(club, game["kickoff"][:10], {near})):
                                if key not in suggestions:
                                    suggestions.append(key)
                hold("bet365-player", ref, side, text, game, choices, reason, suggestions[:3], club, scope)

    for ref, side, text, club, player, first, last in matches:
        choices = owners[club, folded(text)]
        if len(choices) == 1:
            player_names.add(player, text, first, last, club)
        else:
            hold("bet365-player", ref, side, text, fixtures[ref], choices, "player-ambiguous", club=club)
    # Rows the snapshot could not be read for. Only the reference and the reason are kept.
    for ref, reason in sorted(set(problems)):
        key = review_key("bet365-fixture", ref, reason)
        open_keys.add(key)
        item = review.setdefault(key, {"status": "review"})
        if item.get("resolution") == "source-corrected":
            item.pop("resolution", None)
            item.pop("resolved_at", None)
            item["status"] = "review"
        item.update(kind="bet365-fixture", source=SOURCE, managed_by=SOURCE, fixture=ref, reason=reason)
    club_names.finish()
    player_names.finish()
    for key, item in review.items():
        if item.get("managed_by") == SOURCE and key not in open_keys and item.get("status") != "resolved":
            item.update(status="resolved", resolved_at=as_of, resolution="source-corrected")
    return {"bet365_fixtures": len(fixtures), "bet365_club_spellings": len(club_names.active),
            "bet365_player_spellings": len(player_names.active), "bet365_held_rows": len(set(problems))}
