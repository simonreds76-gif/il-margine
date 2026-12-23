// Made-up odds for the tests and for local timing. No real matches or odds.
const BOOKS = ["crown", "sbobet", "macau", "m8bet", "nova88", "hkjc"];
const MARKETS = {
  football: { "1x2": ["home", "draw", "away"], asian_handicap: ["home", "away"], totals: ["over", "under"] },
  basketball: { asian_handicap: ["home", "away"], totals: ["over", "under"] },
};
export function mockSnapshot({ sport = "football", matches = 12, at = 1_800_000_000, steps = 24, lines = 2, seed = 1, started = 0.5 }) {
  let n = seed;
  const rnd = () => ((n = (n * 48271) % 2147483647) / 2147483647);
  const pick = (xs) => xs[Math.floor(rnd() * xs.length)];
  const moves = [];
  const series = new Map();
  for (let i = 0; i < matches; i++) {
    const kickoff = at + (rnd() < started ? -1 : 1) * Math.round(300 + rnd() * 40000);
    const base = {
      sport, event: "ev" + i, home: "Home " + i, away: "Away " + i, kickoff,
      competition: "Cup " + (i % 5), league: "lg_mock" + (i % 5),
    };
    const first = at - 86000 + Math.round(rnd() * 20000);
    const last = Math.min(at, kickoff) - 30;
    for (const [market, sides] of Object.entries(MARKETS[sport]))
      for (const period of ["full_time", "half_time"])
        for (let l = 0; l < (market === "1x2" ? 1 : lines); l++)
          for (const side of sides) {
            const line = market === "1x2" ? "" : String(l * 0.25 - 0.25);
            // The books follow one path with their own delay and noise.
            let fair = 1.6 + rnd() * 1.6;
            const path = Array.from({ length: steps }, () => {
              const t = first + rnd() * Math.max(60, last - first);
              return [t, (fair = Math.max(1.05, fair * (1 + (rnd() - 0.54) * 0.09)))];
            }).sort((a, b) => a[0] - b[0]);
            for (const book of BOOKS.slice(0, 2 + Math.floor(rnd() * 5))) {
              const id = [i, market, period, line, side, book].join("/");
              const runs = [];
              let price = Number(path[0][1].toFixed(2));
              let from = Math.round(first * 1000);
              for (const [t, target] of path) {
                if (rnd() < 0.25) continue;
                const received = Math.round((t + rnd() * 400) * 1000) / 1000;
                const next = Number((target * (0.98 + rnd() * 0.04)).toFixed(2));
                const ms = Math.round(received * 1000);
                if (next === price || ms <= from || received >= last) continue;
                const gap = rnd() < 0.1;
                runs.push([from, price, gap ? Math.max(from, ms - 1800000) : ms - 1, runs.length ? 1 : 0]);
                const m = {
                  ...base, poll: Math.floor(received / 60) * 60, book, market, period, side, line, kind: "price",
                  old: price.toFixed(2), new: next.toFixed(2),
                  drop: Math.round((10000 * (price - next)) / price) / 100, received,
                  quoted: Math.round((received - rnd() * 90) * 1000) / 1000,
                  uk: rnd() < 0.02 ? { at: received + 60, book: "Bet365", price: next } : null,
                };
                moves.push([received, m]);
                if (!series.has(id)) series.set(id, { m, runs });
                price = next;
                from = ms;
                if (gap) runs.push([ms, price, ms, 0]);
              }
              runs.push([from, price, Math.round(last * 1000), 1]);
            }
            if (market !== "1x2" && rnd() < 0.3)
              moves.push([last - 900, {
                ...base, poll: Math.floor((last - 900) / 60) * 60, book: pick(BOOKS), market, period, side: "", line,
                kind: "shift", old: line, new: String(Number(line) + 0.25), drop: null, received: last - 900,
                quoted: last - 930, uk: null,
              }]);
          }
  }
  const rows = moves.sort((a, b) => a[0] - b[0]).map(([, m]) => m);
  const where = new Map(rows.map((m, i) => [m, i]));
  const history = {};
  for (const { m, runs } of series.values()) history[where.get(m)] = runs;
  // The first few moves stand for the ones just before the 24 hours.
  return {
    sport, threshold: 5, run: { state: "complete", poll: at, calls: 9, due: at + 45 },
    health: { at, fixtures: matches, total: 5000, stale: 0, fresh: 5000, missing: 0, scheduled: matches, priced: matches, flagged: 12 },
    leagues: Array.from({ length: 6 }, (_, i) => ({ league: "lg_mock" + i, competition: "Cup " + i, scheduled: 2, priced: i % 2, eligible: 2 })),
    moves: rows, history, leadIn: rows.slice(0, 5).map((m) => ({ ...m, poll: m.poll - 120, received: m.received - 120, quoted: m.quoted - 120 })),
  };
}
