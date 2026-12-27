// Who takes each club's corners and direct free kicks in the league this season, for the club penalty pages.
// Runs before every build, from the match files already in the repo. Players and clubs are joined by ID, never by
// name. It never reads or changes a penalty order. If something is wrong with the files, the last good counts stay.
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { fileURLToPath } from 'node:url';

const root = path.resolve(import.meta.dirname, '..');
const SEASON = '2026/27', LEAGUES = ['epl', 'la-liga', 'serie-a', 'bundesliga', 'ligue-1'];
const SHOWN = 4, RECENT = 6, NOW = 3;
const unzip = file => JSON.parse(zlib.gunzipSync(fs.readFileSync(path.join(root, file))));

/** @returns {{season: string, clubs: Record<string, any>}} */
export function setPieces(matches, pages, map) {
  if (!matches.length) throw new Error('No matches');
  const teams = Object.fromEntries(Object.values(pages).map(club => [club, map.clubs[club]?.ids?.pitchapi?.value]));
  const known = new Map(Object.entries(map.players).flatMap(([id, p]) => p.ids?.pitchapi ? [[p.ids.pitchapi.value, { id, ...p }]] : []));
  const ordered = [...matches].sort((a, b) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id));
  const clubs = {};
  for (const [page, club] of Object.entries(pages)) {
    const team = teams[club];
    if (!team) throw new Error(`No link for ${club}`);
    const own = ordered.filter(m => m.home.id === team || m.away.id === team);
    if (!own.length) throw new Error(`No matches for ${club}`);
    const names = new Map(), recent = new Set();
    for (const [i, m] of own.entries()) {
      const sheet = m.lineups?.[m.home.id === team ? 'home' : 'away'], squad = [...(sheet?.starters ?? []), ...(sheet?.subs ?? []), ...m.players.filter(p => p.team === team)];
      for (const p of squad) {
        if (p.name) names.set(p.id, p.name);
        if (i >= own.length - RECENT) recent.add(p.id);
      }
    }
    // Still at the club: an open spell in the player map, or for a player it does not hold, a recent team sheet.
    const here = id => known.get(id)?.clubs?.length ? known.get(id).clubs.some(s => s.club === club && s.to === null) : recent.has(id);
    const count = (read, goals) => {
      const rows = new Map();
      let total = 0;
      for (const m of own) for (const [id, taken, scored] of read(m)) {
        const row = rows.get(id) ?? { taken: 0, goals: 0, last: '' };
        rows.set(id, { taken: row.taken + taken, goals: row.goals + scored, last: m.date });
        total += taken;
      }
      const show = id => here(id) && (known.get(id)?.name || names.get(id));
      const takers = [...rows].filter(([id]) => show(id))
        .sort(([x, a], [y, b]) => b.taken - a.taken || b.last.localeCompare(a.last) || x.localeCompare(y)).slice(0, SHOWN)
        .map(([id, row]) => ({ id: known.get(id)?.id ?? id, name: known.get(id)?.name || names.get(id), taken: row.taken, ...(goals ? { goals: row.goals } : {}), last: row.last }));
      // The season's leader may be hurt or have lost the job: then also say who has taken most in the last matches.
      const latest = own.slice(-NOW), since = latest[0].date, now = new Map();
      if (goals || own.length <= NOW || !takers[0] || takers[0].last >= since) return { total, takers };
      for (const m of latest) for (const [id, taken] of read(m)) if (show(id)) now.set(id, (now.get(id) ?? 0) + taken);
      const [top] = [...now].sort(([x, a], [y, b]) => b - a || x.localeCompare(y));
      return { total, takers, ...(top ? { now: { name: known.get(top[0])?.name || names.get(top[0]), taken: top[1] } } : {}) };
    };
    clubs[page] = { matches: own.length, through: own.at(-1).date,
      freeKicks: count(m => m.shots.filter(s => s.team === team && s.sit === 'FreeKick' && !s.own && s.p).map(s => [s.p, 1, Number(s.ev === 'Goal')]), true),
      corners: count(m => m.players.filter(p => p.team === team && p.s?.corners > 0).map(p => [p.id, p.s.corners, 0]), false) };
  }
  return { season: SEASON, clubs };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  try {
    const matches = LEAGUES.flatMap(league => {
      const folder = path.join('data/goalscorer/pitchapi', league);
      return fs.readdirSync(path.join(root, folder)).filter(f => f.endsWith('.json.gz')).flatMap(f => Object.values(unzip(path.join(folder, f)).matches));
    });
    const doc = setPieces(matches, JSON.parse(fs.readFileSync(path.join(root, 'config/set-piece-clubs.json'), 'utf8')), unzip('data/identity/map.json.gz'));
    fs.writeFileSync(path.join(root, 'src/data/club-set-pieces.json'), `${JSON.stringify(doc)}\n`);
    console.log(`[set-pieces] ${Object.keys(doc.clubs).length} clubs from ${matches.length} matches`);
  } catch (error) {
    console.warn(`[set-pieces] kept the last counts: ${error.message}`);
  }
}
