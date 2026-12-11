const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { spawnSync } = require("node:child_process");

test("only reader functions retain the map, including the homepage and excluding nested share routes", (t) => {
  const project = fs.mkdtempSync(path.join(os.tmpdir(), "identity-traces-"));
  t.after(() => fs.rmSync(project, { recursive: true, force: true }));
  const pack = "data/identity/map.json.gz";
  const emitted = path.join(project, ".next/server/app");
  fs.mkdirSync(emitted, { recursive: true });
  fs.mkdirSync(path.join(project, "data/identity"), { recursive: true });
  fs.writeFileSync(path.join(project, pack), "rehearsal");
  // Vercel's required-server-files manifest omits Next's trace include rules.
  fs.writeFileSync(path.join(project, ".next/required-server-files.json"), JSON.stringify({
    config: { distDir: ".next" },
  }));
  const routes = ["page", "tips/[slug]/page", "tips/[slug]/opengraph-image/route", "football-atlas/fixtures/page"];
  for (const route of routes) {
    const trace = path.join(emitted, route + ".js.nft.json");
    fs.mkdirSync(path.dirname(trace), { recursive: true });
    const relative = path.relative(path.dirname(trace), path.join(project, pack)).split(path.sep).join("/");
    fs.writeFileSync(trace, JSON.stringify({ version: 1, files: ["shared.js", relative] }));
  }
  const run = () => spawnSync(process.execPath, [path.resolve(__dirname, "../scope-identity-traces.mjs")], { cwd: project, encoding: "utf8" });
  const result = run();
  assert.equal(result.status, 0, result.stderr);
  const read = (route) => JSON.parse(fs.readFileSync(path.join(emitted, route + ".js.nft.json"), "utf8"));
  for (const [index, route] of routes.entries()) {
    const trace = read(route);
    assert.equal(trace.version, 1);
    assert.equal(trace.files.includes("shared.js"), true);
    assert.equal(trace.files.some((f) => f.endsWith(pack)), index < 2, route);
  }
  fs.writeFileSync(path.join(emitted, "page.js.nft.json"), JSON.stringify({ version: 1, files: ["shared.js"] }));
  const missing = run();
  assert.notEqual(missing.status, 0);
  assert.match(missing.stderr, /missing.*identity.*\//i);
  fs.unlinkSync(path.join(project, pack));
  assert.equal(run().status, 0);
});
