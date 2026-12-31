"""Hold what is already published when the odds source changes an old match.

Date: the source re-stamps it by one day.
On 22 December 2026 the source moved 204 past matches one day earlier (time zone),
with the same players, prices, winner and surface. Dates are kept only in that exact
case. Every other difference passes through and is still stopped by the publisher.

Price: the source adds odds for a match we already published at our own recorded price.
On 31 December 2026 it added 178 matches from May; 162 were already public. Those keep
their published row (price, id and players). A match that is not public yet still uses the source.
"""
import json
from datetime import date
from pathlib import Path


class PublishedDates:
    def __init__(self, index):
        self.kept = []
        self.prices_kept = []
        self.rows = {}
        self.players = set()
        self.recorded = set()
        if index:
            players, surfaces = index['players'], index['surfaces']
            self.players = {p['id'] for p in players}
            self.recorded = {(m[1], frozenset((players[m[2]]['id'], players[m[3]]['id'])))
                             for m in index['matches'] if not m[0].startswith('vbt-')}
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

    def player(self, source_id, oncourt_id):
        """A player published under the results archive's id keeps it when the source starts to list him."""
        published = f'oc-{oncourt_id}'
        return published if published in self.players else source_id

    def held(self, match_id, day, p1, p2):
        """True when this match is already public at a price that did not come from the source."""
        if (day, frozenset((p1, p2))) not in self.recorded:
            return False
        self.prices_kept.append(match_id)
        return True
