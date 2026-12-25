// Women's Return Atlas data. Kept apart from the men's files: women's and men's result ids overlap,
// so the two are never decoded into one list.
// Keys are words on purpose: a number-like key would sort first and put WTA 1000 above the Grand Slams.
export const WTA_TIERS = {slam:'Grand Slams', w1000:'WTA 1000', finals:'WTA Finals', tour:'WTA 250 and 500'};
export const WTA_BOOKS = ['pinnacle', 'bet365'];
// Both samples carry the WTA logo the site already serves. WTA 125 adds its number, as there is no separate file for it.
const WTA_LOGO = '/icons/drop-shot-desk/wta-tour.svg';
export const WTA_TOURS = [
  {id:'main', label:'WTA Tour', note:'Main tour & Slams', logo:WTA_LOGO},
  {id:'125', label:'WTA 125', note:'Second tier, like the men’s Challenger Tour', logo:WTA_LOGO, tag:'125'},
];
// By the last cell of a match row: 0 (or no cell) is a saved Tennis-Data price, 1 is one we recorded ourselves.
const BET365_SOURCES = ['Bet365 closing price (Tennis-Data, no clock time)', 'Last Bet365 odds we recorded before the match'];
const day = value => new Intl.DateTimeFormat('en-GB', {day:'numeric', month:'long', year:'numeric', timeZone:'UTC'}).format(new Date(value + 'T12:00:00Z'));

// One sentence a table can sit under: which book, which kind of price, from where, and the dates.
export function bookNote(book) {
  return `${book.label}. ${book.kind}. Source: ${book.source}. ${day(book.first)} to ${day(book.last)}.`;
}

/**
 * `checkedAt` comes from the release pointer: the data file changes only when the data does.
 * `photos` is the saved women's list, keyed by exact women's id. Only players in this file are kept.
 * @param {any} index @param {string} [book] @param {string|null} [checkedAt] @param {Record<string,{url:string}>} [photos]
 */
export function decodeWta(index, book = 'pinnacle', checkedAt = null, photos = {}) {
  if (index.schema !== 1 || !Array.isArray(index.matches) || index.matches.length !== index.metadata.matches) throw new Error('Invalid women’s release');
  if (!WTA_BOOKS.includes(book) || !index.metadata.books[book]) throw new Error('This file holds no prices for the book asked for');
  const {players, surfaces, editions, scores, sources} = index, main = index.tour === 'WTA';
  const matches = [], events = new Map(), spans = {};
  for (const [id, date, a, b, winner, e, round, score, ps1, ps2, open1, open2, b1, b2, source, recorded = 0] of index.matches) {
    const [o1, o2] = book === 'pinnacle' ? [ps1, ps2] : [b1, b2];
    if (o1 === null || o2 === null) continue;
    const edition = editions[e], closing = book === 'pinnacle' && source === 0;
    events.set(edition.family, edition.name);
    const match = {id, date, p1:players[a].id, p2:players[b].id, o1, o2, winner:players[winner === 0 ? a : b].id,
      surface:edition.surface, source:book === 'pinnacle' ? sources[source] : BET365_SOURCES[recorded], status:'completed',
      level:main ? 'WTA-main' : 'WTA125-main', tier:edition.level, round, tournament:edition.family, edition:edition.id,
      event:edition.event, score:scores[score]};
    // An opening price is shown only beside a closing price from the same source.
    if (closing && open1 !== null && open2 !== null) Object.assign(match, {open1, open2});
    matches.push(match);
    const span = spans[date.slice(0, 4)] ??= {first:date, last:date};
    if (date < span.first) span.first = date;
    if (date > span.last) span.last = date;
  }
  const seen = new Set(matches.flatMap(m => [m.p1, m.p2]));
  const coverage = Object.fromEntries(Object.entries(index.metadata.coverage).map(([year, c]) => [year, {
    accepted:c[book], archive_completed_main_draw_matches:c.completed, archive_supplement:book === 'pinnacle' ? c.pinnacleArchive : 0,
    void:c.void, first:spans[year]?.first ?? null, last:spans[year]?.last ?? null}]));
  const portraits = Object.fromEntries(players.filter(player => photos[player.id]?.url).map(player => [player.id, {url:photos[player.id].url}]));
  return {players, matches, portraits, scope:index.tour, book:index.metadata.books[book], events,
    metadata:{matches:matches.length, players:seen.size, years:index.metadata.years, coverage,
      through:matches.reduce((last, m) => m.date > last ? m.date : last, ''), checkedAt},
    eligibleRecords:index.eligible.map(([p, year, s, n]) => [players[p].id, String(year), surfaces[s], n])};
}
