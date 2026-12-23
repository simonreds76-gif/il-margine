"""Hold the published date of a match when the odds source re-stamps it by one day.

On 22 December 2026 the source moved 204 past matches one day earlier (time zone),
with the same players, prices, winner and surface. Dates are kept only in that exact
case. Every other difference passes through and is still stopped by the publisher.
"""
import json
from datetime import date
from pathlib import Path


class PublishedDates:
    def __init__(self, index):
        self.kept = []
        self.rows = {}
        if index:
            players, surfaces = index['players'], index['surfaces']
            self.rows = {m[0]: (m[1], dict(p1=players[m[2]]['id'], p2=players[m[3]]['id'], o1=m[4], o2=m[5],
                                          winner=players[m[2 + m[6]]]['id'], surface=surfaces[m[7]]))
                         for m in index['matches']}

    @classmethod
    def load(cls, path):
        return cls(json.loads(Path(path).read_text(encoding='utf-8')) if path else None)

    def keep(self, match_id, day, **match):
        published, before = self.rows.get(match_id, (day, None))
        if (published == day or before != match
                or abs((date.fromisoformat(published) - date.fromisoformat(day)).days) > 1):
            return day
        self.kept.append(match_id)
        return published
