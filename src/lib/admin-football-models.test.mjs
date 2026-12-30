import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { footballPaperModels, lineRoleSplit, withoutRetired } from "./admin-football-models.ts";
import { monitorFamilies } from "./monitor-families.ts";
import { monitorModels } from "./admin-monitor-display.ts";

const catalog = JSON.parse(readFileSync(new URL("../../config/admin-monitor-catalog.json", import.meta.url), "utf8"));
const row = (id, group = "Football research") => ({ id, name: id, group });

test("the admin page lists the three Fable paper models with their own records", () => {
  assert.deepEqual(footballPaperModels.map(m => [m.id, m.name, m.status, m.ledger]), [
    ["team_shots_fable", "Shots Fable 5.2", "data/football-form/shots-fable-status.json", "data/football-form/shots-fable-shadow.csv"],
    ["corners_fable", "Corners Fable 5.2", "data/football-form/corners-fable-status.json", "data/football-form/corners-fable-shadow.csv"],
    ["gk_fable", "GK Saves Fable 5.2", "data/goalkeeper-saves/gk-saves-fable-status.json", "data/goalkeeper-saves/gk-saves-fable-shadow.csv"],
  ]);
});

test("GK Saves Fable sits beside GK Saves v1 under Goalkeeper saves", () => {
  const families = monitorFamilies([row("gk"), row("gk_fable"), row("team_shots_fable")]);
  const ids = Object.fromEntries(families.map(f => [f.id, f.rows.map(r => r.id)]));
  assert.deepEqual(ids.keepers, ["gk", "gk_fable"]);
  assert.deepEqual(ids.shots, ["team_shots_fable"]);
});

test("the older tennis models stopped on 30 Dec 2026 are off the page; the silent baseline and running studies stay", () => {
  const stopped = ["volume_200", "challenger", "spread_v1", "provisional_hard", "provisional_expansion", "grass_bo3", "clay_bo3", "tennis_hardcourt_scout", "scout-baseline", "scout-fable",
    "tennis_indoor_paper", "tennis_indoor_expansion", "most-df", "ace-compass-candidate", "ace-compass-dispersion-all-control", "first-return", "tennis_astrissimo",
    "slam-bo5", "props", "aces-v3", "aces-v4", "venue-aces", "most-aces-single-count", "most-aces-reference-direct-fixed", "most-aces-v3_aces_gaussian_copula_nb2_evidence_tiers_v3", "atp-opponent-return-after",
    "astra", "trend-aces-candidate", "trend-double_faults-control", "challenger-qual-outdoor-issued", "df-surface-weighted"];
  const kept = ["strict", "category-calibration", "masters-handicap-current"];
  assert.deepEqual(withoutRetired([...stopped, ...kept].map(id => row(id))).map(r => r.id), kept);
  const shape = monitorFamilies(kept.map(id => row(id, "Tennis match markets"))).find(f => f.id === "shape");
  assert.deepEqual(shape.rows.map(r => r.id), ["masters-handicap-current"]);
});

test("the signals desk opens the GK Saves Fable record from the goalkeeper files", () => {
  const model = monitorModels.find(m => m.id === "saves-fable");
  assert.equal(model.name, "GK Saves Fable 5.2");
  assert.deepEqual(model.views.map(v => v[0]), ["gk-fable-record", "gk-fable-candidates"]);
  assert.deepEqual(model.views.map(([view]) => catalog.find(v => v.id === view)?.file),
    ["data/goalkeeper-saves/gk-saves-fable-shadow.csv", "data/goalkeeper-saves/gk-saves-fable-candidates.csv"]);
  assert.equal(monitorModels.find(m => m.id === "saves").views[0][0], "gk-record");   // GK Saves v1 keeps its own record
});

test("a card can show the record on main lines and on other lines", () => {
  const role = (signals, settled, pnl_units, roi) => ({ signals, settled, pnl_units, roi });
  assert.deepEqual(lineRoleSplit({ line_roles: { main: role(5, 4, 1.2, 0.3), other: role(2, 1, -1, -1) } }),
    ["Main line: 5 selections, 4 settled, +1.20u, ROI +30.0%", "Other lines: 2 selections, 1 settled, -1.00u, ROI -100.0%"]);
  assert.deepEqual(lineRoleSplit({ line_roles: { main: role(1, 0, 0, null), other: role(0, 0, 0, null) } }),
    ["Main line: 1 selection, 0 settled", "Other lines: 0 selections, 0 settled"]);
});

test("no split is shown without one in the report or before any selection", () => {
  assert.equal(lineRoleSplit({ signals: 3, settled: 1 }), null);                    // goalkeeper saves: overs only, no main line
  assert.equal(lineRoleSplit({ line_roles: { main: { signals: 0 }, other: { signals: 0 } } }), null);
  assert.equal(lineRoleSplit(null), null);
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
