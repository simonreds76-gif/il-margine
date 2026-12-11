"""Verified regulation-time evidence for the two scheduled football settlers."""
from collections import Counter
from datetime import timedelta
from functools import lru_cache
from urllib.parse import urlencode

from football_feed_consumers import team
from soccer_data_feed import Feed, LEAGUES, Pending, dt, norm, opaque


CLUB_ALIASES = {
    "cagliaricalcio":"cagliari", "bolognafc":"bologna", "acmonza":"monza",
    "acffiorentina":"fiorentina", "udinesecalcio":"udinese", "genoacfc":"genoa",
    "parmacalcio":"parma", "asroma":"roma", "torinofc":"torino", "fsvmainz":"mainz",
    "mainz05":"mainz", "fsvmainz05":"mainz", "1fsvmainz05":"mainz", "rcceltadevigo":"celta",
    "fulhamfc":"fulham", "leedsunited":"leeds", "schalke":"schalke04",
    "estactroyes":"troyes", "lilleosc":"lille", "rcdeportivodeacoruna":"deportivoacoruna",
}

def club(value):
    key = team(value)
    return CLUB_ALIASES.get(key, key)

# Bookmakers decorate club names ("Strasbourg Alsace", "Racing Club De Lens",
# "Venezia FC"). Compare what is left after these words. Whole words only and an
# exact match of what remains: "Paris FC" never becomes Paris Saint-Germain.
DECORATION = {"fc", "afc", "ac", "as", "ssc", "sc", "us", "rc", "cf", "cd", "ud", "sd", "club", "calcio",
              "de", "racing", "alsace", "estac", "olympique", "vfb", "vfl", "tsg", "sv", "1"}
WORD_ALIASES = {"lyonnais": "lyon", "cologne": "koln"}
CORE_ALIASES = {"parissg": "parissaintgermain", "psg": "parissaintgermain", "intermilan": "inter",
                "internazionale": "inter", "internazionalemilano": "inter"}

def _core(value):
    import re, unicodedata
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower()
    words = [WORD_ALIASES.get(w, w) for w in re.findall(r"[a-z0-9]+", text) if w not in DECORATION]
    core = "".join(words)
    return CORE_ALIASES.get(core, core)

def same_club(a, b):
    """One club under two spellings. Callers still bind competition, kickoff and both sides."""
    if not str(a or "").strip() or not str(b or "").strip():
        return False
    if club(a) == club(b):
        return True
    left, right = _core(a), _core(b)
    return bool(left) and left == right

def require(condition, message):
    if not condition:
        raise Pending(message)

def is_count(value):
    return type(value) is int and value >= 0

class SettlementFeed(Feed):
    """Local run cap is subordinate to the shared, atomic daily budget."""
    def reserve(self, path):
        require(self.used < 10, "run allowance reached")
        require(not getattr(self,"no_slots",False),"daily settlement allowance reserved")
        try:
            return super().reserve(path)
        except Pending:
            self.no_slots=True
            raise

class CacheOnlyFeed(SettlementFeed):
    def read(self,path,params=None,ttl=timedelta(days=3),refresh=False):
        key="cache/"+opaque(path+"?"+urlencode(sorted((params or {}).items())))+".json"
        if key not in self.memo:
            self.memo[key]=self.store.get(key)
        obj=self.memo[key]
        require(obj and timedelta(0)<=self.clock()-dt(obj["at"])<ttl,"saved evidence unavailable")
        return obj

class Evidence:
    def __init__(self, feed):
        self.feed = feed
        self.failed = {}

    @lru_cache(maxsize=256)
    def week(self, league, monday):
        params = dict(competition_id=LEAGUES[league][0], date_from=str(monday),
                      date_to=str(monday+timedelta(days=6)), per_page=100)
        fresh = timedelta(days=14) if monday+timedelta(days=8)<self.feed.clock().date() else timedelta(hours=2)
        packet = self.feed.read("matches", params, ttl=fresh)["body"]
        rows = packet["data"]
        require(packet["meta"]["total_pages"] in (0,1) and len(rows)==packet["meta"]["total"]
                and len({f["id"] for f in rows})==len(rows), "incomplete fixture calendar")
        return rows

    def fixture(self, league, kickoff, home, away):
        require(league in LEAGUES, "competition needs review")
        day = kickoff.date()
        key = (league,day-timedelta(days=day.weekday()))
        if key in self.failed:
            raise Pending(self.failed[key])
        try:
            if self.feed.clock().date()-timedelta(days=8)<=day<=self.feed.clock().date():
                rows = self.recent(league)
            else:
                rows = self.week(*key)
        except Pending as exc:
            self.failed[key] = str(exc)
            raise
        hits = [f for f in rows if f["competition_id"]==LEAGUES[league][0] and
                dt(f["utc_date"])==kickoff and same_club(f["home_team"]["name"], home)
                and same_club(f["away_team"]["name"], away)]
        require(len(hits)==1,"exact fixture or revised kickoff needs verification")
        f, = hits
        require(f["status"]=="finished", "final result unconfirmed")
        return f

    @lru_cache(maxsize=8)
    def recent(self, league):
        return self.feed.calendar(league)[0]

    def details(self, fixture):
        mid = fixture["id"]
        if mid in self.failed:
            raise Pending(self.failed[mid])
        try:
            return self._details(mid, fixture)
        except Pending as exc:
            self.failed[mid]=str(exc)
            raise

    def _details(self, mid, f):
        base="matches/"+mid
        require(f.get("shotmap_available") is True, "final shot record unavailable")
        score=f["score"]
        require(score.get("went_to_extra_time") is False and score.get("went_to_penalties") is False,
                "verify extra-time settlement terms")
        ttl=timedelta(days=7)
        shots=self.feed.read(base+"/shotmap",ttl=ttl)["body"]
        stats=self.feed.read(base+"/player-stats",ttl=ttl)["body"]
        return validate(f,shots,stats)

def validate(f, shots, stats):
    require(f["status"]=="finished" and shots["meta"].get("is_final") is True and
            stats["meta"].get("detailed_stats")=="available","final player or event evidence incomplete")
    sides={f[s+"_team"]["id"]:s for s in ("home","away")}
    require(len(sides)==2,"team identity mismatch")
    score=f["score"]
    require(score.get("went_to_extra_time") is False and score.get("went_to_penalties") is False and
            all(is_count(score["regulation"].get(s)) and score["regulation"][s]==score[s] for s in sides.values()),
            "verify regulation score")
    players=stats["data"]
    by_id={p["player_id"]:p for p in players}
    require(len(by_id)==len(players) and all(p.get("player_id") and p.get("player_name") and
            p["team_id"] in sides and type(p["played"]) is bool and type(p["started"]) is bool and
            is_count(p["minutes_played"]) and (p["played"] or not p["started"] and p["minutes_played"]==0)
            for p in players),"player participation incomplete")
    require(all(sum(p["started"] and p["team_id"]==t for p in players)==11 for t in sides),"starting XI incomplete")
    events=shots["data"]
    require(events and len({e["id"] for e in events})==len(events) and all(e.get("id") and
            e["team_id"] in sides and type(e["is_goal"]) is bool and e.get("result") for e in events),
            "incomplete final shot record")
    goals=Counter()
    scores=Counter()
    for e in events:
        if e["is_goal"]:
            require(e["goal_type"] in {"regular","penalty","own"},"goal classification unclear")
            scores[sides[e["team_id"]]]+=1
            if e["goal_type"]!="own":
                pid=e["player_id"]
                require(pid in by_id and by_id[pid]["team_id"]==e["team_id"] and by_id[pid]["played"],
                        "goalscorer identity disagreement")
                goals[pid]+=1
    require(all(scores[s]==score["regulation"][s] for s in sides.values()),"regulation score disagreement")
    require(all(is_count(p["shooting"].get("goals")) and p["shooting"]["goals"]==goals[p["player_id"]]
                for p in players), "goalscorer totals disagree")
    return by_id,events

def player_named(players, names):
    keys={norm(n) for n in names if n}
    hits=[p for p in players if norm(p["player_name"]) in keys]
    require(len(hits)==1,"named player needs identification")
    return hits[0]

def scorer(row, roster, names):
    p=player_named(roster,names)
    book=norm(row["best_bookmaker"])
    require(book in {"bet365","grosvenor","paddypower"},"verify bookmaker goalscorer terms")
    goals=p["shooting"]["goals"]
    if not p["started"] and (book in {"bet365","grosvenor"} or not p["played"]):
        return "void",0,"verified_nonstarter"
    if not p["started"] and book=="paddypower":
        raise Pending("verify nonstarter offer terms")
    if goals:
        return "won",goals,"named_player_scored"
    if book=="grosvenor" or p["minutes_played"]>=90 and not p["general"].get("player_subbed_on"):
        return "lost",0,"named_player_did_not_score"
    # If no substitute scored, both ordinary and replacement-cover tickets lose.
    if not any(q["played"] and not q["started"] and q["shooting"]["goals"] for q in roster):
        return "lost",0,"no_replacement_scored"
    # A simultaneous substitution's bookmaker order can differ from the match
    # sheet. Do not settle a ticket on an offer the archived odds never record.
    raise Pending("verify bookmaker replacement and offer on ticket")

def keeper(row, roster, events, defending_id):
    starters=[p for p in roster if p["started"] and p["position"]=="G"]
    require(len(starters)==1,"starting goalkeeper unverified")
    played=[p for p in roster if p["played"] and p["position"]=="G"]
    require(played and sum(p["minutes_played"] for p in played)==90,"goalkeeper coverage incomplete")
    counts=Counter()
    ids={p["player_id"] for p in played}
    for event in events:
        if event["team_id"]!=defending_id and event["result"]=="save":
            g=(event.get("goalkeeper") or {}).get("id")
            require(g in ids and event.get("is_blocked_shot") is False,"save attribution unverified")
            counts[g]+=1
    for p in played:
        value=p["goalkeeping"].get("saves")
        require(is_count(value) and counts[p["player_id"]]==value,"keeper save totals disagree")
    if row["contract_scope"]=="team_goalkeeper_"+row["venue"]:
        require(norm(row["bookmaker"]) in {"grosvenor","paddypower"},"verify team keeper contract")
        return sum(counts.values())
    require(row["contract_scope"]=="named_player" and norm(row["bookmaker"])=="bet365","verify named keeper terms")
    selected=player_named(roster,[row["goalkeeper"]])
    require(selected["position"]=="G","named goalkeeper identity mismatch")
    if not selected["started"]:
        return None
    require(len(played)==1,"verify named keeper replacement terms")
    return counts[selected["player_id"]]

def archived_keeper(row, records, start):
    league=row["league"]
    matches=[r for r in records if str(r["league_id"])==str(LEAGUES[league][1])
             and dt(r["kickoff"])==start and all(club(r[s]["name"])==club(row[s+"_team"]) for s in ("home","away"))]
    require(len(matches)==1,"verified keeper archive unavailable")
    record,=matches
    # Reviewed decisions scoped to source comparison alone cannot release a ticket.
    require(record["status"]=="agreement" and not record.get("flags"),"verified keeper archive unavailable")
    side=row["venue"]
    require(side in {"home","away"} and club(row["team"])==club(record[side]["name"]),"selected team needs identification")
    players=[p for p in record["keepers"] if p["side"]==side]
    require(players and all(not p["flags"] and p.get("goal_player_id") and p.get("espn_player_id") and
            is_count(p["saves"]["goal"]) and p["saves"]["goal"]==p["saves"]["espn"] and
            is_count(p["goal_minutes_diagnostic_only"]) and p["goal_minutes_diagnostic_only"]>0
            for p in players) and sum(p["goal_minutes_diagnostic_only"] for p in players)==90,
            "verified keeper archive unavailable")
    if row["contract_scope"]=="team_goalkeeper_"+side and norm(row["bookmaker"]) in {"paddypower","grosvenor"}:
        return sum(p["saves"]["goal"] for p in players)
    require(row["contract_scope"]=="named_player" and norm(row["bookmaker"])=="bet365" and
            len(players)==1 and norm(players[0]["player"])==norm(row["goalkeeper"]),"verified keeper archive unavailable")
    return players[0]["saves"]["goal"]

def lineup_scorer(f, row, names, shots, lineup):
    # Independent route when the player-stat sheet is unavailable. A played XI
    # and every regulation goal can settle a starter even without recorded minutes.
    require(f["status"]=="finished" and f["score"].get("went_to_extra_time") is False and
            f["score"].get("went_to_penalties") is False and lineup.get("match_id")==f["id"] and
            lineup.get("confirmed") is True and lineup.get("type") in {"played","official","confirmed","starting"} and
            shots["meta"].get("is_final") is True,"final lineups or goals unverified")
    selected=None
    team_goals=[]
    sides={f[s+"_team"]["id"]:s for s in ("home","away")}
    events=shots["data"]
    require(events and all(e.get("id") and type(e.get("is_goal")) is bool and e.get("team_id") in sides for e in events)
            and len({e["id"] for e in events})==len(events),"incomplete final shot record")
    for tid,side in sides.items():
        group=lineup[side]
        starters=group["starting_xi"]
        require(group["id"]==tid and len(starters)==len({p["id"] for p in starters})==11 and
                all(p.get("id") and p.get("name") for p in starters),"starting XI incomplete")
        goals=[e for e in events if e["is_goal"] and e["team_id"]==tid]
        require(is_count(f["score"]["regulation"][side]) and len(goals)==f["score"]["regulation"][side]==f["score"][side]
                and all(e.get("goal_type") in {"regular","penalty","own"} and e.get("player_id") for e in goals),
                "regulation score disagreement")
        if club(row["team"])!=club(f[side+"_team"]["name"]):continue
        nameset={norm(n) for n in names if n}
        hits=[p for p in starters if norm(p["name"]) in nameset]
        require(len(hits)==1,"named starter needs identification")
        selected=hits[0]["id"]
        team_goals=[g["player_id"] for g in goals if g["goal_type"]!="own"]
        starter_ids={p["id"] for p in starters}
    require(selected is not None,"selected team needs identification")
    book=norm(row["best_bookmaker"])
    require(book in {"grosvenor","bet365","paddypower"},"verify bookmaker goalscorer terms")
    if selected in team_goals:
        return "won",team_goals.count(selected),"named_player_scored"
    require(book=="grosvenor" or set(team_goals)<=starter_ids,"verify bookmaker replacement and offer on ticket")
    return "lost",0,"verified_starter_did_not_score"

def reviewed_scorer(row,league,start,records,names):
    # An operator can add independently confirmed match facts to the private
    # queue. Always calculate the outcome here, never accept a supplied P/L.
    keys={norm(n) for n in names if n}
    matches=[r for r in records if r["league"]==league and dt(r["kickoff"])==start and
             all(club(r[s])==club(row[s+"_team"]) for s in ("home","away")) and
             club(r["team"])==club(row["team"]) and norm(r["player"]) in keys]
    require(len(matches)==1,"reviewed player evidence unavailable")
    r,=matches
    require(r["regulation_final"] is True and r["started"] is True and
            r["scope"]=="anytime_goalscorer" and len(set(r["evidence_refs"]))>=2 and
            norm(row["best_bookmaker"]) in {"bet365","grosvenor","paddypower"} and
            is_count(r["named_goals"]) and is_count(r["team_goals"]) and is_count(r["substitute_goals"])
            and r["named_goals"]+r["substitute_goals"]<=r["team_goals"],
            "reviewed player evidence incomplete")
    if r["named_goals"]:
        return "won",r["named_goals"],"named_player_scored"
    require(r["substitute_goals"]==0 or norm(row["best_bookmaker"])=="grosvenor",
            "verify bookmaker replacement and offer on ticket")
    return "lost",0,"no_replacement_scored"
