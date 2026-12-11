const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const root = path.resolve(__dirname, "../..");
const migration = fs.readFileSync(path.join(root, "db/migrations/20261211_football_tip_identities.sql"), "utf8");
const workflow = fs.readFileSync(path.join(root, ".github/workflows/supabase-schema-maintenance.yml"), "utf8");
const reviewed = require("../../src/data/reviewed-tip-identity-links.json");

const fields = ["category", "event", "match_date", "player", "player_identity_id",
  "home_club_identity_id", "away_club_identity_id", "identity_rule"];
const expandedIds = [1388, 1419, 1420, 1436, 1444, 1445];
const sqlValue = value => "'" + value.replaceAll("'", "''") + "'";

function assertEvidenceRows(sql, expected) {
  const rows = sql.replaceAll("\r\n", "\n").split("INSERT INTO reviewed_tip_identities VALUES\n")[1].split(";")[0].trim();
  assert.equal(rows, expected.map(record => "(" + [record.id,
    ...fields.map(key => sqlValue(record[key]))].join(", ") + ")").join(",\n  "));
  assert.match(sql, /bet\.market = 'props'/);
  assert.match(sql, /\(bet\.category, bet\.event, bet\.match_date, bet\.player\)/);
  for (const identity of ["player_identity_id", "home_club_identity_id", "away_club_identity_id",
    "identity_linked_at", "identity_rule"]) assert.ok(sql.includes("bet." + identity + " IS NULL"));
  assert.match(sql, /backfill stopped/);
}

test("the preview agrees with the original 51 evidence-bound rows", () => {
  assert.equal(new Set(reviewed.map(record => record.id)).size, reviewed.length);
  const original = reviewed.filter(record => !expandedIds.includes(record.id));
  assert.equal(original.length, 51);
  assertEvidenceRows(migration, original);
  assert.match(workflow, /football-tip-identities\)[\s\S]*?--single-transaction/);
});

test("only the six new reviewed tips are eligible for the expansion backfill and preview", () => {
  const expanded = fs.readFileSync(path.join(root, "db/migrations/20261211_football_tip_identity_expanded.sql"), "utf8");
  const added = reviewed.filter(record => expandedIds.includes(record.id));
  assert.deepEqual(added.map(record => record.id), expandedIds);
  assert.ok(added.every(record => record.match_date >= "2026-11-21"));
  assertEvidenceRows(expanded, added);
  assert.match(expanded, /count\(\*\) FROM reviewed_tip_identities\) <> 6/);
  assert.doesNotMatch(expanded, /ALTER TABLE/);
  assert.match(workflow, /football-tip-identity-expanded\)[\s\S]*?20261211_football_tip_identity_expanded\.sql[\s\S]*?--single-transaction/);
});
