"""Cache the free public tennis calendar outside the odds scan and alert paths."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import re
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
import requests

from desk_davis import folded
from desk_tournament_labels import PROGRAMMES, PUBLIC_CALENDAR

URL = "https://www.tennisxchange.com/"
ROME = ZoneInfo("Europe/Rome")


def _base(name):
    return re.sub(r"\s+\d+$", "", folded(name))


def parse(html, day, circuits):
    page = BeautifulSoup(html, "html.parser")
    entries = []
    for table in page.select("table"):
        heading = table.find_previous_sibling("h3", class_="matches-table__subtitle")
        if not heading:
            continue
        label = " ".join(heading.find_all(string=True, recursive=False)).strip()
        label = re.sub(r"\s*\([^()]+\)", "", label.split(" - Qualification", 1)[0]).strip()
        circuit = circuits.get(_base(label))
        if not circuit:
            continue
        for row in table.select("tr#matchtoday"):
            cols = row.find_all("td", recursive=False)
            if len(cols) < 2:
                continue
            clock = re.match(r"^([01]\d|2[0-3]):([0-5]\d)\b", cols[0].get_text(" ", strip=True))
            link = cols[1].find("a", href=re.compile(r"^/confronto/\d+/\d+/$"))
            players = link.get_text("|", strip=True).split("|") if link else []
            if not clock or len(players) != 2 or any("/" in player or not player for player in players):
                continue
            start = datetime.combine(day, datetime.min.time(), ROME).replace(hour=int(clock[1]), minute=int(clock[2]))
            entries.append(dict(name=label, circuit=circuit, start=start.isoformat(), home=players[0],
                                away=players[1], source="public",
                                match_id=f"{label}|{link['href']}|{start.isoformat()}"))
    return entries


def public_calendar(day, schedule, get=requests.get):
    # Only read tournament groups already present in the Desk's tennis calendar.
    candidates = {}
    for row in schedule:
        candidates.setdefault(_base(row["name"]), set()).add(row["circuit"])
    circuits = {name: next(iter(values)) for name, values in candidates.items() if len(values) == 1}
    if not circuits:
        return []

    def fetch(day):
        try:
            remote = get(URL, params={"data": str(day)}, timeout=(3, 6), allow_redirects=False)
            if remote.status_code == 200:
                return parse(remote.content, day, circuits)
        except (requests.RequestException, ValueError):
            pass
        return []

    with ThreadPoolExecutor(max_workers=2) as readers:
        return [match for rows in readers.map(fetch, (day, day + timedelta(days=1))) for match in rows]


def publish(store):
    from tennis_sharp_feed import utc

    latest = store.get("latest.json") or {}
    observed = utc(latest.get("observed"))
    if not observed:
        return
    today = observed.date()
    schedule = []
    for day in (today, today + timedelta(days=1)):
        packet = store.get(f"{PROGRAMMES}{day}.json") or {}
        schedule.extend(packet.get("calendarEvidence") or [])
    matches = public_calendar(today, schedule)
    if matches:
        store.put(PUBLIC_CALENDAR, dict(observed=latest["observed"], calendarEvidence=matches), replace=True)
    print(f"Saved public tennis calendar for scan {latest['observed']}: {len(matches)} matches.")


if __name__ == "__main__":
    from tennis_sharp_feed import Store

    publish(Store())
