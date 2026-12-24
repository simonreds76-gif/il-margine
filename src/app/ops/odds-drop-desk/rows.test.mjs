import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { readFileSync } from "node:fs";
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
const { leagueByName, leagueInfo } = await import("./leagues.ts");
const { groupName, PAIRS } = await import("./record.ts");
const { buildList, buildRow, callOf, goneAfter, indexMoves, matchOf } = await import("./rows.ts");
const { betsOf, callFor, callsOf, entriesOf, shownCall, steamsOf, unpack } = await import("./view.ts");
const lab = JSON.parse(readFileSync(new URL("./verdict-cases.json", import.meta.url), "utf8"));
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
      const fit = fits(f, now);
      const found = indexMoves(data).waves().filter((x) => fit(x.first) && data.moves.includes(x.first))
        .map(({ wave, first }) => ({ id: M.selection(first) + "/" + Math.round(wave.end * 1000), first, books: wave.books, median: wave.median, end: Math.round(wave.end * 1000) }));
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
  football: mockSnapshot({ sport: "football", matches: 7, steps: 9 }),
  basketball: mockSnapshot({ sport: "basketball", seed: 7, matches: 8, steps: 12 }),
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

test("Steam lists every consensus move of the collector's rule, with its medians and order", () => {
  const data = days.football;
  const index = indexMoves(data);
  const desk = unpack(wire(buildList(data, "all", NOW)));
  const found = index.waves().filter((x) => data.moves.includes(x.first));
  assert.ok(found.length > 5);
  assert.equal(desk.steams.length, found.length);
  const mid = (xs) => { const v = xs.toSorted((a, b) => a - b); return (v[(v.length - 1) >> 1] + v[v.length >> 1]) / 2; };
  found.forEach(({ wave, first }, i) => {
    const r = desk.steams[i];
    assert.equal(M.keyOf(r.first), M.keyOf(first));
    assert.ok(Math.abs(r.before - mid(wave.books.map((b) => b.was))) < 1e-9);
    assert.ok(Math.abs(r.after - mid(wave.books.map((b) => b.price))) < 1e-9);
    const last = wave.books.map((b) => index.points(M.selection(first) + "/" + b.book).at(-1).price);
    assert.ok(Math.abs(r.now.price - mid(last)) < 1e-9);
    assert.deepEqual(r.order, wave.books.map((b) => [b.book, b.after]));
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
  const row = buildRow(data.moves.find((m) => m.kind === "price"), indexMoves(data), NOW);
  const list = buildList(data, "all", NOW);
  list.rows = toColumns(data.moves.map((m, i) => ({
    ...Object.fromEntries(Object.entries(list.rows.fields).map(([k, v]) => [k, v[i]])), verdict: "Watch",
  })));
  const desk = unpack(wire(list));
  assert.ok(row.home && row.new);
  assert.equal(entriesOf(desk, { ...base, view: "all", upcoming: false }, NOW)[0].lead.verdict, "Watch");
});

// The lab's own example match as the desk's file would hold it: three books
// cut the home side, a fourth is slow. Every side of a book has a graph.
// As in the real file, only what had arrived by then is there, and a book is
// there only because it changed its odds in the last 24 hours: here, early on.
function example({ from = lab.board[0], leave = [], kickoff, at }) {
  const [books, market] = from.in;
  const moves = [];
  const history = {};
  for (const [book, all] of Object.entries(books)) {
    const [first] = all;
    const early = [first[0] - 4000, first[0] - 60, Object.fromEntries(Object.entries(first[2]).map(([k, v]) => [k, v - 0.02]))];
    const runs = [early, ...all].filter(([start]) => start <= at);
    for (const side of ["home", "draw", "away"]) {
      if (leave.includes(book) || leave.includes(book + "/" + side)) continue;
      history[moves.length] = runs.map(([a, b, p], i) => [Math.round(a * 1000), p[side], Math.round(b * 1000), i ? 1 : 0]);
      runs.slice(1).forEach(([t], i) => {
        const [was, is] = [runs[i][2][side], runs[i + 1][2][side]];
        moves.push({
          sport: "football", event: "ev1", home: "Home", away: "Away", kickoff, competition: "Cup", league: "lg", poll: t, book, market,
          period: "full_time", side, line: "", kind: "price", old: String(was), new: String(is), drop: (100 * (was - is)) / was, received: t, quoted: t - 5, uk: null,
        });
      });
    }
  }
  return { sport: "football", threshold: 5, run: { poll: at }, health: { at }, leagues: [], leadIn: [], moves, history };
}
test("the lab's example gets the lab's verdict from the desk's own file", () => {
  // Rule v3: the slow book on the line, gone, and only 1 to 2% above fair.
  const cases = lab.board.filter((x) => x.name.includes("Tests v3") && x.out);
  assert.deepEqual([cases.length, new Set(cases.map((c) => c.out.books)).size], [15, 2]);
  for (const c of cases) {
    const [, , , , kickoff, at] = c.in;
    const desk = unpack(wire(buildList(example({ from: c, kickoff, at }), "all", at)));
    const mine = [...desk.rows.filter((r) => r.side === "home" && r.moved), ...desk.steams.filter((x) => x.first.side === "home")];
    assert.ok(mine.length >= 4, c.name);
    for (const r of mine) {
      for (const k of ["verdict", "grade", "fair", "minimum", "edge", "reason"]) assert.equal(r[k], c.out[k], c.name + " " + k);
      assert.deepEqual([r.bestBook, r.bestOdds, r.board.split(" ").length], [c.out.book, c.out.odds, c.out.books]);
    }
  }
});
test("a book without every side does not count, and two books give no verdict", () => {
  const [, , , , kickoff, at] = lab.board[2].in;
  const rows = (leave) => unpack(wire(buildList(example({ leave, kickoff, at }), "all", at))).rows.filter((r) => r.side === "home" && r.moved);
  assert.ok(rows(["hkjc/draw"]).every((r) => r.board === "crown nova88 sbobet" && r.verdict));
  const none = rows(["crown/draw", "hkjc"]);
  assert.ok(none.length && none.every((r) => r.moved === 3 && !r.verdict && !r.fair));
});
for (const [sport, data] of Object.entries(days))
  test(sport + ": only consensus moves get a verdict, and each one is on the list", () => {
    const index = indexMoves(data);
    const desk = unpack(wire(buildList(data, "upcoming", NOW)));
    let calls = 0;
    const moves = data.moves.filter((m) => m.kickoff > NOW);
    for (const [i, r] of desk.rows.entries()) {
      const wave = index.wave(moves[i]);
      assert.equal(r.moved, wave?.books.length);
      if (!wave) for (const k of ["verdict", "grade", "fair", "minimum", "edge", "reason", "bestBook", "bestOdds", "board"]) assert.equal(r[k], undefined);
      if (r.verdict) calls++;
    }
    assert.ok(calls > 0);
    for (const st of desk.steams) for (const k of ["moved", "verdict", "fair", "edge"]) assert.equal(st[k], st.first[k]);
  });
test("between scans the page only applies the two clock rules", () => {
  const call = { moved: 4, verdict: "Bet", grade: "A", reason: "x", fair: 2 };
  assert.equal(shownCall(call, 5000, 4000, 3990), call);
  assert.equal(shownCall(call, 5000, 4880, 4870), call);
  assert.deepEqual([shownCall(call, 5000, 4881, 4870).verdict, shownCall(call, 5000, 4881, 4870).grade], ["Skip", "D"]);
  assert.equal(shownCall(call, 5000, 5000, 4990), null);
  assert.equal(shownCall(call, 9000, 4411, 3990).verdict, undefined);
  assert.equal(shownCall(call, 9000, 4410, 3990).verdict, "Bet");
  assert.equal(shownCall({}, 9000, 4000, 3990), null);
  assert.deepEqual(shownCall({ moved: 3 }, 9000, 4000, 3990), { moved: 3 });
});
for (const [sport, data] of Object.entries(days))
  test(sport + ": the Bet list is every consensus move that was a Bet one minute after it was seen", () => {
    const index = indexMoves(data);
    const want = index.waves()
      .filter((x) => data.moves.includes(x.first) && x.wave.detected + 60 <= NOW)
      .map((x) => ({ ...x, call: callOf(x.first, index, x.wave.detected + 60) }))
      .filter((x) => x.call.verdict === "Bet");
    assert.ok(want.length > 3);
    assert.ok(want.some((x) => x.first.kickoff < NOW), "started matches are in it too");
    for (const scope of ["upcoming", "all"]) {
      const { bets } = wire(buildList(data, scope, NOW));
      assert.equal(bets.length, want.length);
      for (const x of want) {
        const b = bets.find((b) => M.keyOf(b) === M.keyOf(x.first) && b.taken === x.wave.detected + 60);
        assert.ok(b);
        for (const k of ["verdict", "grade", "fair", "minimum", "edge", "bestBook", "bestOdds", "reason", "moved"]) assert.equal(b[k], x.call[k], k);
        for (const k of ["home", "away", "kickoff", "market", "period", "line", "side", "league"]) assert.equal(b[k], x.first[k], k);
      }
    }
  });
test("a Bet says how long that book kept the odds, and what it shows now", () => {
  const base = lab.board[2].in;
  const [, , , , kickoff] = base;
  const T0 = kickoff - 7200;
  const at = (now) => wire(buildList(example({ kickoff, at: now }), "upcoming", now)).bets;
  // Not yet a minute old: not on the list.
  assert.equal(at(T0 + 20 + 59).length, 0);
  // Taken at 80 seconds at 2.12 with HKJC, which cut to 1.95 at 240 seconds.
  const [open] = at(T0 + 120);
  assert.deepEqual([open.bestBook, open.bestOdds, open.grade, open.taken, open.gone, open.last], ["hkjc", 2.12, "B", T0 + 80, undefined, 2.12]);
  assert.equal(open.stands, "Bet B");
  const [gone] = at(T0 + 600);
  assert.deepEqual([gone.gone, gone.last, gone.stands], [160, 1.95, undefined]);
  // After kick-off it stays on the list with the last odds before the match.
  const [after] = at(kickoff + 600);
  assert.deepEqual([after.gone, after.last], [160, 1.95]);
});
test("the odds are gone when they fall under the minimum or the book stops offering them", () => {
  const run = (a, b, home) => [a, b, { home }];
  const fall = [run(0, 100, 2.1), run(101, 200, 2.06), run(201, 400, 2.04)];
  assert.equal(goneAfter(fall, "home", 50, 2.06, 390, []), 151);
  assert.equal(goneAfter(fall, "home", 50, 2.04, 390, []), undefined);
  assert.equal(goneAfter(fall, "home", 50, 2.04, 400 + 420, []), undefined);
  assert.equal(goneAfter(fall, "home", 50, 2.04, 400 + 421, []), 350);
  // A line missing at any later scan was gone at the last receipt, even if it came back.
  assert.equal(goneAfter(fall, "home", 50, 2.04, 460, [0, 100, 101, 200, 201, 400, 447]), 350);
  assert.equal(goneAfter(fall, "home", 50, 2.04, 440, [0, 100, 101, 200, 201, 400, 447]), undefined);
  const back = [run(0, 100, 2.1), run(200, 800, 2.1)];
  assert.equal(goneAfter(back, "home", 50, 2, 790, [0, 100, 150, 200, 800]), 50);
  assert.equal(goneAfter(back, "home", 50, 2, 790, [0, 100, 200, 800]), undefined);
  assert.equal(goneAfter([run(0, 100, 2.1), [101, 200, { away: 1.8 }]], "home", 50, 2, 190, [101]), 51);
});
test("a book counts only if it was on the line at its match's latest scan, seen on any line of that match", () => {
  const [, , , , kickoff] = lab.board[2].in;
  const T0 = kickoff - 7200;
  const now = T0 + 120;
  // Everything on the line was last received at 100 seconds, and nothing says it was scanned since.
  const day = (more) => {
    const data = example({ kickoff, at: now });
    for (const runs of Object.values(data.history)) {
      const last = runs.at(-1);
      last[2] = Math.min(last[2], (T0 + 100) * 1000);
    }
    if (more) {
      const [seen, changes] = more;
      data.history[data.moves.length] = [[(T0 - 4000) * 1000, 1.9, seen * 1000, 0]];
      data.moves.push({ ...data.moves[0], book: "macau", market: "totals", period: "half_time", line: "1", side: "over", received: T0 - 4000, poll: T0 - 4000, ...changes });
    }
    return data;
  };
  const home = (data) => unpack(wire(buildList(data, "all", now))).rows.filter((r) => r.market === "1x2" && r.side === "home" && r.moved);
  const verdicts = (data) => new Set(home(data).map((r) => r.verdict));
  assert.deepEqual(verdicts(day()), new Set(["Bet"]));
  // Another line of the match, half time and another book, was received at 110: every book here has left.
  assert.deepEqual(verdicts(day([T0 + 110])), new Set([undefined]));
  // Same reply, a scan still to come, or another match: nothing changes.
  assert.deepEqual(verdicts(day([T0 + 101])), new Set(["Bet"]));
  assert.deepEqual(verdicts(day([T0 + 130])), new Set(["Bet"]));
  assert.deepEqual(verdicts(day([T0 + 110, { event: "ev2" }])), new Set(["Bet"]));
  // The Bet list judges at 80 seconds, when all were there, and says they went at 100.
  const [bet] = wire(buildList(day([T0 + 110]), "all", now)).bets;
  assert.deepEqual([bet.taken, bet.gone, bet.last], [T0 + 80, 20, undefined]);
});
test("1 to 2% above fair is a Watch on the row and never on the Bet list", () => {
  const [v3, v2] = ["v3", "v2"].map((r) => lab.board.find((c) => c.name === `ThinTests ${r}: 60 seconds after the move`));
  assert.equal(v2.out.verdict, "Bet");
  const [, , , , kickoff, now] = v3.in;
  const list = wire(buildList(example({ from: v3, kickoff, at: now + 60 }), "upcoming", now + 60));
  assert.equal(list.bets.length, 0);
  const row = unpack(list).rows.find((r) => r.side === "home" && r.moved);
  assert.deepEqual([row.verdict, row.minimum], ["Watch", v3.out.minimum]);
  assert.ok(Math.abs(row.minimum - 1.02 * row.fair) < 0.002);
});
test("a Bet still counts the books that moved just before the 24 hours", () => {
  const [, , , , kickoff] = lab.board[2].in;
  const now = kickoff - 6600;
  const data = example({ kickoff, at: now });
  const i = data.moves.findIndex((m) => m.book === "nova88" && m.side === "home" && m.received === kickoff - 7180);
  const early = data.moves[i];
  data.moves[i] = { ...early, kind: "shift" };
  assert.equal(wire(buildList(data, "upcoming", now)).bets.length, 0);
  data.leadIn = [early];
  assert.equal(wire(buildList(data, "upcoming", now)).bets.length, 1);
});
test("the Bet list has no Bet on a book that had left the line, which v1 did call", () => {
  const left = lab.board.find((c) => c.name.startsWith("OnTheLineTests v1: 60"));
  const kickoff = left.in[4];
  assert.equal(left.out.verdict, "Bet");
  const now = kickoff - 6600;
  assert.equal(wire(buildList(example({ from: left, kickoff, at: now }), "upcoming", now)).bets.length, 0);
  assert.equal(wire(buildList(example({ kickoff, at: now }), "upcoming", now)).bets.length, 1);
});
test("the Bet list follows the filters and the sort, and never the Upcoming switch", () => {
  const desk = unpack(wire(buildList(days.football, "upcoming", NOW)));
  const all = betsOf(desk, base, NOW);
  assert.equal(all.length, desk.bets.length);
  assert.deepEqual(all.map((b) => b.taken), all.map((b) => b.taken).toSorted((a, b) => b - a));
  const edges = betsOf(desk, { ...base, sort: "largest" }, NOW).map((b) => b.edge);
  assert.deepEqual(edges, edges.toSorted((a, b) => b - a));
  const totals = betsOf(desk, { ...base, market: "totals" }, NOW);
  assert.deepEqual(new Set(totals), new Set(all.filter((b) => b.market === "totals")));
});
test("the counts at the top are one per selection, on the clock, and open exactly those rows", () => {
  const desk = unpack(wire(buildList(days.football, "upcoming", NOW)));
  const names = ["Bet", "Watch", "Skip"];
  const latest = new Map();
  for (const st of desk.steams) {
    const id = M.selection(st.first);
    if (!latest.has(id) || latest.get(id).end < st.end) latest.set(id, st);
  }
  const all = callsOf(desk, base, NOW, NOW, NOW);
  assert.ok(desk.steams.length > latest.size, "a selection can have more than one consensus move");
  assert.equal(names.reduce((n, k) => n + all[k].length, 0) + all.none, latest.size);
  for (const k of names) {
    assert.ok(all[k].length > 0, k);
    assert.deepEqual(new Set(all[k]), new Set([...latest.values()].filter((x) => x.verdict === k)));
  }
  // The same filters as the list, whatever the view. The Book filter does not apply, as in Steam.
  const some = callsOf(desk, { ...base, view: "shift", market: "totals", period: "full_time", book: "hkjc" }, NOW, NOW, NOW);
  for (const k of names)
    assert.deepEqual(some[k], all[k].filter((x) => x.first.market === "totals" && x.first.period === "full_time"));
  const order = (sort, key) => {
    const got = callsOf(desk, { ...base, sort }, NOW, NOW, NOW).Skip.map(key);
    assert.deepEqual(got, got.toSorted((a, b) => (sort === "newest" ? b - a : a - b)));
  };
  order("newest", (x) => x.end);
  order("soonest", (x) => x.first.kickoff);
  // Two minutes from kick-off a Bet is counted as a Skip, and odds over seven minutes old count as nothing.
  const bet = all.Bet[0];
  const late = callsOf(desk, base, NOW, bet.first.kickoff - 60, bet.first.kickoff - 70);
  assert.ok(late.Skip.includes(bet) && !late.Bet.includes(bet));
  const old = callsOf(desk, base, NOW, NOW + 421, NOW);
  assert.deepEqual([old.Bet.length, old.Watch.length, old.Skip.length, old.old], [0, 0, 0, true]);
});
test("an opened move shows its own verdict, else the latest on its selection", () => {
  const desk = unpack(wire(buildList(days.football, "upcoming", NOW)));
  const mine = desk.rows.filter((r) => r.moved);
  assert.equal(callFor(desk, M.selection(mine[3]), M.keyOf(mine[3])), mine[3]);
  assert.equal(M.selection(callFor(desk, M.selection(mine[3]), "none")), M.selection(mine[3]));
  assert.equal(callFor(desk, "none", "none"), undefined);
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
test("the paper record names leagues as the desk does, from the feed's short name or its id", () => {
  assert.equal(leagueByName("football", "EgyPL"), "Egypt · Premier League");
  assert.equal(leagueByName("football", "lg_9JWH2EVH"), "Egypt · Premier League");
  assert.equal(leagueByName("basketball", "NBA"), "USA / Canada · NBA");
  // The desk's own label for the same league, and nothing invented for an unknown one.
  assert.equal(leagueByName("football", "ENPL"), leagueInfo("football", "lg_T9268DXK", "ENPL").label);
  for (const [sport, name] of [["football", "NBA"], ["football", "Secret League"], ["football", "constructor"]]) assert.equal(leagueByName(sport, name), name);
});
test("the paper record's totals name market, sport and league in plain words, and leave the rest alone", () => {
  const football = { sport: "football", league: "EgyPL", market: "asian_handicap" };
  const basketball = { sport: "basketball", league: "NBA", market: "asian_handicap" };
  const name = (group, bets = [football, basketball]) => groupName(group, bets);
  assert.deepEqual(["EgyPL", "NBA", "football", "basketball", "1x2", "totals"].map((g) => name(g)), [
    "Egypt · Premier League", "USA / Canada · NBA", "Football", "Basketball", "Match odds (1X2)", "Over/under",
  ]);
  assert.equal(name("asian_handicap", [football]), "Asian handicap");
  assert.equal(name("asian_handicap", [basketball]), "Spread");
  assert.equal(name("asian_handicap"), "Asian handicap and spread");
  for (const g of ["All", "Grade A", "Secret League", "Rule v3: 2% or more above fair, matches from 25 Dec"]) assert.equal(name(g), g);
  // One short name in two sports would be a guess, so it stays as it came.
  assert.equal(name("NBA", [basketball, { ...football, league: "NBA" }]), "NBA");
});
test("only the two kinds of turned Bets get a tag", () => {
  assert.deepEqual(Object.keys(PAIRS).sort(), ["turn", "turned"]);
  assert.match(PAIRS.turn.title, /earlier Bet/);
  assert.match(PAIRS.turned.title, /later Bet/);
});
