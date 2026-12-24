// Atlas pages: each sport's own tool cards under the title with Matchday first, the top menu's two Matchdays,
// tour logos on every tennis switch, and the women's photo slot.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { toolRow, sportOf } from '../../src/components/sport-tools.mjs';
import { MATCHDAY_LINKS, ATLAS_LINKS } from '../../src/components/nav-links.mjs';
import { TOUR_LINKS } from '../../src/components/return-atlas/tour-links.mjs';
import { decodeWta, WTA_TOURS } from '../../src/components/return-atlas/wta-data.mjs';
import { atlasPlayerPortrait } from '../../src/components/return-atlas/atlas-ui.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const text = (...parts) => fs.readFileSync(path.join(root, ...parts), 'utf8');
const onSite = url => fs.existsSync(path.join(root, 'public', url));
// research-tools.ts is the one list of tools. Read it as text: the test runner does not load TypeScript.
const tools = Object.fromEntries([...text('src/components/research-tools.ts').matchAll(/\{ id: '([^']+)', href: '([^']+)', label: '([^']+)', description: '([^']+)', image: '([^']+)'/g)]
  .map(([, id, href, label, description, image]) => [id, {href, label, description, image}]));

const ROWS = {
  football: {editions:['football', 'managers'], ids:['matchday', 'football', 'managers', 'aerial'], href:/^\/(football-atlas|manager-atlas|fair-odds-lab)(\/|$)/},
  tennis: {editions:['tennis', 'matchup'], ids:['tennis-matchday', 'tennis', 'matchup'], href:/^\/(tennis-matchday|return-atlas|tennis-matchup)$/},
};

test('every Atlas page shows its own sport\'s tools and no other sport\'s', () => {
  assert.equal(Object.keys(tools).length, 7, 'every tool in research-tools.ts is read');
  for (const [sport, expected] of Object.entries(ROWS)) for (const edition of expected.editions) {
    const row = toolRow(edition);
    assert.equal(sportOf(edition), sport);
    assert.deepEqual(row.map(item => item.id), expected.ids);
    assert.ok(row.some(item => item.id === edition), edition + ' is one of its own cards');
    for (const item of row) {
      assert.match(tools[item.id].href, expected.href);
      assert.ok(item.label.length > 3 && item.label.length <= 16);
      assert.ok(onSite(tools[item.id].image), tools[item.id].image);
    }
  }
  assert.equal(toolRow('aerial'), null);
});

test('Matchday leads each row and says what it shows', () => {
  for (const edition of ['football', 'tennis']) {
    const [first, ...rest] = toolRow(edition);
    assert.equal(first.label, 'Matchday');
    assert.equal(first.lead, true);
    assert.ok(rest.every(item => !item.lead));
  }
  assert.match(tools['tennis-matchday'].description, /match/i);
  assert.match(tools['tennis-matchday'].description, /stats/i);
  assert.match(tools.matchday.description, /fixtures/i);
});

test('the two Matchdays share one mark, a ticket, each with its own ball', () => {
  assert.notEqual(tools.matchday.image, tools['tennis-matchday'].image);
  for (const id of ['matchday', 'tennis-matchday']) {
    const svg = text('public', tools[id].image);
    assert.match(svg, /id="ticket"/, id + ' is drawn on the ticket');
    assert.ok(!/<(script|image|foreignObject)|href=/i.test(svg), 'plain shapes only');
  }
});

test('the top menu keeps the two Matchdays together and apart from the returns archives', () => {
  assert.deepEqual(MATCHDAY_LINKS.map(link => [link.href, link.label]), [[tools.matchday.href, 'Football Matchday'], [tools['tennis-matchday'].href, 'Tennis Matchday']]);
  for (const link of MATCHDAY_LINKS) { assert.ok(link.description.length > 10); assert.ok(onSite(link.image), link.image); }
  const matchdays = new Set(MATCHDAY_LINKS.map(link => link.href));
  assert.ok(ATLAS_LINKS.every(link => !matchdays.has(link.href)), 'no Matchday inside the Return Atlas menu');
  assert.ok(ATLAS_LINKS.every(link => link.sport === 'football' || link.sport === 'tennis'));
  const hrefs = [...MATCHDAY_LINKS, ...ATLAS_LINKS].map(link => link.href);
  assert.equal(new Set(hrefs).size, hrefs.length, 'no page is listed twice');
});

test('the women\'s pages are in the top menu, next to the men\'s', () => {
  const tennis = ATLAS_LINKS.filter(link => link.sport === 'tennis').map(link => link.href);
  assert.ok(tennis.indexOf('/return-atlas/wta') === tennis.indexOf('/return-atlas') + 1);
});

test('the menu component reads its links from the one list', () => {
  const source = text('src/components/GlobalNav.tsx');
  assert.match(source, /from "\.\/nav-links\.mjs"/);
  assert.ok(!/["']\/(tennis-matchday|football-atlas\/fixtures)["']/.test(source), 'no Matchday address is written in the component');
});

test('men and women are told apart by the tour logos the site already has', () => {
  assert.deepEqual(TOUR_LINKS.map(link => [link.id, link.href, link.tour]), [['men', '/return-atlas', 'ATP'], ['women', '/return-atlas/wta', 'WTA']]);
  for (const link of TOUR_LINKS) assert.ok(onSite(link.logo), link.logo);
});

test('WTA Tour and WTA 125 carry the WTA logo, and WTA 125 says what it is', () => {
  assert.deepEqual(WTA_TOURS.map(tour => [tour.id, tour.label]), [['main', 'WTA Tour'], ['125', 'WTA 125']]);
  for (const tour of WTA_TOURS) assert.ok(onSite(tour.logo), tour.logo);
  assert.equal(WTA_TOURS[0].tag, undefined);
  assert.equal(WTA_TOURS[1].tag, '125');
  assert.match(WTA_TOURS[1].note, /second tier/i);
  assert.match(WTA_TOURS[1].note, /Challenger/);
});

const index = () => ({
  schema:1, tour:'WTA', surfaces:['outdoor-hard'], levels:['slam','w1000','finals','tour','125'], sources:['Pinnacle closing price (Valuebetennis)'],
  players:[{id:'wta-10', name:'Aryna Sabalenka', country:'BLR', index:0, initials:'AS'}, {id:'wta-11', name:'Iga Swiatek', country:'POL', index:1, initials:'IS'}],
  editions:[{id:'1', event:'Miami Open - Miami', name:'Miami Open - Miami', family:'miami', year:2024, surface:'outdoor-hard', level:'w1000', first:'2024-03-19', last:'2024-03-30', completed:1, void:0, finalPlayed:true}],
  scores:['6-4 6-4'], matches:[['w-a', '2024-03-22', 0, 1, 0, 0, 5, 0, 1.5, 2.7, 1.6, 2.45, 1.44, 2.75, 0]],
  eligible:[], metadata:{matches:1, years:[2024], through:'2024-03-30', coverage:{}, counts:{}, books:{pinnacle:{label:'Pinnacle', kind:'closing', source:'x', first:'2024-03-22', last:'2024-03-22', matches:1}}},
});

test('a women\'s photo is shown only for the exact women\'s id it was saved under', () => {
  const data = decodeWta(index(), 'pinnacle', null, {'wta-10': {url:'/players/wta/10.webp'}, 'wta-999': {url:'/players/wta/999.webp'}, '10': {url:'/men.webp'}});
  assert.deepEqual(data.portraits, {'wta-10': {url:'/players/wta/10.webp'}});
  assert.deepEqual(decodeWta(index(), 'pinnacle', null).portraits, {});
});

test('a woman never borrows a man\'s photo by name', () => {
  const namesake = JSON.parse(text('src/data/tip-tennis-portraits.json')).find(row => row.atlasFallback === true && row.src);
  assert.ok(namesake, 'the men\'s list has a name-matched photo to test against');
  assert.ok(atlasPlayerPortrait({id:'x', name:namesake.name}, {}), 'men: the name fallback still works');
  assert.equal(atlasPlayerPortrait({id:'wta-1', name:namesake.name}, {}, false), null);
  assert.deepEqual(atlasPlayerPortrait({id:'wta-1', name:namesake.name}, {'wta-1': {url:'/a.webp'}}, false), {url:'/a.webp'});
});

test('the saved women\'s photo list is keyed by women\'s ids only', () => {
  const saved = JSON.parse(text('src/data/wta-portraits.json'));
  for (const [id, row] of Object.entries(saved.players)) {
    assert.match(id, /^wta-\d+$/);
    assert.ok(row.url && row.source, id + ' has a picture and says where it is from');
  }
});
