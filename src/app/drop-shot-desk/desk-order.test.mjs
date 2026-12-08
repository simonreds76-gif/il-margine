import assert from "node:assert/strict";
import test from "node:test";
import { groupDrops, largestHidden, orderDrops } from "./desk.ts";

const SCAN = "2026-12-07T20:22:13.959466+00:00", EARLIER = "2026-12-07T19:37:10.000000+00:00";
const drop = (match, market, player, old, now, after = SCAN) => ({
  tour: "Challenger", league: "ATP Challenger " + match, start: "2026-12-08T09:00:00+00:00", fixtureRef: match,
  market, player, opponent: "Other", old, new: now, before: "2026-12-06T23:37:10+00:00", after, quotes: [],
});
// One scan found a large match-winner drop among small ones, in a match whose name sorts last.
const rows = [
  drop("Alpha", "spreads", "A -2 games", 1.9, 1.888),
  drop("Trnava", "spreads", "Pokorny +1 games", 2.04, 1.934),
  drop("Trnava", "totals", "Over 22 games", 1.9, 1.891),
  drop("Trnava", "winner", "Lukas Pokorny", 2.37, 2.07),
  drop("Beta", "winner", "B", 2.0, 1.7, EARLIER),
];

test("newest puts the largest drop of the latest scan first", () => {
  const first = orderDrops(rows, "newest")[0];
  assert.deepEqual([first.player, first.market], ["Lukas Pokorny", "winner"]);
});

test("in newest, a match is headed by the largest drop of its latest scan", () => {
  const groups = groupDrops(orderDrops(rows, "newest"));
  assert.deepEqual(groups.map(g => g.drops[0].player), ["Lukas Pokorny", "A -2 games", "B"]);
});

test("newest still puts a later scan ahead of a larger drop from an earlier one", () => {
  const order = orderDrops(rows, "newest").map(r => r.player);
  assert.ok(order.indexOf("A -2 games") < order.indexOf("B"));
});

test("oldest and largest keep their order", () => {
  assert.equal(orderDrops(rows, "oldest")[0].player, "B");
  assert.deepEqual(orderDrops(rows, "largest").slice(0, 2).map(r => r.player), ["B", "Lukas Pokorny"]);
});

test("a match row names its largest drop when that drop is folded behind a smaller, newer one", () => {
  const later = "2026-12-07T20:37:10.000000+00:00";
  const match = [drop("Trnava", "spreads", "Pokorny +1 games", 2.04, 2.0, later), ...rows.filter(r => r.fixtureRef === "Trnava")];
  const [group] = groupDrops(orderDrops(match, "newest"));
  assert.equal(group.drops[0].player, "Pokorny +1 games");
  assert.equal(largestHidden(group.drops)?.player, "Lukas Pokorny");
});

test("nothing is named when the row already shows the match's largest drop, or it is the only one", () => {
  const [group] = groupDrops(orderDrops(rows.filter(r => r.fixtureRef === "Trnava"), "largest"));
  assert.equal(largestHidden(group.drops), null);
  assert.equal(largestHidden([rows[0]]), null);
});
