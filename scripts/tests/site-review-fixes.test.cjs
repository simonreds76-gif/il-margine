/* eslint-disable @typescript-eslint/no-require-imports */
// Website review of 22 December 2026: each fix keeps its own check.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

const root = path.resolve(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const files = (dir, out = []) => {
  for (const e of fs.readdirSync(path.join(root, dir), { withFileTypes: true })) {
    const p = `${dir}/${e.name}`;
    if (e.isDirectory()) files(p, out); else if (/\.(css|tsx)$/.test(e.name)) out.push(p);
  }
  return out;
};
const load = file => {
  const mod = { exports: {} };
  const js = ts.transpileModule(read(file), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText;
  vm.runInNewContext(js, { module: mod, exports: mod.exports, require, Intl, Date, Math, Number });
  return mod.exports;
};

test('a bookmaker logo is a plain link, so the partner page only opens on a click', () => {
  const s = read('src/components/BookmakerLogo.tsx');
  assert.match(s, /<a\s+href=\{link\}/);
  assert.doesNotMatch(s, /from "next\/link"|^\s*<Link/m);
});

test('the tennis break runs from 1 December to 1 January, UK date', () => {
  const { inTennisBreak } = load('src/lib/tennis-break.ts');
  const at = s => inTennisBreak(Date.parse(s));
  assert.equal(at('2026-11-30T23:59:00Z'), false);
  assert.equal(at('2026-12-01T00:00:00Z'), true);
  assert.equal(at('2026-12-22T12:00:00Z'), true);
  assert.equal(at('2027-01-01T12:00:00Z'), true);
  assert.equal(at('2027-01-02T00:00:00Z'), false);
  assert.equal(at('2026-06-30T23:30:00Z'), false);
  assert.equal(inTennisBreak(null), false);
});

test('visitors never read our internal wording', () => {
  const pages = files('src').filter(f => !/\/(admin|ops)\//.test(f) && f.endsWith('.tsx')).map(read).join('\n');
  for (const words of ['The schedule needs a refresh', 'Waiting for a fresh schedule', 'Archive identity pending', 'Manager archive pending',
    'under review</b>', 'Schedule snapshot needs refreshing', 'does not carry reconciliation counts']) assert.ok(!pages.includes(words), words);
});

test('tennis results describe the full list and open 50 at a time', () => {
  const s = read('src/app/tennis-tips/TennisTipsClient.tsx');
  assert.doesNotMatch(s, /latest 50|showAllRecent/);
  assert.match(s, /recentShown \+ 50/);
});

test('the profit chart keeps zero in view unless the curve is far from it', () => {
  const { chartRange, axisTicks } = load('src/components/ProfitProgressionChart.tsx');
  const [low, high] = chartRange([-2, 5, 12]);
  assert.ok(low <= 0 && high >= 12);
  const [far] = chartRange([300, 340, 320]);
  assert.ok(far > 250, 'a curve far above zero fills the chart');
  const [, below] = chartRange([-300, -340, -320]);
  assert.ok(below < -250);
  const flat = chartRange([5, 5]);
  assert.ok(flat[1] > flat[0]);
  for (const range of [[0, 12], [297, 343], [-40, 160], [0, 1]]) {
    const t = axisTicks(...range);
    assert.ok(t.length >= 2 && t.length <= 7, `${range}: ${t}`);
    assert.equal(new Set(t).size, t.length);
    assert.ok(t.every(v => v >= range[0] && v <= range[1]));
  }
});

test('no public text is set below 11px', () => {
  const skip = /admin|\/ops\/|model-monitor|daily-pitch|tactical-pitch|editorial-pitch|drop-shot-desk|\/og\/|opengraph/;
  const small = [];
  for (const f of files('src')) {
    if (skip.test(f)) continue;
    const s = read(f);
    for (const m of s.matchAll(/(?<!")text-\[(\d+(?:\.\d+)?)px\](?!"\])/g)) if (+m[1] < 11) small.push(`${f} ${m[0]}`);
    if (f.endsWith('.css')) for (const m of s.matchAll(/font-size:\s*(\d*\.?\d+)(px|rem)/g)) if (+m[1] * (m[2] === 'rem' ? 16 : 1) < 11 && +m[1] > 0) small.push(`${f} ${m[0]}`);
  }
  assert.deepEqual(small, []);
});
