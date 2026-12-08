import test from "node:test";
import assert from "node:assert/strict";
import { boardHistory } from "./board-history.ts";
import { scorerComparison } from "./scorer-comparison.ts";

const now = Date.parse("2026-12-11T18:30:00Z");
const time = { now, kickoff: Date.parse("2026-12-11T19:45:00Z"), changed: NaN };
const newModel = { modelVersion: "goalscorer_v3_board_20261207", inputThrough: "2026-12-06", latestClubMatch: "2026-12-06",
  historyCheckedAt: "2026-12-11T18:10:00Z", modelGeneratedAt: "2026-12-11T18:10:00Z" };
const research = { latestLeagueAppearance: "2026-11-29", historyVerifiedAt: null };   // the old pipeline: a day behind and unverified

function compare(player, history) {
  return scorerComparison({ fair: 3, fairAt: player.modelGeneratedAt, fairSnapshotAt: "2026-12-11T18:12:00Z", inputThrough: player.inputThrough,
    ...history, atgPrices: [{ decimal: 3.6, bookmaker: "Bet365", capturedAt: "2026-12-11T18:05:00Z" }] }, time);
}

test("a new model price is checked against its own match data, not the old research pipeline", () => {
  assert.deepEqual(boardHistory(newModel, research), { latestLeagueAppearance: "2026-12-06", historyVerifiedAt: "2026-12-11T18:10:00Z" });
});

test("value is shown when the new model's data holds the club's last match", () => {
  const result = compare(newModel, boardHistory(newModel, research));
  assert.equal(result.reason, "");
  assert.ok(result.edge && result.edge.ev > 0);
});

test("value is withheld when the club has played since the model's data", () => {
  const behind = { ...newModel, latestClubMatch: "2026-12-09" };
  assert.equal(compare(behind, boardHistory(behind, research)).reason, "A newer league appearance is missing from this forecast");
});

test("value is withheld when the club's last match could not be checked", () => {
  const unknown = { ...newModel, latestClubMatch: null };
  assert.notEqual(compare(unknown, boardHistory(unknown, research)).reason, "");
});

test("value is withheld when the data check itself is more than a day old", () => {
  const old = { ...newModel, historyCheckedAt: "2026-12-10T10:00:00Z" };
  assert.equal(compare(old, boardHistory(old, research)).reason, "Player history is due for verification");
});

test("a price from any other model keeps the research pipeline's check", () => {
  const other = { modelVersion: "daily_shrunk_rates_v2", latestClubMatch: "2026-12-06", historyCheckedAt: "2026-12-11T18:10:00Z" };
  assert.deepEqual(boardHistory(other, research), research);
});
