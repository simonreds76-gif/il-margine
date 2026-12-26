import assert from "node:assert/strict";
import test from "node:test";
import { goalkeeperBookRoi } from "./goalkeeper-book-roi.ts";

const quote = (bookmaker, odds_decimal, verification = "verified") => ({
  bookmaker, odds_decimal, verification, captured_at: "2026-12-12T10:00:00Z",
});
const signalAt = "2026-12-12T11:00:00Z";
const entry = (quotes, backfilled = false) => ({
  signal_at: signalAt, backfilled, quotes,
});

test("book and best ROI use each signal's stake, result, and own available prices", () => {
  const rows = [
    { created_at: signalAt, signal_id: "win", status: "won", stake_units: "0.5", odds_decimal: "1.90" },
    { created_at: signalAt, signal_id: "loss", status: "lost", stake_units: "1" },
    { created_at: signalAt, signal_id: "push", status: "push", stake_units: "0.5" },
    { signal_id: "void", status: "void", stake_units: "1" },
    { signal_id: "unpriced", status: "won", stake_units: "1" },
    { signal_id: "quarantined", status: "won", stake_units: "1", integrity_status: "quote_quarantined" },
  ];
  const quotes = {
    win: entry([quote("Grosvenor", 2), quote("Bet365", 3, "unconfirmed")], true),
    loss: entry([quote("Grosvenor", 2)]),
    push: entry([quote("Bet365", 2)]),
    void: entry([quote("Grosvenor", 2)]),
    quarantined: entry([quote("Ladbrokes", 10)]),
  };
  const result = goalkeeperBookRoi("v1", rows, quotes);
  assert.equal(result.eligible, 4);
  assert.equal(result.lines.find((line) => line.book === "Grosvenor").roi, -1 / 3);
  assert.deepEqual(result.lines[0], {
    book: "Best available", settled: 3, stake: 2, profit: 0, roi: 0,
    verified: 2, unconfirmed: 1, backfilled: 1,
  });
  assert.equal(result.lines.find((line) => line.book === "Ladbrokes").roi, null);
  assert.equal(rows[0].odds_decimal, "1.90");
});

test("Fable keys by pick ID and reads the published result", () => {
  const rows = [
    { published_at_utc: signalAt, pick_id: "fable", result: "won", stake_units: "1", book_price_at_publication: "2.30" },
    { pick_id: "fable", result: "won", stake_units: "1" },
    { pick_id: "pending", result: "pending", stake_units: "1" },
  ];
  const fable = goalkeeperBookRoi("fable", rows, { fable: entry([quote("Kambi", 3)]) });
  assert.equal(fable.eligible, 1);
  assert.equal(fable.lines[0].roi, 2);
  assert.equal(fable.lines[0].settled, 1);
  assert.equal(rows[0].book_price_at_publication, "2.30");
});
