import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";
import { mockSnapshot } from "./mock.mjs";

// The site's own files leave out ".ts" in imports.
registerHooks({
  resolve(name, context, next) {
    try {
      return next(name, context);
    } catch (error) {
      if (name.startsWith("./")) return next(name + ".ts", context);
      throw error;
    }
  },
});
const M = await import("./moves.ts");
const { leagueInfo } = await import("./leagues.ts");
const { buildList, buildRow, indexMoves, matchOf } = await import("./rows.ts");
const { entriesOf, steamsOf, unpack } = await import("./view.ts");
const { createOpener } = await import("./opener.ts");
const { packRuns, toColumns, unpackRuns } = await import("./pack.ts");

const NOW = 1_800_000_000;
const books = ["crown", "sbobet", "macau", "m8bet", "nova88", "hkjc"];
const wire = (x) => JSON.parse(JSON.stringify(x));
const base = {
  view: "review", sort: "newest", league: "", book: "", market: "", period: "", query: "", cutoff: 5,
  minBooks: 1, hideLate: true, pullbacks: false, blips: false, upcoming: true,
};

// What the page did in the browser before the list came from the server.
// Kept here as the reference the new rows are checked against.
function before(data) {
  const charts = M.chartIndex(data.moves, data.history);
  const sequences = M.sequenceIndex([...(data.leadIn ?? []), ...data.moves]);
  const names = new Map(data.leagues.map((l) => [l.league, l.competition]));
  for (const m of data.moves) if (m.league) names.set(m.league, m.competition);
  const labels = new Map([...names].map(([id, raw]) => [id, leagueInfo(data.sport, id, raw)]));
  const points = (m) => (m.kind === "price" ? M.chartPoints(m, [], charts.get(M.seriesOf(m))) : []);
  const fits = (f, now, book) => (m) =>
    (!f.upcoming || m.kickoff > now) && (!f.league || f.league === m.league) && (!book || book === m.book) &&
    (!f.market || f.market === m.market) && (!f.period || f.period === m.period) &&
    (!f.query || (m.home + " v " + m.away + " " + (labels.get(m.league)?.search ?? m.competition)).toLowerCase().includes(f.query.trim().toLowerCase()));
  return {
    entries(f, now) {
      return M.feed(data.moves.filter(fits(f, now, f.book)), {
        view: f.view, cutoff: f.cutoff, order: f.sort, minBooks: f.minBooks, hideLate: f.hideLate,
        books: (m) => new Set((sequences.get(m) ?? [{ move: m }]).map((x) => x.move.book)).size,
        skip: (m) =>
          (!f.pullbacks && M.context(m, points(m))?.kind === "pullback") || (!f.blips && M.reversedIn(m, points(m)) != null),
      });
    },
    steams(f, now) {
      const found = M.steams(data.moves.filter(fits(f, now)), (m, b) => M.chartPoints(m, [], charts.get(M.selection(m) + "/" + b)));
      const by = new Map();
      for (const st of found) by.set(M.fixture(st.first), [...(by.get(M.fixture(st.first)) ?? []), st]);
      const strength = (x) => x.books.length * 100 + x.median;
      return [...by.values()]
        .map((l) => l.sort((x, y) => (f.sort === "newest" ? y.end - x.end : 0) || strength(y) - strength(x)))
        .sort((x, y) =>
          (f.sort === "soonest" ? x[0].first.kickoff - y[0].first.kickoff : 0) ||
          (f.sort === "newest" ? y[0].end - x[0].end : 0) || strength(y[0]) - strength(x[0]));
    },
    row(m) {
      const p = points(m);
      const state = M.nowOf(m, p);
      const kind = M.context(m, p)?.kind;
      const day = state && p[0] ? (100 * (state.price - p[0].price)) / p[0].price : null;
      const from = Math.max(p[0]?.t ?? 0, m.received * 1000 - 2 * 3600000);
      return {
        now: state && { price: state.price, state: state.state },
        tag: kind === "low" || kind === "pullback" ? kind : null,
        undone: m.kind === "price" ? M.reversedIn(m, p) : null,
        below: m.kind === "price" && Number(m.drop) > 0
          ? M.outOfLine(m, books.filter((b) => b !== m.book).map((b) => M.chartPoints(m, [], charts.get(M.selection(m) + "/" + b))))
          : null,
        day: day == null ? null : (day < 0 ? "−" : "+") + Math.abs(day).toFixed(1) + "%",
        order: M.bookOrder(sequences.get(m)).map((x) => [x.book, x.after]),
        spark: { from, points: p.filter((x) => x.t >= from) },
      };
    },
    detail(fx) {
      const match = data.moves.filter((m) => M.fixture(m) === fx);
      const priced = match.filter((m) => m.kind === "price");
      return {
        match,
        graphs: priced.map((m) => M.chartPoints(m, priced, charts.get(M.seriesOf(m)))),
        order: priced.map((m) => M.bookOrder(sequences.get(m))),
      };
    },
  };
}
const shown = (r, desk) => {
  const p = r.spark == null ? [] : M.chartPoints({}, [], unpackRuns(desk.sparks[r.spark]));
  const from = Math.max(p[0]?.t ?? 0, r.received * 1000 - 2 * 3600000);
  return {
    now: r.now ?? null, tag: r.tag ?? null, undone: r.undone ?? null, below: r.below ?? null, day: r.day ?? null,
    order: r.order ?? [], spark: { from, points: p.filter((x) => x.t >= from) },
  };
};
const entry = (e) => [e.id, M.keyOf(e.lead), M.keyOf(e.latest), M.keyOf(e.biggest), ...e.moves.map(M.keyOf)];

const days = {
  football: mockSnapshot({ sport: "football", matches: 8, steps: 16 }),
  basketball: mockSnapshot({ sport: "basketball", seed: 7, matches: 10 }),
};
for (const [sport, data] of Object.entries(days)) {
  const old = before(data);
  const lists = { upcoming: unpack(wire(buildList(data, "upcoming", NOW))), all: unpack(wire(buildList(data, "all", NOW))) };

  test(sport + ": every list, in every view, order and filter, is the same as before", () => {
    const changes = [
      {}, { minBooks: 2 }, { minBooks: 3 }, { hideLate: false }, { pullbacks: true }, { blips: true },
      { pullbacks: true, blips: true, hideLate: false }, { book: "sbobet" }, { market: "totals" },
      { period: "half_time" }, { league: "lg_mock2" }, { query: "home 1" }, { query: "cup 3" }, { cutoff: 2 },
    ];
    let seen = 0;
    for (const view of ["review", "steam", "drops", "all", "shift"])
      for (const sort of ["newest", "largest", "soonest"])
        for (const upcoming of [true, false])
          for (const change of changes)
            // A later clock: matches keep starting between two scans.
            for (const now of [NOW, NOW + 3600]) {
              const f = { ...base, view, sort, upcoming, ...change };
              const desk = lists[upcoming ? "upcoming" : "all"];
              if (view === "steam") {
                const was = old.steams(f, now);
                const is = steamsOf(desk, f, now);
                assert.deepEqual(is.map((g) => g.map((x) => x.id)), was.map((g) => g.map((x) => x.id)));
                seen += is.length;
              } else {
                const was = old.entries(f, now).map(entry);
                assert.deepEqual(entriesOf(desk, f, now).map(entry), was);
                seen += was.length;
              }
            }
    assert.ok(seen > 1000);
  });
  test(sport + ": every row shows the same odds, tags, books and small graph as before", () => {
    const count = {};
    for (const [scope, desk] of Object.entries(lists)) {
      const moves = scope === "all" ? data.moves : data.moves.filter((m) => m.kickoff > NOW);
      assert.equal(desk.rows.length, moves.length);
      moves.forEach((m, i) => {
        const r = desk.rows[i];
        assert.equal(M.keyOf(r), M.keyOf(m));
        for (const k of ["old", "new", "drop", "received", "quoted", "home", "away", "league", "competition"])
          assert.deepEqual(r[k], m[k]);
        const got = shown(r, desk);
        assert.deepEqual(got, wire(old.row(m)));
        for (const k of ["now", "tag", "undone", "below", "day"]) if (got[k] != null) count[k] = (count[k] ?? 0) + 1;
      });
    }
    // The made-up day must exercise every field, or the check proves nothing.
    for (const k of ["now", "tag", "undone", "below", "day"]) assert.ok(count[k] > 0, k);
  });
  test(sport + ": a match opened on its own has the same moves, graphs and order as before", () => {
    for (const fx of new Set(data.moves.map(M.fixture))) {
      const was = old.detail(fx);
      const got = wire(matchOf(data, fx));
      assert.deepEqual(got.moves, wire(was.match));
      const now = before({ ...got, leagues: [] }).detail(fx);
      assert.deepEqual(now, wire(was));
      assert.ok(was.graphs.some((g) => g.length > 2));
    }
    assert.equal(matchOf(data, "football/none/1"), null);
  });
}

test("consensus rows carry the medians, the odds now and who came first", () => {
  const data = days.football;
  const index = indexMoves(data);
  const desk = unpack(wire(buildList(data, "all", NOW)));
  const found = M.steams(data.moves, (m, b) => index.points(M.selection(m) + "/" + b));
  assert.ok(found.length > 5);
  const mid = (xs) => { const v = xs.toSorted((a, b) => a - b); return (v[(v.length - 1) >> 1] + v[v.length >> 1]) / 2; };
  found.forEach((st, i) => {
    const r = desk.steams[i];
    assert.equal(M.keyOf(r.first), M.keyOf(st.first));
    assert.ok(Math.abs(r.before - mid(st.books.map((b) => b.before))) < 1e-9);
    assert.ok(Math.abs(r.after - mid(st.books.map((b) => b.after))) < 1e-9);
    const last = st.books.map((b) => index.points(M.selection(st.first) + "/" + b.book).at(-1).price);
    assert.ok(Math.abs(r.now.price - mid(last)) < 1e-9);
    assert.deepEqual(r.order.map(([b]) => b), st.books.map((b) => b.book));
    assert.equal(r.order[0][1], 0);
  });
});
test("the 24h tally is worked out only until the collector sends one", () => {
  const data = days.football;
  assert.ok(buildList(data, "upcoming", NOW).tally.waves > 0);
  const leaders = { since: null, periods: {} };
  const list = buildList({ ...data, leaders }, "upcoming", NOW);
  assert.equal(list.tally, undefined);
  assert.equal(list.leaders, leaders);
  // With the tally sent, started matches are not looked at. Same rows either way.
  const full = buildList(data, "upcoming", NOW);
  for (const k of ["matches", "rows", "orders", "sparks", "steams", "names"]) assert.deepEqual(list[k], full[k]);
});
test("graph stretches survive the trip exactly", () => {
  for (const runs of Object.values(days.football.history)) assert.deepEqual(unpackRuns(wire(packRuns(runs))), runs);
  assert.deepEqual(unpackRuns([]), []);
});
test("the opening list holds no started match and no full graph", () => {
  const list = buildList(days.football, "upcoming", NOW);
  assert.ok(list.matches.length > 0 && list.matches.every((m) => m.kickoff > NOW));
  assert.ok(!("history" in list) && !("moves" in list) && !("leadIn" in list));
});
test("a row is one flat object, so a verdict is one more field", () => {
  const data = days.football;
  const row = buildRow(data.moves.find((m) => m.kind === "price"), indexMoves(data));
  const list = buildList(data, "all", NOW);
  list.rows = toColumns(data.moves.map((m, i) => ({
    ...Object.fromEntries(Object.entries(list.rows.fields).map(([k, v]) => [k, v[i]])), verdict: "Watch",
  })));
  const desk = unpack(wire(list));
  assert.ok(row.home && row.new);
  assert.equal(entriesOf(desk, { ...base, view: "all", upcoming: false }, NOW)[0].lead.verdict, "Watch");
});

function shelf() {
  const s = { mark: "a", scan: 100, marks: 0, opens: 0, time: 0, fail: false };
  s.get = createOpener({
    mark: async () => { s.marks++; return s.mark; },
    open: async () => {
      s.opens++;
      const { scan } = s;
      await new Promise((r) => setTimeout(r, 5));
      if (s.fail) throw Error("store down");
      return { scan };
    },
    scanOf: (v) => v.scan,
    clock: () => s.time,
    trust: 10,
  });
  return s;
}
test("the file is opened once per scan, whoever asks", async () => {
  const s = shelf();
  const all = await Promise.all([s.get(), s.get(), s.get(100)]);
  assert.equal(s.opens, 1);
  assert.ok(all.every((v) => v === all[0]));
  s.time = 50;
  assert.equal(await s.get(), all[0]);
  assert.deepEqual([s.opens, s.marks], [1, 2]);
  // A graph click for the scan on screen does not even ask the store.
  s.time = 500;
  assert.equal(await s.get(100), all[0]);
  assert.deepEqual([s.opens, s.marks], [1, 2]);
  Object.assign(s, { mark: "b", scan: 160 });
  assert.equal((await s.get()).scan, 160);
  assert.equal(s.opens, 2);
});
test("an older copy read under a new label is not kept as the newest", async () => {
  const s = shelf();
  await s.get();
  Object.assign(s, { time: 50, mark: "b" });
  assert.equal((await s.get()).scan, 100);
  Object.assign(s, { time: 100, scan: 160 });
  assert.equal((await s.get()).scan, 160);
});
test("without a label the file is opened again, and an error is passed on", async () => {
  const s = shelf();
  s.mark = null;
  await s.get();
  s.time = 50;
  await s.get();
  assert.equal(s.opens, 2);
  Object.assign(s, { time: 100, fail: true });
  await assert.rejects(s.get());
  Object.assign(s, { fail: false, scan: 200 });
  assert.equal((await s.get()).scan, 200);
});
