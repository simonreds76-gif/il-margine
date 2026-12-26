"""Goalscorer fair odds, candidate v3 (research engine; nothing live reads this yet).

Market-anchored: a team's expected goals come from a bookmaker's match odds and over/under 2.5; this module
splits them between the starters. Price = chance the player scores, given he starts. Walk-forward: every
price uses only matches dated before it. Registered tests and results are kept with the research notes.
"""
FROZEN_PRIMARY = {"team": "market", "rate": "player", "k": 20, "half": 240, "a": 0.5, "minutes": "player", "km": 3, "pool": True}
# Provisional board version: penalty taker and a finishing factor for centre backs on top of the primary.
BOARD_VERSION = dict(FROZEN_PRIMARY, pens=True, t1=0.9, fin_pool=120, fin_roles=["CB"])

import bisect, csv, datetime as dt, gzip, json, math
from collections import defaultdict, Counter

import pitchapi_store as STORE

LEAGUES = {"epl": "E0", "serie-a": "I1", "la-liga": "SP1", "bundesliga": "D1", "ligue-1": "F1"}
ROLES = ["CB", "FB", "WM", "DM", "CM", "W", "AM", "ST"]


def role_of(pos):
    if pos is None:
        return "CM"
    if pos < 20:
        return "GK"
    table = {32: "FB", 38: "FB", 51: "WM", 59: "WM", 62: "WM", 68: "WM", 71: "WM", 72: "WM", 78: "WM", 79: "WM",
             82: "W", 83: "W", 87: "W", 88: "W", 103: "W", 107: "W", 84: "AM", 85: "AM", 86: "AM", 95: "AM",
             104: "ST", 105: "ST", 106: "ST", 115: "ST"}
    if pos in table:
        return table[pos]
    if 33 <= pos <= 37:
        return "CB"
    if 63 <= pos <= 67:
        return "DM"
    if 73 <= pos <= 77:
        return "CM"
    # unknown id: nearest line (converter's band rule)
    if pos < 50:
        return "CB"
    if pos < 60:
        return "WM"
    if pos < 70:
        return "DM"
    if pos < 80:
        return "CM"
    if pos < 100:
        return "AM"
    return "ST"


# ---------- bookmaker lines -> team expected goals ----------
def pois_pmf(lam, n=13):
    out = [math.exp(-lam)]
    for k in range(1, n):
        out.append(out[-1] * lam / k)
    return out


def match_probs(lh, la):
    ph, pa = pois_pmf(lh), pois_pmf(la)
    home = sum(ph[i] * pa[j] for i in range(13) for j in range(i))
    away = sum(ph[i] * pa[j] for j in range(13) for i in range(j))
    return home, away


def p_over25(mu):
    return 1 - math.exp(-mu) * (1 + mu + mu * mu / 2)


def solve_goals(p_home, p_draw, p_away, p_over):
    """De-vigged probabilities in; (home, away) expected goals out. Independent Poisson, nested bisection."""
    lo, hi = 0.2, 8.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if p_over25(mid) < p_over:
            lo = mid
        else:
            hi = mid
    mu = (lo + hi) / 2
    target = p_home - p_away
    lo, hi = 0.02, 0.98
    for _ in range(60):
        mid = (lo + hi) / 2
        h, a = match_probs(mu * mid, mu * (1 - mid))
        if h - a < target:
            lo = mid
        else:
            hi = mid
    f = (lo + hi) / 2
    return mu * f, mu * (1 - f)


def devig(prices):
    inv = [1 / p for p in prices]
    total = sum(inv)
    return [x / total for x in inv]


def fnum(x):
    try:
        v = float(x)
        return v if v > 1 else None
    except (TypeError, ValueError):
        return None


def line_goals(row, closing=False):
    c = "C" if closing else ""
    for book, ou in (("B365", "B365"), ("Avg", "Avg")):
        one = [fnum(row.get(f"{book}{c}{s}")) for s in "HDA"]
        two = [fnum(row.get(f"{ou}{c}>2.5")), fnum(row.get(f"{ou}{c}<2.5"))]
        if all(one) and all(two):
            ph, pd, pa = devig(one)
            po, _ = devig(two)
            return solve_goals(ph, pd, pa, po), book
    return None, None


# ---------- data ----------
def load_season(path, league=""):
    raw = STORE.read(path)                         # month files, or the old single file at this path
    if not raw:
        raise FileNotFoundError(path)
    out = []
    for m in raw["matches"].values():
        if m.get("status") != "finished" or not m.get("lineups"):
            continue
        hid, aid = m["home"]["id"], m["away"]["id"]
        if not all(m["lineups"].get(s) and len(m["lineups"][s].get("starters") or []) == 11 for s in ("home", "away")):
            continue
        stats = {p["id"]: p for p in m["players"]}
        npx, shots, pens, goalmin, og, npg = Counter(), Counter(), [], [], Counter(), Counter()
        pen_goals = Counter()
        for s in m.get("shots") or []:
            if s.get("own"):
                if s["ev"] == "Goal":
                    og[aid if s["team"] == hid else hid] += 1  # own goal counts for the other side
                continue
            if s.get("sit") == "Penalty":
                pens.append((s["p"], s["team"], s["ev"] == "Goal"))
                if s["ev"] == "Goal":
                    pen_goals[s["team"]] += 1
                continue
            npx[s["p"]] += s.get("xg") or 0.0
            shots[s["p"]] += 1
            if s["ev"] == "Goal":
                npg[s["p"]] += 1
                goalmin.append(min(90, max(1, int(s.get("min") or 45))))
        teams = {}
        for side, tid, opp in (("home", hid, aid), ("away", aid, hid)):
            starters = []
            for p in m["lineups"][side]["starters"]:
                st = (stats.get(p["id"]) or {}).get("s") or {}
                starters.append(dict(pid=p["id"], name=p.get("name", ""), role=role_of(p.get("pos")), pos=p.get("pos"),
                                     minutes=min(90, st.get("minutes_played") or 0), goals=st.get("goals") or 0,
                                     npxg=npx[p["id"]], shots=shots[p["id"]], npg=npg[p["id"]]))
            started = {p["pid"] for p in starters}
            subs = []
            for p in m["players"]:
                st = p.get("s") or {}
                if p["team"] == tid and p["id"] not in started and (st.get("minutes_played") or 0) > 0:
                    subs.append(dict(pid=p["id"], name=p.get("name", ""), minutes=min(90, st["minutes_played"]), goals=st.get("goals") or 0,
                                     npxg=npx[p["id"]], shots=shots[p["id"]]))
            teams[side] = dict(tid=tid, name=m[side]["name"], score=m[side]["score"], starters=starters, subs=subs,
                               formation=m["lineups"][side].get("formation") or "",
                               og_for=og[tid], pen_goals=pen_goals[tid],
                               npxg=sum(npx[p["pid"]] for p in starters + subs))
        out.append(dict(id=m["id"], league=league, date=m["date"], home=teams["home"], away=teams["away"], pens=pens, goalmin=goalmin))
    out.sort(key=lambda x: (x["date"], x["id"]))  # one league; run() orders a mixed list itself
    return out


def near(day):
    base = dt.date.fromisoformat(day[:10])
    return [(base + dt.timedelta(days=o)).isoformat() for o in (0, 1, -1)]


def attach_lines(matches, fd_path):
    """football-data rows matched to PitchAPI fixtures by date and score, then by the club pairs that gives."""
    rows = []
    for r in csv.DictReader(open(fd_path, encoding="utf-8-sig")):
        if r.get("HomeTeam") and r.get("FTHG") not in (None, ""):
            d, mth, y = r["Date"].split("/")
            y = y if len(y) == 4 else "20" + y
            rows.append((f"{y}-{mth}-{d}", r))
    by = defaultdict(list)
    for m in matches:
        by[m["date"]].append(m)
    votes = defaultdict(Counter)
    for day, r in rows:
        cands = [m for d in near(day) for m in by.get(d, []) if m["home"]["score"] == int(r["FTHG"]) and m["away"]["score"] == int(r["FTAG"])]
        if len(cands) == 1:
            votes[r["HomeTeam"]][cands[0]["home"]["tid"]] += 1
            votes[r["AwayTeam"]][cands[0]["away"]["tid"]] += 1
    name = {k: v.most_common(1)[0][0] for k, v in votes.items()}
    found = 0
    for day, r in rows:
        h, a = name.get(r["HomeTeam"]), name.get(r["AwayTeam"])
        for d in near(day):
            for m in by.get(d, []):
                if m["home"]["tid"] == h and m["away"]["tid"] == a:
                    m["lines"], m["book"] = line_goals(r)
                    m["lines_close"], _ = line_goals(r, closing=True)
                    found += 1
    return found, len(rows)


# ---------- walk-forward engine ----------
class League:
    """Running league averages; only matches already added are inside."""

    def __init__(self):
        self.goals = self.og = self.pen_goals = 0
        self.role_g = Counter(); self.role_x = Counter(); self.role_n = Counter(); self.role_sh = Counter(); self.role_min = Counter(); self.role_st = Counter()
        self.sub_x = self.sub_n = 0.0
        self.goalmin = [0] * 91
        self.home_x = self.away_x = 0.0; self.matches = 0
        self.npg = 0

    def add(self, m):
        self.matches += 1
        for side in ("home", "away"):
            t = m[side]
            self.goals += t["score"]; self.og += t["og_for"]; self.pen_goals += t["pen_goals"]
            self.npg += t["score"] - t["og_for"] - t["pen_goals"]
            for p in t["starters"]:
                if p["role"] == "GK":
                    continue
                self.role_g[p["role"]] += p.get("npg", 0)
                self.role_x[p["role"]] += p["npxg"]; self.role_n[p["role"]] += p["minutes"] / 90
                self.role_sh[p["role"]] += p["shots"]; self.role_min[p["role"]] += p["minutes"]; self.role_st[p["role"]] += 1
            for p in t["subs"]:
                self.sub_x += p["npxg"]; self.sub_n += p["minutes"] / 90
        self.home_x += m["home"]["npxg"]; self.away_x += m["away"]["npxg"]
        for g in m["goalmin"]:
            self.goalmin[g] += 1

    def prior(self, role):  # npxG per 90 for a starter in this role
        return (self.role_x[role] + 0.1 * 5) / (self.role_n[role] + 5)

    def finishing(self, role, K):  # non-penalty goals per xG for the role, relative to all roles
        x = sum(self.role_x.values())
        if x <= 0:
            return 1.0
        g = sum(self.role_g.values()) / x
        if g <= 0:
            return 1.0
        return (self.role_g[role] + K * g) / (self.role_x[role] + K) / g

    def flat_prior(self):
        return (sum(self.role_x.values()) + 0.1 * 5) / (sum(self.role_n.values()) + 5)

    def xg_per_shot(self, role):
        return (self.role_x[role] + 0.1 * 20) / (self.role_sh[role] + 20)

    def sub_rate(self):
        return (self.sub_x + 0.15 * 5) / (self.sub_n + 5)

    def role_minutes(self, role):
        return (self.role_min[role] + 80 * 5) / (self.role_st[role] + 5)

    def mean_minutes(self):
        return sum(self.role_min.values()) / max(1, sum(self.role_st.values()))

    def og_share(self):
        return (self.og + 0.03 * 100) / (self.goals + 100)

    def pen_share(self):
        return (self.pen_goals + 0.08 * 100) / (self.goals + 100)

    def timing(self, minutes):  # share of non-penalty goals scored up to this minute
        total = sum(self.goalmin)
        if total < 200:
            return minutes / 90
        whole = int(minutes); frac = minutes - whole
        upto = sum(self.goalmin[: whole + 1]) + frac * (self.goalmin[whole + 1] if whole < 90 else 0)
        return min(1.0, upto / total)

    def goals_per_xg(self):
        return (self.npg + 50) / (self.home_x + self.away_x + 50)


def age_w(day, then, half):
    if not half:
        return 1.0
    return 0.5 ** ((day - then) / half)


def run(matches, cfg):
    """cfg keys: team ('market'|'shots'), rate ('role'|'player'|'player_norole'), k, half, a, minutes ('flat'|'player'),
    km, timing (bool), pens (bool), t1. Returns prediction rows (no outcomes) for every outfield starter."""
    matches = sorted(matches, key=lambda x: (x["date"], x.get("league", ""), x["id"]))
    lgs = defaultdict(League)      # one set of running averages per league
    world = League()               # the same sums over every league (pooled finishing)
    pool = bool(cfg.get("pool"))
    who = (lambda m, pid: pid) if pool else (lambda m, pid: (m.get("league", ""), pid))
    hist = defaultdict(list)       # player -> [(dayno, minutes, npxg, shots, role|'SUB', started, league)]
    penhist = defaultdict(list)    # player -> [dayno]
    team = defaultdict(lambda: [0.0, 0.0, 0.0])  # tid -> [npxg for, npxg against, matches] (plain running sums)
    out = []
    i = 0
    while i < len(matches):
        j = i
        while j < len(matches) and matches[j]["date"] == matches[i]["date"]:
            j += 1
        day = dt.date.fromisoformat(matches[i]["date"]).toordinal()
        for m in matches[i:j]:
            lg = lgs[m.get("league", "")]
            goals = None
            if cfg["team"] == "market":
                goals = m.get("lines")
            elif lg.matches >= 20:
                avg = (lg.home_x + lg.away_x) / (2 * lg.matches)
                hf = lg.home_x / max(1e-9, lg.away_x)
                def strength(tid):
                    f, a, n = team[tid]
                    return (f + 6 * avg) / (n + 6) / avg, (a + 6 * avg) / (n + 6) / avg
                ah, dh = strength(m["home"]["tid"]); aa, da = strength(m["away"]["tid"])
                base = avg * lg.goals_per_xg() / (1 - lg.og_share() - lg.pen_share())
                goals = (base * ah * da * math.sqrt(hf), base * aa * dh / math.sqrt(hf))
            if goals is None:
                continue
            o, q = lg.og_share(), lg.pen_share()
            for side, G in (("home", goals[0]), ("away", goals[1])):
                t = m[side]
                field = [p for p in t["starters"] if p["role"] != "GK"]
                w, mins, pen_score = [], [], []
                for p in field:
                    prior = lg.prior(p["role"])
                    if cfg["rate"] == "role":
                        rate = prior
                    else:
                        X = E = 0.0
                        flat = lg.flat_prior()
                        for (d, mn, x, sh, role, _st, where) in hist[who(m, p["pid"])]:
                            wt = age_w(day, d, cfg["half"])
                            then = lgs[where]  # the league that match was played in, as it stands today
                            ref_role = role if role != "SUB" else None
                            if cfg["rate"] == "player_norole":
                                ref = flat
                            else:
                                ref = then.prior(ref_role) if ref_role else then.sub_rate()
                            xs = x
                            if cfg["a"] < 1:
                                per = then.xg_per_shot(ref_role) if ref_role else then.xg_per_shot(p["role"])
                                xs = cfg["a"] * x + (1 - cfg["a"]) * sh * per
                            X += wt * xs; E += wt * ref * mn / 90
                        today = flat if cfg["rate"] == "player_norole" else prior
                        kap = cfg["k"] * today
                        rate = today * (X + kap) / (E + kap)
                    if cfg.get("fin"):
                        rate *= lg.finishing(p["role"], cfg["fin"])
                    if cfg.get("fin_pool") and (not cfg.get("fin_roles") or p["role"] in cfg["fin_roles"]):
                        rate *= world.finishing(p["role"], cfg["fin_pool"])
                    w.append(rate)
                    if cfg["minutes"] == "flat":
                        mf = lg.mean_minutes() / 90 if lg.matches else 0.87
                    else:
                        S = N = 0.0
                        for (d, mn, x, sh, role, st, _where) in hist[who(m, p["pid"])]:
                            if st:
                                wt = age_w(day, d, cfg["half"]); S += wt * mn; N += wt
                        mf = (S + cfg["km"] * lg.role_minutes(p["role"])) / (N + cfg["km"]) / 90
                    if cfg.get("timing"):
                        mf = lg.timing(mf * 90)
                    mins.append(min(1.0, mf))
                    # A starter the line-up names as first or second taker outranks anyone's penalty record.
                    pen_score.append(1e9 - p["pen_order"] if "pen_order" in p else sum(0.5 ** ((day - d) / 180) for d in penhist[who(m, p["pid"])]))
                pool = lg.sub_rate() * sum(1 - x for x in mins)
                denom = sum(a * b for a, b in zip(w, mins)) + pool
                share = [a * b / denom for a, b in zip(w, mins)]
                tau = [0.0] * len(field)
                pen_rank = {}
                if cfg.get("pens"):
                    order = sorted(range(len(field)), key=lambda z: -pen_score[z])
                    t1 = cfg["t1"]
                    for rank, z in enumerate(order[:2]):
                        if pen_score[z] > 0:
                            tau[z] = (t1 if rank == 0 else (1 - t1) / 2) * mins[z]
                            pen_rank[z] = rank
                rest = 1 - sum(tau)
                for z, p in enumerate(field):
                    lam_pen = G * q * (tau[z] + rest * share[z])
                    lam = G * (1 - o - q) * share[z] + lam_pen
                    out.append(dict(league=m.get("league", ""), fixture=m["id"], date=m["date"], pid=p["pid"], name=p["name"], team=t["tid"], role=p["role"],
                                    G=G, share=share[z], m=mins[z], lam=lam, lam_pen=lam_pen, pen_rank=pen_rank.get(z), p=1 - math.exp(-lam)))
        for m in matches[i:j]:
            if m.get("future"):      # not played yet: priced above, never part of anyone's history
                continue
            lgs[m.get("league", "")].add(m)
            world.add(m)
            where = m.get("league", "")
            for side, opp in (("home", "away"), ("away", "home")):
                t = m[side]
                team[t["tid"]][0] += t["npxg"]; team[t["tid"]][1] += m[opp]["npxg"]; team[t["tid"]][2] += 1
                for p in t["starters"]:
                    if p["role"] != "GK":
                        hist[who(m, p["pid"])].append((day, p["minutes"], p["npxg"], p["shots"], p["role"], True, where))
                for p in t["subs"]:
                    hist[who(m, p["pid"])].append((day, p["minutes"], p["npxg"], p["shots"], "SUB", False, where))
            for pid, _tid, _ok in m["pens"]:
                penhist[who(m, pid)].append(day)
        i = j
    return out


# ---------- scoring ----------
def clip(p):
    return min(max(p, 1e-6), 1 - 1e-6)


def ll(p, y):
    p = clip(p)
    return -(math.log(p) if y else math.log(1 - p))


def summary(rows):
    n = len(rows); e = sum(r["p"] for r in rows); a = sum(r["y"] for r in rows)
    return dict(n=n, expected=round(e, 1), actual=a, ea=e / a if a else float("nan"),
                logloss=sum(ll(r["p"], r["y"]) for r in rows) / n, brier=sum((r["p"] - r["y"]) ** 2 for r in rows) / n)


def paired_boot(rows_a, rows_b, seed=20261207, draws=2000):
    """Rows aligned one to one. Returns point and 95% interval of mean log loss(a) - log loss(b), by fixture."""
    import random
    fx = defaultdict(lambda: [0.0, 0])
    for ra, rb in zip(rows_a, rows_b):
        z = fx[(ra.get("league", ""), ra["fixture"])]
        z[0] += ll(ra["p"], ra["y"]) - ll(rb["p"], rb["y"]); z[1] += 1
    keys = sorted(fx)
    vals = [fx[k] for k in keys]
    n = sum(v[1] for v in vals)
    point = sum(v[0] for v in vals) / n
    rng = random.Random(seed); sims = []
    for _ in range(draws):
        s = c = 0
        for _ in keys:
            v = vals[rng.randrange(len(vals))]; s += v[0]; c += v[1]
        sims.append(s / c)
    sims.sort()
    return point, sims[int(0.025 * draws)], sims[int(0.975 * draws) - 1]


def ea_boot(rows, seed=20261207, draws=2000):
    import random
    fx = defaultdict(lambda: [0.0, 0])
    for r in rows:
        z = fx[(r.get("league", ""), r["fixture"])]; z[0] += r["p"]; z[1] += r["y"]
    vals = list(fx.values()); rng = random.Random(seed); sims = []
    for _ in range(draws):
        e = a = 0
        for _ in vals:
            v = vals[rng.randrange(len(vals))]; e += v[0]; a += v[1]
        sims.append(e / a if a else float("nan"))
    sims.sort()
    return sims[int(0.025 * draws)], sims[int(0.975 * draws) - 1]


def fit_logistic(ps, ys, iters=200):
    """p' = sigmoid(a + b logit p), by Newton steps."""
    xs = [math.log(clip(p) / (1 - clip(p))) for p in ps]
    a, b = 0.0, 1.0
    for _ in range(iters):
        g0 = g1 = h00 = h01 = h11 = 0.0
        for x, y in zip(xs, ys):
            mu = 1 / (1 + math.exp(-(a + b * x)))
            g0 += mu - y; g1 += (mu - y) * x
            v = mu * (1 - mu); h00 += v; h01 += v * x; h11 += v * x * x
        det = h00 * h11 - h01 * h01
        if abs(det) < 1e-12:
            break
        da = (h11 * g0 - h01 * g1) / det; db = (h00 * g1 - h01 * g0) / det
        a -= da; b -= db
        if abs(da) + abs(db) < 1e-10:
            break
    return a, b


def apply_logistic(p, ab):
    x = math.log(clip(p) / (1 - clip(p)))
    return 1 / (1 + math.exp(-(ab[0] + ab[1] * x)))
