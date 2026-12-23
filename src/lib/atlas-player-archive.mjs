// Reads the published ATP archive from disk. Only called while the site builds.
import fs from 'node:fs';
import path from 'node:path';
import { decodeAtlas } from '../components/return-atlas/decode.mjs';
import { addContext, addOpening } from '../components/return-atlas/returns-core.mjs';

let archive = null;
export function readAtlasArchive(root = process.cwd()) {
  if (archive) return archive;
  const read = (...parts) => JSON.parse(fs.readFileSync(path.join(root, ...parts), 'utf8'));
  const release = read('src/data/return-atlas-release.json'), extra = read('src/data/return-atlas-opening.json');
  const data = decodeAtlas(read('public', release.indexUrl), release.checkedAt);
  addOpening(data.matches, read('public', extra.atp.url).matches);
  const {events} = addContext(data.matches, [read('public', extra.context.atp.url)]);
  archive = {players:data.players, matches:data.matches, portraits:data.portraits, events, years:release.years,
    checkedAt:release.checkedAt, through:release.through,
    details:id => new Map(read('public', release.detailsBase, `${id}.json`).matches.map(([match, event, score]) => [match, {event, score}]))};
  return archive;
}
