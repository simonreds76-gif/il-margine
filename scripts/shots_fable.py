"""Shots Fable 5.2: team total shots, negative binomial count model (registered and frozen 7 Dec 2026).

mean = this season's league shot level x venue x exp(b0 + b1 log A + b2 log D + b3 log G_team + b4 log G_opp)
A, D: the team's shots for and the opponent's shots against, relative to expectation, time-weighted and shrunk.
G: each side's expected goals from a bookmaker's match odds and over/under 2.5. History is the saved shot data.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import math
import re
import unicodedata
import urllib.request
from collections import defaultdict
from pathlib import Path

import pitchapi_store as STORE
from football_team_names import football_form_team_key as club_key

LEAGUES = {"epl": "E0", "serie-a": "I1", "la-liga": "SP1", "bundesliga": "D1", "ligue-1": "F1"}
LINES_URL = "https://www.football-data.co.uk/"
STOP = {"fc", "cf", "afc", "ac", "as", "ss", "sc", "us", "rc", "rcd", "cd", "ud", "sv", "vfl", "vfb", "tsg", "fsv", "ogc", "aj", "de",
        "club", "calcio", "04", "05", "1899", "1846", "1910", "bc", "ssc"}


# ---------- history ----------
def load_league(folder: Path, league: str) -> list[dict]:
    """Finished matches of last season and this one, oldest first, with each side's shot count."""
    out = []
    for name in (f"{league}-2025-2026.json.gz", f"{league}.json.gz"):
        raw = STORE.read(Path(folder) / name)      # month files, or the old single file
        if not raw:
            continue
        for match in raw["matches"].values():
            if match.get("status") != "finished":
                continue
            shots = defaultdict(int)
            for shot in match.get("shots") or []:
                if not shot.get("own"):
                    shots[shot["team"]] += 1
            side = lambda key: {"tid": match[key]["id"], "name": match[key]["name"], "score": match[key]["score"], "shots": shots[match[key]["id"]]}
            out.append({"id": match["id"], "league": league, "date": match["date"], "season": name, "home": side("home"), "away": side("away")})
    out.sort(key=lambda m: (m["date"], m["id"]))
    return out


class League:
    """Walks one league's matches in date order; `mean` prices a fixture from what came before its day."""

    def __init__(self, matches: list[dict], k: float, half: float, carry: float = 60):
        self.k, self.half, self.carry = k, half, carry
        self.shots_for, self.shots_against = defaultdict(list), defaultdict(list)
        self.names: dict[str, str] = {}
        self.prev_level, self.cur, self.home_sum, self.away_sum, self.season = None, [0.0, 0], 0.0, 0.0, None
        index = 0
        while index < len(matches):
            end = index
            while end < len(matches) and matches[end]["date"] == matches[index]["date"]:
                end += 1
            self._add_day(matches[index:end])
            index = end

    def level(self):
        if self.prev_level is not None:
            return (self.cur[0] + self.carry * self.prev_level) / (self.cur[1] + self.carry)
        return self.cur[0] / self.cur[1] if self.cur[1] >= 40 else None

    def venue(self, side: str) -> float:
        factor = math.sqrt(self.home_sum / self.away_sum) if self.away_sum > 0 else math.sqrt(1.15)
        return factor if side == "home" else 1 / factor

    def _factor(self, history, tid, day):
        top = bottom = 0.0
        for then, ratio in history[tid]:
            weight = 0.5 ** ((day - then) / self.half)
            top += weight * ratio
            bottom += weight
        return (top + self.k) / (bottom + self.k)

    def parts(self, team: str, opponent: str, side: str, day: int):
        """(base, A, D) for `team` playing `opponent` on ordinal `day`, or None before the league has a level."""
        level = self.level()
        if level is None:
            return None
        return level * self.venue(side), self._factor(self.shots_for, team, day), self._factor(self.shots_against, opponent, day)

    def _add_day(self, day_matches):
        day = dt.date.fromisoformat(day_matches[0]["date"]).toordinal()
        if day_matches[0]["season"] != self.season:
            if self.season is not None and self.cur[1]:
                self.prev_level = self.cur[0] / self.cur[1]
            self.season, self.cur = day_matches[0]["season"], [0.0, 0]
        before = {}
        for match in day_matches:
            for side, other in (("home", "away"), ("away", "home")):
                before[(match["id"], side)] = self.parts(match[side]["tid"], match[other]["tid"], side, day)
        for match in day_matches:
            for side, other in (("home", "away"), ("away", "home")):
                team, opponent = match[side], match[other]
                self.names[team["tid"]] = team["name"]
                known = before[(match["id"], side)]
                if known:
                    base, attack, defence = known
                    self.shots_for[team["tid"]].append((day, team["shots"] / (base * defence)))
                    self.shots_against[opponent["tid"]].append((day, team["shots"] / (base * attack)))
                self.cur[0] += team["shots"]
                self.cur[1] += 1
            self.home_sum += match["home"]["shots"]
            self.away_sum += match["away"]["shots"]

    def played(self, tid: str) -> int:
        return len(self.shots_for[tid])


def mean_shots(parts, goals_for: float, goals_against: float, beta: list[float]) -> float:
    base, attack, defence = parts
    return base * math.exp(beta[0] + beta[1] * math.log(attack) + beta[2] * math.log(defence) + beta[3] * math.log(goals_for) + beta[4] * math.log(goals_against))


def nb_logpmf(count: int, mean: float, alpha: float) -> float:
    size = 1 / alpha
    return (math.lgamma(count + size) - math.lgamma(size) - math.lgamma(count + 1) + size * math.log(size / (size + mean))
            + count * math.log(mean / (size + mean)))


def prob_over(line: float, mean: float, alpha: float) -> float:
    return 1 - sum(math.exp(nb_logpmf(count, mean, alpha)) for count in range(int(math.floor(line)) + 1))


# ---------- match odds -> expected goals ----------
def _pmf(lam, n=13):
    out = [math.exp(-lam)]
    for count in range(1, n):
        out.append(out[-1] * lam / count)
    return out


def _result_probs(home, away):
    ph, pa = _pmf(home), _pmf(away)
    return (sum(ph[i] * pa[j] for i in range(13) for j in range(i)), sum(ph[i] * pa[j] for j in range(13) for i in range(j)))


def expected_goals(home: float, draw: float, away: float, over: float, under: float):
    """Decimal prices in; (home goals, away goals) out. Margin removed proportionally, independent Poisson."""
    inverse = [1 / home, 1 / draw, 1 / away]
    p_home, p_away = inverse[0] / sum(inverse), inverse[2] / sum(inverse)
    p_over = (1 / over) / (1 / over + 1 / under)
    low, high = 0.2, 8.0
    for _ in range(60):
        mid = (low + high) / 2
        if 1 - math.exp(-mid) * (1 + mid + mid * mid / 2) < p_over:
            low = mid
        else:
            high = mid
    total = (low + high) / 2
    low, high = 0.02, 0.98
    for _ in range(60):
        mid = (low + high) / 2
        win, lose = _result_probs(total * mid, total * (1 - mid))
        if win - lose < p_home - p_away:
            low = mid
        else:
            high = mid
    share = (low + high) / 2
    return total * share, total * (1 - share)


COMPETITIONS = {"Premier League": "epl", "Serie A": "serie-a", "La Liga": "la-liga", "Bundesliga": "bundesliga", "Ligue 1": "ligue-1"}
BOOK_ORDER = ("Bet365", "Bet365 (no latency)", "Paddy Power", "Kambi", "Grosvenor")


def _moment(text):
    try:
        stamp = dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=dt.timezone.utc)


def live_goals(rows: list[dict], names_by_league: dict[str, dict[str, str]], now: dt.datetime, *, team_matcher=None) -> dict:
    """{(league, home id, away id): (home goals, away goals, capture time)} from the scans' own saved prices.

    Uses the latest pre-match capture at or before `now`: result prices (MATCH_ODDS) and the over/under 2.5
    goals line (MATCH_GOALS), Bet365 first, then the other books. No goals line or no result price: no entry.
    """
    seen = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))   # fixture -> (kind, book) -> capture -> side -> price
    for row in rows:
        league = COMPETITIONS.get(row.get("competition"))
        market = row.get("market")
        if not league or market not in ("MATCH_ODDS", "MATCH_GOALS"):
            continue
        if market == "MATCH_GOALS" and str(row.get("line")) not in ("2.5", "2.50"):
            continue
        captured, kickoff = _moment(row.get("captured_at")), _moment(row.get("kickoff_at"))
        if not captured or not kickoff or captured > now or captured >= kickoff or kickoff <= now:
            continue
        try:
            price = float(row["odds_decimal"])
        except (KeyError, TypeError, ValueError):
            continue
        if price <= 1:
            continue
        fixture = (league, row.get("home_team"), row.get("away_team"))
        seen[fixture][(market, (row.get("bookmaker") or "").strip())][captured][str(row.get("side")).lower()] = price

    def latest(books, market, sides):
        for book in BOOK_ORDER:
            captures = books.get((market, book), {})
            for captured in sorted(captures, reverse=True):
                if all(side in captures[captured] for side in sides):
                    return captured, [captures[captured][side] for side in sides]
        return None, None

    out = {}
    for (league, home_name, away_name), books in seen.items():
        if team_matcher is None:
            names = names_by_league.get(league, {})
            home, away = team_id(home_name, names), team_id(away_name, names)
        else:
            home, away = team_matcher(league, home_name), team_matcher(league, away_name)
        if not home or not away or home == away:
            continue
        when, result = latest(books, "MATCH_ODDS", ("home", "draw", "away"))
        _, total = latest(books, "MATCH_GOALS", ("over", "under"))
        if result and total:
            out[(league, home, away)] = (*expected_goals(*result, *total), when.strftime("%Y-%m-%dT%H:%M"))
    return out


# ---------- names ----------
def words(name) -> list[str]:
    plain = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    return [word for word in re.split(r"[^a-z0-9]+", plain) if len(word) > 1 and word not in STOP]


def _same_word(a, b):
    return a == b or (len(a) >= 5 and len(b) >= 5 and (a[:5] == b[:5] or a in b or b in a))


def alike(a, b) -> bool:
    """Every distinctive word of the shorter name has a partner in the longer one."""
    wa, wb = words(a), words(b)
    short, long = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    return bool(short) and all(any(_same_word(x, y) for y in long) for x in short)


def team_id(name: str, names: dict[str, str]):
    """The one saved club this bookmaker spelling can mean, else None."""
    exact = [tid for tid, saved in names.items() if words(saved) == words(name)]
    if len(exact) == 1:
        return exact[0]
    hits = [tid for tid, saved in names.items() if alike(saved, name)]
    if len(hits) == 1:
        return hits[0]
    # Spellings the word match cannot settle (Bayern Munich, Inter Milano, Espanyol Barcelona): the shared club key.
    same = [tid for tid, saved in names.items() if club_key(saved) == club_key(name)]
    return same[0] if len(same) == 1 else None


def _near(day: str):
    base = dt.date.fromisoformat(day)
    return [(base + dt.timedelta(days=offset)).isoformat() for offset in (0, 1, -1)]


def _iso(date_text: str) -> str:
    day, month, year = date_text.split("/")
    return f"{year if len(year) == 4 else '20' + year}-{month}-{day}"


def learn_line_names(matches: list[dict], season_rows: list[dict]) -> dict[str, str]:
    """{football-data club name: saved club id}, learned from played matches with the same date and score."""
    by_day = defaultdict(list)
    for match in matches:
        by_day[match["date"]].append(match)
    votes = defaultdict(lambda: defaultdict(int))
    for row in season_rows:
        if not row.get("HomeTeam") or row.get("FTHG") in (None, ""):
            continue
        hits = [m for day in _near(_iso(row["Date"])) for m in by_day.get(day, [])
                if m["home"]["score"] == int(row["FTHG"]) and m["away"]["score"] == int(row["FTAG"])]
        if len(hits) == 1:
            votes[row["HomeTeam"]][hits[0]["home"]["tid"]] += 1
            votes[row["AwayTeam"]][hits[0]["away"]["tid"]] += 1
    return {name: max(seen, key=seen.get) for name, seen in votes.items()}


def fetch_csv(path: str, timeout: int = 40) -> list[dict]:
    with urllib.request.urlopen(urllib.request.Request(LINES_URL + path, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout) as reply:
        return list(csv.DictReader(io.StringIO(reply.read().decode("utf-8-sig", "replace"))))


def upcoming_goals(fixture_rows: list[dict], names_by_league: dict[str, dict[str, str]]) -> dict:
    """{(league, home id, away id): (home goals, away goals, source row date)} from the upcoming-fixtures file."""
    codes = {code: league for league, code in LEAGUES.items()}
    out = {}
    for row in fixture_rows:
        league = codes.get(row.get("Div"))
        if not league:
            continue
        names = names_by_league.get(league, {})
        home, away = names.get(row.get("HomeTeam")), names.get(row.get("AwayTeam"))
        try:
            prices = [float(row[column]) for column in ("B365H", "B365D", "B365A", "B365>2.5", "B365<2.5")]
        except (KeyError, TypeError, ValueError):
            try:
                prices = [float(row[column]) for column in ("AvgH", "AvgD", "AvgA", "Avg>2.5", "Avg<2.5")]
            except (KeyError, TypeError, ValueError):
                continue
        if home and away and all(price > 1 for price in prices):
            out[(league, home, away)] = (*expected_goals(*prices), _iso(row["Date"]))
    return out
