"""Measure Paddy Power coverage from the starters on both verified sides."""
from collections import Counter, defaultdict
from difflib import get_close_matches

from football_identity_names import valid_text
from football_identity_review import fingerprint
from football_prop_names import exact, fixture_index, sync_reviews


def starter_report(people, review, results, fixtures, boards, day):
    catalog = fixture_index(fixtures)
    offers = defaultdict(list)
    hub_games = {}
    absent = {"paddy-power":0, "statshub":0}
    for row in results:
        if row["status"] == "absent":
            absent[row["source"]] += 1
        if row["source"] == "paddy-power" and row.get("priced_markets"):
            offers[row.get("fixture")].append(row)
        if row["source"] == "statshub":
            hub_games[row["event"],row["kickoff"],row["home"],row["away"]] = dict(row,event="statshub/"+row["event"])

    # Several source IDs can describe the same native game. Count its starters once.
    games = {}
    for board in [*boards, *hub_games.values()]:
        key = (board["kickoff"], board["home"], board["away"])
        f = catalog.get(key, {}) if all(key) and not board.get("error") else {}
        ref = f.get("id")
        # Include the source ID when the ordered clubs or kickoff are unknown.
        group = key if all(key) else (*key, board["event"])
        game = games.setdefault(group, dict(fixture=ref, kickoff=key[0], home=key[1], away=key[2],
                                home_text=board.get("home_text"),away_text=board.get("away_text"),
                                events=set(), error=f.get("error") or board.get("error")))
        game["events"].add(board["event"])

    active, report = {}, []
    totals = Counter(starters=0, missing=0, missing_shots=0, missing_shots_on_target=0,
                     assessed_fixtures=0, unassessed_fixtures=0, excluded_fixtures=0)
    for game in sorted(games.values(), key=lambda g:(g["kickoff"] or "",str(g["fixture"]),sorted(g["events"]))):
        key = game["kickoff"],game["home"],game["away"]
        f = catalog.get(key, {})
        game["events"] = sorted(game["events"])
        report.append(game)
        sides, sheet = f.get("starters") or {}, f.get("sheet") or {}
        game["outcome_check"] = f.get("outcome_check")
        if game["outcome_check"] == "differ":
            game["status"] = "excluded-team-totals"
            totals["excluded_fixtures"] += 1
            continue
        clubs = key[1:]
        if game["error"] or not all(sides.get(c) and sheet.get(c) for c in clubs):
            game["status"] = game["error"] or "starting-sheet-unavailable"
            totals["unassessed_fixtures"] += 1
            continue
        listed = [(native,name,c) for c in clubs for native,name in sides[c]]
        native_ids = [n for n,_,_ in listed if n is not None]
        if (len(set(native_ids)) != len(native_ids) or any(not valid_text(name) or [n,name] not in sheet[c]
                for n,name,c in listed) or any(not valid_text(name) for c in clubs for _,name in sheet[c])):
            game["status"] = "invalid-starting-sheet"
            totals["unassessed_fixtures"] += 1
            continue
        linked = defaultdict(set)
        candidates = defaultdict(set)
        for r in offers[game["fixture"]]:
            if r["event"] not in game["events"]:
                continue
            if r.get("player") and r["reason"] == "verified-sheet" and r["status"] in {"confirmed","probable"}:
                native = people[r["player"]]["ids"]["feed"]
                linked[native,r["linked_club"]].update(r["priced_markets"])
            elif valid_text(r["name"]):
                for c in clubs:
                    if r.get("club") in (None,c):
                        candidates[c].add(r["name"])
        game.update(status="assessed", starters=len(listed), missing=0, missing_shots=0,
                    missing_shots_on_target=0, missing_players=[])
        totals["assessed_fixtures"] += 1
        for native,name,c in listed:
            markets = linked[native,c]
            for market in ("shots","shots_on_target"):
                game["missing_"+market] += int(market not in markets)
            if markets:
                continue
            labels = sorted(candidates[c])
            folded = {exact(label) for label in labels}
            nearest = get_close_matches(exact(name),sorted(folded),n=3,cutoff=0.65)
            suggestions = [label for match in nearest for label in labels if exact(label)==match][:3]
            game["missing_players"].append(dict(club=c, name=name, native_player=native, suggestions=suggestions))
            game["missing"] += 1
            kind = "paddy-power-starter"
            token = kind+"/"+fingerprint(c,exact(name))
            item = active.setdefault(token,dict(kind=kind,source="paddy-power",managed_by="prop-starters",club=c,
                                     text=name,reason="no-linked-shots-price",fixtures={},suggestions=[]))
            item["fixtures"][game["fixture"]] = game["kickoff"]
            item["suggestions"] = (item["suggestions"]+[s for s in suggestions if s not in item["suggestions"]])[:5]
        for field in ("starters","missing","missing_shots","missing_shots_on_target"):
            totals[field] += game[field]
    sync_reviews(review,active,"prop-starters",day)
    return dict(totals=dict(totals),fixtures=report,absent_names_by_source=absent)
