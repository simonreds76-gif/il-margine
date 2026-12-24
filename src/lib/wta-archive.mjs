// Reads the published women's files from disk. Only called while the site builds.
// Women's files only: nothing here opens a men's file.
import fs from 'node:fs';
import path from 'node:path';
import { decodeWta, WTA_TIERS } from '../components/return-atlas/wta-data.mjs';
import { stillPlaying } from './atlas-player-archive.mjs';

export const WTA_WORDS = {tour:'WTA', she:'She', her:'her', hers:'her'};
const cache = new Map();
const read = (root, ...parts) => JSON.parse(fs.readFileSync(path.join(root, ...parts), 'utf8'));

export function readWtaRelease(root = process.cwd()) {
  return read(root, 'src/data/wta-atlas-release.json');
}

/** @param {'main'|'125'} kind */
export function readWtaIndex(kind, root = process.cwd()) {
  const key = root + kind;
  if (!cache.has(key)) cache.set(key, read(root, 'public', readWtaRelease(root).tours[kind].indexUrl));
  return cache.get(key);
}

// The player pages: WTA main tour at the Pinnacle price, the same records as the interactive page.
let archive = null;
export function readWtaArchive(root = process.cwd()) {
  if (archive) return archive;
  const release = readWtaRelease(root), main = readWtaIndex('main', root), data = decodeWta(main, 'pinnacle', release.checkedAt);
  const lastPlayed = new Map(), saw = (id, day) => { if (day > (lastPlayed.get(id) ?? '')) lastPlayed.set(id, day); };
  for (const index of [main, readWtaIndex('125', root)]) for (const row of index.matches) { saw(index.players[row[2]].id, row[1]); saw(index.players[row[3]].id, row[1]); }
  const scores = new Map(data.matches.map(match => [match.id, {event:match.event, score:match.score}]));
  archive = {...data, playing:stillPlaying(lastPlayed, []), years:data.metadata.years, checkedAt:release.checkedAt, through:data.metadata.through,
    tiers:WTA_TIERS, words:WTA_WORDS, details:() => scores};
  return archive;
}
