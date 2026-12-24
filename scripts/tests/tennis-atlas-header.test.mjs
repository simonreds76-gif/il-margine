// Tennis Atlas pages: tennis tools only under the title, tour logos on every switch, and the women's photo slot.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { toolRow } from '../../src/components/sport-tools.mjs';
import { TOUR_LINKS } from '../../src/components/return-atlas/tour-links.mjs';
import { decodeWta, WTA_TOURS } from '../../src/components/return-atlas/wta-data.mjs';
import { atlasPlayerPortrait } from '../../src/components/return-atlas/atlas-ui.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const text = (...parts) => fs.readFileSync(path.join(root, ...parts), 'utf8');
const onSite = url => fs.existsSync(path.join(root, 'public', url));
// research-tools.ts is the one list of tools. Read it as text: the test runner does not load TypeScript.
const tools = Object.fromEntries([...text('src/components/research-tools.ts').matchAll(/\{ id: '([^']+)', href: '([^']+)', label: '([^']+)', description: '([^']+)'/g)]
  .map(([, id, href, label, description]) => [id, {href, label, description}]));

test('tennis pages show the three tennis tools and no football tool', () => {
  for (const edition of ['tennis', 'matchup']) {
    const row = toolRow(edition);
    assert.deepEqual(row.map(item => item.id), ['tennis-matchday', 'tennis', 'matchup']);
    for (const item of row) {
      assert.ok(tools[item.id], item.id + ' is in research-tools.ts');
      assert.match(tools[item.id].href, /^\/(tennis-matchday|return-atlas|tennis-matchup)$/);
      assert.ok(item.label.length > 3 && item.label.length <= 16);
    }
  }
});

test('Matchday leads the row and says what it shows', () => {
  const [first, ...rest] = toolRow('tennis');
  assert.equal(first.id, 'tennis-matchday');
  assert.equal(first.lead, true);
  assert.ok(rest.every(item => !item.lead));
  assert.match(tools['tennis-matchday'].description, /match/i);
  assert.match(tools['tennis-matchday'].description, /stats/i);
});

test('the Matchday card has its own fixture-list picture, served by the site', () => {
  const [first] = toolRow('tennis');
  assert.match(first.image, /^\/tennis-matchday\/.+\.svg$/);
  assert.ok(onSite(first.image), first.image);
  const svg = text('public', first.image);
  assert.ok(!/<(script|image|foreignObject)|href=/i.test(svg), 'plain shapes only');
});

test('football pages keep their own navigation', () => {
  assert.equal(toolRow('football'), null);
  assert.equal(toolRow('managers'), null);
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
