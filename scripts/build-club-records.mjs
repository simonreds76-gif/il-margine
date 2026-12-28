// One betting record per club in a covered league this season, for the club pages. Runs before every build,
// from the same archive and the same sums as /football-atlas.
import fs from 'node:fs';
import path from 'node:path';
import ts from 'typescript';

const root = path.resolve(import.meta.dirname, '..');
const source = fs.readFileSync(path.join(root, 'src/components/football-atlas/football-core.ts'), 'utf8');
const { outputText } = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } });
const core = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`);
const POINTS = 90;
const round = (value, digits = 2) => Number(value.toFixed(digits));

/** @returns {any[]} */
export function clubRecords(archive) {
  const fixtures = archive.fixtures.map(r => ({ id: r[0], date: r[1], league: archive.leagues[r[2]], season: archive.seasons[r[3]], home: archive.teams[r[4]], away: archive.teams[r[5]],
    hg: r[6], ag: r[7], odds: r[8] === null ? null : [r[8], r[9], r[10]], basis: null })).sort((a, b) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id));
  const latest = [...archive.seasons].sort().at(-1), clubs = new Map();
  for (const m of fixtures) if (m.season === latest) for (const name of [m.home, m.away]) clubs.set(name, m.league);
  const line = (label, rows) => {
    const s = core.summary(rows), { expected, wonAbove } = core.luckSummary(rows);
    return { label, bets: s.bets, wins: s.wins, profit: round(s.profit), roi: round(s.roi, 1), expected: round(expected, 1), wonAbove: round(wonAbove, 1) };
  };
  return [...clubs].map(([name, league]) => {
    const own = fixtures.filter(m => m.home === name || m.away === name), take = change => core.observations(own, name, { ...core.defaults, ...change });
    const all = take({}), band = core.luckBand(all), curve = core.summary(all).curve.slice(1), step = Math.max(1, all.length / POINTS);
    const at = [...new Set(Array.from({ length: Math.min(POINTS, all.length) }, (_, i) => Math.min(all.length - 1, Math.ceil((i + 1) * step) - 1)))];
    const { luck } = core.luckSummary(all);
    return { name, league, crest: archive.crests?.[name] ?? null, first: all[0]?.date ?? null, last: all.at(-1)?.date ?? null, ...line('All matches', all),
      luck: luck && { low: round(luck.low, 1), high: round(luck.high, 1), position: luck.position },
      chart: at.map(i => [all[i].date.slice(0, 7), round(curve[i], 1), round(band[i].low, 1), round(band[i].high, 1)]),
      ways: [['As favourite', { role: 'favourite' }], ['As underdog', { role: 'underdog' }], ['At home', { venue: 'home' }], ['Away', { venue: 'away' }], ['The draw in its matches', { side: 'draw' }], ['Its opponents', { side: 'opponent' }]].map(([label, change]) => line(label, take(change))),
      seasons: [...new Set(all.map(r => r.season))].reverse().map(season => line(`${season.slice(0, 4)}/${season.slice(-2)}`, all.filter(r => r.season === season))),
      ...Object.fromEntries([['home', 'At home'], ['away', 'Away']].map(([venue, label]) => [venue, line(label, all.filter(r => r.season === latest && r.venue === venue))])) };
  }).sort((a, b) => a.name.localeCompare(b.name, 'en-GB'));
}

/** The most profitable clubs in each league each season, and what the same bets returned the season after. Finished seasons only. */
export function nextSeason(archive, best = 3) {
  const order = [...archive.seasons].sort(), books = new Map(), short = season => `${season.slice(0, 4)}/${season.slice(-2)}`;
  for (const f of archive.fixtures) {
    if (f[8] === null) continue;
    for (const [club, won, odds] of [[f[4], f[6] > f[7], f[8]], [f[5], f[7] > f[6], f[10]]]) {
      const key = `${archive.seasons[f[3]]}|${f[2]}`, table = books.get(key) ?? books.set(key, new Map()).get(key), own = table.get(club) ?? { bets: 0, profit: 0 };
      own.bets++; own.profit += won ? odds - 1 : -1; table.set(club, own);
    }
  }
  const then = { bets: 0, profit: 0 }, after = { bets: 0, profit: 0, clubs: 0, up: 0 };
  for (let i = 0; i + 2 < order.length; i++) for (const league of archive.leagues.keys()) {
    const now = books.get(`${order[i]}|${league}`), next = books.get(`${order[i + 1]}|${league}`);
    for (const [club, own] of [...now ?? []].sort((a, b) => b[1].profit - a[1].profit || a[0] - b[0]).slice(0, best)) {
      then.bets += own.bets; then.profit += own.profit;
      const later = next?.get(club);
      if (later) { after.bets += later.bets; after.profit += later.profit; after.clubs++; if (later.profit > 0) after.up++; }
    }
  }
  return { best, clubs: after.clubs, inProfit: after.up, bets: after.bets, roi: round(100 * after.profit / after.bets, 1), before: round(100 * then.profit / then.bets, 1), from: short(order[0]) };
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.join(root, 'scripts/build-club-records.mjs')) {
  const release = JSON.parse(fs.readFileSync(path.join(root, 'src/data/football-atlas-release.json'), 'utf8'));
  const archive = JSON.parse(fs.readFileSync(path.join(root, 'public', release.indexUrl), 'utf8')), records = clubRecords(archive);
  fs.writeFileSync(path.join(root, 'src/data/club-records.json'), `${JSON.stringify({ version: release.version, next: nextSeason(archive), records })}\n`);
  console.log(`Club records: ${records.length} clubs`);
}
