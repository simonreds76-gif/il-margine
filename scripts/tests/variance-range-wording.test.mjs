// The band around a record is called its variance range. "Luck" stays only where people search for it.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { VARIANCE_RANGE, rangeLabel } from '../../src/lib/variance-range.mjs';

const read = path => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8');
const files = dir => readdirSync(new URL(`../../${dir}`, import.meta.url), { recursive: true }).filter(name => /\.(tsx?|mjs)$/.test(name)).map(name => `${dir}/${name}`);
const pages = [
  ...files('src/components/football-atlas'), ...files('src/components/return-atlas'), ...files('src/app/football-atlas'), ...files('src/app/manager-atlas'),
  ...files('src/app/return-atlas'), ...files('src/app/tennis-matchup'), 'src/components/PopularPlayers.tsx', 'src/components/LuckBar.tsx', 'src/components/HomeFixtures.tsx',
  'src/lib/manager-atlas-faq.ts', 'src/lib/tennis-matchup-faq.ts', 'src/lib/atlas-player-pages.mjs', 'src/lib/club-records.ts', 'src/lib/betting-tools.ts',
];
/** The question people type into Google, its short answer, and the page title Google already knows. */
const kept = ['Is a high ROI skill or luck?', 'Usually luck.', 'Football Club Betting Returns: ROI, Profit and Luck'];

test('the labels and the explanation are the agreed words', () => {
  assert.equal(VARIANCE_RANGE, 'Variance range: where 95 in 100 records like this would finish if the odds were right.');
  assert.deepEqual(rangeLabel, { inside: 'Within variance', above: 'Above variance', below: 'Below variance' });
});

test('no page uses luck as a label or in a sentence', () => {
  for (const file of pages) {
    let text = read(file).replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
    for (const words of kept) text = text.replaceAll(words, '');
    assert.doesNotMatch(text, /\b(?:luck (?:alone|range|explains?|can|could|usually|would)|(?:than|whether|what|within|inside|above|below|or|from|are|the|by|a) luck\b(?! *[?.&|=:]))/i, file);
  }
});

test('the question people search for, its answer and the page title stay', () => {
  for (const file of ['src/app/football-atlas/page.tsx', 'src/app/return-atlas/page.tsx', 'src/lib/manager-atlas-faq.ts']) {
    assert.ok(read(file).includes('Is a high ROI skill or luck?'), file);
    assert.ok(read(file).includes('Usually luck.'), file);
  }
  assert.ok(read('src/app/football-atlas/page.tsx').includes(kept[2]));
});

test('every page that shows the range explains it', () => {
  for (const file of ['src/components/football-atlas/FootballAtlasClient.tsx', 'src/components/football-atlas/ReturnsKit.tsx', 'src/components/football-atlas/ClubRecordPanel.tsx', 'src/app/manager-atlas/ManagerClient.tsx',
    'src/components/return-atlas/atlas-ui.mjs', 'src/app/return-atlas/players/page.tsx', 'src/app/return-atlas/players/[slug]/page.tsx', 'src/lib/tennis-matchup-faq.ts', 'src/components/PopularPlayers.tsx'])
    assert.match(read(file).replace(/^import.*$/gm, ''), /\bVARIANCE_RANGE\b/, file);
});
