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

const leagueScope = {
  pl: ["Premier League", "England"],
  seriea: ["Serie A", "Italy"],
  laliga: ["La Liga", "Spain"],
  bundesliga: ["Bundesliga", "Germany"],
  ligue1: ["Ligue 1", "France"],
};
const outcomes = () => ({ linked: 0, ambiguous: 0, unmatched: 0, skipped: 0 });
const sha256 = value => createHash("sha256").update(value).digest("hex");

function classifyTip(lookup, tip, league) {
  const skip = reason => ({ outcome: "skipped", reason });
  if (tip.market !== "props") return skip("market-out-of-scope");
  if (league === "worldcup") return skip("national-team-scope");
  if (!Object.hasOwn(leagueScope, league)) return skip("league-out-of-scope");

  const date = tip.match_date ?? "";
  const parsed = new Date(date + "T00:00:00Z");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(parsed.getTime()) ||
      parsed.toISOString().slice(0, 10) !== date) return skip("invalid-match-date");
  const sides = (tip.event ?? "").split(/\s+(?:vs?\.?|versus)\s+|\s+[–—-]\s+/i).map(name => name.trim());
  if (sides.length !== 2 || !sides.every(Boolean)) return skip("fixture-sides-unparseable");

  const [leagueName, country] = leagueScope[league];
  const leagueId = lookup.lookupPublic({ kind: "leagues", name: leagueName, country })?.id;
  if (!leagueId) return skip("league-unresolved");
  const [home, away] = sides.map(name => lookup.lookupPublic({
    kind: "clubs", name, country, league: leagueId,
  })?.id);
  if (!home || !away) return skip(!home && !away ? "both-clubs-unresolved" : !home ? "home-club-unresolved" : "away-club-unresolved");
  if (home === away) return skip("same-club-on-both-sides");
  if (!tip.player?.trim()) return { outcome: "unmatched", reason: "missing-posted-player" };

  const candidates = lookup.fixturePlayerArtworkMatches(tip.player, date, [home, away])
    .map(hit => ({
      ...hit,
      club: hit.clubs.map(id => lookup.displayName("clubs", id) ?? id).join(" / "),
    })).sort((a, b) => a.id.localeCompare(b.id));
  if (!candidates.length) return { outcome: "unmatched", reason: "no-dated-player-candidate" };
  if (candidates.length > 1) return {
    outcome: "ambiguous", reason: "multiple-dated-player-candidates",
    candidates: candidates.map(({ id, name, club, clubs }) => ({ id, name, club, club_ids: clubs })),
  };

  const [player] = candidates;
  return {
    outcome: "linked",
    player_identity_id: player.id,
    home_club_identity_id: home,
    away_club_identity_id: away,
    identity_rule: player.exact ? "fixture-exact-name-or-spelling" : "fixture-name-suffix",
    full_name: player.name,
    club: player.club,
  };
}

function auditTips(lookup, tips, seed) {
  const result = { totals: outcomes(), byLeague: {}, reasons: {}, linked: [], ambiguous: [], unmatched: [], skipped: [] };
  for (const tip of tips) {
    const league = normalizeBetCategory(tip.category);
    const { outcome, ...detail } = classifyTip(lookup, tip, league);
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
  if (args.length !== 3) throw new Error("Usage: node scripts/tip-identity-dry-run.cjs <map.json.gz> <tips.json> <output-directory>");
  const [mapFile, tipsFile, output] = args;
  const started = performance.now();
  const tipBytes = fs.readFileSync(tipsFile);
  const mapSha256 = sha256(fs.readFileSync(mapFile));
  const tipsSha256 = sha256(tipBytes);
  const seed = sha256(mapSha256 + tipsSha256);
  const tips = JSON.parse(tipBytes);
  if (!Array.isArray(tips) || !tips.length || new Set(tips.map(tip => tip.id)).size !== tips.length) {
    throw new Error("Expected a non-empty export with one row per tip");
  }
  const result = auditTips(IdentityMap.load(mapFile), tips, seed);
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
  const report = { mode: "dry-run", inputRows: tips.length,
    pending: tips.filter(row => row.status === "pending").length, mapSha256, tipsSha256, seed,
    totals: result.totals, byLeague: result.byLeague, reasons: result.reasons,
    elapsedMs: Math.round(performance.now() - started) };
  fs.writeFileSync(path.join(output, "report.json"), JSON.stringify(report, null, 2) + "\n");
  console.log(JSON.stringify(report, null, 2));
}

if (require.main === module) main(process.argv.slice(2));
module.exports = { IdentityMap, auditTips, asCsv };
