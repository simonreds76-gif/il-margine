import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { footballPaperModels, withoutRetired } from "./admin-football-models.ts";
import { monitorFamilies } from "./monitor-families.ts";
import { monitorModels } from "./admin-monitor-display.ts";

const catalog = JSON.parse(readFileSync(new URL("../../config/admin-monitor-catalog.json", import.meta.url), "utf8"));
const row = (id, group = "Football research") => ({ id, name: id, group });

test("the admin page lists the two Fable paper models with their own records", () => {
  assert.deepEqual(footballPaperModels.map(m => [m.id, m.name, m.status, m.ledger]), [
    ["team_shots_fable", "Shots Fable 5.2", "data/football-form/shots-fable-status.json", "data/football-form/shots-fable-shadow.csv"],
    ["corners_fable", "Corners Fable 5.2", "data/football-form/corners-fable-status.json", "data/football-form/corners-fable-shadow.csv"],
  ]);
});

test("replaced football models come off the admin page", () => {
  const kept = withoutRetired([row("gk"), row("team_shots_v4"), row("corners_v3"), row("team_shots_opponent"), row("team_shots_fable"), row("strict", "Tennis")]);
  assert.deepEqual(kept.map(r => r.id), ["gk", "team_shots_fable", "strict"]);
});

test("the Fable models sit under Team shots and Corners; sections for replaced models are gone", () => {
  const families = monitorFamilies([row("gk"), row("team_shots_fable"), row("corners_fable")]);
  const ids = Object.fromEntries(families.map(f => [f.id, f.rows.map(r => r.id)]));
  assert.deepEqual(ids.shots, ["team_shots_fable"]);
  assert.deepEqual(ids.corners, ["corners_fable"]);
  assert.equal("goals" in ids, false);
  assert.equal("shots" in Object.fromEntries(monitorFamilies([row("gk")]).map(f => [f.id, 1])), false);
});

test("the signals desk opens the Fable records and no longer offers replaced models", () => {
  const byId = Object.fromEntries(monitorModels.map(m => [m.id, m]));
  assert.equal(byId.shots.name, "Shots Fable 5.2");
  assert.deepEqual(byId.shots.views.map(v => v[0]), ["shots-fable-shadow.csv", "shots-fable-candidates.csv"]);
  assert.equal(byId.corners.name, "Corners Fable 5.2");
  assert.deepEqual(byId.corners.views.map(v => v[0]), ["corners-fable-shadow.csv", "corners-fable-candidates.csv"]);
  for (const gone of ["opponent", "calibration", "goalscorer"]) assert.equal(gone in byId, false, gone);
  for (const [view] of [...byId.shots.views, ...byId.corners.views]) {
    const entry = catalog.find(v => v.id === view);
    assert.ok(entry, view);
    assert.equal(entry.file, `data/football-form/${view}`);
  }
});
