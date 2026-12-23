import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { readAtlasArchive } from '../src/lib/atlas-player-archive.mjs';
import { KNOWN_AS, PAGE_MINIMUM, playerDirectory } from '../src/lib/atlas-player-pages.mjs';
import { observations, summarise } from '../src/components/return-atlas/returns-core.mjs';
import { atlasPlayerPortrait } from '../src/components/return-atlas/atlas-ui.mjs';

// Small lists the rest of the site needs to link a named player to his returns page.
// The archive itself is far too big for a visitor's browser or a server function.
const POPULAR = ['jannik-sinner', 'carlos-alcaraz', 'novak-djokovic', 'alexander-zverev', 'taylor-fritz', 'ben-shelton', 'daniil-medvedev', 'lorenzo-musetti', 'jack-draper', 'joao-fonseca'];
const one = value => { const n = Number(value.toFixed(1)); return n === 0 ? 0 : n; };

/** Pages that stopped because the player did. Their addresses send readers to the list. */
export function formerPlayers(root = process.cwd()) {
  const data = readAtlasArchive(root), now = new Set(playerDirectory(data).map(p => p.slug));
  return playerDirectory({players:data.players, matches:data.matches}).map(p => p.slug).filter(slug => !now.has(slug));
}

export function buildPlayerLinks(root = process.cwd()) {
  const read = file => JSON.parse(fs.readFileSync(path.join(root, file), 'utf8'));
  const data = readAtlasArchive(root), directory = playerDirectory(data), byId = new Map(data.players.map(p => [p.id, p]));
  const sums = new Map(directory.map(p => [p.id, summarise(observations(data.matches, p.id))]));
  // Player id -> page, return, matches and the name people know him by.
  const links = Object.fromEntries(directory.map(p => [p.id, [p.slug, one(sums.get(p.id).roi), p.bets, p.name]]));

  // Every tennis name we know, with a page or not, so a shared surname is never guessed.
  const names = new Map();
  const add = (name, id) => { if (!names.has(name) || (!names.get(name) && id)) names.set(name, id ?? null); };
  for (const p of directory) { add(byId.get(p.id).name, p.id); add(p.name, p.id); }
  const matchup = read(path.join('public', read('src/data/tennis-matchup-release.json').indexUrl));
  for (const p of [...data.players, ...matchup.players]) { const id = links[p.id] ? p.id : null; add(p.name, id); if (KNOWN_AS[p.name]) add(KNOWN_AS[p.name], id); }
  for (const p of [...read('src/data/tip-tennis-portraits.json'), ...read('public/tennis-matchup/portraits.json')]) add(p.name, null);

  const popular = POPULAR.map(slug => {
    const p = directory.find(entry => entry.slug === slug);
    if (!p) throw Error(`No player page for ${slug}`);
    const {roi, bets, luck} = sums.get(p.id);
    return {slug, name:p.name, photo:atlasPlayerPortrait(byId.get(p.id), data.portraits)?.url ?? null, roi:one(roi), bets, low:one(luck.low), high:one(luck.high), luck:luck.position};
  });
  return { links, names:[...names].sort((a, b) => a[0].localeCompare(b[0], 'en-GB')), popular:{minimum:PAGE_MINIMUM, since:data.years[0], through:data.through ?? data.checkedAt, players:popular} };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { links, names, popular } = buildPlayerLinks();
  const rows = value => JSON.stringify(value).replaceAll('],"', '],\n"').replaceAll('],[', '],\n[') + '\n';
  fs.writeFileSync('src/data/atlas-player-links.json', rows(links));
  fs.writeFileSync('src/data/atlas-player-names.json', rows(names));
  fs.writeFileSync('src/data/atlas-popular-players.json', JSON.stringify(popular, null, 1) + '\n');
  const former = formerPlayers();
  fs.writeFileSync('src/data/atlas-former-players.json', JSON.stringify(former, null, 1) + '\n');
  console.log(`Player links: ${Object.keys(links).length} pages, ${names.length} names, ${former.length} no longer playing`);
}
