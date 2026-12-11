"""Read saved football prices and Theo models without touching the capture jobs."""
from datetime import datetime
import gzip
import json
from math import isclose
import re

from football_prop_names import utc
from football_shots_extract import HUB_LEAGUES, HUB_MARKETS, decimal, hub_kickoff

LEAGUES = {**HUB_LEAGUES, 7: "champions-league"}
MARKETS = {**HUB_MARKETS, "totalTackle": "tackles"}
HORIZONS = {"S": "short", "M": "medium", "L": "long", "XL": "extraLong"}
MOVIODDS_SOURCE = "moviodds_bet365"
MOVIODDS_MARKETS = {
    "50921": "shots", "50538": "shots_on_target", "177759": "fouls_committed",
    "177868": "fouls_won", "50922": "tackles",
}


def document(path):
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes())


def common(f, who, at, capture, status, offset=None):
    scope = LEAGUES.get(f.get("tournamentId"))
    market = MARKETS.get(who.get("statType"))
    line = decimal(who.get("line"))
    kickoff, captured = hub_kickoff(f.get("start")), utc(at)
    if not (scope and market and kickoff and captured and line is not None and line >= 0):
        return None
    if not all(isinstance(s, str) and s.strip() for s in (f.get("home"), f.get("away"), who.get("playerName"))):
        return None
    return {
        "source_event": str(f["id"]), "source_player": str(who["playerId"]) if who.get("playerId") is not None else None,
        "scope": scope, "market": market, "line": line, "name": who["playerName"], "club_text": who.get("teamName"),
        "home_text": f["home"], "away_text": f["away"], "kickoff": kickoff, "captured_at": captured,
        "offset_minutes": (datetime.fromisoformat(captured)-datetime.fromisoformat(kickoff)).total_seconds()/60,
        "capture_kind": capture, "capture_status": status, "scheduled_offset_minutes": offset,
    }


def price_record(row, book, side, raw):
    price = decimal(raw)
    if isinstance(book, str) and book.strip() and side in ("over","under") and price is not None and price > 1:
        return dict(row, kind="price", book=book, side=side, decimal_odds=price)


def prop_observations(doc, capture):
    fixtures = [doc["fixture"]] if capture == "fixture" else doc["fixtures"]
    by_id = {str(f["id"]):f for f in fixtures}
    if len(by_id) != len(fixtures):
        raise ValueError("Duplicate fixture in props snapshot")
    required = {"eventId","playerId","playerName","teamName","statType","line","oddsType","books"}
    cols = doc["columns"]
    if not required.issubset(cols) or len(set(cols)) != len(cols):
        raise ValueError("Invalid prop snapshot columns")
    for raw in doc["rows"]:
        who = dict(zip(cols, raw, strict=True))
        f = by_id.get(str(who["eventId"]))
        if not f:
            raise ValueError("Prop row does not name an included fixture")
        base = common(f, who, doc["at"], capture, doc.get("status") or doc.get("state") or "saved", doc.get("offsetMinutes"))
        if base:
            for book, value in who["books"].items():
                row = price_record(base,book,who["oddsType"],value)
                if row:
                    yield row


def archive_time(value):
    """Normalize a MoviOdds timestamp to UTC, retaining sub-microsecond precision."""
    normalized = utc(value)
    if not normalized:
        return None
    fraction = re.search(r"(\.\d+)(?:Z|[+-]\d{2}:\d{2})$", value)
    return normalized[:19], fraction[1].rstrip("0").rstrip(".") if fraction else ""


def moviodds_observations(doc):
    if (doc["schemaVersion"], doc["source"], doc["bookmaker"]) != (1, "moviodds", "Bet365"):
        raise ValueError("Invalid MoviOdds Bet365 archive header")
    scope = doc["league"]
    if scope not in LEAGUES.values():
        return
    kickoff = utc(doc["kickoff_utc"])
    if not kickoff or doc["fixture_id"] is None or not all(
        isinstance(doc[k], str) and doc[k].strip() for k in ("home_team", "away_team")
    ):
        raise ValueError("Invalid MoviOdds fixture")
    fields = doc["fields"]
    required = {"group_id", "side", "line", "team", "handicap", "odds", "price_ts", "suspended"}
    if not required.issubset(fields) or len(set(fields)) != len(fields):
        raise ValueError("Invalid MoviOdds archive columns")
    polls = {gid:archive_time(group.get("polled_at")) for gid,group in doc.get("groups", {}).items()
             if gid in MOVIODDS_MARKETS}
    for quote in doc["quotes"]:
        raw = dict(zip(fields, quote, strict=True))
        gid = str(raw["group_id"])
        market = MOVIODDS_MARKETS.get(gid)
        threshold = re.fullmatch(r"([1-9][0-9]*)\+", str(raw["side"]))
        poll = polls.get(gid)
        name = raw["line"]
        if not (poll and threshold and isinstance(name, str) and name.strip()) or raw["suspended"]:
            continue
        changed = archive_time(raw["price_ts"])
        if not changed or changed > poll:
            continue
        line = int(threshold[1]) - .5
        if raw["handicap"] is not None and decimal(raw["handicap"]) != line:
            continue
        captured = "".join(poll) + "Z"
        base = dict(source=MOVIODDS_SOURCE, source_event=str(doc["fixture_id"]), source_player=None,
                    scope=scope, market=market, line=line, name=name, club_text=raw["team"],
                    home_text=doc["home_team"], away_text=doc["away_team"], kickoff=kickoff, captured_at=captured,
                    price_ts=raw["price_ts"],
                    offset_minutes=(datetime.fromisoformat(captured)-datetime.fromisoformat(kickoff)).total_seconds()/60,
                    capture_kind="moviodds", capture_status="saved", scheduled_offset_minutes=None)
        row = price_record(base, "Bet365", "over", raw["odds"])
        if row:
            yield row


def theo_rows(base, raw):
    scanned = raw.get("scan") or {}
    candidates = {}
    for model in raw.get("models") or []:
        name = model.get("name")
        if not isinstance(name, str) or not name:
            continue
        for side, key in (("over","fo"),("under","fu")):
            price=decimal(model.get(key))
            if price is not None and price>1:
                candidates[name,"base",side]=(price,decimal(model.get("lam")))
        for short,pair in (model.get("w") or {}).items():
            if short not in HORIZONS or not isinstance(pair,list) or len(pair)!=2:
                continue
            # Window records contain the fitted rate and the over fair price.
            rate, price = map(decimal,pair)
            if price is not None and price>1:
                candidates[name,HORIZONS[short],"over"]=(price,rate)
    selected_price = decimal(scanned.get("fair"))
    horizon=scanned.get("h")
    priorities=("base",horizon) if scanned.get("fell") else (horizon,"base")
    selected=None
    for choice in priorities:
        matches=[key for key,(price,_) in candidates.items() if selected_price and key[0]==scanned.get("model")
                 and key[1]==choice and isclose(price,selected_price,abs_tol=1e-7)]
        if matches:
            selected=matches[0] if len(matches)==1 else None
            break
    for (name,horizon,side),(price,rate) in candidates.items():
        yield dict(base,kind="theo",book="Theo",side=side,decimal_odds=price,theo_model=name,
                   theo_horizon=horizon,theo_rate=rate,theo_selected=(name,horizon,side)==selected,theo_schema=2)


def value_observations(doc, capture="value-bets"):
    fixture = doc.get("fixture") if capture == "value-fixture" else None
    for raw in doc["rows"]:
        if fixture and str(raw.get("mid", fixture["id"])) != str(fixture["id"]):
            raise ValueError("Value-bets row does not name the captured fixture")
        f = fixture or {"tournamentId":raw.get("comp"),"id":raw["mid"],"start":raw.get("ko"),
                        "home":raw.get("home"),"away":raw.get("away")}
        who = {"statType":raw.get("market"),"line":raw.get("line"),"playerName":raw.get("player"),"playerId":raw.get("pid"),"teamName":raw.get("team")}
        base = common(f,who,raw.get("at") or doc["at"],capture,
                      doc.get("status") or doc.get("state") or "saved",doc.get("offsetMinutes"))
        if not base:
            continue
        for book in raw.get("books") or []:
            if isinstance(book,list) and len(book)>=3:
                for side, price in zip(("over","under"),book[1:3]):
                    row = price_record(base,book[0],side,price)
                    if row:
                        yield row
        yield from theo_rows(base,raw)


def files(props, value):
    for path in sorted(props.glob("statshub-props-*.json.gz")):
        yield path,"sweep"
    for path in sorted((props/"by-fixture").glob("*/props-*.json.gz")):
        yield path,"fixture"
    # The consolidated files include the component parts. If the consolidated
    # capture is unavailable, the saved parts can still be used independently.
    for path in sorted(value.glob("statshub-valuebets-*.json*")):
        part, sep, _ = path.name.partition("-part")
        if sep and (path.parent/(part+"-ALL.json.gz")).is_file():
            continue
        yield path,"value-bets"

    for path in sorted((value/"by-fixture").glob("*/*.json*")):
        yield path,"value-fixture"
