#!/usr/bin/env node
// Dry-run only. Read a saved tip export and a pinned public identity map.
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const ts = require("typescript");

require.extensions[".ts"] = (mod, filename) => {
  const source = fs.readFileSync(filename, "utf8");
  const options = {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true },
  };
  mod._compile(ts.transpileModule(source, options).outputText, filename);
};
const { IdentityMap } = require("../src/lib/identity-map.ts");
const { normalizeBetCategory } = require("../src/lib/bet-category.ts");

const { classifyTipIdentity } = require("../src/lib/tip-identity-match.ts");
const outcomes = () => ({ linked: 0, ambiguous: 0, unmatched: 0, skipped: 0 });
const sha256 = value => createHash("sha256").update(value).digest("hex");

function auditTips(lookup, tips, seed, scope) {
  const result = { totals: outcomes(), byLeague: {}, reasons: {}, linked: [], ambiguous: [], unmatched: [], skipped: [] };
  for (const tip of tips) {
    const league = normalizeBetCategory(tip.category);
    const { outcome, ...detail } = classifyTipIdentity(lookup, tip, scope);
    const record = { id: tip.id, status: tip.status, league, category: tip.category,
      event: tip.event, match_date: tip.match_date, player: tip.player, ...detail };
    result[outcome].push(record);
    result.totals[outcome]++;
    const totals = result.byLeague[league] ??= outcomes();
    totals[outcome]++;
    if (detail.reason) result.reasons[detail.reason] = (result.reasons[detail.reason] ?? 0) + 1;
  }
  result.sample = result.linked.map(row => ({ row, rank: sha256(seed + ":" + row.id) }))
    .sort((a, b) => a.rank.localeCompare(b.rank)).slice(0, 20).map(entry => entry.row);
  return result;
}

function asCsv(rows, fields) {
  const cell = value => {
    let text = value == null ? "" : typeof value === "object" ? JSON.stringify(value) : String(value);
    if (typeof value === "string" && /^[=+@\-\t\r]/.test(text)) text = "'" + text;
    return '"' + text.replaceAll('"', '""') + '"';
  };
  return [fields.join(","), ...rows.map(row => fields.map(field => cell(row[field])).join(","))].join("\n") + "\n";
}

function main(args) {
  const [mapFile, tipsFile, output, scope = "expanded"] = args;
  if (args.length < 3 || args.length > 4 || !["domestic", "champions-league", "expanded"].includes(scope)) {
    throw new Error("Usage: node scripts/tip-identity-dry-run.cjs <map.json.gz> <tips.json> <output-directory> [domestic|champions-league|expanded]");
  }
  const started = performance.now();
  const tipBytes = fs.readFileSync(tipsFile);
  const mapSha256 = sha256(fs.readFileSync(mapFile));
  const tipsSha256 = sha256(tipBytes);
  const seed = sha256(mapSha256 + tipsSha256);
  const tips = JSON.parse(tipBytes);
  if (!Array.isArray(tips) || !tips.length || new Set(tips.map(tip => tip.id)).size !== tips.length) {
    throw new Error("Expected a non-empty export with one row per tip");
  }
  const result = auditTips(IdentityMap.load(mapFile), tips, seed, scope);
  const fields = ["id", "status", "league", "category", "event", "match_date", "player"];
  const linkedFields = [...fields, "player_identity_id", "home_club_identity_id", "away_club_identity_id",
    "identity_rule", "full_name", "club"];
  fs.mkdirSync(output, { recursive: true });
  for (const [filename, rows, columns] of [
    ["linked-proposals.csv", result.linked, linkedFields],
    ["linked-samples.csv", result.sample, linkedFields],
    ["review-ambiguous.csv", result.ambiguous, [...fields, "reason", "candidates"]],
    ["review-unmatched.csv", result.unmatched, [...fields, "reason"]],
    ["review-skipped.csv", result.skipped, [...fields, "reason"]],
  ]) fs.writeFileSync(path.join(output, filename), asCsv(rows, columns), "utf8");
  const report = { mode: "dry-run", scope, inputRows: tips.length,
    pending: tips.filter(row => row.status === "pending").length, mapSha256, tipsSha256, seed,
    totals: result.totals, byLeague: result.byLeague, reasons: result.reasons,
    elapsedMs: Math.round(performance.now() - started) };
  fs.writeFileSync(path.join(output, "report.json"), JSON.stringify(report, null, 2) + "\n");
  console.log(JSON.stringify(report, null, 2));
}

if (require.main === module) main(process.argv.slice(2));
module.exports = { IdentityMap, auditTips, asCsv };
