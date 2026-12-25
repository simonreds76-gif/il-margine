const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const Module = require("node:module");
const ts = require("typescript");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const root = path.resolve(__dirname, "../..");
const silhouette = "/images/placeholder-player.svg";
const shield = "/images/placeholder-shield.svg";
const imageMap = "./data/identity/map.json.gz";
const readers = [
  "/admin/models", "/admin/player-props",
  "/api/admin/model-signals",
  "/api/admin/bets",
  "/",
  "/player-props",
  "/tips/*",
  "/betting-tips/*",
  "/api/public-record",
  "/api/tip-portrait/*",
  "/api/img/*/*/*",
  "/football-atlas/clubs/*",
  "/fair-odds-lab",
  "/fair-odds-lab/match/*",
  "/model-monitor/corners",
  "/model-monitor/gk-saves",
  "/model-monitor/team-shots",
  "/model-monitor/goalscorer",
  "/model-monitor/goalscorer/lineups",
];

test("the production tracing configuration includes the identity pack only for its readers", async () => {
  const filename = path.join(root, "next.config.ts");
  const src = fs
    .readFileSync(filename, "utf8")
    .replace(
      '"./scripts/identity-trace-config.mjs"',
      JSON.stringify(pathToFileURL(path.join(root, "scripts", "identity-trace-config.mjs")).href),
    )
    .replaceAll(
      "import.meta.url",
      JSON.stringify(pathToFileURL(filename).href),
    );
  const js = ts.transpileModule(src, {
    compilerOptions: {
      module: ts.ModuleKind.ESNext,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText;
  const { default: config } = await import(
    "data:text/javascript;base64," + Buffer.from(js).toString("base64")
  );
  const routes = Object.entries(config.outputFileTracingIncludes)
    .filter(([, files]) => files.includes(imageMap))
    .map(([route]) => route);
  assert.deepEqual(routes.sort(), readers.sort());
});

test("export off renders local player and badge placeholders and serves valid image requests without private I/O", async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "identity-export-off-"));

  const fallbackLoad = Module._load;
  t.mock.method(Module, "_load", function (id, parent, isMain) {
    if (id === "server-only") return {};
    if (id === "next/cache") return { unstable_cache: (fn) => fn };
    if (id.startsWith("@/")) id = path.join(root, "src", id.slice(2));
    return fallbackLoad.call(this, id, parent, isMain);
  });
  const compile = (m, p) =>
    m._compile(
      ts.transpileModule(fs.readFileSync(p, "utf8"), {
        compilerOptions: {
          target: ts.ScriptTarget.ES2022,
          module: ts.ModuleKind.CommonJS,
          jsx: ts.JsxEmit.ReactJSX,
          esModuleInterop: true,
        },
      }).outputText,
      p,
    );
  require.extensions[".ts"] = require.extensions[".tsx"] = compile;
  const {
    footballArtwork,
  } = require("../../src/lib/football-identity-artwork.ts");
  const { getTipArtwork } = require("../../src/lib/tip-artwork.ts");
  const { labCrest } = require("../../src/lib/lab-crest.ts");
  const {
    TeamLabel,
    LeagueLabel,
  } = require("../../src/app/model-monitor/shared.tsx");
  const { GET } = require("../../src/app/api/img/[kind]/[id]/[size]/route.ts");
  const original = process.cwd();
  process.chdir(dir);
  t.after(() => {
    process.chdir(original);
    fs.rmdirSync(dir);
  });
  assert.equal(fs.existsSync("data/identity/map.json.gz"), false);
  const fetch = t.mock.method(globalThis, "fetch", () => {
    throw Error("Unexpected network request");
  });
  const pick = {
    market: "props",
    category: "epl",
    event: "Arsenal vs Chelsea",
    match_date: "2026-12-10",
    player: "Bukayo Saka",
  };
  assert.equal(getTipArtwork(pick)[0].src, silhouette);
  assert.ok(
    getTipArtwork({ ...pick, player: null }).every((row) => row.src === shield),
  );
  assert.equal(
    labCrest("epl", ["Arsenal"], "/team-logos/epl/arsenal.png"),
    shield,
  );
  assert.equal(
    footballArtwork({
      kind: "player",
      name: pick.player,
      league: "epl",
      date: pick.match_date,
      clubs: ["Arsenal"],
      size: 96,
    }),
    silhouette,
  );
  for (const [component, props] of [
    [TeamLabel, { league: "epl", team: "Arsenal" }],
    [LeagueLabel, { league: "epl" }],
  ]) {
    assert.match(
      renderToStaticMarkup(React.createElement(component, props)),
      /placeholder-shield\.svg/,
    );
  }
  for (const [kind, id, size] of [
    ["player", "IMP-000001", "96"],
    ["club", "IMC-00001", "128"],
    ["league", "IML-0001", "64"],
  ]) {
    const res = await GET(
      new Request(
        "https://example.test/api/img/" + kind + "/" + id + "/" + size + "?v=1",
      ),
      { params: Promise.resolve({ kind, id, size }) },
    );
    assert.equal(res.status, 200);
    assert.equal(res.headers.get("content-type"), "image/svg+xml");
    assert.match(res.headers.get("cache-control"), /max-age=0|no-store/);
    assert.match(await res.text(), kind === "player" ? /data-shirt=/ : /<path\b/);
  }
  const bad = await GET(new Request("https://example.test"), {
    params: Promise.resolve({ kind: "player", id: "junk", size: "96" }),
  });
  assert.equal(bad.status, 404);
  assert.equal(fetch.mock.callCount(), 0);
});
