// Which player a written name means. Server only: the browser never needs the full name list.
import names from '../data/atlas-player-names.json' with { type: 'json' };
import { playerReturns } from './atlas-player-links.mjs';

const fold = value => String(value ?? '').normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase().replaceAll('ø', 'o').replaceAll('ł', 'l').replaceAll('đ', 'd')
  .replace(/['’]/g, '').replace(/[^a-z0-9]+/g, ' ').trim();
const known = names.map(([name, id]) => ({name:fold(name), id}));
const exact = new Map();
for (const row of known) if (!exact.get(row.name)?.id) exact.set(row.name, row);
// Both have a brother or cousin on tour. Tips on current ATP matches mean these two.
const SHORTHAND = {zverev:'alexander zverev', berrettini:'matteo berrettini'};

// One person only, and one with a page. Two people sharing the name means no link.
const only = rows => { const people = new Set(rows.map(row => row.id ?? row.name)); return people.size === 1 && rows[0].id ? rows[0].id : null; };

/** The player a tip means, or null when the name could be anyone else.
 * @param {string} written @param {{surnameAlone?:boolean}} [options] @returns {string|null} */
export function playerIdFor(written, {surnameAlone = false} = {}) {
  const query = fold(written);
  if (!query) return null;
  if (exact.has(query)) return exact.get(query).id;
  const parts = query.split(' ');
  // "Zverev A." and "A. Zverev"
  const initial = parts.length > 1 && (parts.at(-1).length === 1 ? parts.at(-1) : parts[0].length === 1 ? parts[0] : null);
  if (initial) {
    const surname = (parts.at(-1).length === 1 ? parts.slice(0, -1) : parts.slice(1)).join(' ');
    return only(known.filter(row => row.name.endsWith(` ${surname}`) && row.name.startsWith(initial)));
  }
  if (!surnameAlone) return null;
  if (SHORTHAND[query]) return exact.get(SHORTHAND[query])?.id ?? null;
  return only(known.filter(row => row.name.endsWith(` ${query}`)));
}

/** Both players of a tennis tip who have a page, in the order the tip names them.
 * @param {{market:string,category?:string|null,event:string,match_date?:string|null}} tip
 * @returns {{name:string,href:string,roi:number,bets:number}[]} */
export function tipPlayers({market, category, event}) {
  if (market !== 'tennis') return [];
  const sides = String(event).split(/\s+(?:vs?\.?|versus)\s+/i);
  if (sides.length !== 2) return [];
  // A lone surname is safe on the main tour. On lower tours it is often somebody else.
  const surnameAlone = !['challenger', 'other', 'itf'].includes(String(category ?? '').toLowerCase());
  const ids = sides.map(side => playerIdFor(side, {surnameAlone}));
  return [...new Set(ids)].filter(Boolean).map(playerReturns);
}

/** Adds the returns page to every named player on the Matchday board, upcoming and finished.
 * @template T @param {T} board @returns {T} */
export function withPlayerReturns(board) {
  return {...board,
    fixtures:board.fixtures.map(f => ({...f, players:f.players.map(p => ({...p, returns:playerReturns(p.id)}))})),
    results:board.results && {...board.results, matches:board.results.matches.map(m => ({...m, returns:m.players.map(name => playerReturns(playerIdFor(name)))}))}};
}
