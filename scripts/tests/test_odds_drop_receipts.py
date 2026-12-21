import unittest

from test_odds_drop import EVENT, T, desk, entry, quote


class ReceiptTests(unittest.TestCase):
    def compare(self, sport, change, snapshot=T + 584, stale=False):
        db = desk.connect(":memory:")
        self.addCleanup(db.close)
        e = dict(EVENT, sport=sport)
        desk.ingest(db, [e], {"data": [entry(T, quote(T - 1500))]}, T, T)
        db.execute("INSERT INTO runs VALUES(?,?,?,?)", (T, "complete", 27, T + 584))
        item = entry(snapshot, quote(change, 1.75))
        item["odds"]["stale"] = stale
        desk.ingest(db, [e], {"data": [item]}, T + 584, T + 584)
        return desk.board(db, sport, T + 600)

    def test_old_snapshot_proves_a_new_change_in_both_sports(self):
        for sport in desk.MARKETS:
            board = self.compare(sport, T + 1, T + 10)
            self.assertEqual(1, board["health"]["old_snapshot"])
            (move,) = board["moves"]
            self.assertEqual(
                (12.5, T + 1, T + 584), (move["drop"], move["quoted"], move["received"])
            )

    def test_publication_before_or_at_last_receipt_cannot_trigger(self):
        for change in (T - 1, T):
            self.assertFalse(self.compare("football", change, T + 90)["moves"])

    def test_untrusted_clocks_and_explicit_staleness(self):
        self.assertFalse(self.compare("football", T + 490, T + 489)["moves"])
        self.assertFalse(self.compare("football", T + 585)["moves"])
        self.assertFalse(self.compare("football", T + 490, stale=True)["moves"])


class ProviderLagTests(unittest.TestCase):
    def run_pair(self, change):
        # The first receipt at T carries a provider snapshot from T - 60.
        db = desk.connect(":memory:")
        self.addCleanup(db.close)
        desk.ingest(db, [EVENT], {"data": [entry(T - 60, quote(T - 1500))]}, T, T)
        db.execute("INSERT INTO runs VALUES(?,?,?,?)", (T, "complete", 27, T + 180))
        desk.ingest(
            db, [EVENT], {"data": [entry(change, quote(change, 1.75))]}, T + 180, T + 180
        )
        return desk.board(db, "football", T + 200)["moves"]

    def test_change_after_seen_snapshot_but_before_our_receipt_counts(self):
        (move,) = self.run_pair(T - 30)
        self.assertEqual((12.5, T - 30), (move["drop"], move["quoted"]))

    def test_change_inside_the_snapshot_we_already_saw_cannot_trigger(self):
        self.assertFalse(self.run_pair(T - 60))
