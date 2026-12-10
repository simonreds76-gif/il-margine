"""Link spelling text from the saved private Bet365 scorer snapshot."""
from collections import defaultdict
from datetime import datetime, timezone
from difflib import get_close_matches
import gzip
from hashlib import sha256
import json

from football_identity_names import ClubNames, folded, valid_text
from football_pitchapi_map import PlayerIndex
from oddsdirect_capture import COMPETITIONS

SOURCE = "bet365"


def stamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Missing time zone on scorer snapshot")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def extend_range(bounds, first, last):
    return [min(bounds[0], first), max(bounds[1], last)] if bounds else [first, last]


def observe(archive, as_of):
    """Keep dated names when the upcoming fixture list rotates. Copy only selected fields."""
    path = archive / "identity/bet365-scorer-evidence.json.gz"
    fixtures = json.loads(gzip.decompress(path.read_bytes())) if path.exists() else {}
    source = json.loads((archive/"prices/oddsdirect-bet365/state/scorers.json").read_bytes())
    if (source.get("bookmaker"), source.get("source"), source.get("market")) != (
            "Bet365", "oddsdirect_bet365", "anytime_goalscorer"):
        raise ValueError("Unexpected scorer snapshot")
    for row in source["fixtures"]:
        seen = stamp(row["captured_at"])
        if seen[:10] > as_of:
            continue
        ref = row["fixture_id"]
        if type(ref) not in (int, str) or not str(ref).strip():
            raise ValueError("Missing scorer fixture reference")
        context = {"competition": row["competition"], "kickoff": stamp(row["kickoff"]),
                   "home": row["home"], "away": row["away"]}
        if not valid_text(context["competition"]) or any(
                context[s] != "" and not valid_text(context[s]) for s in ("home", "away")):
            raise ValueError("Invalid scorer fixture metadata")
        game = fixtures.get(str(ref))
        if game is None:
            game = fixtures[str(ref)] = dict(context, first_seen=seen, last_seen=seen, players={})
        elif any(game[k] != v for k, v in context.items()):
            if seen < game["last_seen"]:
                continue
            if seen == game["last_seen"]:
                raise ValueError("Conflicting scorer fixture metadata")
            # The source corrected the teams or the date. Re-evaluate only names it actually
            # observed in the replacement fixture context.
            game = fixtures[str(ref)] = dict(context, first_seen=seen, last_seen=seen, players={})
        game["first_seen"], game["last_seen"] = extend_range(
            [game["first_seen"], game["last_seen"]], seen, seen)
        for selection in row["players"]:
            text = selection["name"]
            if not valid_text(text):
                raise ValueError("Invalid scorer spelling")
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


def add_spellings(root, fixtures, people, clubs, leagues, listings, review, as_of):
    player_names, club_names = Spellings(people), Spellings(clubs)
    club_index = ClubNames(clubs, leagues, root, listings)
    players = PlayerIndex(people, clubs, {}, review)
    names_by_club = defaultdict(set)
    for club, name in players.by_name:
        names_by_club[club].add(name)
    open_keys = set()
    matches = []
    owners = defaultdict(set)

    def hold(kind, ref, side, text, game, choices, reason, suggestions=()):
        key = review_key(kind, ref, side, text)
        open_keys.add(key)
        item = review.setdefault(key, {"status": "review"})
        if item.get("resolution") == "source-corrected":
            item.pop("resolution", None)
            item.pop("resolved_at", None)
            item["status"] = "review"
        item.update(kind=kind, source=SOURCE, managed_by=SOURCE, fixture=ref, side=side, text=text,
                    kickoff=game["kickoff"], home=game["home"], away=game["away"],
                    competition=game["competition"], candidates=sorted(choices), reason=reason,
                    suggestions=list(suggestions))

    for ref, game in sorted(fixtures.items()):
        scope = COMPETITIONS.get(game["competition"], "")
        sides = {}
        for side in ("home", "away"):
            candidates = club_index.find(scope, game[side])
            sides[side] = {key for key in candidates if clubs[key].get("status") == "confirmed"}
        same_club = bool(sides["home"] & sides["away"])
        for side, choices in sides.items():
            if not same_club and len(choices) == 1:
                club_names.add(next(iter(choices)), game[side], game["first_seen"], game["last_seen"])
            else:
                hold("bet365-club", ref, side, game[side], game, choices, "club-ambiguous" if choices else "club-unmatched")
        for text, reports in game["players"].items():
            known = set(reports) & {"home", "away"}
            for side, (first, last) in reports.items():
                if side == "unknown" and len(known) == 1 and last < reports[next(iter(known))][1]:
                    # A later explicitly sided observation settled the open question. Only its
                    # own date range can support a spelling on that club.
                    continue
                choices = set()
                suggestions = []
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
                hold("bet365-player", ref, side, text, game, choices, reason, suggestions[:3])

    for ref, side, text, club, player, first, last in matches:
        choices = owners[club, folded(text)]
        if len(choices) == 1:
            player_names.add(player, text, first, last, club)
        else:
            hold("bet365-player", ref, side, text, fixtures[ref], choices, "player-ambiguous")
    club_names.finish()
    player_names.finish()
    for key, item in review.items():
        if item.get("managed_by") == SOURCE and key not in open_keys and item.get("status") != "resolved":
            item.update(status="resolved", resolved_at=as_of, resolution="source-corrected")
    return {"bet365_fixtures": len(fixtures), "bet365_club_spellings": len(club_names.active),
            "bet365_player_spellings": len(player_names.active)}
