"""Summarise a frozen price_identity_shadow replay, without touching the forward job."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import json
from pathlib import Path

from fable_checks.price_identity_shadow import fraction
from fable_forward import STATSHUB_SOURCE, canonical_book


class Stage:
    def __init__(self):
        self.linked = self.results = 0
        self.pairs = set()
        self.unresolved = Counter()
        self.missing = Counter()

    def add(self, row, player, value, reason):
        if value != "" and (not player or not row["fixture"] or row["fixture_check"] != "ok"):
            raise ValueError("Result without verified fixture and player")
        if not player:
            self.unresolved[reason] += 1
            return
        self.linked += 1
        if value == "":
            self.missing[reason] += 1
        else:
            self.results += 1
            self.pairs.add((row["fixture"], player))

    def report(self, quotes):
        return dict(with_id=self.linked, with_result=self.results,
                    quote_to_id=fraction(self.linked, quotes),
                    id_to_result=fraction(self.results, self.linked),
                    result_pairs=len(self.pairs), unresolved=dict(self.unresolved),
                    missing_results=dict(self.missing))

    def merge(self, part):
        self.linked += part.linked
        self.results += part.results
        self.pairs.update(part.pairs)
        self.unresolved.update(part.unresolved)
        self.missing.update(part.missing)


class Comparison:
    def __init__(self):
        self.before, self.after = Stage(), Stage()
        self.quotes = self.lost_ids = self.reassigned = self.lost_results = 0

    def add(self, row):
        old, new = row["before"], row["after"]
        if old == new and row["old_value"] != row["value"]:
            raise ValueError("Result changed on the same player")
        self.quotes += 1
        self.lost_ids += bool(old and not new)
        self.reassigned += bool(old and new and old != new)
        self.lost_results += row["old_value"] != "" and row["value"] == ""
        self.before.add(row, old, row["old_value"], row["old_reason"])
        self.after.add(row, new, row["value"], row["reason"])

    def report(self):
        return dict(quotes=self.quotes, lost_ids=self.lost_ids, reassigned=self.reassigned,
                    lost_results=self.lost_results, before=self.before.report(self.quotes),
                    after=self.after.report(self.quotes))


def combine(parts):
    result = Comparison()
    for part in parts:
        result.quotes += part.quotes
        result.lost_ids += part.lost_ids
        result.reassigned += part.reassigned
        result.lost_results += part.lost_results
        result.before.merge(part.before)
        result.after.merge(part.after)
    return result.report()


def summarize(rows):
    """Discover the shots roster from the whole sample before excluding any fixtures."""
    books, shots, seen = set(), set(), set()
    groups = defaultdict(Comparison)
    for row in rows:
        if row["source"] != STATSHUB_SOURCE:
            continue
        book = canonical_book(row["book"].strip())
        if not book or not row["key"] or row["key"] in seen:
            raise ValueError("Missing book or missing/duplicate StatsHub quote key")
        seen.add(row["key"])
        books.add(book)
        if row["market"] == "shots":
            shots.add(book)
        groups[book, row["market"], row["fixture_check"] == "ok"].add(row)
    if not shots:
        raise ValueError("No StatsHub shots prices")

    def cohort(roster, only_shots=False):
        output = {}
        for sample in ("all", "accepted"):
            selected = {book: [] for book in sorted(roster)}
            for (book, market, passed), part in groups.items():
                if book in roster and (not only_shots or market == "shots") and (sample == "all" or passed):
                    selected[book].append(part)
            output[sample] = dict(total=combine(p for parts in selected.values() for p in parts),
                                  books={book: combine(parts) for book, parts in selected.items()})
        return output

    return dict(shots=cohort(shots, only_shots=True), roster=cohort(shots),
                all_books=cohort(books), extra_books=sorted(books-shots))


def verify(audit, controls):
    expected = {tuple(r["group"]): r for r in controls
                if r["group"][:1] == [STATSHUB_SOURCE] and len(r["group"]) <= 2}
    sample = audit["all_books"]["all"]
    actual = {(STATSHUB_SOURCE, book): counts for book, counts in sample["books"].items()}
    actual[(STATSHUB_SOURCE,)] = sample["total"]
    if actual.keys() != expected.keys():
        raise ValueError("StatsHub books disagree with frozen replay")
    for key, counts in actual.items():
        for stage in ("before", "after"):
            saved = expected[key][stage]
            if saved["quotes"] != counts["quotes"] or any(
                saved[field] != counts[stage][field] for field in ("with_id", "with_result")
            ):
                raise ValueError(f"Counts disagree with frozen replay for {key} {stage}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    report = json.loads((args.replay / "report.json").read_text(encoding="utf-8"))
    path = args.replay / "quotes.csv.gz"
    with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
        audit = summarize(csv.DictReader(stream))
    verify(audit, report["coverage"])
    with path.open("rb") as handle:
        audit["quotes_sha256"] = hashlib.file_digest(handle, "sha256").hexdigest()
    audit["replay"] = {k: report[k] for k in ("archive", "first", "last", "observed_sha256", "mode")}
    with args.out.open("x", encoding="utf-8") as handle:
        json.dump(audit, handle, indent=2)
        handle.write("\n")


if __name__ == "__main__":
    main()
