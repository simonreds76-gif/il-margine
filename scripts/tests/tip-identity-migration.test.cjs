const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const root = path.resolve(__dirname, "../..");
const migration = fs.readFileSync(path.join(root, "db/migrations/20261211_football_tip_identities.sql"), "utf8");
const workflow = fs.readFileSync(path.join(root, ".github/workflows/supabase-schema-maintenance.yml"), "utf8");
const reviewed = require("../../src/data/reviewed-tip-identity-links.json");

test("the reviewed preview uses the same 51 evidence-bound rows as the migration", () => {
  assert.equal(new Set(reviewed.map(record => record.id)).size, 51);
  const fields = ["category", "event", "match_date", "player", "player_identity_id",
    "home_club_identity_id", "away_club_identity_id", "identity_rule"];
  const sqlValue = value => "'" + value.replaceAll("'", "''") + "'";
  const sqlRows = migration.replaceAll("\r\n", "\n").split("INSERT INTO reviewed_tip_identities VALUES\n")[1].split(";")[0].trim();
  assert.equal(sqlRows, reviewed.map(record => "(" + [record.id,
    ...fields.map(key => sqlValue(record[key]))].join(", ") + ")").join(",\n  "));
  assert.match(migration, /bet\.market = 'props'/);
  assert.match(migration, /bet\.player_identity_id IS NULL/);
  assert.match(migration, /backfill stopped/);
  assert.match(workflow, /football-tip-identities\)[\s\S]*?--single-transaction/);
});
