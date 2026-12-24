// Favourite against underdog by tournament, from the same women's records as the player pages. No model.
import { decodeWta } from '../components/return-atlas/wta-data.mjs';

export const COVER_MINIMUM = 80, BAND_MINIMUM = 30, SETTLED_DAYS = 14;
export const BANDS = [['Heavy favourite', 1, 1.3], ['Clear favourite', 1.3, 1.6], ['Close match', 1.6, Infinity]];

// Two flat 1u bets on the same matches: the shorter price and the longer price. Equal prices are in neither.
export function favouriteUnderdog(rows) {
  const bettable = rows.filter(row => row.o1 !== row.o2);
  const side = favourite => {
    let wins = 0, profit = 0;
    for (const row of bettable) {
      const pick = (row.o1 < row.o2) === favourite ? 0 : 1, won = row.winner === pick;
      wins += won; profit += won ? (pick === 0 ? row.o1 : row.o2) - 1 : -1;
    }
    const stake = bettable.length;
    return {wins, losses:stake - wins, stake, profit:+profit.toFixed(6), roi:stake ? +(100 * profit / stake).toFixed(6) : null};
  };
  return {paired:rows.length, pickems:rows.length - bettable.length, bettable:bettable.length, favourite:side(true), underdog:side(false)};
}

const days = (from, to) => (Date.parse(to + 'T12:00:00Z') - Date.parse(from + 'T12:00:00Z')) / 86400000;

export function tournamentReturns(index, book, checkedAt) {
  const data = decodeWta(index, book), byEdition = Map.groupBy(data.matches, match => match.edition), families = new Map();
  for (const edition of index.editions) {
    const rows = (byEdition.get(edition.id) ?? []).map(m => ({o1:m.o1, o2:m.o2, winner:m.winner === m.p1 ? 0 : 1}));
    const family = families.get(edition.family) ?? {id:edition.family, name:edition.name, surface:edition.surface, level:edition.level, events:[], editions:[]};
    if (!family.events.includes(edition.event)) family.events.push(edition.event);
    family.level = edition.level;
    family.editions.push({id:edition.id, year:edition.year, event:edition.event, first:edition.first, last:edition.last, completed:edition.completed, void:edition.void,
      priced:rows.length, coveragePct:edition.completed ? 100 * rows.length / edition.completed : 0,
      finished:edition.finalPlayed || days(edition.last, checkedAt) >= SETTLED_DAYS, rows, ...favouriteUnderdog(rows)});
    families.set(edition.family, family);
  }
  for (const family of families.values()) {
    family.editions.sort((a, b) => a.year - b.year || a.first.localeCompare(b.first));
    const perYear = Map.groupBy(family.editions, e => e.year);
    for (const e of family.editions) {
      [e.status, e.reason] = !e.finished ? ['running', 'Still being played']
        : perYear.get(e.year).length > 1 ? ['excluded', 'Two editions in one year']
        : e.coveragePct < COVER_MINIMUM ? ['excluded', `Fewer than ${COVER_MINIMUM}% of matches priced`] : ['included', null];
    }
    const finished = family.editions.filter(e => e.finished);
    family.windows = {};
    for (const size of [3, 5]) {
      // The last editions by date, whatever they returned. A rejected one is not replaced by an older one.
      const chosen = finished.slice(-size), included = chosen.filter(e => e.status === 'included'), rows = included.flatMap(e => e.rows);
      const completed = included.reduce((n, e) => n + e.completed, 0);
      family.windows[size] = {years:included.map(e => e.year), chosen:chosen.map(e => e.year), completed,
        pool:{...favouriteUnderdog(rows), coveragePct:completed ? 100 * rows.length / completed : null},
        bands:BANDS.map(([label, low, high]) => {
          const band = favouriteUnderdog(rows.filter(row => Math.min(row.o1, row.o2) >= low && Math.min(row.o1, row.o2) < high));
          return {label, low, high, ...band, showRoi:band.bettable >= BAND_MINIMUM};
        })};
    }
    for (const e of family.editions) delete e.rows;
    family.latest = family.editions.at(-1).year;
  }
  return [...families.values()].sort((a, b) => a.name.localeCompare(b.name, 'en-GB'));
}
