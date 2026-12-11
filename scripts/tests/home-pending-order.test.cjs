// Homepage "today's tips" must list the earliest match date first (11 Dec 2026).
// The page's first render came from src/lib/public-record.ts, but the browser
// refresh used a second copy in the API route that sorted newest-posted first,
// so tomorrow's tips pushed tonight's Udinese v Frosinone pick to the bottom.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "../..");
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");

test("the API route uses the shared homepage query, not its own copy", () => {
  const route = read("src/app/api/public-record/route.ts");
  assert.doesNotMatch(route, /async function fetchHomePayload\s*\(/);
  assert.match(route, /import\s*\{[^}]*\bfetchHomePayload\b[^}]*\}\s*from\s*"@\/lib\/public-record"/);
});

test("the shared query puts the earliest match date first, from today onwards", () => {
  const lib = read("src/lib/public-record.ts");
  const body = lib.slice(lib.indexOf("export async function fetchHomePayload"));
  const pending = body.slice(body.indexOf('.eq("status", "pending")'), body.indexOf(".limit(20)"));
  assert.match(pending, /match_date\.gte\.\$\{today\}/);
  const dateFirst = pending.indexOf('.order("match_date", { ascending: true');
  const posted = pending.indexOf('.order("posted_at"');
  assert.ok(dateFirst >= 0 && posted > dateFirst, "match date must sort before posting time");
});
