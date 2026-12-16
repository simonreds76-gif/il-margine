import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../../' + path, import.meta.url), 'utf8');
const executable = path => stripTypeScriptTypes(read(path)
  .replace(/^import [^;]+;[ \t]*$/gm, '')
  .replace(/^export /gm, ''));

test('homepage resolves a registered manager ID when the fixture portrait is missing', () => {
  const portraits = JSON.parse(read('public/manager-atlas/portraits.json'));
  const footballHomeFeed = vm.runInNewContext(
    executable('src/lib/manager-photo.ts') + '\n' +
    executable('src/lib/home-fixtures.ts') + '\nfootballHomeFeed;',
    { portraits },
  );
  const record = { meetings: 0, results: null };
  const home = { name: 'Frosinone', crest: null, manager: { id: 'mgr-0408', name: 'Massimiliano Alvini', portrait: null } };
  const away = { name: 'Lazio', crest: null, manager: { id: 'unknown', name: 'Other manager', portrait: null } };
  const board = { fixtures: [{ id: 'frosinone-lazio', league: 'serie-a', home, away, clubs: record, managers: record }] };
  const [alvini, unknown] = footballHomeFeed(board).fixtures[0].managers.sides;
  assert.equal(alvini.name, 'Massimiliano Alvini');
  assert.equal(alvini.image, '/manager-atlas/portraits/mgr-0408-local.webp');
  assert.equal(unknown.image, null);
});
