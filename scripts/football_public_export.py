"""Project the private identity maps onto the public schema, then replace one file."""
import argparse
from collections import defaultdict
from datetime import date
import gzip
import html
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

from player_name_matching import fold_name_text

KINDS = {"players":r"IMP-[0-9]{6}", "clubs":r"IMC-[0-9]{5}", "leagues":r"IML-[0-9]{4}"}
SOURCES = {"bet365","paddy-power","statshub","pitchapi","logs","goalscorer","penalty-names","settlement",
           "european-display","fixture-names","club-display","site-names","form","archive-names",
           "site-corrections","player-names","sisal","grosvenor","kambi","fair-odds-lab","fable","admin","fixture-club-name"}
FIXTURE_CLUB_RULES = {"verified-club-spelling", "verified-club-fixtures"}
FIXTURE_DECISION_RULE = "verified-fixture-decision"
SPELLING_FIELDS = ("text", "club", "status", "rule", "first_seen", "last_seen")
APOSTROPHES = str.maketrans("", "", "'’")
UNSAFE_TEXT = re.compile(r"[\\@:\x00-\x1f<>]|//|(?:^|\s)/|/\.|\b\w+\.(?:com|net|org|io|app|co|bet)\b|\d{4}-\d{2}-\d{2}",re.I)


def label(value):
    if value is None or value=="":
        return None
    if isinstance(value,str):
        value=value.replace("\t"," ").strip()
    if not isinstance(value,str) or len(value)>180 or UNSAFE_TEXT.search(value):
        raise ValueError("Invalid public text")
    return value


def status(value):
    return value if value in ("confirmed","probable") else "review"


def checked_date(value):
    if value is None:
        return None
    if date.fromisoformat(value).isoformat()!=value:
        raise ValueError("Invalid public date")
    return value


def club_spellings(spellings):
    def exact(text):
        return " ".join(fold_name_text(html.escape(text, quote=False)).lower().split())

    proved = {exact(s["text"]): s for s in spellings
              if s.get("rule") in FIXTURE_CLUB_RULES | {FIXTURE_DECISION_RULE} and s["status"] == "confirmed"}
    variants = {name.translate(APOSTROPHES): proof for name, proof in sorted(proved.items())
                if proof["rule"] in FIXTURE_CLUB_RULES}
    held = {exact(s["text"]) for s in spellings if s["status"] == "review"}
    kept = {}
    for spelling in spellings:
        if spelling["status"] == "probable":
            name = exact(spelling["text"])
            if name in proved:
                continue
            proof = variants.get(name.translate(APOSTROPHES))
            if proof and name not in held:
                # The observed spelling differs from verified evidence only in apostrophes.
                spelling = dict(proof, text=spelling["text"])
        kept[tuple(spelling.get(field, "") for field in SPELLING_FIELDS)] = spelling
    return [kept[key] for key in sorted(kept)]


def exported(maps,kind,key,item):
    if item.get("id")!=key or not re.fullmatch(KINDS[kind],key):
        raise ValueError("Invalid canonical identity")
    def reference(target,value):
        if value is not None and value not in maps[target]:
            raise ValueError("Unknown identity reference")
        return value
    image=item.get("image") or {}
    blocked=image.get("blocked",False)
    if type(blocked) is not bool:
        raise ValueError("Invalid image block")
    version=image.get("version")
    saved=image.get("saved") is True and not blocked
    if saved and not re.fullmatch("[a-f0-9]{12}",version or ""):
        raise ValueError("Invalid image version")
    row={"name":label(item.get("name")),"status":status(item.get("status")),
         "image":{"blocked":blocked,"saved":saved,"version":version if saved else None}}
    native = item.get("ids", {}).get("feed")
    if not blocked and type(native) is int and native > 0 and item.get("status") == "confirmed" and not item.get("merged_into"):
        row["image"]["on_demand"] = True
    if item.get("merged_into"):
        row["merged_into"]=reference(kind,item["merged_into"])
    ids={}
    for source,value in item.get("ids",{}).items():
        if source not in {"pitchapi","logs"}:
            continue
        pattern=({"clubs":r"t_[A-Za-z0-9_-]+","players":r"p_[A-Za-z0-9_-]+"}.get(kind,r"(?!)")
                 if source=="pitchapi" else r"[0-9]+")
        if not re.fullmatch(pattern,str(value)):
            raise ValueError("Invalid public source ID")
        ids[source]={"value":str(value),"status":status(item.get("links",{}).get(source,{}).get("status"))}
    row["ids"]=ids
    spellings={}
    def keep(spelling):
        # Only public fields determine uniqueness and ordering.
        spellings[tuple(spelling.get(k, "") for k in SPELLING_FIELDS)] = spelling

    reviewed = defaultdict(set)
    log_copies = []
    for s in item.get("spellings",[]):
        if s.get("source") not in SOURCES or not s.get("text"):
            continue
        spelling={"text":label(s["text"]),"status":status(s.get("status"))}
        fixture_decision = (s.get("rule") == FIXTURE_DECISION_RULE and s.get("managed_by") == "identity-decisions"
                            and s.get("automatic") is False and spelling["status"] == "confirmed"
                            and (kind == "clubs" or kind == "players" and s.get("club")))
        parent=item.get("links",{}).get(s["source"])
        if parent is not None:
            parent_status = status(parent.get("status"))
            if parent_status == "review" or not fixture_decision:
                evidence={spelling["status"], parent_status}
                spelling["status"]="review" if "review" in evidence else "probable" if "probable" in evidence else "confirmed"
        if fixture_decision or s.get("rule") in ({"admin","manual","verified-sheet","dated-registry","repeated-near-match",
                              "name-club-date","spelling-table","club-key-country-league"} | FIXTURE_CLUB_RULES):
            spelling["rule"]=s["rule"]
        if s.get("club"):
            spelling["club"]=reference("clubs",s["club"])
        for k in ("first_seen","last_seen"):
            if s.get(k):
                spelling[k]=checked_date(s[k])
        if kind == "players" and fixture_decision and s["source"] == "pitchapi" and spelling["status"] == "confirmed":
            reviewed[spelling["text"]].add(spelling["club"])
        if (kind == "players" and s["source"] == "logs" and s.get("managed_by") == "pitchapi"
                and s.get("rule") == "id-bridge" and s.get("automatic") is True
                and not s.get("club") and spelling["status"] == "probable"):
            log_copies.append(spelling)
            continue
        keep(spelling)
    # A second, unscoped copy would downgrade the reviewed name in confirmed-only lookups.
    # Retain the original probable evidence for every other club in this player's export.
    for spelling in log_copies:
        approved = reviewed.get(spelling["text"])
        # A separate unresolved source is not part of the reviewed link.
        if not approved or any(s["text"] == spelling["text"] and s["status"] != "confirmed"
                               and (not s.get("club") or s["club"] in approved)
                               for s in spellings.values()):
            keep(spelling)
            continue
        for club in {spell["club"] for spell in item.get("clubs", [])} - approved:
            keep(dict(spelling, club=club))
    public_spellings = [spellings[k] for k in sorted(spellings)]
    row["spellings"] = club_spellings(public_spellings) if kind == "clubs" else public_spellings
    if kind=="players":
        row["clubs"]=[]
        for spell in item.get("clubs",[]):
            start,end=checked_date(spell["from"]),checked_date(spell.get("to"))
            club=reference("clubs",spell["club"])
            if not club or not start or (end and end<start):
                raise ValueError("Invalid club spell")
            row["clubs"].append({"club":club,"from":start,"to":end,"status":status(spell.get("status"))})
    else:
        row["country"]=label(item.get("country"))
        if kind=="clubs":
            row.update(short_name=label(item.get("short_name")),national=item.get("national") is True,
                       current_league=reference("leagues",item.get("current_league")))
    return row


def priced_scope(maps, listings):
    from football_identity_names import LEAGUES, folded

    # Use the same five league scopes as the hosted pricing models.
    priced_names = {name: scope for scope, name in LEAGUES.items()}
    priced_names["spain", "laliga"] = "la-liga"
    leagues = {}
    seen = set()
    for key, league in maps["leagues"].items():
        scope = priced_names.get((folded(league.get("country")), folded(league.get("name"))))
        if scope and league.get("status") == "confirmed" and not league.get("merged_into"):
            if scope in seen:
                raise ValueError("Ambiguous priced league")
            leagues[key] = league
            seen.add(scope)
    if seen != LEAGUES.keys():
        raise ValueError("Missing priced league")

    native_ids = {team["id"] for league in leagues.values()
                  for team in listings.get(str(league.get("ids", {}).get("feed")), {}).get("clubs", [])}
    clubs = {}
    for key, club in maps["clubs"].items():
        league = club.get("current_league")
        if not club.get("national") and (league in leagues or club.get("ids", {}).get("feed") in native_ids):
            clubs[key] = dict(club, current_league=league if league in leagues else None)

    def keep_references(records):
        # Remove merged aliases whose target is outside scope, including chains.
        while True:
            dangling = {key for key, row in records.items()
                        if row.get("merged_into") and row["merged_into"] not in records}
            if not dangling:
                return records
            for key in dangling:
                del records[key]

    clubs = keep_references(clubs)
    players = {}
    for key, player in maps["players"].items():
        spells = [spell for spell in player.get("clubs", []) if spell["club"] in clubs]
        if spells:
            players[key] = dict(player, clubs=spells)
    players = keep_references(players)
    for records in (clubs, players):
        for key, row in records.items():
            records[key] = dict(row, spellings=[alias for alias in row.get("spellings", [])
                                               if not alias.get("club") or alias["club"] in clubs])
    return {"leagues": leagues, "clubs": clubs, "players": players}


def export_map(archive,output,*,private_origin=None,clubs_only=False,priced_leagues_only=False):
    maps = {kind: {} if clubs_only and kind == "players" else
            json.loads((archive/"identity"/(kind+".json")).read_bytes()) for kind in KINDS}
    choices = {}
    portraits = archive / "identity/portrait-decisions.json"
    if not clubs_only and portraits.exists():
        from football_portrait_decisions import KEY, canonical
        for key, row in json.loads(portraits.read_bytes()).items():
            if not KEY.fullmatch(key):
                raise ValueError("Invalid portrait scope")
            choices[key] = None
            if row["status"] == "confirmed":
                pid = canonical(maps["players"], row["id"])
                if maps["players"][pid]["status"] == "confirmed":
                    choices[key] = pid
    portrait_people = {k: maps["players"][k] for k in set(choices.values()) if k}
    listings=json.loads((archive/"registry/state.json").read_bytes())["teams"]
    if priced_leagues_only:
        if clubs_only:
            raise ValueError("Priced scope applies only to the public map")
        maps = priced_scope(maps, listings)
    blocks = {}
    if not clubs_only:
        from football_image_takedowns import archive_blocks

        blocks = archive_blocks(archive)
    doc={"version":1}
    for kind,records in maps.items():
        doc[kind]={key:exported(maps,kind,key,item) for key,item in records.items()}
        for key in records.keys() & blocks.keys():
            doc[kind][key]["image"] = {"blocked": True, "saved": False, "version": blocks[key]}
    if choices:
        # Image-only references cannot become new candidates in public or model name matching.
        doc["atlas_portraits"] = choices
        for pid, person in portrait_people.items():
            if pid not in doc["players"]:
                minimal = dict(person, name=None, clubs=[], spellings=[], ids={"feed":person["ids"].get("feed")})
                image = exported(maps, "players", pid, minimal)["image"]
                if pid in blocks:
                    image = {"blocked":True, "saved":False, "version":blocks[pid]}
                doc.setdefault("atlas_images", {})[pid] = image
    clubs={r["ids"]["feed"]:key for key,r in maps["clubs"].items() if "feed" in r.get("ids",{})}
    for league,r in sorted(maps["leagues"].items()):
        for team in listings.get(str(r.get("ids",{}).get("feed")),{}).get("clubs",[]):
            key=clubs.get(team["id"])
            if key and not doc["clubs"][key]["national"]:
                memberships=doc["clubs"][key].setdefault("leagues_seen",[])
                if league not in memberships:memberships.append(league)
    if clubs_only:
        day = checked_date(json.loads((archive/"identity/review-report.json").read_bytes())["as_of"])
        if not day or not doc["leagues"] or not any(
            alias.get("rule") == "verified-club-spelling" and alias["status"] == "confirmed"
            for club in doc["clubs"].values() for alias in club["spellings"]
        ):
            raise ValueError("Private club snapshot is not ready")
        doc["as_of"] = day
    body=json.dumps(doc,ensure_ascii=False,separators=(",",":"),sort_keys=True).encode()
    if private_origin is not None:
        host=urlsplit(private_origin).hostname or ""
        protected={s for s in host.split(".")[:-1] if s and s not in {"api","www"}}
        if not protected or any(s.encode() in body.lower() for s in protected):
            raise ValueError("Private source in public export")
    packed=gzip.compress(body,compresslevel=6,mtime=0)
    if not output.exists() or output.read_bytes()!=packed:
        output.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=output.parent,delete=False) as f:
            path=Path(f.name)
        try:
            path.write_bytes(packed)
            os.replace(path,output)
        finally:
            path.unlink(missing_ok=True)
    return {kind:len(records) for kind,records in maps.items()}


def hosted_club_snapshot(doc):
    """Project only unique, confirmed club names within the five hosted league scopes."""
    from football_identity_names import LEAGUES
    from soccer_data_feed import norm

    scopes = {(norm(country), norm(name)): scope for scope, (country, name) in LEAGUES.items()}
    league_ids = {}
    for key, league in doc["leagues"].items():
        scope = scopes.get((norm(league.get("country")), norm(league.get("name"))))
        if scope and league.get("status") == "confirmed" and not league.get("merged_into"):
            if scope in league_ids.values():
                raise ValueError("Ambiguous hosted league")
            league_ids[key] = scope
    entries = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    for key, club in doc["clubs"].items():
        if club.get("national"):
            continue
        memberships = set(club.get("leagues_seen", ())) | {club.get("current_league")}
        names = [(club.get(field), "display") for field in ("name", "short_name")]
        names.extend((s["text"], s["status"]) for s in club.get("spellings", ()) if not s.get("club"))
        for league_id in memberships & league_ids.keys():
            scope = league_ids[league_id]
            for name, evidence in names:
                key_name = norm(name)
                if key_name:
                    effective = evidence if club["status"] == "confirmed" and not club.get("merged_into") else "review"
                    entries[scope][key_name][key].add(effective)
    clubs = {}
    for league, aliases in entries.items():
        selected = {}
        for name, claims in aliases.items():
            if len(claims) == 1:
                (club, evidence), = claims.items()
                # An older "probable" copy of a confirmed name takes nothing away; a "review" mark still does.
                if "display" in evidence or evidence - {"probable"} == {"confirmed"}:
                    selected[name] = club
        if selected:
            clubs[league] = selected
    if not clubs:
        raise ValueError("No confirmed hosted club names")
    return {"version": 1, "as_of": checked_date(doc["as_of"]), "clubs": clubs}


def publish_hosted_clubs(archive, store):
    from hosted_match_consumers import CLUB_SNAPSHOT

    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "club-map.json.gz"
        export_map(archive, path, clubs_only=True)
        with gzip.open(path, "rt", encoding="utf8") as file:
            snapshot = hosted_club_snapshot(json.load(file))
    store.put(CLUB_SNAPSHOT, snapshot)
    return sum(map(len, snapshot["clubs"].values()))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive",required=True,type=Path)
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--output", type=Path)
    target.add_argument("--publish-hosted-clubs", action="store_true")
    p.add_argument("--clubs-only", action="store_true", help="prepare a dated club snapshot for a private runner")
    p.add_argument("--guard-origin",action="store_true",help="check public strings against the private connection settings")
    p.add_argument("--priced-leagues-only", action="store_true", help="include only the five priced leagues")
    args=p.parse_args()
    try:
        if args.publish_hosted_clubs:
            import requests
            from soccer_data_feed import PrivateStore
            try:
                print(f"Hosted club snapshot: {publish_hosted_clubs(args.archive, PrivateStore())} names")
            except requests.RequestException:
                p.exit(1, "Private hosted club snapshot publication failed.\n")
            raise SystemExit(0)
        origin=None
        if args.guard_origin:
            import hashlib
            from published_team_context_job import ORIGIN_HASH
            from soccer_data_feed import PrivateStore
            origin=(PrivateStore().get("published-team-xg-v1/connection.json") or {}).get("origin","").rstrip("/")
            if hashlib.sha256(origin.encode()).hexdigest()!=ORIGIN_HASH:
                raise ValueError("Unknown source")
        counts = export_map(args.archive, args.output, private_origin=origin, clubs_only=args.clubs_only,
                            priced_leagues_only=args.priced_leagues_only)
        print(json.dumps(dict(counts, compressed_bytes=args.output.stat().st_size), sort_keys=True))
    except (OSError,ValueError,TypeError,AttributeError,KeyError):
        p.exit(1,"Public identity export failed validation.\n")
