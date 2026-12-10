"""Read player rows from the two private price sources without persisting prices in the map."""
import gzip
import json
from football_prop_names import utc
from football_identity_names import valid_text
from football_shots_extract import HUB_LEAGUES, HUB_MARKETS, PLAYER_MARKETS, decimal, hub_kickoff, market_quotes


def document(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def remap(row, club):
    if "scope" not in row:
        return row
    scope=row["scope"]
    stated=row.get("club_text")
    return dict(row,home=club(scope,row["home_text"]),away=club(scope,row["away_text"]),
                club=(club(scope,stated) or "unknown") if stated else None)


def paddy_rows(archive, club, prices=True):
    months = sorted((archive/"prices/odds-api-io").glob("*/*.json.gz"))
    if not months:
        raise ValueError("Missing private price months")
    for path in months:
        scope = path.parent.name
        for event, f in document(path)["events"].items():
            if not isinstance(f, dict) or not all(valid_text(f.get(s)) for s in ("home","away")):
                yield dict(source="paddy-power",event=str(event),name=None,kickoff=None,home=None,away=None,
                           error="invalid-source-fixture"),None
                continue
            base = dict(source="paddy-power", event=str(event), kickoff=utc(f.get("date")),
                        home=club(scope,f.get("home")), away=club(scope,f.get("away")),
                        scope=scope, home_text=f.get("home"), away_text=f.get("away"), club=None, source_id=None)
            if str(f.get("id")) != str(event):
                base["error"] = "source-fixture-conflict"
            books = f.get("books") or {}
            markets = books.get("Paddy Power", []) if isinstance(books,dict) else None
            if not isinstance(markets,list):
                yield dict(base,name=None,error="invalid-source-fixture"),None
                continue
            for m in markets:
                if isinstance(m, dict) and m.get("name") not in PLAYER_MARKETS and m.get("name") != "Player Props":
                    continue
                if not isinstance(m,dict) or not isinstance(m.get("odds"),list):
                    yield dict(base,name=None,error="invalid-source-market"),None
                    continue
                if any(not isinstance(o,dict) or not valid_text(o.get("label")) for o in m["odds"]):
                    if m.get("name") in PLAYER_MARKETS or m.get("name") == "Player Props":
                        yield dict(base,name=None,error="invalid-name"),None
                    m=dict(m,odds=[o for o in m["odds"] if isinstance(o,dict) and valid_text(o.get("label"))])
                if m.get("name") == "Player Props":
                    for o in m["odds"]:
                        label=o.get("label") or ""
                        name=label.removesuffix(" (Player Shots Created)")
                        if name != label:
                            yield dict(base,name=name),None
                        else:
                            yield dict(base,name=label,error="unclassified-player-prop"),None
                    continue
                if m.get("name") not in PLAYER_MARKETS:
                    continue
                for o in m["odds"]:
                    yield dict(base,name=o.get("label")), None
                if not prices:
                    continue
                for q in market_quotes(m):
                    yield dict(base,name=q["name"]), q



def capture_rows(archive, snapshots, club):
    yield from paddy_rows(archive, club)
    captures = sorted(snapshots.glob("statshub-props-*.json.gz"))
    if not captures:
        raise ValueError("Missing private prop snapshots")
    for path in captures:
        doc = document(path)
        if doc.get("source") != "statshub prop screener (logged-in website)":
            raise ValueError("Unexpected prop capture source")
        fixtures = {f["id"]:f for f in doc["fixtures"]}
        if len(fixtures) != len(doc["fixtures"]):
            raise ValueError("Duplicate snapshot fixture")
        for values in doc["rows"]:
            r = dict(zip(doc["columns"],values,strict=True))
            event = r["eventId"]
            f = fixtures.get(event,{})
            scope = HUB_LEAGUES.get(f.get("tournamentId"))
            stated = r["teamName"]
            # The source's own side text may exactly reproduce a fixture side spelling.
            home, away = club(scope,f.get("home")), club(scope,f.get("away"))
            team = club(scope,stated) if valid_text(stated) else None
            base = dict(source="statshub",event=str(event),kickoff=hub_kickoff(f.get("start")),
                        home=home,away=away,scope=scope,home_text=f.get("home"),away_text=f.get("away"),
                        club=team if team or not stated else "unknown",club_text=stated,
                        source_id=str(r["playerId"]) if r["playerId"] is not None else None,
                        name=r["playerName"] if valid_text(r["playerName"]) else None)
            yield base,None
            market = HUB_MARKETS.get(r["statType"])
            if market:
                for book, price in r["books"].items():
                    yield base,dict(market=market, line=decimal(r["line"]), direction=r["oddsType"],
                                    book=book, price=decimal(price), captured=utc(doc["at"]))
