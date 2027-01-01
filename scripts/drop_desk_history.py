"""Private price history and result projection from immutable capture and delivery evidence."""
import os
import hashlib
import json
import re
import unicodedata
import desk_davis
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

import requests
from tennis_sharp_feed import BUCKET, Store, retry_report_request, utc
from price_drop_watch import START, object_key, womens
from desk_games import market_limit, pairs, remember_first


RETIREMENT = re.compile(r"\b(?:ret(?:ired|irement)?|def(?:ault(?:ed)?)?|disqualifi(?:ed|cation)|dsq|dq)\b", re.I)
WALKOVERS = {"wo", "w/o", "w.o.", "walkover", "walk-over", "withdrawn", "withdrawal", "w/d"}


def retirement_grade(ticket, score, selected_won):
    """A match moneyline needs a verified first set and the officially awarded winner."""
    if ticket.get("market", "winner") in ("spreads", "totals"):
        return {"result":"Void", "score":score, "settled_stake":0, "profit":0}
    raw = RETIREMENT.sub("", score).strip(" .")
    raw = re.sub(r"\s*\(\.?\)$","",raw).strip()
    if not re.fullmatch(r"\d+-\d+(?:\(\d+\))?(?:\s+\d+-\d+(?:\(\d+\))?)*", raw):
        return None
    sets = [(int(a),int(b)) for a,b in re.findall(r"(\d+)-(\d+)",raw)]
    short_sets = "next gen" in normal(ticket.get("league","")).replace("nextgen","next gen")
    target = 4 if short_sets else 6
    for index,(a,b) in enumerate(sets):
        hi,lo = max(a,b),min(a,b)
        complete = ((hi == 4 and lo <= 3) if short_sets else
                    ((hi == 6 and lo <= 4) or (hi == 7 and lo in (5,6))))
        partial = hi < target or (not short_sets and hi == 6 and lo in (5,6))
        if not complete and (not partial or index < len(sets)-1):
            return None
        if index == 0:
            first_complete = complete
    if not first_complete:
        return {"result":"Void", "score":score, "settled_stake":0, "profit":0}
    return {"result":"Won" if selected_won else "Lost", "score":score}


def completed_score(score, sets_needed):
    """Canonical winner-first completed sets. Retirements/incomplete scores stay open."""
    if not re.fullmatch(r"\d+-\d+(?:\(\d+\))?(?:\s+\d+-\d+(?:\(\d+\))?)*",score):
        return False
    won = lost = 0
    for a,b in re.findall(r"(\d+)-(\d+)",score):
        left,right = int(a),int(b)
        hi,lo = max(left,right),min(left,right)
        if won == sets_needed or lost == sets_needed:
            return False
        if not ((hi == 6 and lo <= 4) or (hi >= 7 and hi-lo == 2) or (hi,lo) == (7,6)):
            return False
        won += left > right
        lost += left < right
    return won == sets_needed and lost < sets_needed


def rows(store, prefix):
    response = store.request("POST", "/object/list/" + BUCKET, json={
        "prefix": prefix + "/", "limit": 100, "sortBy": {"column": "name", "order": "asc"}})
    store.require(response)
    return sorted(r["name"] for r in response.json() if re.fullmatch(r"\d{4}\.json", r["name"]))


def key(row):
    return "|".join((row["id"], row["fixture"], row["start"]))


def append_snapshot(tape, filename, snapshot):
    stamp = snapshot["observed"]
    exists = filename in tape["slots"]
    if exists and tape["slots"][filename] != stamp:
        raise ValueError("A saved scan slot changed identity")
    if filename in tape.get("limit_slots", {}):
        return
    held = set(snapshot.get("held_fixtures", []))
    for row in snapshot["events"].values():
        if row["fixture"] in held:
            continue
        for code, pair in pairs(row):
            series_key = key(row) if code == "winner" else key(row) + "|" + code
            series = tape["series"].setdefault(series_key, {"players":pair["labels"], "quotes":[]})
            prices = dict(zip(pair["labels"], pair["prices"]))
            if set(prices) != set(series["players"]):
                raise ValueError("Price series player identity changed")
            quote = [stamp, *[prices[name] for name in series["players"]]]
            if exists:
                saved = next((q for q in series["quotes"] if q[0] == stamp), None)
                if saved is None or saved[:3] != quote:
                    raise ValueError("Stored chart odds and snapshot disagree")
            else:
                series["quotes"].append(quote)
            limit = market_limit(row, pair)
            if limit is not None:
                series.setdefault("limits", {})[stamp] = limit
    tape.setdefault("limit_slots", {})[filename] = True
    tape["slots"][filename] = stamp


def restore_first_prices(store, through):
    """One-time upgrade from the private price archive, including scans awaiting chart projection."""
    book = {}
    day = START.date()
    cutoff = utc(through)
    verified_cutoff = False
    while day <= cutoff.date():
        folder = "snapshots/" + day.strftime("%Y/%m/%d")
        tape = store.get(f"presentation/desk-tapes/{day.isoformat()}.json", fresh=True) or {"slots": {}, "series": {}}
        # A capture can have succeeded before the chart worker wrote its tape.
        for name in rows(store, folder):
            if day == cutoff.date() and name[:4] > cutoff.strftime("%H%M"):
                continue
            if name not in tape["slots"]:
                snapshot = store.get(folder + "/" + name)
                if snapshot is None:
                    raise ValueError("Listed capture missing during opening odds recovery")
                append_snapshot(tape, name, snapshot)
        verified_cutoff |= through in tape["slots"].values()
        for key, series in tape["series"].items():
            eid, fixture, start, *contract = key.split("|")
            first = min((q for q in series["quotes"] if q[0] <= through and q[0] < start),
                        key=lambda q: q[0], default=None)
            if first is None:
                continue
            entry = book.setdefault(eid + "|" + fixture, {"start": start, "lines": {}})
            entry["start"] = max(entry["start"], start)
            remember_first(entry["lines"], contract[0] if contract else "winner", series["players"], first[:3])
        day += timedelta(days=1)
    if not verified_cutoff:
        raise ValueError("The opening odds archive has not reached the saved scan")
    return {k: v for k, v in book.items() if utc(v["start"]) + timedelta(days=7) > cutoff}


def normal(text):
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().casefold()
    return " ".join(re.findall(r"[a-z0-9]+", folded))


def competition(label):
    text = normal(label)
    if text in ("atp finals", "nitto atp finals turin"):
        return "atp finals turin"
    return " ".join(p for p in text.split() if p not in ("atp", "challenger", "wta", "125", "125k"))


# "M15 Bali", "W35 Pune 2": the archive names an ITF event by its prize level, the price board by the tour ("ITF Men Bali").
ITF_EVENT = re.compile(r"^\s*(?:[MW]\d+\b|\$?\d+K\b|ITF\b)", re.I)


def itf_place(name):
    place = normal(re.sub(r"^\s*(?:ITF\s+(?:Men|Women)\s+)?(?:\$?\d+K\b|[MW]\d+\b)?(?:\s*\+\s*H\b)?", "", name, flags=re.I))
    return re.sub(r" [1-9][0-9]?$", "", place).replace(" ", "")


def tournament_labels(name):
    if ITF_EVENT.match(name):
        # Never a plain city: an ATP or WTA bet must not find an ITF match in the same town.
        return {"itf " + itf_place(name)}
    exact = competition(name)
    labels = {exact}
    if desk_davis.ARCHIVE.fullmatch(name):
        labels.add("davis cup")
    if desk_davis.UNITED.match(name):
        labels.add("united cup")
    if "challenger" in normal(name).split():
        # A price board can omit the edition number on successive weeks in one city.
        labels.add(re.sub(r" [1-9][0-9]?$", "", exact))
    elif " - " in name:
        # The archive writes "event - city". The board writes the city, or the event at a Grand Slam.
        labels.update(filter(None, (competition(part) for part in name.rsplit(" - ", 1))))
        labels.update({"u s open": {"us open"}, "french open": {"roland garros"}}.get(competition(name.rsplit(" - ", 1)[0]), ()))
    return labels


# Alternate price-board spellings verified against the singles draws and player IDs.
PLAYER_ALIASES = {
    "adam faragcao": (99304, "adam farag cao"),
    "enzo lima": (85002, "enzo camargo lima"),
    "herbert jody maginley": (36878, "jody maginley"),
    "martinez elias sebastian": (134133, "sebastian martinez elias"),
    "tai leonard sach": (68624, "tai sach"),
    "yun seong chung": (28742, "yunseong chung"),
}


def same_player(label, player_id, names):
    registered = names.get(player_id)
    return label == registered or PLAYER_ALIASES.get(label) == (player_id, registered)


def round_ids(label, tour):
    rounds = {"groups":{8},"qf":{9},"sf":{10},"final":{12},"q1":{1},"q2":{2},
              "q3":{3},"qualifiers":{1,2,3},"r1":{4},"r2":{5}}
    if tour == "Challenger" or tour.startswith("ITF"):
        rounds.update({"r32":{4},"r16":{5}})
    else:
        # A round of 16 is the second, third or fourth round, depending on the size of the draw.
        rounds.update({"r3":{6},"r4":{7},"r128":{4},"r64":{4,5},"r32":{4,5,6},"r16":{5,6,7},"round robin":{8}})
    return rounds.get(label.casefold(), set())


def api_rows(table, fields, **filters):
    url = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/" + table
    token = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    response = retry_report_request(
        requests.get, url, headers={"apikey": token, "Authorization": "Bearer " + token},
        params={"select": fields, "limit": 1000, **filters}, timeout=18, allow_redirects=False,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Result records unavailable (HTTP {response.status_code})")
    result = response.json()
    if not isinstance(result,list) or len(result) >= 1000:
        raise RuntimeError("Incomplete result page")
    return result


def in_filter(ids):
    return "in.(" + ",".join(str(int(x)) for x in sorted(set(ids))) + ")"


def bind(ticket, tours, schedule, games, names):
    player, opponent = normal(ticket["player"]), normal(ticket["opponent"])
    day = date.fromisoformat(ticket["start"][:10])
    label, _, round_label = ticket["league"].rpartition(" - ")
    rounds = round_ids(round_label, ticket["tour"])
    davis_singles = desk_davis.market(ticket["league"]) == "singles"
    united = bool(desk_davis.united_tour(ticket["league"]))
    itf = ticket["tour"].startswith("ITF")
    wanted = "davis cup" if davis_singles else "united cup" if united else "itf " + itf_place(label) if itf else competition(label)
    matches = set()
    for row in [*schedule, *games]:
        tour = tours.get(row["tour_id"])
        if not tour:
            continue
        if davis_singles:
            if not desk_davis.singles_round(ticket["league"], tour["name"]) or row["round_id"] not in {13,14,15,16}:
                continue
        elif not united and row["round_id"] not in rounds:
            continue
        if not womens(ticket["tour"]) and ("challenger" in tour["name"].casefold()) != (ticket["tour"] == "Challenger"):
            continue
        first, last = (-3, 13) if ticket["tour"] == "Challenger" or itf else (-9, 15)
        if not first <= (day - date.fromisoformat(tour["date"][:10])).days <= last:
            continue
        if wanted not in tournament_labels(tour["name"]):
            continue
        if united or wanted != competition(tour["name"]):
            row_day = row.get("date")
            if row_day:
                if abs((day - date.fromisoformat(row_day[:10])).days) > 1:
                    continue
            elif not -3 <= (day - date.fromisoformat(tour["date"][:10])).days <= 6:
                continue
        p = row.get("player1_id",row.get("winner_id"))
        q = row.get("player2_id",row.get("loser_id"))
        if same_player(player, q, names) and same_player(opponent, p, names):
            p,q = q,p
        if same_player(player, p, names) and same_player(opponent, q, names) and p != q:
            matches.add((row["tour_id"],row["round_id"],p,q))
    return list(matches.pop()) if len(matches) == 1 else None


def native_outcome(ticket, games, schedule, now):
    if not ticket.get("binding") or utc(ticket["start"]) >= now:
        return None
    tour, rnd, player, other = ticket["binding"]
    pair = {player, other}
    candidates = [r for r in games if r["tour_id"] == tour and r["round_id"] == rnd
                  and {r["winner_id"],r["loser_id"]} == pair]
    day = date.fromisoformat(ticket["start"][:10])
    voids = [r for r in schedule if r["tour_id"] == tour and r["round_id"] == rnd
             and {r["player1_id"],r["player2_id"]} == pair and str(r.get("result") or "").lower().strip() in WALKOVERS]
    if len(candidates) != 1:
        return {"result":"Void","score":"W/O"} if not candidates and len(voids) == 1 else None
    row = candidates[0]
    if not row.get("date") or abs((date.fromisoformat(row["date"][:10]) - day).days) > 1:
        return None
    score = str(row["result"] or "").strip()
    if score.lower() in WALKOVERS:
        return {"result":"Void","score":score}
    if voids:
        return None
    if RETIREMENT.search(score):
        return retirement_grade(ticket, score, row["winner_id"] == player)
    if ticket.get("market") in ("spreads","totals") and re.search(r"\babandoned\b",score,re.I):
        return {"result":"Void","score":score,"settled_stake":0,"profit":0}
    label = normal(ticket["league"])
    slam = any(title in label for title in ("australian open","roland garros","french open","wimbledon","us open"))
    need = 3 if slam and rnd >= 4 and not womens(ticket.get("tour", "")) else 2
    return grade_completed(ticket,score,row["winner_id"]==player,need)


def grade_completed(ticket, score, selected_won, need):
    if not completed_score(score,need):
        return None
    if ticket.get("market","winner") in ("spreads","totals"):
        from desk_games import grade
        sets = [(int(a),int(b)) for a,b in re.findall(r"(\d+)-(\d+)",score)]
        return {"score":score, **grade(ticket,sets,selected_won)}
    return {"result":"Won" if selected_won else "Lost","score":score}


# Reviewed draw snapshot for the November backlog. Only the scheduled single writer grades it.
DRAW_REVIEW = "f52e8197cb69cda7b9a500b469b7360f34af2e4a29a35d14193a353192367ec5"


@lru_cache(maxsize=1)
def draw_review():
    packet = Store().get("presentation/result-reviews/" + DRAW_REVIEW + ".json")
    if packet is None:
        return {}
    encoded = json.dumps(packet, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(encoded).hexdigest() != DRAW_REVIEW:
        raise ValueError("Reviewed draw evidence failed its integrity check")
    return {(r["league"], utc(r["start"]), tuple(r["players"])): r for r in packet}


def reviewed_outcome(ticket, games, schedule, now):
    grade = native_outcome(ticket, games, schedule, now)
    if grade or ticket.get("tour") != "Challenger" or not "2026-11-22" <= ticket["start"][:10] <= "2026-11-24":
        return grade
    start = utc(ticket["start"])
    if not start or now <= start:
        return None
    key = (ticket["league"], start, tuple(sorted([ticket["player"], ticket["opponent"]])))
    review = draw_review().get(key)
    if not review:
        return None
    replacement = review.get("replaced")
    if replacement:
        # No score from the replacement match can be carried over to the original bet.
        def recorded(opponent):
            return [g for g in games if (g["tour_id"],g["round_id"]) == (replacement["tour_id"],replacement["round_id"])
                    and {g["winner_id"],g["loser_id"]} == {replacement["player"],opponent}]
        if not ticket.get("binding") and not recorded(replacement["original"]) and len(recorded(replacement["replacement"])) == 1:
            return {"result":"Void","score":"Opponent replaced before play"}
        return None
    row = review["row"]
    binding = ticket.get("binding")
    if not binding or list(binding[:2]) != [row["tour_id"],row["round_id"]] or set(binding[2:]) != {row["winner_id"],row["loser_id"]}:
        return None
    if any(g["tour_id"] == binding[0] and g["round_id"] == binding[1] and
           {g["winner_id"],g["loser_id"]} == set(binding[2:]) for g in games):
        return None
    return native_outcome(ticket, [row], schedule, now)


def official_draw_outcome(ticket, games, schedule, now):
    from desk_draw_scores import event_ids, load_draw
    binding = ticket.get("binding")
    league, _, rnd = ticket["league"].rpartition(" - ")
    city = competition(league)
    start = utc(ticket["start"])
    if (ticket.get("tour") != "Challenger" or not binding or binding[1]!=4 or rnd.lower() not in ("r1","r32")
            or not start or start >= now or now-start>timedelta(days=14)):
        return None
    tour, rnd_id, p, q = binding
    def pair(row,a,b):
        return (row["tour_id"],row["round_id"])==(tour,rnd_id) and {row[a],row[b]}=={p,q}
    if any(pair(r,"winner_id","loser_id") for r in games):
        return None
    scheduled = [r for r in schedule if pair(r,"player1_id","player2_id")]
    if len(scheduled)!=1 or city not in event_ids():
        return None
    scores,digest = load_draw(city,start.date())
    def draw_name(name,player_id):
        label=normal(name)
        alias=PLAYER_ALIASES.get(label)
        return alias[1] if alias and alias[0]==player_id else label
    player,other = draw_name(ticket["player"],p),draw_name(ticket["opponent"],q)
    result=scores.get(tuple(sorted((player,other))))
    if not result or not digest:
        return None
    winner,score = result
    # A conflicting/non-final score in the archive needs a review.
    saved = str(scheduled[0].get("result") or "").strip()
    if saved and saved != score:
        return None
    grade=grade_completed(ticket,score,winner==player,2)
    return {**grade,"draw_sha256":digest} if grade else None


def outcome(ticket, games, schedule, now):
    return reviewed_outcome(ticket,games,schedule,now) or official_draw_outcome(ticket,games,schedule,now)


def mens_grade(ticket, tours, schedule, games, names, now):
    if desk_davis.market(ticket["league"]) == "tie":
        matched = desk_davis.tie_result(ticket, tours, games, now)
        if matched:
            ticket["binding"], grade = matched
            return grade
        return None
    ticket["binding"] = ticket.get("binding") or bind(ticket, tours, schedule, games, names)
    return outcome(ticket, games, schedule, now)


def player_match(label, registered):
    """2 for the same name, 1 when one is the other with a name left out ("James Trotter", "James Kent Trotter"), else 0."""
    a, b = set(normal(label).split()), set((registered or "").split())
    return 2 if a == b and a else 1 if len(a & b) >= 2 and (a <= b or b <= a) else 0


def find_by_players(tickets, tours):
    """For bets the usual route cannot place: the board gave no town, another town, or a shorter name than the archive.
    Same level, same two players (one of them exact), a day apart at most, and only one match that fits. Binds the bets it
    finds and returns their matches."""
    days = sorted({date.fromisoformat(t["start"][:10]) + timedelta(days=n) for t in tickets for n in (-1, 0, 1)})
    games = [r for day in days for r in api_rows("oncourt_games", "tour_id,round_id,winner_id,loser_id,date,result", date=f"eq.{day}")
             if r["tour_id"] in tours]
    ids = sorted({r[c] for r in games for c in ("winner_id", "loser_id")})
    names = {}
    for start in range(0, len(ids), 100):
        names.update({r["id"]: normal(r["name"]) for r in api_rows("oncourt_players", "id,name", id=in_filter(ids[start:start+100]))})
    kept = []
    for t in tickets:
        day, itf, fits = date.fromisoformat(t["start"][:10]), t["tour"].startswith("ITF"), []
        for r in games:
            title = tours[r["tour_id"]]["name"]
            if (bool(ITF_EVENT.match(title)) != itf or ("challenger" in title.casefold()) != (t["tour"] == "Challenger")
                    or abs((date.fromisoformat(r["date"][:10]) - day).days) > 1):
                continue
            for p, q in ((r["winner_id"], r["loser_id"]), (r["loser_id"], r["winner_id"])):
                found = player_match(t["player"], names.get(p)), player_match(t["opponent"], names.get(q))
                if min(found) and max(found) == 2:
                    fits.append((r, [r["tour_id"], r["round_id"], p, q]))
        if len(fits) == 1:
            if fits[0][0] not in kept:  # one result per match, however many bets are on it
                kept.append(fits[0][0])
            t["binding"] = fits[0][1]
    return kept


def mens_grades(tickets, now):
    """The result of each men's bet, or None. A second look only for bets six hours after the start that still have no match,
    or whose match sits in a tournament the usual route did not read."""
    tours, schedule, games, names = event_data(tickets)
    grades = [mens_grade(t, tours, schedule, games, names, now) for t in tickets]
    read = {r["tour_id"] for r in [*schedule, *games]}
    lost = [t for t, g in zip(tickets, grades) if not g and (not t.get("binding") or t["binding"][0] not in read)
            and not desk_davis.market(t["league"]) and not desk_davis.UNITED.match(t["league"])
            and now - utc(t["start"]) > timedelta(hours=6)]
    if not lost:
        return grades
    try:
        extra = find_by_players(lost, tours)
    except (requests.RequestException, RuntimeError) as exc:  # the usual results stand; the next check looks again
        print(f"Second look for results unavailable: {type(exc).__name__}.")
        return grades
    known = {(g["tour_id"], g["round_id"], g["winner_id"], g["loser_id"]) for g in games}
    games = games + [g for g in extra if (g["tour_id"], g["round_id"], g["winner_id"], g["loser_id"]) not in known]
    return [g or (mens_grade(t, tours, schedule, games, names, now) if t.get("binding") else None) for g, t in zip(grades, tickets)]


def event_data(tickets):
    days = [date.fromisoformat(t["start"][:10]) for t in tickets]
    tours = {r["id"]:r for r in api_rows("oncourt_tours","id,date,name",
             **{"and":f"(date.gte.{min(days)-timedelta(days=16)},date.lte.{max(days)+timedelta(days=9)})"})}
    wanted = {"davis cup" if desk_davis.market(t["league"]) else "united cup" if desk_davis.UNITED.match(t["league"])
              else "itf " + itf_place(t["league"].rpartition(" - ")[0]) if t["tour"].startswith("ITF") else competition(t["league"].rpartition(" - ")[0])
              for t in tickets}
    ids = sorted(i for i,r in tours.items() if tournament_labels(r["name"]) & wanted)
    schedule, games, names = [], [], {}
    for start in range(0,len(ids),2):
        sel = in_filter(ids[start:start+2])
        schedule.extend(api_rows("oncourt_today","tour_id,round_id,player1_id,player2_id,result",tour_id=sel))
        games.extend(api_rows("oncourt_games","tour_id,round_id,winner_id,loser_id,date,result",tour_id=sel))
    player_ids = sorted({r[c] for r in schedule for c in ("player1_id","player2_id")} |
                        {r[c] for r in games for c in ("winner_id","loser_id")})
    for start in range(0,len(player_ids),100):
        names.update({r["id"]:normal(r["name"]) for r in api_rows("oncourt_players","id,name",id=in_filter(player_ids[start:start+100]))})
    return tours, schedule, games, names


def wta_result(ticket, events):
    """Match a women's singles result to the recorded city/event, round, players and UTC date."""
    label, _, rnd = ticket["league"].rpartition(" - ")
    location = normal(re.sub(r"^WTA\s+(?:125k?\s+)?", "", label, flags=re.I))
    rounds = {"sf":{"semifinal"}, "qf":{"quarterfinal"}, "final":{"final"},
              "r1":{"first round"}, "r2":{"second round"}, "r3":{"third round"},
              "qualifiers":{"qualifying first round","qualifying second round","qualifying final"},
              "q1":{"qualifying first round"}, "groups":{"round robin","group stage"}}
    expected = rounds.get(rnd.casefold(), set())
    numbered = re.fullmatch(r"r(16|32|64|128)", rnd.casefold())
    if numbered:
        expected = {"round of " + numbered[1]}
    names = (normal(ticket["player"]), normal(ticket["opponent"]))
    united = bool(desk_davis.UNITED.match(ticket["league"]))
    matches = []
    for event in events:
        if united and not any(desk_davis.UNITED.match(event.get(k) or "") for k in ("name", "shortName")):
            continue
        for group in event.get("groupings", []):
            if group.get("grouping", {}).get("slug") != "womens-singles":
                continue
            for game in group.get("competitions", []):
                city = normal((game.get("venue") or {}).get("fullName","").split(",")[0])
                if not united and (not location or location not in {city, normal(event.get("name","")), normal(event.get("shortName",""))}):
                    continue
                if not united and normal((game.get("round") or {}).get("displayName","")) not in expected:
                    continue
                played = utc(game.get("date"))
                if not played or abs((played.date() - utc(ticket["start"]).date()).days) > 1:
                    continue
                sides = game.get("competitors",[])
                if len(sides) == 2 and {normal((p.get("athlete") or {}).get("displayName","")) for p in sides} == set(names):
                    matches.append((event["id"],game,sides))
    if len(matches) != 1:
        return None
    edition, game, sides = matches[0]
    if not game.get("id") or not all(s.get("id") for s in sides) or sides[0]["id"] == sides[1]["id"]:
        return None
    binding = ["wta",edition,game["id"],*[s["id"] for s in sides]]
    status = game.get("status",{}).get("type",{})
    if not status.get("completed") or status.get("state") != "post":
        return None
    state = status.get("name")
    if state in {"STATUS_WALKOVER","STATUS_WALK_OVER"}:
        return binding, {"score":"W/O","result":"Void","profit":0,"settled_stake":0}
    is_games = ticket.get("market") in ("spreads","totals")
    retired = state in {"STATUS_RETIRED","STATUS_RETIREMENT","STATUS_DISQUALIFIED","STATUS_DEFAULT","STATUS_DEFAULTED"}
    if retired and is_games:
        return binding, {"score":"Retired","result":"Void","profit":0,"settled_stake":0}
    if (not retired and state != "STATUS_FINAL") or any(type(s.get("winner")) is not bool for s in sides) or sum(s["winner"] for s in sides) != 1:
        return None
    winner,loser = sorted(sides,key=lambda p:not p["winner"])
    w,l = (p.get("linescores",[]) for p in (winner,loser))
    if not isinstance(w,list) or not isinstance(l,list) or len(w)!=len(l) or any(not isinstance(s,dict) or type(s.get("value")) not in (int,float) or not float(s["value"]).is_integer() for s in [*w,*l]):
        return None
    sets = [(int(a["value"]),int(b["value"])) for a,b in zip(w,l)]
    if retired:
        while len(sets) > 1 and sets[-1] == (0,0):
            sets.pop()
    score = " ".join(f"{a}-{b}" for a,b in sets)
    picked_winner = normal(winner["athlete"]["displayName"])==names[0]
    if retired:
        grade = retirement_grade(ticket, score + " RET", picked_winner)
        return (binding, grade) if grade else None
    if not completed_score(score,2):
        return None
    if is_games:
        from desk_games import grade
        return binding, {"score":score, **grade(ticket,sets,picked_winner)}
    return binding, {"score":score,"result":"Won" if picked_winner else "Lost"}


@lru_cache(maxsize=32)
def wta_scoreboard(day, circuit="wta"):
    response = requests.get(f"https://site.api.espn.com/apis/site/v2/sports/tennis/{circuit}/scoreboard",
                            params={"dates":day.replace("-","")}, timeout=12, allow_redirects=False)
    response.raise_for_status()
    events = response.json()["events"]
    if not isinstance(events,list):
        raise ValueError("Invalid women's singles scoreboard")
    return events


WTA_TOURNAMENTS = "https://api.wtatennis.com/tennis/tournaments/"
# Verified against the official player IDs and the tournament draws.
WTA_PLAYER_SPELLINGS = {"330116":{"daria khomutsianskaya","darya khomutsianskaya"},
                        "321157":{"irene burillo escorihuela"}}


def official_wta_json(path="", params=None):
    response = requests.get(WTA_TOURNAMENTS+path,params=params,timeout=(3,8),allow_redirects=False)
    if response.status_code != 200:
        response.raise_for_status()
        raise ValueError("Unexpected official WTA response")
    return response.json()


@lru_cache(maxsize=32)
def wta_125_calendar(day):
    data = official_wta_json(params={"from":str(day-timedelta(days=9)),"to":str(day+timedelta(days=2)),
                                     "excludeLevels":"ITF","pageSize":100,"page":0})
    if data["pageInfo"]["numEntries"] > len(data["content"]):
        raise ValueError("Incomplete official WTA calendar")
    return [e for e in data["content"] if e.get("level")=="WTA 125"
            and date.fromisoformat(e["startDate"])-timedelta(days=1)<=day<=date.fromisoformat(e["endDate"])+timedelta(days=1)]


@lru_cache(maxsize=32)
def wta_125_matches(code, year):
    data = official_wta_json(f"{code}/{year}/matches")
    t = data["tournament"]
    if (t["tournamentGroup"]["id"],t["year"],t["level"]) != (code,year,"WTA 125") or not isinstance(data["matches"],list):
        raise ValueError("Unexpected official WTA tournament")
    return data


def wta_125_round(row, label):
    level, rnd = row.get("DrawLevelType"), row.get("RoundID")
    if level=="Q":
        return label=="qualifiers" or (label=="q1" and rnd=="1")
    if level!="M":
        return False
    if label in ("r16","r32","r64","r128"):
        # Main-draw knockout IDs run from LS001 for the final outwards.
        size, slot = int(label[1:]), int(row["MatchID"][2:])
        return size//2 <= slot < size
    return rnd=={"r1":"1","r2":"2","r3":"3","qf":"Q","sf":"S","final":"F"}.get(label) and rnd is not None


def wta_125_grade(ticket, row, picked_a):
    if row.get("MatchState")!="F":
        return None
    code, text = row.get("Winner"), (row.get("ScoreString") or "").strip()
    if code in ("6","7") and text.casefold() in WALKOVERS:
        return {"score":"W/O","result":"Void","profit":0,"settled_stake":0}
    if code not in ("2","3","4","5"):
        return None
    winner_a = code in ("2","4")
    retired = code in ("4","5")
    score = re.sub(r"\s+Ret'd$", "", text, flags=re.I) if retired else text
    if retired and score==text:
        return None
    if not re.fullmatch(r"\d+-\d+(?:\(\d+\))?(?:,\s*\d+-\d+(?:\(\d+\))?)*",score):
        return None
    sets = re.findall(r"(\d+)-(\d+)",score)
    ordered = "AB" if winner_a else "BA"
    if len(sets)>3 or any(tuple(str(row.get(f"ScoreSet{i}{side}","")) for side in ordered)!=pair
                          for i,pair in enumerate(sets,1)):
        return None
    score = " ".join(part.strip() for part in score.split(","))
    won = winner_a==picked_a
    return retirement_grade(ticket,score+" RET",won) if retired else grade_completed(ticket,score,won,2)


def wta_125_result(ticket):
    label, _, rnd = ticket["league"].rpartition(" - ")
    match = re.fullmatch(r"WTA\s+125k?\s+(.+)",label,re.I)
    start = utc(ticket["start"])
    if not match or not start:
        return None
    day = start.date()
    location = normal(match[1])
    editions = [e for e in wta_125_calendar(day) if location in {normal(e["city"]),normal(e["tournamentGroup"]["name"])}]
    if len(editions)!=1:
        return None
    edition, = editions
    code, year = edition["tournamentGroup"]["id"], edition["year"]
    names = [normal(ticket[k]) for k in ("player","opponent")]
    found = []
    for row in wta_125_matches(code,year)["matches"]:
        mid = row.get("MatchID","")
        if (row.get("EventID")!=str(code) or row.get("EventYear")!=year or row.get("DrawMatchType")!="S"
                or not re.fullmatch(r"(?:LS|RS)\d{3}",mid) or not wta_125_round(row,rnd.casefold())):
            continue
        played = utc(row.get("MatchTimeStamp"))
        ids = [row.get("PlayerID"+side) for side in "AB"]
        if not played or abs((played.date()-day).days)>1 or ids[0]==ids[1] or not all(ids):
            continue
        sides = [{normal(row["PlayerNameFirst"+s]+" "+row["PlayerNameLast"+s])} | WTA_PLAYER_SPELLINGS.get(pid,set())
                 for s,pid in zip("AB",ids)]
        for i in range(2):
            if names[0] in sides[i] and names[1] in sides[1-i] and names[0]!=names[1]:
                found.append((row,ids,i))
    if len(found)!=1:
        return None
    row,ids,pick = found[0]
    grade = wta_125_grade(ticket,row,pick==0)
    return (["wta-official",f"{code}-{year}",row["MatchID"],*ids],grade) if grade else None


WOMENS_ARCHIVE = "presentation/oncourt-women/recent.json"
WOMENS_ITF_ARCHIVE = "presentation/oncourt-women/recent-itf.json"
WOMENS_BACKUP_AFTER = timedelta(hours=36)


@lru_cache(maxsize=2)
def womens_archive(path=WOMENS_ARCHIVE):
    """Recent women's results from our own daily export, saved privately after each verified run, or None."""
    packet = Store().get(path)
    if (not isinstance(packet, dict) or packet.get("schema") != 1 or not utc(packet.get("completed_at"))
            or not all(isinstance(packet.get(k), list) for k in ("tours", "games", "voids")) or not isinstance(packet.get("players"), dict)):
        return None
    return packet


def womens_archive_result(ticket, packet, now):
    """The men's rules on the women's archive. Its player and tournament numbers are its own, never the men's."""
    tours = {t["id"]: t for t in packet["tours"]}
    names = {int(k): normal(v) for k, v in packet["players"].items()}
    found = bind(ticket, tours, packet["voids"], packet["games"], names)
    grade = found and native_outcome({**ticket, "binding": found}, packet["games"], packet["voids"], now)
    return (["oncourt-women", *found], grade) if grade else None


def womens_result(ticket, now=None):
    """Our own archive first. Another scoreboard only when the archive is missing or still silent after a day and a half."""
    now = now or datetime.now(timezone.utc)
    itf = ticket["tour"].startswith("ITF")
    try:
        packet = womens_archive(WOMENS_ITF_ARCHIVE) if itf else womens_archive()
        if packet:
            if found := womens_archive_result(ticket, packet, now):
                return found
            if now - utc(ticket["start"]) < WOMENS_BACKUP_AFTER:
                return None
    except (requests.RequestException, RuntimeError, KeyError, TypeError, ValueError) as exc:
        print(f"Women's archive unavailable: {type(exc).__name__}.")
    if itf:  # the other scoreboards do not list ITF
        return None
    try:
        if ticket["tour"]=="WTA 125":
            return wta_125_result(ticket)
        day = ticket["start"][:10]
        found = wta_result(ticket,wta_scoreboard(day))
        if not found and desk_davis.UNITED.match(ticket["league"]):
            # A mixed event may be listed with the men.
            found = wta_result(ticket,wta_scoreboard(day,"atp"))
        return found
    except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
        print(f"WTA score check unavailable for {ticket['start'][:10]}: {type(exc).__name__}.")
        return None


def settle(store, state, now):
    pending = state["pending"]
    due = {}
    for mid,ticket in pending.items():
        start = utc(ticket["start"])
        last = utc(ticket.get("last_check"))
        if ticket.get("binding") and now < start:
            continue
        interval = timedelta(days=1) if now - start > timedelta(days=7) else timedelta(hours=1)
        if last and now - last < interval:
            continue
        women = womens(ticket["tour"])
        if women and now < start:
            continue
        due.setdefault((ticket["start"][:10],women),{})[mid] = ticket
    if not due:
        return
    resolved = defaultdict(dict)
    for (day,women), group in due.items():
        men = {} if women else dict(zip(group, mens_grades(list(group.values()), now)))
        for mid,ticket in group.items():
            if women:
                graded = womens_result(ticket)
                result = None
                if graded:
                    ticket["binding"], result = graded
            else:
                result = men[mid]
            ticket["last_check"] = now.isoformat()
            if result:
                resolved[ticket["after"][:10]][mid] = {**result,**{k:ticket[k] for k in ("market","line","side","selection") if k in ticket},"binding":ticket["binding"],
                    "settled_at":now.isoformat(),"alerted_price":ticket["new"],"message_id":ticket["message_id"]}
    for day,changes in resolved.items():
        path = f"presentation/outcomes/{day}.json"
        records = store.get(path) or {}
        for mid,value in changes.items():
            if mid in records and any(records[mid].get(k) != value[k] for k in ("result","score")):
                raise ValueError("Existing outcome differs from verified result")
            records.setdefault(mid,value)
        store.put(path,records,replace=True)
        for mid in changes:
            del pending[mid]


def project(store, now):
    state_path = "presentation/desk-checkpoint-v1.json"
    state = store.get(state_path) or {"next_day":START.date().isoformat(),"pending":{}}
    day = date.fromisoformat(state["next_day"])
    while day <= now.date():
        prefix = "snapshots/" + day.strftime("%Y/%m/%d")
        dest = f"presentation/desk-tapes/{day.isoformat()}.json"
        tape = store.get(dest) or {"slots":{},"series":{}}
        # Checkpoint intake independently so a retry after writing a tape still registers its alerts.
        processed = state.setdefault("intake",{})
        changed = False
        for name in rows(store,prefix):
            # Limit capture started at the 11:00 UTC slot on 21 November.
            missing_limits = ((day.isoformat(), name) >= ("2026-11-21", "1100.json")
                              and name not in tape.get("limit_slots", {}))
            if name in processed and name in tape["slots"] and not missing_limits:
                continue
            snap = store.get(prefix + "/" + name)
            if snap is None:
                raise ValueError("Listed scan missing")
            if name not in tape["slots"] or missing_limits:
                append_snapshot(tape,name,snap)
                changed = True
            if name in processed:
                continue
            stamp = snap["observed"]
            if utc(stamp) >= START:
                batch = store.get("drop-scans-v2/" + object_key(stamp))
                if batch is None:
                    continue
                if batch.get("alert_ids",batch["moves"]):
                    receipt = store.get("drop-deliveries-v2/" + object_key(stamp))
                    if not receipt or receipt.get("state") != "sent":
                        continue
                    delivered = set(receipt["move_ids"])
                    for m in batch["moves"]:
                        if m["move_id"] in delivered:
                            t = {k:m[k] for k in ("player","opponent","tour","league","start","after","new")}
                            t.update({k:m[k] for k in ("market","line","side","contract","selection") if k in m})
                            state["pending"].setdefault(m["move_id"],{**t,"message_id":receipt["message_id"]})
            processed[name] = True
        if changed:
            store.put(dest,tape,replace=True)
        if day < now.date():
            state["intake"] = {}
            state["next_day"] = (day + timedelta(days=1)).isoformat()
        day += timedelta(days=1)
    # Save newly observed receipts before attempting any independent result reads.
    store.put(state_path,state,replace=True)
    settle(store,state,now)
    store.put(state_path,state,replace=True)
    print("Private quote history and settlement check completed.")


if __name__ == "__main__":
    project(Store(),datetime.now(timezone.utc))
