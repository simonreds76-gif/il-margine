const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const ts = require("typescript");

const root = path.resolve(__dirname, "../..");
const load = Module._load;
Module._load = function (id, parent, isMain) {
  if (id === "server-only") return {};
  if (id.startsWith("@/")) id = path.join(root, "src", id.slice(2));
  return load.call(this, id, parent, isMain);
};
require.extensions[".ts"] = (m, filename) => {
  m._compile(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText, filename);
};
const { IdentityMap } = require("../../src/lib/identity-map.ts");
const { adminFootballIdentity } = require("../../src/lib/admin-football-identity.ts");
const arsenal = "IMC-00001";
const chelsea = "IMC-00002";
const pack = new IdentityMap({
  version: 1,
  leagues: {},
  clubs: {
    [arsenal]: { name: "Arsenal", status: "confirmed", image: { saved: true, version: "123456789abc" } },
    [chelsea]: { name: "Chelsea", status: "confirmed" },
  },
  players: {
    "IMP-000001": {
      name: "Bukayo Saka", status: "confirmed",
      spellings: [{ text: "B Saka", status: "probable" }],
      clubs: [{ club: arsenal, from: "2026-01-01", to: null, status: "confirmed" }],
    },
  },
});
const fixture = { clubs: ["Arsenal", "Chelsea"], date: "2026-12-10" };

test("a dated confirmed player supplies their own club badge", () => {
  const hit = adminFootballIdentity({ ...fixture, player: "Bukayo Saka" }, pack);
  assert.equal(hit.review, false);
  assert.match(hit.badge, /\/api\/img\/club\/IMC-00001\//);
});

test("probable, ambiguous, wrong-side and unavailable identities remain in review", () => {
  for (const query of [
    { ...fixture, player: "B Saka" },
    { ...fixture, player: "Bukayo Saka", clubs: ["Chelsea"] },
    { ...fixture, player: "Missing player" },
  ]) assert.equal(adminFootballIdentity(query, pack).review, true);
  assert.deepEqual(adminFootballIdentity({ ...fixture, player: "Bukayo Saka" }, null), {
    badge: "/images/placeholder-shield.svg",
    review: true,
  });
});
