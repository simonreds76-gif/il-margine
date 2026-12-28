// One readable page per player, from the same records and sums as the interactive Atlas.
import { observations, summarise, priceMoves, luckBand, LUCK_MINIMUM, ROUNDS } from '../components/return-atlas/returns-core.mjs';
import { SURFACES, TIERS } from '../components/return-atlas/atlas-view.mjs';

export const PAGE_MINIMUM = LUCK_MINIMUM;
// The women's pages pass their own words; these are the men's.
const MENS_WORDS = {tour:'ATP', she:'He', her:'him', hers:'his'};
const ODDS_GROUPS = [['Under 1.30', 0, 1.3], ['1.30 to 1.59', 1.3, 1.6], ['1.60 to 1.99', 1.6, 2], ['2.00 to 2.99', 2, 3], ['3.00 and over', 3, Infinity]];

const ROUND_NAMES = {4:'First round', 5:'Second round', 6:'Third round', 7:'Fourth round', 8:'Round robin', 9:'Quarter-final', 10:'Semi-final', 12:'Final'};

// The archive keeps full or oddly spelled names. People search for these.
export const KNOWN_AS = {
  'Albert Ramos-Vinolas':'Albert Ramos', 'Alex De Minaur':'Alex de Minaur', 'Botic Van De Zandschulp':'Botic van de Zandschulp', 'Chak Lam Coleman Wong':'Coleman Wong',
  'Chun Hsin Tseng':'Chun-Hsin Tseng', 'Daniel Merida Aguilar':'Daniel Merida', 'Diego Sebastian Schwartzman':'Diego Schwartzman', 'Felix Auger Aliassime':'Felix Auger-Aliassime',
  'Jason Murray Kubler':'Jason Kubler', 'Jaume Antoni Munar Clar':'Jaume Munar', 'Jeff Wolf':'J.J. Wolf', 'Jesper De Jong':'Jesper de Jong', 'Pablo Carreno-Busta':'Pablo Carreno Busta',
  'Pedro Martinez Portero':'Pedro Martinez', 'Taylor Harry Fritz':'Taylor Fritz', 'Thiago Moura Monteiro':'Thiago Monteiro',
};
export const knownAs = name => KNOWN_AS[name] ?? name;

export function playerSlug(name) {
  return name.normalize('NFKD').toLowerCase().replaceAll('ø', 'o').replaceAll('ł', 'l').replaceAll('đ', 'd')
    .replace(/[\u0300-\u036f'’.]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
}

const directories = new WeakMap();
/** @returns {{id:string,name:string,country:string,slug:string,bets:number,last:string}[]} */
export function playerDirectory(data) {
  if (directories.has(data)) return directories.get(data);
  const found = new Map();
  for (const match of data.matches) for (const id of [match.p1, match.p2]) {
    const entry = found.get(id) ?? {bets:0, last:''};
    entry.bets++; if (match.date > entry.last) entry.last = match.date;
    found.set(id, entry);
  }
  const directory = data.players.filter(p => (found.get(p.id)?.bets ?? 0) >= (data.minimum ?? PAGE_MINIMUM))
    .map(p => ({id:p.id, name:knownAs(p.name), country:p.country, slug:playerSlug(knownAs(p.name)), ...found.get(p.id)}))
    .sort((a, b) => a.name.localeCompare(b.name, 'en-GB'));
  const taken = new Set();
  for (const entry of directory.toSorted((a, b) => b.bets - a.bets || a.id.localeCompare(b.id))) {
    if (taken.has(entry.slug)) entry.slug += `-${entry.id.replace(/^(vbt|wta)-/, '')}`;
    taken.add(entry.slug);
  }
  // Addresses are settled above over everyone, so a player's address never changes when another one retires.
  const listed = data.playing ? directory.filter(entry => data.playing.has(entry.id)) : directory;
  directories.set(data, listed);
  return listed;
}

const grouped = (rows, key) => {
  const groups = new Map();
  for (const row of rows) { const value = key(row); if (!groups.has(value)) groups.set(value, []); groups.get(value).push(row); }
  return groups;
};

/** @returns {any} */
export function playerPage(data, id) {
  const directory = playerDirectory(data), entry = directory.find(p => p.id === id), slugs = new Map(directory.map(p => [p.id, p.slug]));
  const names = new Map(data.players.map(p => [p.id, knownAs(p.name)])), rows = observations(data.matches, id);
  const line = (label, picked, extra = {}) => ({label, ...summarise(picked), ...extra});
  const some = lines => lines.filter(row => row.bets);
  const bySurface = grouped(rows, r => r.surface), byYear = grouped(rows, r => r.date.slice(0, 4)), byTier = grouped(rows, r => r.tier), byRound = grouped(rows, r => r.round);
  const singleRounds = ROUNDS.filter(round => round.id !== 'late');
  let running = 0;
  const all = summarise(rows);
  return {
    player:{...data.players.find(p => p.id === id), name:entry.name}, slug:entry.slug, last:entry.last, first:rows[0].date, checkedAt:data.checkedAt, all,
    roles:[line('All matches', rows), line('As favourite', rows.filter(r => r.playerRole === 'favourite')), line('As underdog', rows.filter(r => r.playerRole === 'underdog')),
      line(`Betting against ${(data.words ?? MENS_WORDS).her}`, observations(data.matches, id, {side:'opponent'}))],
    surfaces:some(Object.entries(SURFACES).map(([key, label]) => line(label, bySurface.get(key) ?? []))),
    seasons:some(data.years.toReversed().map(year => line(String(year), byYear.get(String(year)) ?? []))),
    odds:some(ODDS_GROUPS.map(([label, low, high]) => line(label, rows.filter(r => r.odds >= low && r.odds < high)))),
    levels:some(Object.entries(data.tiers ?? TIERS).map(([key, label]) => line(label, byTier.get(key) ?? []))),
    rounds:some(singleRounds.map(round => line(round.label, round.codes.flatMap(code => byRound.get(code) ?? [])))),
    opponents:[...grouped(rows, r => r.opponent)].map(([key, picked]) => line(names.get(key), picked, {slug:slugs.get(key) ?? null}))
      .sort((a, b) => b.bets - a.bets || a.label.localeCompare(b.label)).slice(0, 10),
    tournaments:[...grouped(rows, r => r.tournament)].filter(([, picked]) => picked.length >= 5)
      .map(([key, picked]) => line(data.events.get(key), picked)).sort((a, b) => b.bets - a.bets || a.label.localeCompare(b.label)).slice(0, 10),
    moves:priceMoves(rows),
    curve:rows.map(r => running += r.profit), band:luckBand(rows), dates:rows.map(r => ({date:r.date})),
    latest:rows.slice(-10).reverse().map(r => ({id:r.id, date:r.date, opponent:names.get(r.opponent), slug:slugs.get(r.opponent) ?? null, surface:SURFACES[r.surface],
      tournament:data.events.get(r.tournament), round:ROUND_NAMES[r.round], opened:r.openPlayer, odds:r.odds, won:r.won, profit:r.profit})),
  };
}

/** Players ranked by profit in the newest year with enough of them on 30 or more matches, so January still shows last year.
 * @returns {{year:number,players:{name:string,slug:string,id:string,season:any,all:any}[]}} */
export function seasonRanking(data, enough = 20) {
  const listed = playerDirectory(data).map(entry => ({name:entry.name, slug:entry.slug, id:entry.id, rows:observations(data.matches, entry.id)}));
  let year = data.years.at(-1), players = [];
  for (year of data.years.toReversed()) {
    players = listed.map(({rows, ...entry}) => ({...entry, season:summarise(rows.filter(r => r.date.startsWith(String(year)))), all:summarise(rows)}))
      .filter(player => player.season.bets >= (data.minimum ?? PAGE_MINIMUM))
      .sort((a, b) => b.season.profit - a.season.profit || a.name.localeCompare(b.name, 'en-GB'));
    if (players.length >= enough) break;
  }
  return {year, players};
}

export const signed = (value, digits = 1) => { const text = value.toFixed(digits); return Number(text) > 0 ? `+${text}` : Number(text) === 0 ? text.replace('-', '') : text; };

/** @returns {{title:string,description:string,question:string,answer:string,luck:string,split:string}} */
export function pageCopy({player, all, roles, first, last}, words = MENS_WORDS) {
  const name = player.name, [, favourite, underdog, against] = roles, years = `${first.slice(0, 4)} to ${last.slice(0, 4)}`;
  const outcome = Math.abs(all.profit) < .05 ? 'broke even' : `${all.profit > 0 ? 'made a profit of' : 'lost'} ${Math.abs(all.profit).toFixed(1)} units, an ROI of ${signed(all.roi)}%`;
  // Under 30 matches there is no variance range, so nothing is said about it.
  const luck = !all.luck ? '' : {
    inside:`The return is within variance for these odds (${signed(all.luck.low)}% to ${signed(all.luck.high)}%), so it is not evidence of an edge.`,
    above:`The return is above variance for these odds (${signed(all.luck.low)}% to ${signed(all.luck.high)}%). It is still a past record, not a forecast.`,
    below:`The return is below variance for these odds (${signed(all.luck.low)}% to ${signed(all.luck.high)}%): the market rated ${words.her} higher than ${words.hers} results.`,
  }[all.luck.position];
  const split = favourite.bets >= 10 && underdog.bets >= 10
    ? `As favourite the return was ${signed(favourite.roi)}% from ${favourite.bets} matches, and as underdog ${signed(underdog.roi)}% from ${underdog.bets}. ` : '';
  return {
    title:`${name} betting record: ROI and odds`,
    description:`${name}: ${signed(all.roi)}% ROI over ${all.bets} ${words.tour} matches at recorded odds. See results by surface, season, opponent, tournament and price.`,
    question:`Is ${name} profitable to bet on?`,
    answer:`Backing ${name} with the same stake in all ${all.bets} ${words.tour} main-draw matches we hold odds for, ${years}, ${outcome}. ${words.she} won ${all.wins} and lost ${all.losses}. The odds implied about ${all.expectedWins.toFixed(0)} wins.`,
    luck,
    split:`${split}Backing ${words.hers} opponent every time returned ${signed(against.roi)}%.`,
  };
}
