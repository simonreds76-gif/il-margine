const test = require("node:test");
const assert = require("node:assert/strict");
const { auditTips, asCsv, IdentityMap } = require("../tip-identity-dry-run.cjs");

const north = "IMC-00001";
const south = "IMC-00002";
const visiting = "IMC-00003";
const league = "IML-0001";
const person = "IMP-000001";
const merged = "IMP-000002";
const collision = "IMP-000003";
const row = {
  id: 1, market: "props", category: "Serie A", status: "pending",
  event: "North vs South", player: "Bobcek", match_date: "2026-12-11",
};
const spell = (club, from = "2026-11-28") => ({ club, from, to: null, status: "confirmed" });
const club = (name, leagueId = league) => ({ name, status: "confirmed", leagues_seen: [leagueId] });
function map(extra = {}) {
  return new IdentityMap({
    version: 1,
    leagues: {
      [league]: { name: "Serie A", country: "Italy", status: "confirmed" },
      "IML-0002": { name: "La Liga", country: "Spain", status: "confirmed" },
    },
    clubs: {
      [north]: club("North"),
      [south]: club("South"),
      [visiting]: club("Visiting", "IML-0002"),
    },
    players: {
      [person]: {
        name: "Tomáš Bobček", status: "confirmed", clubs: [spell(north)],
        image: { blocked: true, saved: false, version: null },
      },
      [merged]: {
        name: "Tom Bobček", status: "probable", merged_into: person,
        spellings: [{ text: "Tomas Bobby", status: "review", club: north }],
      },
      ...extra,
    },
  });
}

test("a unique surname or spelling links to the surviving ID even when its image is blocked", () => {
  const identities = map();
  const result = auditTips(identities, [row, { ...row, id: 2, player: "Bobby", status: "won" }], "test");
  assert.deepEqual(result.totals, { linked: 2, ambiguous: 0, unmatched: 0, skipped: 0 });
  assert.equal(result.linked[0].player_identity_id, person);
  assert.equal(result.linked[1].player_identity_id, person);
  assert.equal(result.linked[0].home_club_identity_id, north);
  assert.equal(result.linked[0].away_club_identity_id, south);
  assert.equal(result.linked[0].player, "Bobcek");
  assert.equal(result.linked[0].full_name, "Tomáš Bobček");
  assert.equal(result.linked[0].identity_rule, "fixture-name-suffix");
  assert.equal(identities.lookupFixturePlayerArtwork("Bobcek", row.match_date, [north, south]), person);
});

test("two fixture candidates are held even when one spelling is on review; a third club or future spell does not count", () => {
  const identities = map({
    [collision]: {
      name: "Jan Else", status: "confirmed", clubs: [spell(south)],
      spellings: [{ text: "Jan Bobcek", club: south, status: "review" }],
    },
    "IMP-000004": { name: "Filip Bobcek", status: "confirmed", clubs: [spell(visiting)] },
    "IMP-000005": { name: "Adam Bobcek", status: "confirmed", clubs: [spell(south, "2026-12-12")] },
  });
  const result = auditTips(identities, [row], "test");
  assert.equal(result.ambiguous.length, 1);
  assert.deepEqual(result.ambiguous[0].candidates.map(x => [x.id, x.name, x.club]), [
    [person, "Tomáš Bobček", "North"], [collision, "Jan Else", "South"],
  ]);
  assert.equal(identities.lookupFixturePlayerArtwork("Bobcek", row.match_date, [north, south]), null);
  assert.match(asCsv(result.ambiguous, ["player", "candidates"]), /"\[\{""id"":""IMP-000001""/);
});

test("fixture and scope skips are distinct from dated player misses", () => {
  const result = auditTips(map(), [
    { ...row, id: 2, match_date: "2026-11-27" },
    { ...row, id: 3, event: "North vs Visiting" },
    { ...row, id: 4, category: "worldcup", event: "France vs England" },
    { ...row, id: 5, category: "ucl" },
    { ...row, id: 6, market: "tennis" },
    { ...row, id: 7, event: "North vs North" },
  ], "test");
  assert.deepEqual(result.totals, { linked: 0, ambiguous: 0, unmatched: 1, skipped: 5 });
  assert.equal(result.unmatched[0].reason, "no-dated-player-candidate");
  assert.deepEqual(result.skipped.map(x => x.reason), [
    "away-club-unresolved", "national-team-scope", "league-out-of-scope",
    "market-out-of-scope", "same-club-on-both-sides",
  ]);
});

test("legacy posted market text is not substituted with a selection and linked samples are reproducible", () => {
  const rows = Array.from({ length: 40 }, (_, id) => ({ ...row, id: id + 1 }));
  const result = auditTips(map(), [...rows, {
    ...row, id: 999, player: "Over 1.5 Tackles", selection: "Bobcek",
  }], "stable-seed");
  assert.equal(result.sample.length, 20);
  assert.deepEqual(result.sample, auditTips(map(), rows, "stable-seed").sample);
  assert.equal(result.unmatched[0].id, 999);
  assert.equal(result.sample[0].full_name, "Tomáš Bobček");
});
