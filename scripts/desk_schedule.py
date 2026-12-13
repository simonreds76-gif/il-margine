"""Published singles orders of play, indexed by the tournament's playing day."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Comment
import requests

from desk_davis import folded
from desk_reschedules import fetch as read_scoreboard


ATP = "https://www.atptour.com"
WTA = "https://www.wtatennis.com"
WTA_API = "https://api.wtatennis.com/tennis/tournaments/"


def next_singles(day, load=read_scoreboard, *, until=None, calendar_evidence=None):
    """Fetch the named singles in an inclusive UTC range in one calendar read."""
    until = until or day
    board = load("games", sports=3, startDate=day.strftime("%d/%m/%Y"), endDate=until.strftime("%d/%m/%Y"))
    countries = {row["id"]: folded(row["name"]) for row in board["countries"]}
    circuits = {"challenger": "ATP", "atp": "ATP", "wta": "WTA", "wta 125k": "WTA", "wta 125": "WTA"}
    competitions = {}
    for row in board["competitions"]:
        level = circuits.get(countries.get(row.get("countryId")))
        if level and row.get("sportId") == 3:
            name = row["name"].strip()
            if row["id"] == 8710 and name == "Chinisau":
                name = "Chisinau"
            competitions[row["id"]] = level, name
    matches = {}
    for game in board["games"]:
        key = game.get("competitionId")
        status = game.get("statusGroup")
        if key not in competitions or game.get("sportId") != 3:
            continue
        if status != 2 and (calendar_evidence is None or status not in (3, 4)):
            continue
        try:
            when = datetime.fromisoformat(game["startTime"].replace("Z", "+00:00"))
        except (AttributeError, KeyError, ValueError):
            if status == 2:
                raise
            continue
        if when.utcoffset() != timedelta(0) or not day <= when.date() <= until:
            continue
        players = [game.get(side) or {} for side in ("homeCompetitor", "awayCompetitor")]
        if any(p.get("type") != 4 or not p.get("id") or not p.get("name") for p in players):
            continue
        a, b = (p["name"].strip() for p in players)
        if (players[0]["id"] == players[1]["id"] or folded(a) == folded(b)
                or any(folded(n) in {"", "bye", "tbd", "qualifier", "lucky loser", "winner"} or "/" in n for n in (a,b))):
            continue
        level, place = competitions[key]
        identity = key, when.date(), tuple(sorted(p["id"] for p in players))
        record = dict(tour=level, tournament=place, home=a, away=b, start=when.isoformat())
        if calendar_evidence is not None and game.get("id"):
            calendar_evidence.append(dict(name=place, circuit=level, home=a, away=b,
                                          start=record["start"], source="desk", match_id=str(game["id"])))
        if status != 2:
            continue
        if identity in matches and matches[identity] != record:
            raise ValueError("Conflicting start times in next-day schedule")
        matches[identity] = record
    return sorted(matches.values(), key=lambda row: (row["start"],row["tournament"],row["home"]))


def get(url, params=None):
    response = requests.get(url, params=params, timeout=(3, 8))
    response.raise_for_status()
    return response


def atp_dates(text):
    from datetime import datetime
    match = re.fullmatch(r"(\d+)\s*(\w+)?\s*[-–]\s*(\d+) (\w+), (\d{4})", text)
    if not match:
        return None
    a, month, b, end_month, year = match.groups()
    def day(n, m):
        return datetime.strptime(f"{n} {m} {year}", "%d %B %Y").date()
    start, end = day(a, month or end_month), day(b, end_month)
    if start > end:
        start = start.replace(year=start.year - 1)
    return start, end


def directory(level, today, tomorrow):
    found = {}
    if level == "WTA":
        # Include qualifying before the tournament's official main-draw start date.
        data = get(WTA_API, {"from": str(today), "to": str(tomorrow+timedelta(days=3)),
                            "excludeLevels": "ITF", "pageSize": 100, "page": 0}).json()
        if data["pageInfo"]["numEntries"] > len(data["content"]):
            raise ValueError("Incomplete tournament calendar")
        for item in data["content"]:
            group = item["tournamentGroup"]
            if item["level"].upper().startswith(("ITF", "WTT")):
                continue
            code, year = int(group["id"]), int(item["year"])
            city = item["city"].strip()
            slug = folded(group["name"]).replace(" ", "-")
            found[f"wta-{year}-{code}"] = dict(tour="WTA", city=city.title(), start=item["startDate"],
                end=item["endDate"], url=f"{WTA}/tournaments/{code}/{slug}/{year}/order-of-play", code=str(code))
        return found
    for year in {today.year, (tomorrow+timedelta(days=3)).year}:
        data = get(ATP+"/en/-/tournaments/calendar/"+level, {"year":year}).json()
        for month in data["TournamentDates"]:
            for item in month["Tournaments"]:
                span = atp_dates(item.get("FormattedDate") or "")
                if not span or span[1] < today or span[0] > tomorrow+timedelta(days=3):
                    continue
                path = item.get("ScheduleUrl") or ""
                code = str(item["Id"])
                if not re.fullmatch(r"/en/scores/current(?:-challenger)?/[\w%().-]+/"+re.escape(code)+"/daily-schedule", path):
                    path = ""
                city = item["Location"].split(",")[0].strip()
                found[f"{level}-{year}-{code}"] = dict(tour="ATP",city=city, start=str(span[0]),
                    end=str(span[1]),url=ATP+path if path else "",code=code)
    return found


def atp_page(soup, code):
    board = soup.select_one(".atp_scores-schedule")
    if not board or not any("/"+code+"/" in a["href"] for a in board.select(".title a[href]")):
        raise ValueError("Unexpected schedule identity")
    pairs = defaultdict(dict)
    for cell in board.select(".schedule[data-matchdate]"):
        day = str(date.fromisoformat(cell["data-matchdate"]))
        matches = pairs[day]
        sides = cell.select(".schedule-players .name")
        if len(sides) == 4:
            continue
        if len(sides) != 2:
            raise ValueError("Unknown draw type")
        names = []
        for side in sides:
            link = side.select_one('a[href*="/players/"]')
            match = re.search(r"/players/([^/]+)/([^/]+)/",link["href"]) if link else None
            names.append(folded(match[1] if match else side.get_text(" ",strip=True)))
        # Unnamed slots are distinct court appointments, even when both display TBD.
        key = "|".join(sorted(names)) if all(names) and names[0]!=names[1] and all(
            n not in ("qualifier","alternate","tbd","lucky loser") for n in names) else f"slot-{len(matches)}"
        matches[key] = names
    return {day:list(items.values()) for day,items in pairs.items()}


def wta_page(soup, code):
    wrapper = soup.select_one('.tournament-oop[data-tournament-id]')
    if not wrapper or wrapper["data-tournament-id"] != code:
        raise ValueError("Unexpected schedule identity")
    result = {}
    for section in wrapper.select("section.js-oop-day[data-date]"):
        day = str(date.fromisoformat(section["data-date"]))
        # The published site renders these server-produced match cards on interaction.
        cards = list(section.select("[data-match-id]"))
        for blob in section.find_all(string=lambda s:isinstance(s,Comment) and "data-match-id" in s):
            cards.extend(BeautifulSoup(str(blob),"html.parser").select("[data-match-id]"))
        if not cards:
            continue
        matches = {}
        for card in cards:
            mid = card["data-match-id"].upper()
            if re.fullmatch(r"[A-Z]*D\d+",mid):
                continue
            if not re.fullmatch(r"[A-Z]*S\d+",mid):
                raise ValueError("Unknown draw type")
            sides = []
            for side in ("a","b"):
                link = card.select_one(f".js-team-{side}-players a[href*='/players/']")
                sides.append(folded(urlsplit(link["href"]).path.rstrip("/").split("/")[-1]) if link else "")
            matches[mid] = sides
        result[day] = list(matches.values())
    return result


def programme(event, days):
    if not event["url"]:
        return {}
    soup = BeautifulSoup(get(event["url"]).content,"html.parser")
    if event["tour"] == "WTA":
        wrapper=soup.select_one(".tournament-oop[data-utcoffset]")
        value=wrapper.get("data-utcoffset","") if wrapper else ""
        m=re.fullmatch(r"([+-])(\d\d):?(\d\d)",value)
        if m:
            event["offsets"]={str(d):(1 if m[1]=="+" else -1)*(60*int(m[2])+int(m[3])) for d in days}
        return wta_page(soup,event["code"])
    def parse(page):
        rows=atp_page(page,event["code"])
        for tag in page.select(".schedule[data-datetime][data-displaytime][data-matchdate]"):
            day=tag["data-matchdate"]
            match=re.fullmatch(r"Starts At (\d{1,2}):(\d{2})(?:\s+(AM|PM))?",tag["data-displaytime"],re.I)
            if not tag["data-datetime"] or not match:continue
            hh=int(match[1]) if not match[3] else int(match[1])%12+(12 if match[3].upper()=="PM" else 0)
            local=datetime.combine(date.fromisoformat(day),datetime.min.time()).replace(hour=hh,minute=int(match[2]))
            delta=(local-datetime.fromisoformat(tag["data-datetime"])).total_seconds()/60
            if -720<=delta<=840:event.setdefault("offsets",{})[day]=int(delta)
        return rows
    result = parse(soup)
    opts = soup.select("#matchDate-filter option")
    selected = next((int(o["value"]) for o in opts if o.has_attr("selected") and o["value"].isdigit()),None)
    if len(result)==1 and selected is not None:
        anchor = date.fromisoformat(next(iter(result)))
        available = {o["value"] for o in opts}
        for day in days:
            number = str(selected+(day-anchor).days)
            if str(day) not in result and number in available:
                other = BeautifulSoup(get(event["url"],{"day":number}).content,"html.parser")
                result.update(parse(other))
    return result


def schedules(today):
    tomorrow = today+timedelta(days=1)
    days = (today,tomorrow)
    events, failed = {}, set()
    def safe_directory(level):
        try:
            return directory(level,today,tomorrow), None
        except (ValueError, KeyError, TypeError, requests.RequestException):
            return {}, "WTA" if level=="WTA" else "ATP"
    def safe_programme(item):
        try:
            return programme(item,days)
        except (ValueError, KeyError, TypeError, requests.RequestException):
            return {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        for result,error in pool.map(safe_directory,("tour","challenger","WTA")):
            events.update(result)
            if error: failed.add(error)
        for event,result in zip(events.values(),pool.map(safe_programme,events.values())):
            event["days"] = {str(d):result[str(d)] for d in days if str(d) in result}
    return events, failed
