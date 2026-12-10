/* Run against a local production build made with the public export absent.
   Enable MODEL_MONITOR_PUBLIC=1 for the monitored football pages. */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const base = new URL(
  process.env.IDENTITY_EXPORT_OFF_BASE || "http://127.0.0.1:3118",
);
assert.ok(["127.0.0.1", "localhost", "[::1]"].includes(base.hostname));
const shield = "/images/placeholder-shield.svg",
  player = "/images/placeholder-player.svg";
const pages = [
  ["/", player],
  ["/player-props", player],
  ["/tips/derby-county-vs-bristol-city-betting-tip-1440", player],
  [
    "/betting-tips/props-arsenal-vs-real-madrid-prediction-2026-12-09-0z2admn",
    player,
  ],
  ["/fair-odds-lab", shield],
  ["/fair-odds-lab/match/2026-12-03-epl-tottenham-hotspur-fulham", player],
  ["/football-atlas/clubs/arsenal", player],
  ["/model-monitor/corners", shield],
  ["/model-monitor/team-shots", shield],
  ["/model-monitor/gk-saves", shield],
  ["/model-monitor/goalscorer", shield],
  ["/model-monitor/goalscorer/lineups", shield],
];
for (const [route, expected] of pages)
  test("export-off production page " + route, async (t) => {
    const r = await fetch(new URL(route, base), {
      redirect: "manual",
      signal: AbortSignal.timeout(90000),
    });
    assert.equal(r.status, 200, route);
    const page = await r.text();
    assert.ok(page.startsWith("<!DOCTYPE html>"), route + " HTML response");
    assert.doesNotMatch(
      page,
      /__next_error__|NEXT_HTTP_ERROR_FALLBACK;500|Application error: a server-side exception/,
    );
    const srcs = [
      ...page.matchAll(/<(?:img|source)\b[^>]*?\bsrc(?:set)?="([^"]*)"/gi),
    ].map((m) => m[1]);
    assert.ok(
      srcs.every((src) => !decodeURIComponent(src).includes("/api/img/")),
    );
    if (route === "/") {
      // The homepage renders today's lead sport. Football rows also travel in
      // its initial payload when the visible lead selection is tennis.
      assert.ok(
        page.includes(player),
        "missing football placeholder in the home payload",
      );
      const response = await fetch(
        new URL("/api/public-record?scope=home", base),
      );
      assert.equal(response.status, 200);
      const { recent, pending } = await response.json();
      assert.ok(
        [...recent, ...pending].some(
          (bet) =>
            bet.market === "props" &&
            bet.artwork?.some((portrait) => portrait.src === player),
        ),
      );
    } else {
      assert.ok(
        srcs.some((src) => decodeURIComponent(src).includes(expected)),
        route + " did not render " + expected,
      );
    }
    t.diagnostic(
      "player silhouettes " +
        (page.split(player).length - 1) +
        " / shield references " +
        (page.split(shield).length - 1),
    );
  });
test("the public record, portrait redirect and three image kinds survive an absent pack", async () => {
  const record = await fetch(new URL("/api/public-record?scope=props", base));
  assert.equal(record.status, 200);
  assert.ok(JSON.stringify(await record.json()).includes(player));
  const tip = await fetch(new URL("/api/tip-portrait/1440", base), {
    redirect: "manual",
  });
  assert.equal(tip.status, 307);
  assert.equal(new URL(tip.headers.get("location"), base).pathname, player);
  for (const [kind, id, size] of [
    ["player", "IMP-000001", 96],
    ["club", "IMC-00001", 64],
    ["league", "IML-0001", 128],
  ]) {
    const r = await fetch(
      new URL("/api/img/" + kind + "/" + id + "/" + size + "?v=1", base),
      { redirect: "manual" },
    );
    assert.equal(r.status, 200);
    assert.equal(r.headers.get("content-type"), "image/svg+xml");
    assert.match(await r.text(), kind === "player" ? /<circle\b/ : /<path\b/);
  }
});
