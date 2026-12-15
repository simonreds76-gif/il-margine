const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..", "..");
const page = fs.readFileSync(path.join(root, "src/app/football-atlas/fixtures/page.tsx"), "utf8");
const css = fs.readFileSync(path.join(root, "src/app/football-atlas/fixtures/fixtures.css"), "utf8");

test("Matchday says plainly, above the board, that records are league matches only", () => {
  const note = page.match(/<p className="fm-scope">([\s\S]*?)<\/p>/);
  assert.ok(note, "scope note missing");
  assert.ok(page.indexOf('className="fm-scope"') < page.indexOf("<FixtureHistoryBoard"), "note must sit above the board");
  for (const words of ["League matches only", "no cups, Europe or playoffs", "across all five leagues"]) {
    assert.match(note[1], new RegExp(words, "i"));
  }
});

test("the scope note is not hidden on mobile", () => {
  for (const block of css.matchAll(/([^{}]*)\{[^{}]*display:\s*none[^{}]*\}/g)) {
    assert.doesNotMatch(block[1], /fm-scope/);
  }
  assert.match(css, /\.fm-scope\s*\{/);
});
