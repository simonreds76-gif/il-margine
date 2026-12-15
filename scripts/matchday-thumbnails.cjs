#!/usr/bin/env node
const fs = require("node:fs");
const path = require("node:path");
const { execFileSync } = require("node:child_process");

const london = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/London", dateStyle: "short" });
const onDay = (value, day) => Number.isFinite(Date.parse(value)) && london.format(new Date(value)) === day;
const COACH_DAYS = 7;
// Coaches are known days ahead, so check the coming week and flag gaps before match day.
const inCoachWindow = (value, day) => {
  if (!Number.isFinite(Date.parse(value))) return false;
  const local = london.format(new Date(value));
  const end = new Date(Date.parse(day + "T12:00:00Z") + (COACH_DAYS - 1) * 86400000).toISOString().slice(0, 10);
  return local >= day && local <= end;
};
const folded = value => value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

function auditThumbnails(cards, matches, day, playerPortrait, coachPhoto) {
  const people = new Map();
  function add(kind, club, name, photo) {
    const key = [kind, folded(club), folded(name)].join("/");
    const old = people.get(key);
    people.set(key, { kind, club, name, photo: old?.photo || photo });
  }
  for (const card of cards.filter(card => inCoachWindow(card.kickoff, day))) {
    for (const club of [card.home, card.away]) {
      if (!club.manager?.name) continue;
      const person = { name: club.manager.name, club: club.name };
      add("coach", person.club, person.name, coachPhoto(person, club.manager.portrait));
    }
  }
  for (const match of matches.filter(match => onDay(match.kickoffUtc, day))) {
    for (const club of match.teams) {
      // The bench is displayed as text. Only the player cards have a portrait slot.
      for (const player of club.players) {
        add("player", club.name, player.name, playerPortrait(player, club, match));
      }
    }
  }
  const rows = [...people.values()];
  return {
    day, coaches: rows.filter(row => row.kind === "coach").length,
    players: rows.filter(row => row.kind === "player").length,
    missing: rows.filter(row => !row.photo).map(({ kind, club, name }) => ({ kind, club, name }))
      .sort((a, b) => a.kind.localeCompare(b.kind) || a.club.localeCompare(b.club) || a.name.localeCompare(b.name)),
  };
}

function main([file, output, day = london.format(new Date())]) {
  if (!file || !output) throw new Error("Usage: node scripts/matchday-thumbnails.cjs <lab-board.json> <output.json> [London date]");
  const ts = require("typescript");
  require.extensions[".ts"] = (mod, filename) => {
    const source = fs.readFileSync(filename, "utf8").replace(/^import "server-only";$/m, "");
    mod._compile(ts.transpileModule(source, {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true },
    }).outputText, filename);
  };
  const root = path.resolve(__dirname, "..");
  process.chdir(root);
  const { labPlayerPortrait } = require("../src/lib/lab-player-portrait.ts");
  const { applyReviewedFixtureCoaches } = require("../src/components/football-atlas/fixtures/reviewed-coaches.ts");
  const { managerPhoto } = require("../src/lib/manager-photo.ts");
  const approvedLocal = new Set(execFileSync("git", ["ls-tree", "-r", "--name-only", "HEAD", "public/players/football", "public/manager-atlas/portraits"], { encoding: "utf8", maxBuffer: 4 * 1024 * 1024 }).split(/\r?\n/));
  const local = url => url && (approvedLocal.has("public" + url) || fs.existsSync("public" + url)) ? url : null;
  const board = applyReviewedFixtureCoaches(require("../src/data/atlas-fixtures.json"));
  const lab = JSON.parse(fs.readFileSync(file, "utf8"));
  if (!Array.isArray(lab.fixtures) || !Array.isArray(board.fixtures)) throw new Error("Invalid Matchday board");
  const result = auditThumbnails(board.fixtures, lab.fixtures, day,
    (p, club, match) => {
      const url = labPlayerPortrait(p.name, club.name, match.kickoffUtc, match.league, p.photoUrl);
      return url?.startsWith("/api/img/") ? url : local(url);
    },
    (_person, url) => local(managerPhoto(url)));
  fs.writeFileSync(output, JSON.stringify(result, null, 2) + "\n");
  console.log(`Checked ${result.coaches} coaches and ${result.players} players, ${result.missing.length} without approved portraits`);
}

module.exports = { auditThumbnails };
if (require.main === module) main(process.argv.slice(2));
