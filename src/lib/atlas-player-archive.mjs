// Reads the published ATP archive from disk. Only called while the site builds.
import fs from 'node:fs';
import path from 'node:path';
import { decodeAtlas } from '../components/return-atlas/decode.mjs';
import { addContext, addOpening } from '../components/return-atlas/returns-core.mjs';

// Still playing: a match on the ATP or Challenger Tour in the last 12 months, and not retired.
// Retirements are kept by hand in tennis-retired-players.json, because a player who stopped in October still has recent matches.
export function stillPlaying(lastPlayed, retired) {
  const gone = new Set(retired.map(player => player.id)), newest = [...lastPlayed.values()].reduce((a, b) => a > b ? a : b, '');
  const since = `${Number(newest.slice(0, 4)) - 1}${newest.slice(4)}`;
  return new Set([...lastPlayed].filter(([id, day]) => day >= since && !gone.has(id)).map(([id]) => id));
}

let archive = null;
export function readAtlasArchive(root = process.cwd()) {
  if (archive) return archive;
  const read = (...parts) => JSON.parse(fs.readFileSync(path.join(root, ...parts), 'utf8'));
  const release = read('src/data/return-atlas-release.json'), extra = read('src/data/return-atlas-opening.json');
  const data = decodeAtlas(read('public', release.indexUrl), release.checkedAt);
  addOpening(data.matches, read('public', extra.atp.url).matches);
  const {events} = addContext(data.matches, [read('public', extra.context.atp.url)]);
  // Dates only, from every result we hold on both tours: the ATP archive, the Challenger archive and the Matchup Lab history.
  const lastPlayed = new Map(), saw = (id, day) => { if (day > (lastPlayed.get(id) ?? '')) lastPlayed.set(id, day); };
  const lower = read('src/data/challenger-atlas-release.json'), history = read('src/data/tennis-matchday-history.json');
  for (const m of [...data.matches, ...decodeAtlas(read('public', lower.indexUrl), lower.checkedAt).matches]) { saw(m.p1, m.date); saw(m.p2, m.date); }
  for (const [day, a, b] of [...history.matches, ...history.results]) { saw(history.players[a].id, day); saw(history.players[b].id, day); }
  archive = {playing:stillPlaying(lastPlayed, read('src/data/tennis-retired-players.json')), players:data.players, matches:data.matches, portraits:data.portraits, events, years:release.years,
    checkedAt:release.checkedAt, through:release.through,
    details:id => new Map(read('public', release.detailsBase, `${id}.json`).matches.map(([match, event, score]) => [match, {event, score}]))};
  return archive;
}
