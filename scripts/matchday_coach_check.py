"""Review the current coach roster against official club evidence."""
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
import unicodedata
from urllib.error import URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

ROSTER_URL = "https://m.dongqiudi.com/en/managers"
LEAGUES = {"Premier League", "La Liga", "Serie A", "Bundesliga", "Ligue 1"}
BROWSER_AGENT = "Mozilla/5.0 (compatible; IlMargine Matchday editorial verification)"
APPOINTMENT = re.compile(
    r"\b(appoints?|appointed|named|announces?|nomme|nomme[eo]|nomination|"
    r"nombrado|nombra|nuovo|nouvel|neuer|ernannt|uber[nm]immt|benannt)\b")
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


class ManagerTable(HTMLParser):
    def __init__(self):
        super().__init__()
        self.group = ""
        self.field = None
        self.text = []
        self.row = []
        self.rows = {}

    def handle_starttag(self, tag, attrs):
        if tag in {"h2", "td"}:
            self.field = tag
            self.text = []
        if tag == "tr":
            self.row = []

    def handle_data(self, data):
        if self.field:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == self.field:
            value = " ".join("".join(self.text).split())
            if tag == "h2":
                self.group = value.partition(" managers")[0]
            else:
                self.row.append(value)
            self.field = None
        if tag != "tr" or self.group not in LEAGUES or len(self.row) != 3:
            return
        club, coach, appointed = self.row
        try:
            start = datetime.strptime(appointed, "%d %b %Y").date()
        except ValueError:
            return
        key = (self.group, normalize(club))
        if key in self.rows:
            raise ValueError("Duplicate club in current coach roster")
        self.rows[key] = (coach, start)


def roster_rows(html):
    table = ManagerTable()
    table.feed(html)
    return table.rows


def get(url):
    request = Request(url, headers={"User-Agent": BROWSER_AGENT})
    with urlopen(request, timeout=8) as response:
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
        if not (today - timedelta(days=90) <= published <= today and abs((published - roster_start).days) <= 62):
            continue
        return link, published
    return None


def find_announcement(row, coach, roster_start, today):
    club_domain = row.get("officialDomain") or host(row["source"])
    query = urlencode({
        "q": f'"{coach}" site:{club_domain}', "hl": "en-GB", "gl": "GB", "ceid": "GB:en",
    })
    return official_appointment(get("https://news.google.com/rss/search?" + query), club_domain, coach, roster_start, today)


def audit(clubs, rows, today, read_club, find_change):
    def check(entry):
        identity, row = entry
        key = (row["league"], normalize(row["rosterClub"]))
        coach = rows.get(key)
        context = {"club": row["club"], "id": identity}
        if not coach:
            return "held", {**context, "reason": "Absent from independent current roster"}
        name, started = coach
        same = normalize(name) == normalize(row["name"].removesuffix(" (interim)")) or (
            normalize(name) == normalize(row["rosterName"]) and started.isoformat() == row["rosterAppointedOn"]
        )
        try:
            if not same:
                proof = find_change(row, name, started, today)
                if not proof:
                    return "held", {**context, "candidate": name, "reason": "Awaiting official club appointment"}
                source, appointed = proof
                return "changes", {
                    **context, "previous": row["name"], "name": name, "appointedOn": appointed.isoformat(),
                    "startsOn": started.isoformat(), "source": source, "secondarySource": ROSTER_URL,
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
                          "archive-unavailable": "archive could not be read"}[row["archiveStatus"]]
                stream.write(f'- {club} · {coach} · {status}\n')
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--review", type=Path, default=Path("src/data/matchday-manager-review.json"))
    parser.add_argument("--roster", type=Path, help="Replay a saved independent roster")
    parser.add_argument("--day", type=date.fromisoformat, default=None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    day = args.day or datetime.now(ZoneInfo("Europe/London")).date()
    review = json.loads(args.review.read_bytes())
    roster = args.roster.read_text(encoding="utf-8") if args.roster else get(ROSTER_URL)
    report = audit(review["clubs"], roster_rows(roster), day, club_mentions, find_announcement)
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
