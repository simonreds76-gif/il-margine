import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

// Small summaries for Matchday and the homepage, worked out when the site is built:
// the last five meetings of each fixture, and each club's league season so far.
// The full lists behind them are far too big to send to every visitor for five letters.
const blank = () => ({ p: 0, w: 0, d: 0, l: 0, gf: 0, ga: 0 });
/** League season so far: all matches, home only, away only, and the last five results, latest first. */
function seasonRecords(read, board) {
  const release = read('src/data/football-atlas-release.json'), archive = read(path.join('public', release.indexUrl));
  const season = archive.seasons.length - 1, wanted = new Set(board.fixtures.flatMap(f => [f.home.name, f.away.name])), teams = {};
  for (const [, date, , year, home, away, hg, ag] of archive.fixtures) {
    if (year !== season) continue;
    for (const [team, gf, ga, venue] of [[home, hg, ag, 'home'], [away, ag, hg, 'away']]) {
      const name = archive.teams[team];
      if (!wanted.has(name)) continue;
      const t = teams[name] ??= { all: blank(), home: blank(), away: blank(), run: [] }, result = gf > ga ? 'w' : gf === ga ? 'd' : 'l';
      for (const r of [t.all, t[venue]]) { r.p++; r[result]++; r.gf += gf; r.ga += ga; }
      t.run.push([date, result.toUpperCase()]);
    }
  }
  for (const name of wanted) if (!teams[name]) throw Error(`No league season found for ${name}`);
  return { label: archive.seasons[season], through: release.through, teams: Object.fromEntries(Object.entries(teams).map(([name, { run, ...t }]) => [name, { ...t, last: run.sort((a, b) => b[0].localeCompare(a[0])).slice(0, 5).map(r => r[1]).join('') }])) };
}

export function matchdayForm(root = process.cwd()) {
  const read = file => JSON.parse(fs.readFileSync(path.join(root, file), 'utf8'));
  const board = read('src/data/atlas-fixtures.json'), evidence = read(path.join('public', board.evidenceUrl));
  if (evidence.version !== board.version) throw Error('Matchday meetings belong to another board');
  const fixtures = {};
  for (const f of board.fixtures) {
    const rows = [...(evidence.fixtures[f.id]?.clubs ?? [])].sort((a, b) => b.date.localeCompare(a.date));
    if (!rows.length) continue;
    // From today's home side: did it win, draw or lose that day, wherever it was played?
    const results = rows.map(r => r.score[0] === r.score[1] ? 'D' : (r.score[0] > r.score[1]) === r.firstWasHome ? 'W' : 'L');
    const goals = rows.map(r => r.score[0] + r.score[1]);
    fixtures[f.id] = { last: results.slice(0, 5).join(''), n: rows.length, goals: Number((goals.reduce((a, b) => a + b, 0) / rows.length).toFixed(2)),
      over: goals.filter(g => g > 2.5).length, both: rows.filter(r => r.score[0] > 0 && r.score[1] > 0).length };
  }
  return { version: board.version, fixtures, season: seasonRecords(read, board) };
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const form = matchdayForm();
  fs.writeFileSync('src/data/matchday-form.json', JSON.stringify(form).replaceAll('},"', '},\n"') + '\n');
  console.log(`Matchday form: ${Object.keys(form.fixtures).length} fixtures with meetings`);
}
