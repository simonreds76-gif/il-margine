'use strict';

const fs = require('node:fs');
const path = require('node:path');
const {randomUUID} = require('node:crypto');
const {gzipSync, gunzipSync} = require('node:zlib');

const HOUR = 3_600_000;
const PAUSE_MS = 1500;
const ORIGIN = 'https://www.statshub.com';
const CUP_IDS = [7, 679, 17015];
const DOMESTIC_IDS = [1, 4, 33, 36, 42];
const COMPETITIONS = new Set([...DOMESTIC_IDS, 1462, ...CUP_IDS]);
const MARKETS = new Map([
  [50921, ['shots', 'shots']],
  [50538, ['onTargetScoringAttempt', 'shots_on_target']],
  [177759, ['fouls', 'fouls_committed']],
  [177868, ['wasFouled', 'fouls_won']],
]);
const STOPS = new Set(['SIGN_IN', 'ACCESS_DENIED', 'RATE_LIMIT']);
const emptyState = () => ({resumeAt: 0, cups: {}, filterDisabled: false, filterVerified: false, completed: {}});
const stamp = time => new Date(time).toISOString();
const fixtureKey = fixture => String(fixture.id) + '-' + fixture.start;
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

function marketFor(value) {
  const text = String(value);
  for (const [id, [provider, market]] of MARKETS) {
    if (text === String(id) || text === provider) return {id, market};
  }
  return null;
}

function slotFor(fixture, now) {
  const kickoff = fixture.start * 1000;
  const begin = kickoff - 168 * HOUR;
  const finish = kickoff - 48 * HOUR;
  if (!/^\d{1,20}$/.test(String(fixture.id)) || !Number.isSafeInteger(kickoff) ||
      !COMPETITIONS.has(Number(fixture.tournamentId)) || !(now >= begin && now < finish)) return null;
  const slot = Math.floor((now - begin) / (6 * HOUR));
  const target = begin + slot * 6 * HOUR;
  return {target, offsetHours: -168 + slot * 6, finish: Math.min(finish, target + 6 * HOUR)};
}

function load(file, fallback) {
  try {
    const bytes = fs.readFileSync(file);
    return JSON.parse((file.endsWith('.gz') ? gunzipSync(bytes) : bytes).toString('utf8'));
  } catch (error) {
    if (error.code === 'ENOENT') return fallback;
    throw error;
  }
}

function write(file, value) {
  fs.mkdirSync(path.dirname(file), {recursive: true});
  const temp = file + '.' + randomUUID() + '.tmp';
  const bytes = Buffer.from(JSON.stringify(value));
  try {
    fs.writeFileSync(temp, file.endsWith('.gz') ? gzipSync(bytes) : bytes);
    fs.renameSync(temp, file);
  } finally {
    fs.rmSync(temp, {force: true});
  }
}

function fixtureFile(folder, fixture) {
  return path.join(folder, 'fixtures', fixtureKey(fixture) + '.json.gz');
}

function readFixture(folder, fixture) {
  return load(fixtureFile(folder, fixture), {
    capture_kind: 'opening-props', fixture, slots: [], quotes: [],
  });
}

function candidates(fixtures, state, now) {
  const cups = Object.values(state.cups).flatMap(calendar => calendar.fixtures);
  const upcoming = new Map(fixtures.concat(cups).map(f => [String(f.id), f]));
  const priority = f => f.start * 1000 - 48 * HOUR;
  return [...upcoming.values()].filter(f => {
    const slot = slotFor(f, now);
    if (!slot) return false;
    return state.completed?.[fixtureKey(f)] !== slot.target;
  }).sort((a, b) => priority(a) - priority(b));
}

function due(fixtures, folder, now = Date.now()) {
  const state = load(path.join(folder, 'state.json'), emptyState());
  return now >= state.resumeAt && (CUP_IDS.some(cup => now - (state.cups[cup]?.at || 0) >= 6 * HOUR) ||
    candidates(fixtures, state, now).length > 0);
}

function propsUrl(fixture, page, filterParam, filterId, baseUrl) {
  const url = new URL(baseUrl(fixture.id, page), ORIGIN);
  if (filterParam) url.searchParams.set(filterParam, MARKETS.get(filterId)[0]);
  return url.pathname + url.search;
}

async function requestOnce(page, url, body, deadline) {
  return page.evaluate(async ({url, body, deadline, origin}) => {
    const now = Date.now();
    if (location.origin !== origin || /sign.?in|login/i.test(location.pathname) ||
        [...document.querySelectorAll('a,button,[role=button]')].some(e => e.getClientRects().length &&
          /^(log in|sign in|login)$/i.test((e.getAttribute('aria-label') || e.innerText || '').trim()))) {
      return {at: now, error: 'SIGN_IN', attempted: false};
    }
    if (deadline <= now) return {at: now, error: 'WINDOW_EXPIRED', attempted: false};
    try {
      const res = await fetch(url, {method: body ? 'POST' : 'GET', credentials: 'include', redirect: 'manual',
        ...(body ? {headers: {'content-type': 'application/json'}, body: JSON.stringify(body)} : {}),
        signal: AbortSignal.timeout(Math.min(30_000, deadline - now))});
      if (res.status === 401 || res.type === 'opaqueredirect') return {at: Date.now(), error: 'SIGN_IN'};
      if (res.status === 403) return {at: Date.now(), error: 'ACCESS_DENIED'};
      if (res.status === 429) {
        const header = res.headers.get('retry-after') || '';
        const seconds = /^\d+$/.test(header) ? Number(header) : Math.ceil((Date.parse(header) - Date.now()) / 1000);
        return {at: Date.now(), error: 'RATE_LIMIT', retrySeconds: Number.isFinite(seconds) ? Math.max(60, seconds) : 60};
      }
      if (!res.ok) return {at: Date.now(), error: res.status === 400 || res.status === 422 ? 'FILTER_REJECTED' : 'READ_FAILED'};
      if (!(res.headers.get('content-type') || '').includes('json')) return {at: Date.now(), error: 'SIGN_IN'};
      return {data: await res.json(), at: Date.now()};
    } catch {
      return {at: Date.now(), error: 'READ_FAILED'};
    }
  }, {url, body, deadline, origin: ORIGIN});
}

function pageData(result, fixture) {
  const list = result.data?.data;
  const pagination = result.data?.pagination;
  if (!Array.isArray(list) || !/^\d+$/.test(String(pagination?.totalCount)) ||
      !/^\d+$/.test(String(pagination?.totalPages))) return {error: 'INVALID_PAGE'};
  const total = Number(pagination.totalCount);
  const pages = Number(pagination.totalPages);
  if (!Number.isSafeInteger(total) || !Number.isSafeInteger(pages) || pages > 250 || list.length > total ||
      (pages === 0 && total !== 0)) return {error: 'INVALID_PAGE'};
  if (list.some(row => String(row?.eventId) !== String(fixture.id))) return {error: 'MIXED_FIXTURE'};
  return {list, total, pages};
}

function quoteKey(row) {
  return JSON.stringify([row.book, row.player_id ?? [row.player, row.team], row.market, row.line, row.side]);
}

function appendQuotes(record, list, at) {
  for (const row of list) {
    const market = marketFor(row.statType);
    const side = String(row.oddsType).toLowerCase();
    const line = Number(row.line);
    if (!market || !['over', 'under'].includes(side) || row.line == null || row.line === '' ||
        !Number.isFinite(line) || (row.playerId == null && !row.playerName)) continue;
    const bookmakers = row.allBookmakerOdds ?? row.bookmakers;
    for (const quote of Array.isArray(bookmakers) ? bookmakers : []) {
      const price = Number(quote?.oddsValue);
      if (typeof quote?.bookmakerName !== 'string' || !quote.bookmakerName.trim() ||
          !Number.isFinite(price) || price <= 1) continue;
      record.quotes.push({
        captured_at: stamp(at), book: quote.bookmakerName, player_id: row.playerId == null ? null : String(row.playerId),
        player: row.playerName || null, team: row.teamName || null, market: market.market, line, side, price,
      });
    }
  }
  const firstSeen = new Map();
  for (const quote of record.quotes) {
    const key = quoteKey(quote);
    const previous = firstSeen.get(key);
    if (!previous || quote.captured_at < previous.captured_at) firstSeen.set(key, quote);
  }
  for (const quote of record.quotes) {
    const first = firstSeen.get(quoteKey(quote));
    quote.first_seen_at = first.captured_at;
    quote.first_seen_price = first.price;
  }
}

async function readUnfiltered(read, baseUrl, fixture, slot, record, save) {
  let observed = 0;
  let total, pages;
  for (let page = 1; page === 1 || page <= pages; page++) {
    const result = await read(propsUrl(fixture, page, null, null, baseUrl), null, slot.finish, 'props');
    if (result.error) return result;
    const parsed = pageData(result, fixture);
    if (parsed.error) return parsed;
    if (page === 1) ({total, pages} = parsed);
    observed += parsed.list.length;
    appendQuotes(record, parsed.list, result.at);
    save();
    if (parsed.total !== total || parsed.pages !== pages || (observed < total && !parsed.list.length)) {
      return {error: 'INCOMPLETE_PAGINATION'};
    }
  }
  return observed === total ? {done: true} : {error: 'INCOMPLETE_PAGINATION'};
}

async function collectFixture(folder, fixture, slot, state, filterParam, read, baseUrl) {
  const record = readFixture(folder, fixture);
  let saved = record.slots.find(row => row.target === slot.target);
  if (!saved) {
    saved = {target: slot.target, offset_hours: slot.offsetHours, markets: [], done: false};
    record.slots.push(saved);
  }
  const save = () => write(fixtureFile(folder, fixture), record);
  if (saved.done) return {};
  if (filterParam && !state.filterDisabled) {
    for (const id of MARKETS.keys()) {
      if (saved.markets.includes(id)) continue;
      const result = await read(propsUrl(fixture, 1, filterParam, id, baseUrl), null, slot.finish, 'props');
      if (result.error && result.error !== 'FILTER_REJECTED') return result;
      const parsed = pageData(result, fixture);
      if (parsed.error === 'MIXED_FIXTURE') return parsed;
      if (parsed.error || parsed.pages > 1 || parsed.total !== parsed.list.length ||
          parsed.list.some(row => marketFor(row.statType)?.id !== id)) {
        state.filterDisabled = true;
        break;
      }
      appendQuotes(record, parsed.list, result.at);
      if (parsed.list.length) state.filterVerified = true;
      saved.markets.push(id);
      save();
    }
    if (state.filterVerified && saved.markets.length === MARKETS.size) {
      saved.done = true;
      save();
      return {};
    }
  }
  const result = await readUnfiltered(read, baseUrl, fixture, slot, record, save);
  saved.done = result.done === true;
  if (!state.filterVerified && filterParam && saved.done && record.quotes.some(quote =>
    Date.parse(quote.captured_at) >= slot.target)) state.filterDisabled = true;
  save();
  return result;
}

function cupFixtures(data, cup) {
  if (!Array.isArray(data?.data)) return null;
  return data.data.filter(f => {
    const advertised = f.uniqueTournamentId ?? f.uniqueTournament?.id;
    return f.status === 'notstarted' && (advertised == null || Number(advertised) === cup) &&
      Number.isSafeInteger(Number(f.tournamentId)) && !DOMESTIC_IDS.includes(Number(f.tournamentId));
  }).map(f => ({id: String(f.id), start: Number(f.startTime), tournamentId: cup, stageId: Number(f.tournamentId),
    home: f.homeTeamName, away: f.awayTeamName}));
}

async function captureDue(page, fixtures, folder, {
  now = Date.now, pause = wait, request = requestOnce, baseUrl = defaultPropsUrl,
  filterParam = null, discoverCups = false, runLimit = 10,
} = {}) {
  const stateFile = path.join(folder, 'state.json');
  const state = load(stateFile, emptyState());
  const started = now();
  if (started < state.resumeAt) return {reads: 0, fixtures: 0, paused: true};
  fs.mkdirSync(folder, {recursive: true});
  let reads = 0;
  let captured = 0;
  let outcome = {};
  const read = async (url, body, deadline, kind) => {
    if (reads) await pause(PAUSE_MS);
    if (now() >= deadline) return {error: 'WINDOW_EXPIRED'};
    let result;
    try {
      result = await request(page, url, body, deadline);
    } catch {
      result = {error: 'READ_FAILED', at: now()};
    }
    if (result.attempted !== false) {
      reads++;
      fs.appendFileSync(path.join(folder, 'reads.jsonl'), JSON.stringify({at: stamp(result.at), kind}) + '\n');
    }
    return (!result.error && result.at >= deadline) ? {error: 'WINDOW_EXPIRED'} : result;
  };
  try {
    if (discoverCups) {
      for (const cup of CUP_IDS) {
        if (started - (state.cups[cup]?.at || 0) < 6 * HOUR) continue;
        // The feed can return the current stage ID without the parent competition ID.
        outcome = await read('/api/tournament/upcoming-fixtures-multi', {uniqueTournamentIds: [cup], days: 7},
          now() + 30_000, 'calendar');
        if (outcome.error) break;
        const collected = cupFixtures(outcome.data, cup);
        if (!collected) {
          outcome = {error: 'CALENDAR_SCHEMA'};
          break;
        }
        state.cups[cup] = {at: outcome.at, fixtures: collected};
      }
    }
    if (!outcome.error) {
      for (const fixture of candidates(fixtures, state, now()).slice(0, runLimit)) {
        const slot = slotFor(fixture, now());
        if (!slot) continue;
        outcome = await collectFixture(folder, fixture, slot, state, filterParam, read, baseUrl);
        if (outcome.error && outcome.error !== 'WINDOW_EXPIRED') break;
        if (!outcome.error) {
          (state.completed ||= {})[fixtureKey(fixture)] = slot.target;
          captured++;
        }
      }
    }
  } finally {
    if (outcome.error && outcome.error !== 'WINDOW_EXPIRED') {
      const delay = outcome.error === 'RATE_LIMIT' ? Math.max(60, outcome.retrySeconds || 60) * 1000 :
        STOPS.has(outcome.error) ? 30 * 60_000 : 5 * 60_000;
      state.resumeAt = now() + delay;
    }
    for (const [id, target] of Object.entries(state.completed || {})) {
      if (target < now() - 7 * 24 * HOUR) delete state.completed[id];
    }
    write(stateFile, state);
  }
  const filter = state.filterDisabled ? 'paged' : state.filterVerified ? 'verified' : 'unverified';
  return {reads, fixtures: captured, filter, ...(outcome.error ? {error: outcome.error} : {})};
}

function defaultPropsUrl(id, page) {
  return '/api/props/screener?' + new URLSearchParams({eventIds: id, games: id, page: String(page),
    pageSize: '1000', perPage: '1000'});
}

function weekReport(folder, start) {
  const end = start + 7 * 24 * HOUR;
  const inside = at => Date.parse(at) >= start && Date.parse(at) < end;
  const day = new Intl.DateTimeFormat('en-CA', {timeZone: 'Europe/London', dateStyle: 'short'});
  const days = new Map();
  for (let date = start; date < end; date += 24 * HOUR) days.set(day.format(date), 0);
  let reads = 0;
  const log = path.join(folder, 'reads.jsonl');
  if (fs.existsSync(log)) {
    for (const row of fs.readFileSync(log, 'utf8').split('\n').filter(Boolean).map(line => JSON.parse(line))) {
      if (!inside(row.at)) continue;
      const date = day.format(new Date(row.at));
      days.set(date, (days.get(date) || 0) + 1);
      reads++;
    }
  }
  let bookLines = 0;
  const pricedFixtures = new Set();
  const byBook = Object.create(null);
  const records = path.join(folder, 'fixtures');
  if (fs.existsSync(records)) {
    for (const file of fs.readdirSync(records).filter(name => name.endsWith('.json.gz'))) {
      const document = load(path.join(records, file));
      const keys = new Set();
      for (const quote of document.quotes) {
        if (!inside(quote.first_seen_at)) continue;
        const key = quoteKey(quote);
        if (keys.has(key)) continue;
        keys.add(key);
        const section = byBook[quote.book] ||= {};
        section[quote.market] = (section[quote.market] || 0) + 1;
      }
      if (keys.size) pricedFixtures.add(String(document.fixture.id));
      bookLines += keys.size;
    }
  }
  return {start: stamp(start), end: stamp(end), reads, reads_by_uk_date: Object.fromEntries(days),
    coverage: {fixtures: pricedFixtures.size, book_lines: bookLines, by_book_and_market: byBook}};
}

if (require.main === module) {
  const [command, folder, from] = process.argv.slice(2);
  const start = Date.parse(from);
  if (command !== '--report' || !folder || !/(?:Z|[+-]\d\d:\d\d)$/.test(from || '') || !Number.isFinite(start)) {
    console.error('Usage: node statshub-opening-props.cjs --report <folder> <start timestamp with offset>');
    process.exitCode = 2;
  } else console.log(JSON.stringify(weekReport(folder, start), null, 2));
}

module.exports = {captureDue, due, readFixture, slotFor, weekReport};
