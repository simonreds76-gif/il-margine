// One list of tools (src/lib/sport-tools.mjs) feeds the strip under an Atlas title, the top menu, the tools page and the
// page headers. Also: tour logos on every tennis switch, and the women's photo slot.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { SPORT_TOOLS, MATCHDAY_TOOLS, ATLAS_TOOLS, sportTool, toolStrip } from '../../src/lib/sport-tools.mjs';
import { TOUR_LINKS } from '../../src/components/return-atlas/tour-links.mjs';
import { decodeWta, WTA_TOURS } from '../../src/components/return-atlas/wta-data.mjs';
import { resolveTennisPortrait } from '../../src/lib/tennis-portrait.mjs';
import { countryFlag, NEUTRAL } from '../../src/lib/country-flag.mjs';
import { atlasPlayerPortrait } from '../../src/components/return-atlas/atlas-ui.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const text = (...parts) => fs.readFileSync(path.join(root, ...parts), 'utf8');
const onSite = url => fs.existsSync(path.join(root, 'public', url));

test('each tool is listed once, with a real page, a mark and short lines', () => {
  for (const key of ['id', 'href', 'title']) assert.equal(new Set(SPORT_TOOLS.map(tool => tool[key])).size, SPORT_TOOLS.length, key);
  for (const tool of SPORT_TOOLS) {
    assert.ok(fs.existsSync(path.join(root, 'src/app', tool.href, 'page.tsx')), tool.href);
    assert.ok(tool.line.length <= 32, tool.line);
    assert.match(text('src/components/ToolEmblem.tsx'), new RegExp(`"${tool.mark}"`));
    if (tool.image) assert.ok(onSite(tool.image), tool.image);
  }
});

test('the strip shows the page\'s own sport only, Matchday first and alone in the lead', () => {
  assert.deepEqual(toolStrip('football').map(item => item.tool.id), ['matchday', 'lab', 'aerial', 'penalties', 'football', 'managers']);
  assert.deepEqual(toolStrip('matchup').map(item => item.tool.id), ['tennis-matchday', 'matchup', 'tennis', 'players']);
  for (const id of ['football', 'managers', 'tennis', 'wta', 'matchup']) {
    const strip = toolStrip(id);
    assert.ok(strip.every(item => item.tool.sport === sportTool(id).sport));
    assert.deepEqual(strip.map(item => item.lead), strip.map((_, i) => i === 0));
    assert.equal(strip[0].label, 'Matchday');
  }
});

test('the marked tile is the page you are on, women\'s page included', () => {
  for (const id of ['football', 'managers', 'tennis', 'wta', 'matchup']) {
    const here = toolStrip(id).filter(item => item.here);
    assert.deepEqual(here.map(item => item.href), [sportTool(id).href]);
  }
});

test('the two Matchdays share one mark, a ticket, each with its own ball', () => {
  const [football, tennis] = MATCHDAY_TOOLS;
  assert.deepEqual([football.title, tennis.title], ['Football Matchday', 'Tennis Matchday']);
  assert.notEqual(football.image, tennis.image);
  for (const tool of MATCHDAY_TOOLS) {
    const svg = text('public', tool.image);
    assert.match(svg, /id="ticket"/, tool.id);
    assert.ok(!/<(script|image|foreignObject)|href=/i.test(svg), 'plain shapes only');
  }
});

test('the Return Atlas menu holds returns only, with the women\'s pages next to the men\'s', () => {
  const ids = ATLAS_TOOLS.map(tool => tool.id);
  assert.ok(MATCHDAY_TOOLS.every(tool => !ids.includes(tool.id)));
  assert.equal(ids.indexOf('wta'), ids.indexOf('tennis') + 1);
});

test('the menu, the tools page and the headers write no tool address of their own', () => {
  assert.doesNotMatch(text('src/components/GlobalNav.tsx'), /["']\/(tennis-matchday|football-atlas|manager-atlas|return-atlas|tennis-matchup)/);
  assert.doesNotMatch(text('src/lib/betting-tools.ts'), /["']\/(tennis-matchday|football-atlas|manager-atlas|return-atlas|tennis-matchup|fair-odds-lab|penalty-takers)/);
  for (const file of ['src/components/AtlasEditionNav.tsx', 'src/components/AtlasPageHeader.tsx', 'src/components/GlobalNav.tsx', 'src/lib/betting-tools.ts']) assert.match(text(file), /sport-tools\.mjs/);
});

test('tennis research pages carry no football links in the page', () => {
  for (const file of ['src/app/return-atlas/page.tsx', 'src/app/return-atlas/wta/page.tsx', 'src/app/tennis-matchup/page.tsx', 'src/app/tennis-matchday/page.tsx'])
    assert.doesNotMatch(text(file), /href[:=] ?\{?["']\/(football-atlas|manager-atlas|fair-odds-lab|penalty-takers|player-props)|<MatchdayPromo/, file);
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

// A photo is on file in one of two lists, never both and never neither: the free photos with their credit, or the
// photos Simone added while he asks the owner for permission. The second list keeps the page each one came from.
const pending = () => JSON.parse(text('src/data/player-photo-permissions.json'));
const onOneList = (photos, credits, waiting) => {
  assert.deepEqual(Object.keys(photos).sort(), [...Object.keys(credits), ...Object.keys(waiting)].sort());
  assert.deepEqual(Object.keys(credits).filter(id => Object.hasOwn(waiting, id)), [], 'no photo on both lists');
};
const waitingRow = (row, name, id) => {
  assert.equal(row.name, name, id + ' is this player on file');
  assert.match(row.source, /^https:\/\/[^\s]+$/, id + ' keeps the page it came from');
  assert.ok(row.rights.trim(), id + ' says what is known about its rights');
};

test('every women\'s photo is on our server under her own id, and is either free with a credit or waiting for permission', () => {
  const photos = JSON.parse(text('src/data/wta-portraits.json')).players, credits = JSON.parse(text('src/data/wta-photo-credits.json')).players, waiting = pending().wta;
  const release = JSON.parse(text('src/data/wta-atlas-release.json')), names = new Map();
  for (const tour of Object.values(release.tours)) for (const player of JSON.parse(text('public', tour.indexUrl)).players) names.set(player.id, player.name);
  onOneList(photos, credits, waiting);
  for (const [id, row] of Object.entries(photos)) {
    const credit = credits[id];
    assert.ok(names.has(id), id + ' is a player on file');
    assert.equal(row.url, `/players/wta/${id}.webp`);
    assert.ok(onSite(row.url), row.url);
    if (!credit) { waitingRow(waiting[id], names.get(id), id); continue; }
    assert.match(credit.source, /^https:\/\/commons\.wikimedia\.org\/wiki\/File:/, id);
    assert.match(credit.licence, /^(CC0|Public domain|CC BY(-SA)? [1-4]\.[05])/, id);
    assert.ok(credit.author.trim(), id + ' names the photographer');
    if (/^CC BY/.test(credit.licence)) assert.match(credit.licenceUrl, /^https:\/\/creativecommons\.org\/licenses\//, id);
  }
  const files = fs.existsSync(path.join(root, 'public/players/wta')) ? fs.readdirSync(path.join(root, 'public/players/wta')) : [];
  assert.equal(files.length, Object.keys(photos).length, 'no photo file that is on neither list');
});

test('every men\'s photo we host is under his own id with one name, and is either free with a credit or waiting for permission', () => {
  const photos = JSON.parse(text('src/data/atp-portraits.json')).players, credits = JSON.parse(text('src/data/atp-photo-credits.json')).players, waiting = pending().atp;
  const names = new Map(['return-atlas', 'challenger-atlas'].flatMap(file => JSON.parse(text('public', JSON.parse(text(`src/data/${file}-release.json`)).indexUrl)).players.map(p => [p.id, p.name])));
  onOneList(photos, credits, waiting);
  for (const [id, known] of Object.entries(photos)) {
    const credit = credits[id], own = {name:known[0], url:`/players/atp/${id}.webp`};
    assert.equal(names.get(id), known[0], id + ' is this player on file');
    assert.ok(onSite(own.url), own.url);
    // Our photo comes before the old one from another site, on the Atlas and wherever only his name is known.
    assert.deepEqual(atlasPlayerPortrait({id, name:own.name}, {[id]:{url:'https://a.espncdn.com/old.png'}}), {url:own.url});
    for (const name of known) assert.equal(resolveTennisPortrait(name)?.src, own.url, name);
    if (!credit) { waitingRow(waiting[id], known[0], id); continue; }
    assert.match(credit.source, /^https:\/\/commons\.wikimedia\.org\/wiki\/File:/, id);
    assert.match(credit.licence, /^(CC0|Public domain|CC BY(-SA)? [1-4]\.[05])/, id);
    assert.ok(credit.author.trim(), id + ' names the photographer');
    if (/^CC BY/.test(credit.licence)) assert.match(credit.licenceUrl, /^https:\/\/creativecommons\.org\/licenses\//, id);
  }
  assert.equal(fs.readdirSync(path.join(root, 'public/players/atp')).length, Object.keys(photos).length, 'no photo file that is on neither list');
});

test('photos waiting for permission are not shown as free: the credits page lists the credited ones only', () => {
  const waiting = pending();
  assert.ok(Object.keys(waiting.wta).length + Object.keys(waiting.atp).length > 0, 'the list is in use');
  const sources = [];
  const walk = dir => { for (const entry of fs.readdirSync(path.join(root, dir), {withFileTypes:true})) entry.isDirectory() ? walk(dir + '/' + entry.name) : sources.push(dir + '/' + entry.name); };
  walk('src/app'); walk('src/components'); walk('src/lib');
  for (const file of sources) if (/\.(tsx?|mjs|js)$/.test(file)) assert.doesNotMatch(text(file), /player-photo-permissions/, file);
});

test('photo credits stay off the player pages, in one closed list on the credits page', () => {
  for (const page of ['src/app/return-atlas/wta/players/[slug]/page.tsx', 'src/app/return-atlas/players/[slug]/page.tsx']) {
    assert.doesNotMatch(text(page), /photo-credits\.json/);
    assert.match(text(page), /href="\/return-atlas\/credits"/);
  }
  const credits = text('src/app/return-atlas/credits/page.tsx');
  assert.match(credits, /atp-photo-credits\.json/); assert.match(credits, /wta-photo-credits\.json/);
  assert.match(credits, /<details/); assert.doesNotMatch(credits, /<details[^>]* open/);
});

test('a man matched by his full name keeps a photo when we host our own copy, and it is our copy', () => {
  const fallbacks = JSON.parse(text('src/data/tip-tennis-portraits.json')).filter(row => row.atlasFallback === true && row.src);
  const photos = JSON.parse(text('src/data/atp-portraits.json')).players;
  const hosted = fallbacks.map(row => [row, Object.keys(photos).find(id => photos[id].includes(row.name))]).filter(([, id]) => id);
  assert.ok(hosted.length > 0, 'at least one name-matched player has our own photo');
  for (const [row, id] of hosted) assert.deepEqual(atlasPlayerPortrait({id:'another-id', name:row.name}, {}), {url:`/players/atp/${id}.webp`});
});

test('every women\'s player has her country\'s flag, except neutral players', () => {
  const release = JSON.parse(text('src/data/wta-atlas-release.json')), missing = new Set(), seen = new Set();
  for (const tour of Object.values(release.tours)) for (const player of JSON.parse(text('public', tour.indexUrl)).players) {
    const flag = countryFlag(player.country); seen.add(player.country);
    if (!flag) missing.add(player.country); else assert.ok(onSite(flag), flag);
  }
  assert.ok(seen.size > 50);
  // A new country from the daily refresh shows initials until its flag is added. It must stay rare.
  assert.ok([...missing].filter(code => !NEUTRAL.includes(code)).length <= 3, [...missing].join(' '));
  for (const code of NEUTRAL) assert.equal(countryFlag(code), null);
  assert.equal(countryFlag('GER'), '/flags/de.png');
  assert.equal(countryFlag(undefined), null);
});
