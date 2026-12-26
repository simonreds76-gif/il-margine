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

test("checks coaches for the next seven days, not only today, so gaps show before match day", () => {
  const club = (name, portrait) => ({ name, manager: { name: "Coach " + name, portrait } });
  const cards = [
    { kickoff: "2026-12-18T19:45:00Z", home: club("Frosinone", null), away: club("Lazio", "/ok.webp") },
    { kickoff: "2026-12-21T14:00:00Z", home: club("Sevilla", null), away: club("Betis", "/ok.webp") },
    { kickoff: "2026-12-23T14:00:00Z", home: club("Too late", null), away: club("Later", null) },
    { kickoff: "2026-12-14T14:00:00Z", home: club("Already played", null), away: club("Past", null) },
  ];
  const answer = auditThumbnails(cards, [], "2026-12-15", () => null, (_person, url) => url);
  assert.equal(answer.coaches, 4);
  assert.equal(answer.players, 0);
  assert.deepEqual(answer.missing, [
    { kind: "coach", club: "Frosinone", name: "Coach Frosinone" },
    { kind: "coach", club: "Sevilla", name: "Coach Sevilla" },
  ]);
});
