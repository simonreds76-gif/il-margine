import assert from "node:assert/strict";
import test from "node:test";
import { deskTournament, tournamentLeague, tournamentHost, tournamentKey } from "./tournament-labels.ts";
import { publicFixture } from "./public-view.ts";
import { countryForTournament } from "../../lib/tennis-tournament-country.mjs";

const observed = "2026-12-13T15:22:14.518331+00:00";
const start = "2026-12-13T18:30:00Z";
const row = {home: "A", away: "B", tour: "Challenger", league: "ATP Challenger", start};
const saved = { observed, labels: { "100": { fixture: "f-1", start, league: "ATP Challenger La Paz", city: "La Paz" } } };

test("a presentation label and host flow through without changing the raw league or start", () => {
  const display = deskTournament(saved, observed, "100", "f-1", start);
  const decorated = {...row, ...display};
  const publicRow = publicFixture(decorated);
  assert.equal(publicRow.league, "ATP Challenger");
  assert.equal(publicRow.start, start);
  assert.equal(tournamentLeague(publicRow), "ATP Challenger La Paz");
  assert.equal(tournamentHost(publicRow), "La Paz");
  assert.equal(countryForTournament(tournamentHost(publicRow), row.tour, start.slice(0,10))?.code, "bo");
  assert.match(tournamentKey(publicRow), /La Paz/);
});

test("no label is used for stale scans, wrong identities, or revised starts", () => {
  assert.deepEqual(deskTournament(saved, "2026-12-13T16:07:13Z", "100", "f-1", start), {});
  assert.deepEqual(deskTournament(saved, "2026-12-13T15:07:13Z", "100", "f-1", start), {});
  assert.deepEqual(deskTournament(saved, observed, "100", "f-2", start), {});
  assert.deepEqual(deskTournament(saved, observed, "100", "f-1", "2026-12-13T19:00:00Z"), {});
  assert.deepEqual(deskTournament(null, observed, "100", "f-1", start), {});
  assert.equal(tournamentLeague(row), "ATP Challenger");
});


test("bad saved labels fall back and verified tournament flags stay edition-scoped", () => {
  const corrupt = { observed, labels: { "100": { fixture: "f-1", start, league: 42 } } };
  assert.deepEqual(deskTournament(corrupt, observed, "100", "f-1", start), {});
  assert.equal(countryForTournament("Next Gen Finals", "ATP", "2026-12-13")?.code, "it");
  assert.equal(countryForTournament("Next Gen Finals", "ATP", "2026-12-14"), null);
});

test("UK playing dates keep late-summer listings in the correct edition", async () => {
  const { tournamentDay } = await import("./tournament-labels.ts");
  assert.equal(tournamentDay("2026-06-13T23:30:00Z"), "2026-06-14");
  assert.equal(tournamentDay("2026-12-13T23:30:00Z"), "2026-12-13");
  assert.equal(countryForTournament("Guanzate", "Challenger", "2026-12-13")?.code, "it");
  assert.equal(countryForTournament("Blumenau", "Challenger", "2026-12-14")?.code, "br");
  assert.equal(countryForTournament("Blumenau", "Challenger", "2026-12-21"), null);
});

test("a saved city label omits the edition and keeps the verified flag", () => {
  for (const [league, city, code] of [
    ["ATP Challenger La Paz 2", "La Paz", "bo"],
    ["ATP Challenger Nonthaburi 4", "Nonthaburi", "th"],
  ]) {
    const packet = { observed, labels: { "100": { fixture: "f-1", start, league, city: league.slice("ATP Challenger ".length) } } };
    const decorated = {...row, ...deskTournament(packet, observed, "100", "f-1", start)};
    assert.equal(decorated.league, "ATP Challenger");
    assert.equal(tournamentLeague(decorated), "ATP Challenger " + city);
    assert.equal(tournamentHost(decorated), city);
    assert.equal(countryForTournament(tournamentHost(decorated), row.tour, "2026-12-13")?.code, code);
  }
});

test("labels from the scan before still apply while the new scan's labels are being written", () => {
  assert.equal(deskTournament(saved, "2026-12-13T15:37:13Z", "100", "f-1", start).tournamentCity, "La Paz");
  assert.deepEqual(deskTournament(saved, "2026-12-13T15:37:13Z", "100", "f-2", start), {});
});
