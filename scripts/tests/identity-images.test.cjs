const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  ts = require("typescript");
require.extensions[".ts"] = (mod, file) =>
  mod._compile(
    ts.transpileModule(fs.readFileSync(file, "utf8"), {
      compilerOptions: {
        module: ts.ModuleKind.CommonJS,
        target: ts.ScriptTarget.ES2022,
        esModuleInterop: true,
      },
    }).outputText,
    file,
  );
const { imageFor, imageParams } = require("../../src/lib/identity-images.ts");
const {
  imageResponse,
  fetchRaster,
} = require("../../src/lib/football-image-response.ts");
const key = "IMP-000001",
  ver = "abc123def456";
const query = { kind: "player", id: key, size: 96 };
const saved = { saved: true, version: ver, blocked: false, on_demand: true };
const missing = {
  saved: false,
  version: null,
  blocked: false,
  on_demand: true,
};
test("imageFor looks up the published metadata when called with just a canonical ID and size", (t) => {
  const { IdentityMap } = require("../../src/lib/identity-map.ts");
  t.mock.method(
    IdentityMap,
    "load",
    () =>
      new IdentityMap({
        version: 1,
        players: { [key]: { status: "confirmed", image: saved } },
        clubs: {},
        leagues: {},
      }),
  );
  assert.equal(imageFor(query).src, "/api/img/player/" + key + "/96?v=" + ver);
});
test("a missing club returns its letter shield and discards markup in its display name", async () => {
  const d = deps({ ...missing, label: "North United <script>" });
  const r = await imageResponse(
    { kind: "club", id: "IMC-00001", size: 64 },
    "1",
    { ...d, source: async () => ({ retryAt: 4000000 }) },
  );
  const svg = await r.text();
  assert.match(svg, />NU<\/text>/);
  assert.doesNotMatch(svg, /<script/i);
});
test("valid PNG becomes a square WebP, without upstream metadata or a redirect", async () => {
  const sharp = require("sharp");
  const png = await sharp({
    create: { width: 25, height: 10, channels: 4, background: "#446688" },
  })
    .png()
    .toBuffer();
  const cfg = {
    origin: "https://example.invalid/img/",
    kind: "club",
    native: 7,
  };
  const result = await fetchRaster(cfg, async (url, init) => {
    assert.equal(url.pathname, "/img/team/7/");
    assert.equal(init.redirect, "error");
    assert.ok(init.signal);
    return new Response(png, {
      headers: { "content-type": "image/png", "x-secret": "private" },
    });
  });
  assert.equal(result.state, "ready");
  const info = await sharp(result.bytes).metadata();
  assert.equal(info.format, "webp");
  assert.equal(info.width, 128);
  assert.equal(info.height, 128);
  for (const [mime, bytes] of [
    ["image/jpeg", png],
    ["image/png", Buffer.from("invalid")],
  ]) {
    assert.equal(
      (
        await fetchRaster(
          cfg,
          async () =>
            new Response(bytes, { headers: { "content-type": mime } }),
        )
      ).state,
      "temporary",
    );
  }
});
test("fixture artwork permits unique unconfirmed name evidence only across two known sides", () => {
  const { IdentityMap } = require("../../src/lib/identity-map.ts");
  const { createRequire } = require("node:module"),
    filename = path.resolve(
      __dirname,
      "../../src/lib/football-identity-artwork.ts",
    );
  const mod = { exports: {} },
    req = createRequire(filename);
  const js = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText;
  new Function("module", "exports", "require", js)(mod, mod.exports, (id) =>
    id === "server-only" ? {} : req(id),
  );
  const { footballArtwork } = mod.exports;
  const club = (id) => ({ status: "confirmed", name: id, image: missing });
  const person = (club, status = "confirmed") => ({
    name: "Áda",
    status: "confirmed",
    clubs: [{ club, from: "2026-01-01", to: null, status }],
    image: saved,
  });
  const pack = {
    version: 1,
    clubs: { "IMC-00001": club("North"), "IMC-00002": club("South") },
    leagues: {},
    players: { [key]: person("IMC-00001") },
  };
  const opts = {
    kind: "player",
    name: "Ada",
    date: "2026-12-10",
    clubs: ["North", "South"],
    size: 96,
  };
  const choose = (other = {}) =>
    footballArtwork({ ...opts, ...other }, new IdentityMap(pack));
  assert.equal(choose(), "/api/img/player/" + key + "/96?v=" + ver);
  assert.equal(choose({ date: "2025-01-01" }), undefined);
  assert.equal(choose({ clubs: ["North", "Unknown"] }), undefined);
  assert.equal(choose({ clubs: ["North"], name: "Missing Player" }), undefined);
  pack.players["IMP-000002"] = person("IMC-00002");
  pack.players["IMP-000003"] = person("IMC-00002");
  assert.equal(choose(), undefined);
  pack.players = { [key]: person("IMC-00001", "probable") };
  assert.equal(choose(), "/api/img/player/" + key + "/96?v=" + ver);
  assert.equal(choose({ clubs: ["North"] }), undefined);
});
test("Lab portraits require the reviewed La Liga club, the right date and a unique confirmed player", () => {
  const { IdentityMap } = require("../../src/lib/identity-map.ts");
  const { createRequire } = require("node:module");
  const filename = path.resolve("src/lib/football-identity-artwork.ts");
  const mod = { exports: {} }, req = createRequire(filename);
  const js = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  new Function("module", "exports", "require", js)(mod, mod.exports, (id) =>
    id === "server-only" ? {} : req(id),
  );
  for (const [team, club, name] of [
    ["Deportivo La Coruña", "IMC-00662", "Deportivo de A Coruña"],
    ["Racing de Santander", "IMC-00784", "Real Racing Club"],
  ]) {
    const league = "IML-0003";
    const entity = { name, leagues_seen: [league], status: "confirmed",
      spellings: [{ text: team, status: "probable" }] };
    const player = { name: "Áda", status: "confirmed", image: saved,
      clubs: [{ club, from: "2026-12-01", to: null, status: "confirmed" }] };
    const pack = { version: 1, clubs: { [club]: entity }, players: { [key]: player },
      leagues: { [league]: { name: "La Liga", country: "Spain", status: "confirmed" } } };
    const choose = (other = {}) => mod.exports.footballArtwork({
      kind: "player", name: "Ada", clubs: [team], date: "2026-12-12",
      size: 96, league: "la-liga", ...other,
    }, new IdentityMap(pack));
    assert.equal(choose(), "/api/img/player/" + key + "/96?v=" + ver);
    assert.equal(choose({ date: "2026-11-30" }), undefined);
    assert.equal(choose({ league: "epl" }), undefined);
    assert.equal(choose({ kind: "club", name: team }), undefined);
    player.image = { ...saved, blocked: true };
    assert.equal(choose(), "/images/placeholder-player.svg");
    player.image = saved;
    pack.players["IMP-000002"] = player;
    assert.equal(choose(), undefined);
    delete pack.players["IMP-000002"];
    pack.clubs["IMC-00999"] = { ...entity, name: "Other" };
    assert.equal(choose(), undefined);
    delete pack.clubs["IMC-00999"];
    entity.name = "Different club";
    assert.equal(choose(), undefined);
  }
});
test("choose versioned saved or on-demand route, blocked or unknown always neutral", () => {
  assert.deepEqual(imageFor(query, saved), {
    src: "/api/img/player/IMP-000001/96?v=" + ver,
    placeholder: false,
  });
  assert.equal(
    imageFor(query, missing).src,
    "/api/img/player/IMP-000001/96?v=1",
  );
  for (const meta of [
    null,
    { ...saved, blocked: true },
    { ...missing, on_demand: false },
  ])
    assert.deepEqual(imageFor(query, meta), {
      src: "/images/placeholder-player.svg",
      placeholder: true,
    });
  assert.equal(imageParams("club", key, "64"), null);
  assert.equal(imageParams("player", key, "64"), null);
  assert.equal(imageParams("player", "../../1", "96"), null);
});
function deps(meta = missing) {
  return {
    meta: () => meta,
    native: async () => 42,
    saved: async () => new Uint8Array([1]),
    source: async () => ({ bytes: new Uint8Array([2]) }),
    resize: async (bytes) => bytes,
    now: () => 1000000,
  };
}
test("route authenticates canonical id, applies block before IO, serves local bytes only", async () => {
  let d = deps(),
    calls = 0;
  d.source = async () => {
    calls++;
    return { bytes: new Uint8Array([2]) };
  };
  assert.equal(
    (await imageResponse(query, "1", { ...d, native: async () => undefined }))
      .status,
    404,
  );
  let blocked = await imageResponse(query, "1", {
    ...d,
    meta: () => ({ ...saved, blocked: true }),
  });
  assert.match(blocked.headers.get("content-type"), /svg/);
  assert.equal(calls, 0);
  let r = await imageResponse(query, ver, { ...d, meta: () => saved });
  assert.deepEqual([...new Uint8Array(await r.arrayBuffer())], [1]);
  assert.equal(calls, 0);
  assert.equal(r.headers.get("cdn-cache-control"), "public, max-age=31536000");
  assert.equal(r.headers.get("cache-control"), "public, max-age=86400");
  assert.equal(r.headers.get("location"), null);
  assert.equal(
    (await imageResponse(query, "old", { ...d, meta: () => saved })).status,
    404,
  );
  r = await imageResponse(query, "1", d);
  assert.equal(calls, 1);
});
test("placeholder TTLs respect an absolute deadline across sizes", async () => {
  const d = deps();
  for (const [time, ttl, browser] of [
    [1000000, 604800, 3600],
    [605799500, 0, 0],
  ]) {
    d.source = async () => ({ retryAt: 605800000 });
    d.now = () => time;
    const r = await imageResponse({ ...query, size: 256 }, "1", d);
    assert.equal(r.headers.get("cdn-cache-control"), "public, max-age=" + ttl);
    assert.equal(r.headers.get("cache-control"), "public, max-age=" + browser);
  }
});
test("only explicit missing signal is weekly, invalid upstream responses are temporary", async () => {
  const cfg = {
    origin: "https://test.invalid/img/",
    kind: "player",
    native: 42,
  };
  assert.equal(
    (
      await fetchRaster(
        cfg,
        async () => new Response("", { headers: { "x-image-missing": "1" } }),
      )
    ).state,
    "missing",
  );
  for (const make of [
    () => new Response("", { status: 404 }),
    () => Response.redirect("https://wrong.invalid"),
    () =>
      new Response("<svg/>", { headers: { "content-type": "image/svg+xml" } }),
    () =>
      new Response("x", {
        headers: {
          "content-type": "image/png",
          "content-length": String(2 * 1024 * 1024 + 1),
        },
      }),
    () =>
      new Response(new Uint8Array(2 * 1024 * 1024 + 1), {
        headers: { "content-type": "image/png" },
      }),
    () => {
      throw Error("timeout");
    },
  ])
    assert.equal(
      (await fetchRaster(cfg, async () => make())).state,
      "temporary",
    );
});
test("GET revalidates the private index, serves the saved object or a shared raster, and obeys a subsequent block", async (t) => {
  const sharp = require("sharp");
  const png = await sharp({
    create: { width: 64, height: 32, channels: 4, background: "#123456" },
  })
    .png()
    .toBuffer();
  const webp = await sharp(png).resize(96, 96).webp().toBuffer();
  let native = 71,
    etag = '"a"',
    meta = saved,
    failIndex = false;
  const calls = [],
    dataCache = new Map();
  t.mock.method(globalThis, "fetch", async (url, init) => {
    const u = new URL(url),
      headers = new Headers(init.headers);
    calls.push({ path: u.pathname, host: u.host, headers });
    if (u.host === "service.example") {
      if (u.pathname === "/rest/v1/football_image_takedowns") return Response.json([]);
      if (u.pathname.endsWith("/image-ids.json")) {
        if (failIndex) return new Response(null, { status: 503 });
        if (headers.get("if-none-match") === etag)
          return new Response(null, { status: 304 });
        return Response.json(
          { version: 1, ids: { [key]: native } },
          { headers: { etag } },
        );
      }
      if (u.pathname.endsWith(key + "-" + ver + "-96.webp"))
        return new Response(webp);
      if (u.pathname.endsWith("image_begin"))
        return Response.json({ lease: "test-lease" });
      if (u.pathname.endsWith("image_finish")) return Response.json(100);
    }
    if (u.host === "upstream.example" && u.pathname === "/img/player/71/")
      return new Response(png, {
        headers: { "content-type": "image/png", "x-private": "only-upstream" },
      });
    throw Error("Unexpected request");
  });
  const previous = [process.env.NEXT_PUBLIC_SUPABASE_URL, process.env.SUPABASE_SERVICE_ROLE_KEY];
  process.env.NEXT_PUBLIC_SUPABASE_URL = "https://service.example";
  process.env.SUPABASE_SERVICE_ROLE_KEY = "local-test";
  t.after(() => {
    for (const [i, name] of ["NEXT_PUBLIC_SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY"].entries()) {
      if (previous[i] === undefined) delete process.env[name];
      else process.env[name] = previous[i];
    }
  });
  const requireForRoute = (id) => {
    if (id === "next/cache")
      return {
        unstable_cache: (fill, parts) => async () => {
          const key = JSON.stringify(parts);
          if (!dataCache.has(key)) dataCache.set(key, await fill());
          return dataCache.get(key);
        },
      };
    if (id === "@/lib/football-identity-artwork")
      return { publicImageMeta: () => meta };
    if (id.startsWith("@/lib/"))
      return require("../../src/lib/" + id.slice(6) + ".ts");
    return require(id);
  };
  const module = { exports: {} };
  const file = path.join(
    __dirname,
    "../../src/app/api/img/[kind]/[id]/[size]/route.ts",
  );
  const js = ts.transpileModule(fs.readFileSync(file, "utf8"), {
    compilerOptions: {
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.CommonJS,
      esModuleInterop: true,
    },
  }).outputText;
  new Function("module", "exports", "require", "process", js)(
    module,
    module.exports,
    requireForRoute,
    {
      env: {
        NEXT_PUBLIC_SUPABASE_URL: "https://service.example",
        SUPABASE_SERVICE_ROLE_KEY: "local-test",
        FOOTBALL_IMAGE_ORIGIN: "https://upstream.example/img/",
      },
    },
  );
  const get = (v, size) =>
    module.exports.GET(
      new Request(
        "https://site.example/api/img/player/" + key + "/" + size + "?v=" + v,
      ),
      {
        params: Promise.resolve({
          kind: "player",
          id: key,
          size: String(size),
        }),
      },
    );
  assert.deepEqual(Buffer.from(await (await get(ver, 96)).arrayBuffer()), webp);
  meta = missing;
  for (const size of [96, 256]) {
    const out = await get("1", size);
    assert.equal(out.headers.get("x-private"), null);
    assert.equal(out.headers.get("location"), null);
    assert.equal(
      (await sharp(Buffer.from(await out.arrayBuffer())).metadata()).width,
      size,
    );
  }
  assert.ok(calls.some((c) => c.headers.get("if-none-match") === '"a"'));
  const upstream = calls.filter((c) => c.host === "upstream.example");
  assert.equal(upstream.length, 1);
  assert.equal(upstream[0].headers.get("apikey"), null);
  assert.equal(upstream[0].headers.get("authorization"), null);
  native = null;
  etag = '"b"';
  assert.match((await get("1", 96)).headers.get("content-type"), /svg/);
  failIndex = true;
  assert.equal(
    (await get("1", 96)).headers.get("cache-control"),
    "public, max-age=0",
  );
  assert.equal(calls.filter((c) => c.host === "upstream.example").length, 1);
});

test("a fresh takedown wins over old saved versions and a fetch already in flight", async () => {
  for (const startBlocked of [true, false]) {
    let blocked = startBlocked;
    let saves = 0;
    const svc = {
      ...deps(saved),
      blocked: async () => blocked,
      saved: async () => {
        saves += 1;
        blocked = true;
        return Uint8Array.from([1, 2, 3]);
      },
    };
    const response = await imageResponse(query, ver, svc);
    assert.equal(response.headers.get("content-type"), "image/svg+xml");
    assert.equal(saves, startBlocked ? 0 : 1);
  }
});

test("photo success tags every size by the same identity, while a failed block check serves a placeholder", async () => {
  const svc = { ...deps(saved), saved: async () => Uint8Array.from([1, 2, 3]) };
  for (const size of [96, 256]) {
    const response = await imageResponse({ ...query, size }, ver, { ...svc, blocked: async () => false });
    assert.equal(response.headers.get("vercel-cache-tag"), "football-image-" + key);
  }
  const failed = await imageResponse(query, ver, {
    ...svc,
    blocked: async () => { throw Error("storage offline"); },
  });
  assert.equal(failed.headers.get("content-type"), "image/svg+xml");
});

test("an admin request blocks first and retries physical cleanup after a partial failure", async () => {
  const { takeDownImage } = require("../../src/lib/football-image-takedown.ts");
  const stages = [];
  let attempt = 0;
  const service = {
    block: async (id) => { stages.push("block:" + id); },
    purge: async (tag) => { stages.push("purge:" + tag); },
    remove: async (id) => {
      stages.push("remove:" + id);
      if (++attempt === 1) throw Error("temporary failure");
    },
  };
  assert.deepEqual(await takeDownImage(key, service), { blocked: true, purged: true, removed: false });
  assert.deepEqual(await takeDownImage(key, service), { blocked: true, purged: true, removed: true });
  assert.deepEqual(stages, [
    "block:" + key, "purge:football-image-" + key, "remove:" + key,
    "block:" + key, "purge:football-image-" + key, "remove:" + key,
  ]);
  await assert.rejects(takeDownImage("../not-an-id", service));
  assert.equal(stages.length, 6);
});


test("only an exact canonical ID can produce one image purge tag", async () => {
  const { footballImageTag, takeDownImage } = require("../../src/lib/football-image-takedown.ts");
  const effects = [];
  const service = {
    block: async (id) => { effects.push(["block", id]); },
    purge: async (...tags) => { effects.push(["purge", tags]); },
    remove: async (id) => { effects.push(["remove", id]); },
  };
  for (const id of ["", "football-image", "football-image-*", "*", "IMP-*",
    "IMP-000001,IMC-00001", "IMP-000001*", "IMP-000001\n", "IMP-000001%0a",
    "IMP-000001 ", "IMP-00001", "IMP-000001/96", "imp-000001", ["IMP-000001"]]) {
    assert.throws(() => footballImageTag(id), /Invalid canonical/);
    await assert.rejects(takeDownImage(id, service), /Invalid canonical/);
  }
  assert.deepEqual(effects, []);
  for (const id of ["IMP-000001", "IMC-00001", "IML-0001"]) {
    await takeDownImage(id, service);
    assert.deepEqual(effects.splice(0), [
      ["block", id], ["purge", ["football-image-" + id]], ["remove", id],
    ]);
  }
});

test("failed CDN purge preserves the durable block and a later blocked export defeats an old photo URL", async () => {
  const { takeDownImage } = require("../../src/lib/football-image-takedown.ts");
  const persisted = new Set();
  let removed = false;
  const result = await takeDownImage(key, {
    block: async (id) => { persisted.add(id); },
    purge: () => { throw Error("CDN unavailable"); },
    remove: async () => { removed = true; },
  });
  assert.deepEqual(result, { blocked: true, purged: false, removed: true });
  assert.ok(removed && persisted.has(key));

  const oldUrl = "/api/img/player/" + key + "/96?v=" + ver;
  assert.equal(imageFor(query, saved).src, oldUrl);
  const exported = { blocked: true, saved: false, version: "000000000012" };
  assert.equal(imageFor(query, exported).placeholder, true);
  let remoteReads = 0;
  const fail = async () => { remoteReads += 1; throw Error("Unexpected image I/O"); };
  const response = await imageResponse(query, new URL(oldUrl, "https://example.invalid").searchParams.get("v"), {
    ...deps(exported), blocked: fail, native: fail, saved: fail, source: fail, resize: fail,
  });
  assert.equal(response.headers.get("content-type"), "image/svg+xml");
  assert.equal(response.headers.get("cdn-cache-control"), "public, max-age=0");
  assert.equal(remoteReads, 0);
});

test("production takedown schema is pinned to the committed golden migration and verifies after commit", () => {
  const workflow = fs.readFileSync(path.resolve(__dirname, "../../.github/workflows/supabase-schema-maintenance.yml"), "utf8");
  assert.match(workflow, /- football-image-takedowns/);
  assert.match(workflow, /github\.ref == 'refs\/heads\/golden-with-speed-insights'/);
  assert.match(workflow, /sql=db\/migrations\/20261211_football_image_takedowns\.sql/);
  assert.match(workflow, /verify=scripts\/tests\/football-image-takedown-schema\.sql/);
  assert.match(workflow, /--single-transaction -f "\$sql" -f "\$verify"/);
  assert.match(workflow, /default_transaction_read_only=on' psql.+ -f "\$verify"/);
  const ci = fs.readFileSync(path.resolve(__dirname, "../../.github/workflows/football-identity-site-images.yml"), "utf8");
  assert.match(ci, /^[ ]+\/\.github\/workflows\/\r?$/m);
  assert.match(ci, /-f db\/migrations\/20261211_football_image_takedowns\.sql/);
  assert.match(ci, /-f scripts\/tests\/football-image-takedown\.sql/);

});
