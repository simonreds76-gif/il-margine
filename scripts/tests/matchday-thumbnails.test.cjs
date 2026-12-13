const { test } = require("node:test");
const assert = require("node:assert/strict");
const { auditThumbnails } = require("../matchday-thumbnails.cjs");

test("counts only today in London, only people with a portrait slot, and deduplicates display rows", () => {
  const club = name => ({ name, manager: { name: "Coach " + name, portrait: "/approved.webp" } });
  const fixture = { kickoff: "2026-07-12T23:30:00Z", home: club("A"), away: club("B") };
  const makeMatch = kickoffUtc => ({
    kickoffUtc, league: "epl",
    teams: [{ name: "A", players: [{ name: "Clear" }, { name: "Missing" }], substitutes: ["No portrait slot"] }],
  });
  const answer = auditThumbnails(
    [fixture], [makeMatch(fixture.kickoff), makeMatch(fixture.kickoff), makeMatch("2026-07-12T22:30:00Z")],
    "2026-07-13", player => player.name === "Clear" ? "/api/img/player/IMP-000001/96?v=1" : null,
    (person, url) => url === "/approved.webp" && person.club === "B",
  );
  assert.equal(answer.coaches, 2);
  assert.equal(answer.players, 2);
  assert.deepEqual(answer.missing, [
    { kind: "coach", club: "A", name: "Coach A" },
    { kind: "player", club: "A", name: "Missing" },
  ]);
});
