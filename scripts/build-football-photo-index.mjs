// The shared photo lookup (src/lib/local-football-portrait.ts) goes by name and club, and the live pages cannot open the
// player map. So before every build this writes the map's own answer for each current player at each club we cover: every
// spelling the map holds for his ID, and the photo kept under that ID. Only names the saved files miss are written.
// Two players who share a spelling at one club are left out: no photo is better than somebody else's.
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { fileURLToPath } from 'node:url';

const root = path.resolve(import.meta.dirname, '..');
const folds = { ø: 'o', Ø: 'O', ł: 'l', Ł: 'L', đ: 'd', Đ: 'D', ð: 'd', Ð: 'D', þ: 'th', Þ: 'TH', æ: 'ae', Æ: 'AE', œ: 'oe', Œ: 'OE', ß: 'ss', ẞ: 'SS', ı: 'i', ħ: 'h', Ħ: 'H' };
/** The same key as local-football-portrait.ts; a test compares the two. */
export const nameKey = value => String(value ?? '').replace(/[øØłŁđĐðÐþÞæÆœŒßẞıħĦ]/g, c => folds[c]).normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase().replace(/[^a-z0-9]/g, '');

/**
 * @param {Record<string, string>} pages club page to our club ID
 * @param {any} map the identity map
 * @param {{clubs: string[], players: {name: string, aliases: string[], file?: string}[]}[]} squads the saved photo files
 * @param {Record<string, string[]>} [extra] our player ID to more spellings
 * @returns {{clubs: Record<string, string>, players: Record<string, Record<string, string>>}}
 */
export function photoIndex(pages, map, squads, extra = {}) {
  const clubs = {}, players = {};
  for (const [page, club] of Object.entries(pages)) {
    const row = map.clubs[club], keys = new Set([page.split('/').pop(), row?.name, ...(row?.spellings ?? []).map(s => s.text)].map(nameKey).filter(Boolean));
    const saved = new Set(squads.filter(t => t.clubs.some(name => keys.has(nameKey(name))) && t.clubs.some(name => nameKey(name) === nameKey(page.split('/').pop())))
      .flatMap(t => t.players.filter(p => p.file).flatMap(p => [p.name, ...p.aliases].map(nameKey))));
    const found = new Map();
    for (const [id, p] of Object.entries(map.players)) {
      if (p.merged_into || p.status !== 'confirmed' || !p.clubs?.some(s => s.club === club && s.to === null)) continue;
      const photo = p.image?.saved && !p.image.blocked && p.image.version ? `${id}/${p.image.version}` : null;
      const names = [p.name, ...(p.spellings ?? []).filter(s => s.status !== 'review' && (!s.club || s.club === club)).map(s => s.text), ...(extra[id] ?? [])];
      for (const key of new Set(names.map(nameKey).filter(Boolean))) found.set(key, found.has(key) ? null : photo);
    }
    for (const key of keys) clubs[key] = clubs[key] && clubs[key] !== club ? '' : club;
    players[club] = Object.fromEntries([...found].filter(([key, photo]) => photo && !saved.has(key)).sort(([a], [b]) => a.localeCompare(b)));
  }
  return { clubs, players };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const json = file => JSON.parse(fs.readFileSync(path.join(root, file), 'utf8'));
  try {
    const map = JSON.parse(zlib.gunzipSync(fs.readFileSync(path.join(root, 'data/identity/map.json.gz'))));
    const doc = photoIndex(json('config/set-piece-clubs.json'), map, json('src/data/football-squad-portraits.json'), json('config/player-photo-spellings.json').players);
    fs.writeFileSync(path.join(root, 'src/data/football-photo-index.json'), `${JSON.stringify(doc)}\n`);
    console.log(`[player-photos] ${Object.values(doc.players).reduce((n, list) => n + Object.keys(list).length, 0)} spellings linked by player ID at ${Object.keys(doc.players).length} clubs`);
  } catch (error) {
    console.warn(`[player-photos] kept the last list: ${error.message}`);
  }
}
