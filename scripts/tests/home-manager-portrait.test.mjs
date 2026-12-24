import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../../' + path, import.meta.url), 'utf8');
const executable = path => stripTypeScriptTypes(read(path)
  .replace(/^import [^;]+;[ \t]*$/gm, '')
  .replace(/^export /gm, ''));

test('a registered manager ID finds his photo when the fixture has none', () => {
  const portraits = JSON.parse(read('public/manager-atlas/portraits.json'));
  const managerPhoto = vm.runInNewContext(executable('src/lib/manager-photo.ts') + '\nmanagerPhoto;', { portraits });
  assert.equal(managerPhoto(null, 'mgr-0408'), '/manager-atlas/portraits/mgr-0408-local.webp');
  assert.equal(managerPhoto(null, 'unknown'), null);
});
