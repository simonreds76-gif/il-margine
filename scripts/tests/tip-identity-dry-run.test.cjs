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
function map(extra = {}, overrides = {}) {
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
    ...overrides,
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
    { ...row, id: 5, category: "europa" },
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

const secondLeague = "IML-0002";
const outsideLeague = "IML-0003";

test("Champions League resolves exact club names across the covered domestic leagues only", () => {
  const result = auditTips(map(), [
    { ...row, category: "UEFA Champions League", event: "North vs Visiting" },
    { ...row, category: "uefa champions league", event: "North vs Visiting FC" },
    { ...row, category: "Europa League", event: "North vs Visiting" },
  ], "test");
  assert.deepEqual(result.totals, { linked: 1, ambiguous: 0, unmatched: 0, skipped: 2 });
  assert.equal(result.linked[0].away_club_identity_id, visiting);
  assert.equal(result.skipped[0].reason, "away-club-unresolved");
  assert.equal(result.skipped[1].reason, "league-out-of-scope");
});

test("Champions League requires a single exact club across the five leagues", () => {
  const clubs = {
    [north]: club("North"),
    [south]: club("South"),
    [visiting]: club("Visiting", secondLeague),
    "IMC-00004": club("Visiting", outsideLeague),
    "IMC-00005": club("Other", outsideLeague),
  };
  const leagueRows = {
    [league]: { name: "Serie A", country: "Italy", status: "confirmed" },
    [secondLeague]: { name: "La Liga", country: "Spain", status: "confirmed" },
    [outsideLeague]: { name: "Championship", country: "England", status: "confirmed" },
  };
  const at = (event, clubRows) => auditTips(map({}, { leagues: leagueRows, clubs: clubRows }),
    [{ ...row, category: "ucl", event }], "test");

  assert.equal(at("North vs Visiting", clubs).linked[0].away_club_identity_id, visiting);
  assert.equal(at("North vs Other", clubs).skipped[0].reason, "away-club-unresolved");
  assert.equal(at("North vs Visiting", { ...clubs, "IMC-00006": club("Visiting") }).skipped[0].reason,
    "away-club-unresolved");
  assert.equal(at("North vs North", clubs).skipped[0].reason, "same-club-on-both-sides");
});

test("reviewed tip aliases validate the scoped canonical ID and reject conflicting exact names", () => {
  const verona = "IMC-00076";
  const veronaClub = club("Hellas Verona");
  const clubs = { [north]: club("North"), [verona]: veronaClub, [south]: club("South") };
  const at = (category, clubRows, scope) => auditTips(map({}, { clubs: clubRows }),
    [{ ...row, category, event: "North vs Verona" }], "test", scope);

  assert.equal(at("seriea", clubs).linked[0].away_club_identity_id, verona);
  assert.equal(at("ucl", clubs).linked[0].away_club_identity_id, verona);
  assert.equal(at("ucl", clubs, "champions-league").skipped[0].reason, "away-club-unresolved");
  assert.equal(at("seriea", clubs, "domestic").skipped[0].reason, "away-club-unresolved");
  assert.equal(at("laliga", clubs).skipped[0].reason, "both-clubs-unresolved");
  assert.equal(at("ucl", { ...clubs, [south]: club("Verona") }).skipped[0].reason, "away-club-unresolved");
  assert.equal(at("ucl", { ...clubs, [verona]: club("Different name") }).skipped[0].reason, "away-club-unresolved");
  const probable = { ...veronaClub, spellings: [{ text: "Verona", status: "probable" }] };
  assert.equal(at("ucl", { ...clubs, [verona]: probable }).linked[0].away_club_identity_id, verona);
});
