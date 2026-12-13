import assert from "node:assert/strict";
import test from "node:test";
import { groupDrops, largestHidden, orderDrops } from "./desk.ts";

const SCAN = "2026-12-07T20:22:13.959466+00:00", EARLIER = "2026-12-07T19:37:10.000000+00:00";
const drop = (match, market, player, old, now, after = SCAN) => ({
  // Each named match is its own pair of players; drops group by pair and start.
  tour: "Challenger", league: "ATP Challenger " + match, start: "2026-12-08T09:00:00+00:00", fixtureRef: match,
  fixtureLabel: match + " home vs " + match + " away",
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

test("last-seen Newest can still identify a larger folded move without promoting it", () => {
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

test("newest leads each match with its latest drop and still names a larger earlier one", () => {
  const latest = "2026-12-07T20:37:10.000000+00:00";
  const smallLatest = drop("Trnava", "spreads", "Small latest", 2.04, 2.0, latest);
  const largestEarlier = drop("Trnava", "winner", "Largest earlier", 2.37, 2.07, EARLIER);
  const middle = drop("Trnava", "totals", "Middle detection", 1.9, 1.891);
  const oldest = drop("Trnava", "totals", "Oldest detection", 1.9, 1.89, "2026-12-07T19:30:00.000000+00:00");
  const other = drop("Alpha", "winner", "Other match", 2.5, 1.7);
  const sorted = orderDrops([middle, largestEarlier, other, oldest, smallLatest], "newest");
  const groups = groupDrops(sorted);

  assert.deepEqual(groups.map(g => g.drops.map(d => d.player)), [
    ["Small latest", "Middle detection", "Largest earlier", "Oldest detection"],
    ["Other match"],
  ]);
  assert.equal(largestHidden(groups[0].drops)?.player, "Largest earlier");
});

test("newest preserves detection order for equal-size drops within the same match", () => {
  const a = drop("Alpha", "winner", "Older equal", 2.0, 1.7, EARLIER);
  const b = drop("Alpha", "winner", "Newer equal", 2.0, 1.7);
  const [group] = groupDrops(orderDrops([a, b], "newest"));
  assert.deepEqual(group.drops, [b, a]);
});

test("starting soonest and largest retain their own group leads", () => {
  const earlierKickoff = { ...drop("Alpha", "winner", "Earliest kickoff", 2.0, 1.95), start: "2026-12-08T08:00:00Z" };
  const laterKickoff = drop("Beta", "winner", "Largest drop", 2.0, 1.7);
  assert.deepEqual(groupDrops(orderDrops([laterKickoff, earlierKickoff], "soonest")).map(g => g.drops[0].player),
    ["Earliest kickoff", "Largest drop"]);
  assert.deepEqual(groupDrops(orderDrops([earlierKickoff, laterKickoff], "largest")).map(g => g.drops[0].player),
    ["Largest drop", "Earliest kickoff"]);
});
