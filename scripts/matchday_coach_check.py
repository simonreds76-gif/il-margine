"""Review our coaches against the current league pages and official club evidence.

The list of coaches comes from Wikipedia's five season pages, read through its public API.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

WIKIPEDIA = "https://en.wikipedia.org"
WIKIPEDIA_AGENT = "IlMargineMatchday/1.0 (https://ilmargine.bet/contact)"
LEAGUES = ("Premier League", "La Liga", "Serie A", "Bundesliga", "Ligue 1")
EMPTY_SEAT = {"", "vacant", "tba", "tbd", "none"}
BROWSER_AGENT = "Mozilla/5.0 (compatible; IlMargine Matchday editorial verification)"
APPOINTMENT = re.compile(
    r"\b(appoints?|appointed|named|announces?|nomme|nomme[eo]|nomination|"
    r"nombrado|nombra|nuevo|nuovo|nouvel|neuer|ernannt|uber[nm]immt|benannt)\b")
ROLE = re.compile(
    r"\b(manager|head coach|entraineur|entrenador|allenatore|cheftrainer|"
    r"trainer der profis|tecnico|first team coach)\b")
EXCLUDED = re.compile(
    r"\b(could|might|rumou?rs?|reportedly|in talks|set to|expected to|women|feminin|femenino|"
    r"frauen|femminile|academy|reserve|youth|under \d+|u ?(?:17|18|19|20|21|23)|assistant|adjoint)\b")


def normalize(value):
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", value))


def contains(text, phrase):
    return bool(phrase) and f" {phrase} " in f" {text} "


def host(url):
    return (urlparse(url).hostname or "").removeprefix("www.")


class Tables(HTMLParser):
    """Every table as rows of (tag, text), with merged cells filled in and footnotes left out."""

    VOID = {"br", "img", "link", "meta", "hr", "input", "wbr", "col"}

    def __init__(self):
        super().__init__()
        self.tables = []
        self.open = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.hidden:
            self.hidden += tag not in self.VOID
            return
        if tag in {"style", "script"} or (tag == "sup" and "reference" in (attrs.get("class") or "")) or (
                tag not in self.VOID and "display:none" in (attrs.get("style") or "").replace(" ", "")):
            self.hidden = 1
        elif tag == "table":
            self.open.append({"rows": [], "cell": None})
        elif self.open:
            table = self.open[-1]
            if tag == "tr":
                table["rows"].append([])
            elif tag in {"td", "th"} and table["rows"]:
                span = lambda name: max(1, min(60, int(re.sub(r"\D", "", attrs.get(name) or "") or 1)))
                table["cell"] = [tag, span("rowspan"), span("colspan"), ""]
                table["rows"][-1].append(table["cell"])
            elif tag == "br" and table["cell"]:
                table["cell"][3] += " "

    def handle_endtag(self, tag):
        if self.hidden:
            self.hidden -= tag not in self.VOID
        elif tag == "table" and self.open:
            self.tables.append(filled(self.open.pop()["rows"]))
        elif tag in {"td", "th"} and self.open:
            self.open[-1]["cell"] = None

    def handle_data(self, data):
        if not self.hidden and self.open and self.open[-1]["cell"]:
            self.open[-1]["cell"][3] += data


def filled(rows):
    result, carried = [], {}
    for cells in rows:
        line, waiting = [], list(cells)
        while waiting or len(line) in carried:
            column = len(line)
            if column in carried:
                left, cell = carried.pop(column)
                line.append(cell)
                if left > 1:
                    carried[column] = (left - 1, cell)
                continue
            tag, down, across, text = waiting.pop(0)
            for _ in range(across):
                if down > 1:
                    carried[len(line)] = (down - 1, (tag, " ".join(text.split())))
                line.append((tag, " ".join(text.split())))
        result.append(line)
    return result


def table_date(text):
    match = re.search(r"\b\d{1,2} [A-Z][a-z]+ \d{4}\b", text)
    try:
        return datetime.strptime(match[0], "%d %B %Y").date() if match else None
    except ValueError:
        return None


def person(name):
    return re.sub(r"\s*\((?:interim|caretaker)[^)]*\)", "", name or "", flags=re.I).strip()


def same_coach(first, second):
    """One person, also when one source writes a longer version of his name."""
    first, second = normalize(person(first)).split(), normalize(person(second)).split()
    short, long = sorted((first, second), key=len)
    return bool(short) and (short == long or (len(short) > 1 and long[:len(short)] == short))


def league_coaches(html):
    """Club -> (coach, start). An empty seat is (None, the day the last coach left)."""
    parser = Tables()
    parser.feed(html)
    current, moves = {}, []
    for table in parser.tables:
        titles = [text for tag, text in (table[0] if table else []) if tag == "th"]
        if "Team" not in titles:
            continue
        role = next((title for title in ("Manager", "Head coach") if title in titles), None)
        body = [[text for _, text in row] for row in table if row and row[0][0] == "td"]
        if role and "Captain" in titles:
            team, coach = titles.index("Team"), titles.index(role)
            for row in body:
                if normalize(row[team]) in current:
                    raise ValueError("Duplicate club in the league page")
                current[normalize(row[team])] = row[coach]
        elif any(title.startswith("Outgoing") for title in titles):
            moves += body
    if not current:
        raise ValueError("No table of clubs and coaches in the league page")

    def dates(club, wanted):
        # The first cell is the club and the second the man who left. Merged cells can shift the rest.
        found = [[day for day in map(table_date, row[2:]) if day] for row in moves
                 if normalize(row[0]) == club and wanted(row)]
        return found[-1][-1] if found and found[-1] else None

    return {club: (coach, dates(club, lambda row: any(same_coach(cell, coach) for cell in row[2:])))
            if normalize(coach) not in EMPTY_SEAT else (None, dates(club, lambda row: True))
            for club, coach in current.items()}


def league_page(league, today):
    first = today.year if today.month >= 7 else today.year - 1
    return f"{first}–{(first + 1) % 100:02d} {league}"


def league_url(league, today):
    return WIKIPEDIA + "/wiki/" + quote(league_page(league, today).replace(" ", "_"))


def league_roster(league, today, tries=8, wait=time.sleep):
    query = urlencode({"action": "parse", "page": league_page(league, today), "prop": "text", "format": "json",
                       "formatversion": 2, "redirects": 1, "disableeditsection": 1, "disablelimitreport": 1})
    for attempt in range(tries):
        try:
            return league_coaches(json.loads(get(f"{WIKIPEDIA}/w/api.php?{query}", WIKIPEDIA_AGENT, 25))["parse"]["text"])
        except HTTPError as error:
            # Wikipedia says how long to wait when it is busy. Any other refusal is final.
            if error.code not in {429, 503} or attempt == tries - 1:
                raise
            pause = error.headers.get("Retry-After", "")
            wait(min(60, max(5, int(pause) if pause.isdigit() else 10)))


def read_rosters(today, read=None):
    rows, missing = {}, []
    for league in LEAGUES:
        try:
            rows.update({(league, club): coach for club, coach in (read or league_roster)(league, today).items()})
        except (OSError, ValueError, KeyError) as error:
            print(f"{league}: {type(error).__name__} {error}")
            missing.append(league)
    return rows, missing


def get(url, agent=BROWSER_AGENT, timeout=8):
    request = Request(url, headers={"User-Agent": agent})
    with urlopen(request, timeout=timeout) as response:
        if urlparse(response.url).scheme != "https" or host(response.url) != host(url):
            raise ValueError("Unexpected evidence redirect")
        data = response.read(6_000_001)
        if len(data) > 6_000_000:
            raise ValueError("Football evidence response too large")
        return data.decode("utf-8", errors="replace")


class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            meta = dict(attrs)
            if meta.get("property") in {"og:title", "og:description"} or meta.get("name") == "description":
                self.text.append(meta.get("content", ""))

    def handle_data(self, data):
        self.text.append(data)


def club_mentions(url, coach):
    if urlparse(url).path.endswith(".pdf"):
        return False
    page = PageText()
    page.feed(get(url))
    return contains(normalize(" ".join(page.text)), normalize(coach.removesuffix(" (interim)")))


def official_appointment(xml, club_domain, coach, roster_start, today):
    """Only an explicit first-team appointment from the club's own publisher."""
    for item in ElementTree.fromstring(xml).findall("./channel/item"):
        source = item.find("source")
        if source is None or host(source.get("url", "")) != club_domain:
            continue
        title = normalize(item.findtext("title", ""))
        if not (contains(title, normalize(coach)) and APPOINTMENT.search(title) and ROLE.search(title)):
            continue
        if EXCLUDED.search(title):
            continue
        try:
            published = parsedate_to_datetime(item.findtext("pubDate", "")).date()
        except (TypeError, ValueError):
            continue
        link = item.findtext("link", "")
        if host(link) != "news.google.com" or urlparse(link).scheme != "https":
            continue
        if not (today - timedelta(days=90) <= published <= today and
                (roster_start is None or abs((published - roster_start).days) <= 62)):
            continue
        return link, published
    return None


def find_announcement(row, coach, roster_start, today):
    club_domain = row.get("officialDomain") or host(row["source"])
    query = urlencode({
        "q": f'"{coach}" site:{club_domain}', "hl": "en-GB", "gl": "GB", "ceid": "GB:en",
    })
    return official_appointment(get("https://news.google.com/rss/search?" + query), club_domain, coach, roster_start, today)


def audit(clubs, rows, today, read_club, find_change, missing=()):
    def check(entry):
        identity, row = entry
        key = (row["league"], normalize(row["rosterClub"]))
        coach = rows.get(key)
        context = {"club": row["club"], "id": identity}
        if row["league"] in missing:
            return "held", {**context, "reason": f"Coaches not checked: the {row['league']} page could not be read"}
        if not coach:
            return "held", {**context, "reason": "Club not found in the league page"}
        name, started = coach
        if name is None:
            if row["name"] is None or row.get("interim"):
                return "rosterOnly", context
            return "changes", {
                **context, "previous": row["name"], "name": "No coach yet", "vacant": True,
                "appointedOn": (started or today).isoformat(), "startsOn": (started or today).isoformat(),
                "source": f"https://{row.get('officialDomain') or host(row['source'])}/",
                "secondarySource": league_url(row["league"], today),
            }
        same = same_coach(name, row["name"]) or same_coach(name, row["rosterName"])
        try:
            if not same:
                proof = find_change(row, name, started, today)
                if not proof:
                    return "held", {**context, "candidate": name, "reason": "Awaiting official club appointment"}
                source, appointed = proof
                return "changes", {
                    **context, "previous": row["name"], "name": name, "appointedOn": appointed.isoformat(),
                    "startsOn": (started or appointed).isoformat(), "source": source,
                    "secondarySource": league_url(row["league"], today),
                }
            recent = today - timedelta(days=7) < date.fromisoformat(row["appointedOn"]) <= today
            if today.weekday() != 0 and not recent:
                return "rosterOnly", context
            if read_club(row.get("currentClubSource") or row["source"], row.get("clubEvidenceName") or row["name"]):
                return "verified", context
            return "held", {**context, "reason": "Official club source did not confirm coach"}
        except (OSError, ValueError, URLError, ElementTree.ParseError):
            return "held", {**context, "reason": "Source unavailable"}

    result = {"verified": 0, "rosterOnly": 0, "held": [], "changes": []}
    with ThreadPoolExecutor(max_workers=10) as pool:
        for status, row in pool.map(check, clubs.items()):
            if status in {"verified", "rosterOnly"}:
                result[status] += 1
            else:
                result[status].append(row)
    return result


def archive_links(changes, managers):
    """Resolve each corroborated appointment to a unique published manager."""
    by_name = {}
    for manager in managers:
        for label in {manager["name"], *manager.get("aliases", [])}:
            by_name.setdefault(normalize(label), set()).add(manager["id"])
    linked = []
    for change in changes:
        if change.get("vacant"):
            linked.append({**change, "archiveStatus": "vacant"})
            continue
        candidates = by_name.get(normalize(change["name"]), set())
        row = dict(change)
        if len(candidates) == 1:
            identity, = candidates
            row.update(archiveStatus="linked", archiveId=identity,
                       archiveUrl="https://ilmargine.bet/manager-atlas?manager=" + quote(identity, safe=""))
        else:
            row.update(archiveStatus="ambiguous" if candidates else "record-needed",
                       identityEvidence=[change["source"], change["secondarySource"]])
        linked.append(row)
    return linked


def tracked_json(relative):
    path = Path(relative)
    if path.is_file():
        return json.loads(path.read_bytes())
    # The scheduled workflow has a sparse checkout of the public repository.
    return json.loads(subprocess.check_output(
        ["git", "show", "HEAD:" + relative], timeout=30, stderr=subprocess.DEVNULL,
    ))


def published_archive_managers():
    release = tracked_json("src/data/manager-atlas-release.json")
    index = release["indexUrl"]
    if not re.fullmatch(r"/manager-atlas/index-[0-9a-f]{12}\.json", index):
        raise ValueError("Invalid Manager Atlas index")
    registry = tracked_json("scripts/config/manager-atlas-identities.json")
    aliases = {manager["id"]: manager.get("aliases", []) for manager in registry["managers"]}
    return [{**manager, "aliases": aliases.get(manager["id"], [])}
            for manager in tracked_json("public" + index)["managers"]]


def write_archive_summary(changes):
    if not changes or not (summary := os.getenv("GITHUB_STEP_SUMMARY")):
        return
    from html import escape
    with Path(summary).open("a", encoding="utf8") as stream:
        stream.write("### Manager archive links\n\n")
        for row in changes:
            coach = escape(row["name"])
            club = escape(row["club"])
            if row.get("archiveUrl"):
                identity = escape(row["archiveId"])
                archive_url = escape(row["archiveUrl"], quote=True)
                stream.write(f'- {club} · <a href="{archive_url}">{coach}</a> · {identity}\n')
            else:
                status = {"ambiguous": "identity review required", "record-needed": "new archive record required",
                          "archive-unavailable": "archive could not be read", "vacant": "seat is empty"}[row["archiveStatus"]]
                stream.write(f'- {club} · {coach} · {status}\n')
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--review", type=Path, default=Path("src/data/matchday-manager-review.json"))
    parser.add_argument("--day", type=date.fromisoformat, default=None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    day = args.day or datetime.now(ZoneInfo("Europe/London")).date()
    review = json.loads(args.review.read_bytes())
    rows, missing = read_rosters(day)
    if len(missing) == len(LEAGUES):
        print("::error title=Coaches not checked::Wikipedia could not be read today. "
              "The coaches on Matchday stay as they were.")
        sys.exit(1)
    if missing:
        print(f"::warning title=Coaches not checked in {', '.join(missing)}::"
              "The page could not be read today. The other leagues were checked.")
    report = audit(review["clubs"], rows, day, club_mentions, find_announcement, missing)
    if report["changes"]:
        try:
            report["changes"] = archive_links(report["changes"], published_archive_managers())
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            for row in report["changes"]:
                row["archiveStatus"] = "archive-unavailable"
        write_archive_summary(report["changes"])
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f'{report["verified"]} two-source checks, {report["rosterOnly"]} roster checks, '
          f'{len(report["held"])} awaiting evidence, {len(report["changes"])} changes')


if __name__ == "__main__":
    main()
