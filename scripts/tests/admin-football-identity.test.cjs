const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const ts = require("typescript");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");

const root = path.resolve(__dirname, "../..");
const load = Module._load;
Module._load = function (id, parent, isMain) {
  if (id === "server-only") return {};
  if (id.startsWith("@/")) id = path.join(root, "src", id.slice(2));
  return load.call(this, id, parent, isMain);
};
require.extensions[".ts"] = require.extensions[".tsx"] = (m, filename) => {
  m._compile(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText, filename);
};
const { IdentityMap } = require("../../src/lib/identity-map.ts");
const { adminFootballIdentity, adminFootballSignalIdentities } = require("../../src/lib/admin-football-identity.ts");
const Badge = require("../../src/components/model-monitor/AdminFootballBadge.tsx").default;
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

test("probable, wrong-side and unavailable identities remain in review", () => {
  for (const query of [
    { ...fixture, player: "B Saka" },
    { ...fixture, player: "Bukayo Saka", clubs: ["Chelsea"] },
    { ...fixture, player: "Bukayo Saka", club: "Chelsea" },
    { ...fixture, player: "Missing player" },
  ]) assert.equal(adminFootballIdentity(query, pack).review, true);
  assert.deepEqual(adminFootballIdentity({ ...fixture, player: "Bukayo Saka" }, null), {
    badge: "/images/placeholder-shield.svg",
    review: true,
  });
});

test("multiple plausible fixture players share no confirmed badge", () => {
  const duplicate = new IdentityMap({
    version: 1,
    leagues: {},
    clubs: {
      [arsenal]: { name: "Arsenal", status: "confirmed" },
      [chelsea]: { name: "Chelsea", status: "confirmed" },
    },
    players: Object.fromEntries([arsenal, chelsea].map((club, i) => [`IMP-00000${i + 1}`, {
      name: "Same Name", status: "confirmed",
      clubs: [{ club, from: "2026-01-01", to: null, status: "confirmed" }],
    }])),
  });
  assert.equal(adminFootballIdentity({ ...fixture, player: "Same Name" }, duplicate).review, true);
});

test("football decorations preserve positional correspondence and render only supplied review tags", (t) => {
  const cwd = process.cwd();
  process.chdir(__dirname); // No identity pack in this fixture directory.
  t.after(() => process.chdir(cwd));
  const raw = "team,player,date\nArsenal,A Player,\n,,2026-12-10\nChelsea,B Player,\n";
  assert.equal(adminFootballSignalIdentities("data/tennis-props/test.csv", raw), undefined);
  const rows = adminFootballSignalIdentities("data/football-form/test.csv", raw);
  assert.equal(rows.length, 3);
  assert.equal(rows[1], null);
  assert.match(renderToStaticMarkup(React.createElement(Badge, { identity: rows[0] })), /placeholder-shield\.svg.*Review/s);
  const confirmed = adminFootballIdentity({ ...fixture, player: "Bukayo Saka" }, pack);
  assert.doesNotMatch(renderToStaticMarkup(React.createElement(Badge, { identity: confirmed })), /Review/);
});

test("the Models overview renders badges beside players when its Skyline board has fixtures", async (t) => {
  const original = Module._load;
  t.mock.method(Module, "_load", function (id, parent, isMain) {
    if (id === "@/lib/goalscorer-monitor-snapshot") return {
      readSkylineMonitorReport: async () => ({
        stats: {}, ledger: [],
        board: [{ key: "fixture-player", player: "Bukayo Saka", match: "Arsenal vs Chelsea", kickoff: "2026-12-10T19:30:00Z" }],
      }),
    };
    if (id === "./ModelProfitChart") return { default: () => null };
    return original.call(this, id, parent, isMain);
  });
  const Overview = require("../../src/components/model-monitor/SkylineModelCards.tsx").default;
  const html = renderToStaticMarkup(await Overview());
  assert.match(html, /placeholder-shield\.svg.*Review.*Bukayo Saka/s);
});
