import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {stripTypeScriptTypes} from 'node:module';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../'+path, import.meta.url));
const portraits = JSON.parse(read('public/manager-atlas/portraits.json'));
const identifiers = ['mgr-0142','mgr-0366','mgr-0689','mgr-0694','mgr-0695','mgr-0682','mgr-0685','mgr-0700'];
const code = read('src/lib/manager-photo.ts').toString()
  .replace(/^import [^;]+;/, '').replace('export function', 'function');
const photo = vm.runInNewContext(stripTypeScriptTypes(code)+'\nmanagerPhoto;', {portraits});
const board = JSON.parse(read('src/data/atlas-fixtures.json'));
for (const id of identifiers) {
  const manager = board.fixtures.flatMap(f=>[f.home.manager,f.away.manager]).find(m=>m?.id===id);
  assert.ok(manager, id + ' appears on Matchday');
  const item = portraits[id];
  assert.equal(photo(null, id), '/manager-atlas/portraits/'+id+'-commons.webp', id);
  assert.equal(photo(manager.portrait, id), item.file);
  assert.ok(item.credit && item.changes);
  assert.match(item.source, /^https:\/\/commons\.wikimedia\.org\/wiki\/File:/);
  assert.match(item.licenseUrl, /^https:\/\/creativecommons\.org\//);
  assert.equal(read('public'+item.file).toString('ascii', 8, 12), 'WEBP');
}
const existing = Object.values(portraits).find(p=>!identifiers.includes(p.id));
assert.equal(photo(existing.file, identifiers[0]), existing.file);
assert.equal(photo(null, 'unresolved'), null);
assert.equal(photo('https://example.test/unchecked.jpg', 'unresolved'), null);
console.log('8 Matchday portraits, credits and local WebP files verified; existing and unresolved cases preserved');
