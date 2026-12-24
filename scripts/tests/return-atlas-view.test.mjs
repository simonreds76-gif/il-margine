import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {decodeAtlas} from '../../src/components/return-atlas/decode.mjs';
import {challengerData} from '../../src/components/return-atlas/tour-data.mjs';
import {observations, summarise, addContext, leaderboard, ROUNDS} from '../../src/components/return-atlas/returns-core.mjs';
import {startingViews, viewForScope, viewToQuery, queryToView, describeView, RANKING_DEFAULTS, RECORD_DEFAULTS} from '../../src/components/return-atlas/atlas-view.mjs';
import {shareCardContent} from '../../src/components/return-atlas/share-card.mjs';

const match = (id, extra={}) => ({id, date:'2025-05-01', level:'ATP-main', status:'completed', surface:'clay', p1:'p', p2:'q', o1:2, o2:2, winner:'p', ...extra});
const context = {idLength:0, levels:['slam','masters'], events:[['wimbledon','Wimbledon'],['rome','Rome · Internazionali']],
  matches:[['a',0,4,0],['b',0,9,0],['c',1,12,1]]};
const ids = rows => rows.map(r => r.id);

test('level, round and tournament filter the record', () => {
  const {matches, events} = addContext([match('a'), match('b'), match('c'), match('d')], [context]);
  assert.deepEqual(ids(observations(matches,'p',{tier:'slam'})), ['a','b']);
  assert.deepEqual(ids(observations(matches,'p',{round:'qf'})), ['b']);
  assert.deepEqual(ids(observations(matches,'p',{round:'late'})), ['b','c']);
  assert.deepEqual(ids(observations(matches,'p',{tournament:'rome'})), ['c']);
  assert.equal(observations(matches,'p').length, 4);      // a match without details stays in the full record
  assert.equal(events.get('rome'), 'Rome · Internazionali');
});

test('a Challenger city never mixes with the ATP event of the same name', () => {
  const lower = {idLength:13, tour:'challenger', levels:['challenger'], events:[['rome','Rome']], matches:[['ch-0123456789',0,4,0]]};
  const {matches, events} = addContext([match('c'), match('ch-0123456789abcdef')], [context, lower]);
  assert.deepEqual(ids(observations(matches,'p',{tournament:'rome'})), ['c']);
  assert.deepEqual(ids(observations(matches,'p',{tournament:'c-rome'})), ['ch-0123456789abcdef']);
  assert.equal(events.get('c-rome'), 'Rome Challenger');
});

test('the opponent filter is the betting head to head, from either side', () => {
  const matches = [match('a'), match('b',{p2:'r',winner:'r'}), match('c',{p1:'q',p2:'p',winner:'q'})];
  assert.deepEqual(ids(observations(matches,'p',{opponent:'q'})), ['a','c']);
  assert.deepEqual(ids(observations(matches,'q',{opponent:'p'})), ['a','c']);
});

test('the last 12 months end on the day the archive was checked', () => {
  const matches = [match('a',{date:'2025-12-20'}), match('b',{date:'2025-12-21'}), match('c',{date:'2026-12-01'})];
  assert.deepEqual(ids(observations(matches,'p',{year:'last12',since:'2025-12-21'})), ['b','c']);
  assert.equal(leaderboard(matches,[{id:'p',name:'P'}],{minimum:0,year:'last12',since:'2025-12-21'})[0].bets, 2);
});

test('every round code in the saved archive has a name, and every match has details', () => {
  const json = f => JSON.parse(fs.readFileSync(new URL('../../'+f, import.meta.url)));
  const pointer = json('src/data/return-atlas-opening.json').context, codes = new Set(ROUNDS.flatMap(r => r.codes));
  for (const [tour,file,decode] of [['atp','return-atlas-release.json',decodeAtlas],['challenger','challenger-atlas-release.json',challengerData]]) {
    const release = json('src/data/'+file), data = decode(json('public'+release.indexUrl), release.checkedAt);
    const {matches} = addContext(data.matches, [json('public'+pointer[tour].url)]);
    assert.ok(matches.every(m => m.tier && codes.has(m.round) && m.tournament), tour);
    const named = ROUNDS.filter(r => r.id !== 'late').flatMap(r => r.codes);
    assert.equal(new Set(named).size, named.length);
  }
});

const known = {players:new Set(['p','q']), years:[2024,2025]};
test('a link carries only what differs from the defaults', () => {
  assert.equal(viewToQuery(RANKING_DEFAULTS, RANKING_DEFAULTS).toString(), '');
  assert.equal(viewToQuery({...RECORD_DEFAULTS, year:'2025', surface:'clay', side:'opponent'}, RECORD_DEFAULTS).toString(), 'year=2025&surface=clay&side=against');
});

test('every filter survives a trip through the link', () => {
  const ranking = {...RANKING_DEFAULTS, year:'last12', surface:'grass', role:'underdog', side:'opponent', oddsRange:'2.00-2.20', minimum:10,
    activity:'all', sort:'winsAbove', direction:'asc', tier:'slam', round:'late', tournament:'c-biella'};
  assert.deepEqual({...RANKING_DEFAULTS, ...queryToView('?'+viewToQuery(ranking, RANKING_DEFAULTS), known)}, ranking);
  const record = {...RECORD_DEFAULTS, role:'favourite', oddsRange:'custom', oddsMin:'1.21', oddsMax:'', opponent:'q'};
  assert.deepEqual({...RECORD_DEFAULTS, ...queryToView('?'+viewToQuery(record, RECORD_DEFAULTS), known)}, record);
});

test('a broken or edited link falls back to the defaults, part by part', () => {
  assert.deepEqual(queryToView('?year=1999&surface=clay&role=x&odds=9-2&min=7&level=<b>&round=zz&event=%3Cscript%3E&vs=nobody&sort=__proto__', known), {surface:'clay'});
});

test('the view reads as one plain line', () => {
  const events = new Map([['rome','Rome · Internazionali']]), name = id => ({q:'Carlos Alcaraz'})[id];
  assert.equal(describeView({...RECORD_DEFAULTS}, {events, name, range:'2021–2026'}), '2021–2026');
  assert.equal(describeView({...RECORD_DEFAULTS, year:'last12', surface:'clay', tier:'masters', round:'qf', tournament:'rome', opponent:'q', oddsRange:'1.50-1.80'}, {events, name, range:''}),
    'Last 12 months · Clay · Masters 1000 · Quarter-finals · Rome · Internazionali · vs Carlos Alcaraz · Odds 1.50–1.80');
});

test('the share card says what was bet, on how many matches, and whether it is in the variance range', () => {
  const rows = observations(Array.from({length:30}, (_,i) => match(String(i).padStart(2,'0'), {winner:i<17?'p':'q'})),'p');
  const card = shareCardContent({name:'Ben Shelton', role:'favourite', side:'opponent', summary:summarise(rows), view:'2021–2026 · Clay', scope:'ATP'});
  assert.equal(card.title, 'Ben Shelton');
  assert.equal(card.bet, 'Betting against him as favourite');
  assert.equal(card.roi, '+13.3%'); assert.equal(card.tone, 'positive');
  assert.deepEqual(card.stats, [['Bets','30'],['Won–lost','17–13'],['Profit','+4.0u'],['Wins vs expected','+2.0']]);
  assert.equal(card.verdict, 'Within variance');
  assert.equal(card.footer, '1u per match at recorded odds. Past results, not a forecast. 18+');
  assert.equal(shareCardContent({name:'X', role:'all', side:'player', summary:summarise(rows.slice(0,5)), view:'', scope:'ATP'}).verdict, 'Too few bets to judge');
});

test('a player link filters that record and leaves the ranking alone', () => {
  const player = startingViews('?player=p&surface=clay&event=rome&role=underdog', {...known, ids:['p']});
  assert.deepEqual(player, {ranking:{}, record:{surface:'clay', tournament:'rome', role:'underdog'}});
  const ranking = startingViews('?surface=clay&min=10', {...known, ids:[]});
  assert.deepEqual(ranking, {ranking:{surface:'clay', minimum:10}, record:{}});
});

test('changing tour drops filters that tour does not have', () => {
  const view = {...RANKING_DEFAULTS, surface:'clay', tier:'slam', tournament:'rome'};
  assert.deepEqual(viewForScope(view, 'Challenger'), {...view, tier:'all', tournament:'all'});
  assert.deepEqual(viewForScope(view, 'ATP + Challenger'), view);
  assert.deepEqual(viewForScope({...view, tier:'challenger', tournament:'c-biella'}, 'ATP'), {...view, tier:'all', tournament:'all'});
});
