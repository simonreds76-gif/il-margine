const { test } = require("node:test"),
  assert = require("node:assert/strict");
const fs = require("node:fs"),
  ts = require("typescript");
require.extensions[".ts"] = (m, p) =>
  m._compile(
    ts.transpileModule(fs.readFileSync(p, "utf8"), {
      compilerOptions: {
        module: ts.ModuleKind.CommonJS,
        target: ts.ScriptTarget.ES2022,
      },
    }).outputText,
    p,
  );
const { sharedSource } = require("../../src/lib/football-image-retry.ts");
test("concurrent sizes share a fetch, honour the stored deadline, and retry at expiry", async () => {
  for (const [outcome, seconds] of [
    ["missing", 604800],
    ["temporary", 3600],
  ]) {
    let time = 1000,
      retry = 0,
      calls = 0;
    const cache = new Map();
    const backend = {
      begin: async () =>
        retry > time ? { retry_at: retry } : { lease: "test" },
      finish: async (k, lease, state) => {
        retry = time + 1000 * seconds;
        return retry;
      },
      cached: async (k, fill) => {
        if (!cache.has(k)) cache.set(k, await fill());
        return cache.get(k);
      },
    };
    const get = () =>
      sharedSource(
        "IMP-000001/1",
        backend,
        async () => {
          calls++;
          return { state: outcome };
        },
        () => time,
      );
    const both = await Promise.all([get(), get()]);
    assert.deepEqual(both, [
      { retryAt: 1000 + seconds * 1000 },
      { retryAt: 1000 + seconds * 1000 },
    ]);
    assert.equal(calls, 1);
    time = retry - 1;
    await get();
    assert.equal(calls, 1);
    time++;
    await get();
    assert.equal(calls, 2);
  }
});
test("private retry state restricts access and brakes only on a majority of the last 50", () => {
  const sql = fs
    .readFileSync(
      require("node:path").join(
        __dirname,
        "../../db/migrations/20261210_football_image_retry.sql",
      ),
      "utf8",
    )
    .toLowerCase();
  for (const term of [
    "pg_advisory_xact_lock",
    "service_role",
    "enable row level security",
    "limit 50",
    "'7 days'",
    "'1 hour'",
    "temporary",
    "> 25",
    "= 50",
  ])
    assert.ok(sql.includes(term), term);
});
test("served surfaces use the identity resolver, with a confirmed club and date for player queries", () => {
  const code = (f) =>
    fs.readFileSync(require("node:path").join(__dirname, "../../" + f), "utf8");
  for (const f of [
    "src/lib/lab-crest.ts",
    "src/lib/lab-board-view.ts",
    "src/lib/tip-artwork.ts",
    "src/app/fair-odds-lab/page.tsx",
    "src/app/model-monitor/shared.tsx",
  ])
    assert.match(code(f), /football-identity-artwork/, f);
  assert.match(code("src/lib/football-identity-artwork.ts"), /lookupPublic/);
  assert.doesNotMatch(
    code("src/components/fair-odds-lab/DailyPitchBoard.tsx"),
    /src=\{\x60\/league-logos\//,
  );
  assert.ok(
    fs.existsSync(
      require("node:path").join(
        __dirname,
        "../../public/images/placeholder-player.svg",
      ),
    ),
  );
});
