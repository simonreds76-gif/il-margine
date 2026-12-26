const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '../..');
function files(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap(entry => {
    const file = path.join(dir, entry.name);
    return entry.isDirectory() ? files(file) : [file];
  });
}
const src = files(path.join(root, 'src'));
test('site sources, image configuration and image maps exclude the retired provider', () => {
  const paths = new Set([...src, path.join(root, 'next.config.ts')]);
  for (const file of src.filter(file => /\.[cm]?[jt]sx?$/.test(file))) {
    const code = fs.readFileSync(file, 'utf8');
    for (const [, name] of code.matchAll(/["']([^"']*(?:logo|crest|portrait|image|badge)[^"']*\.json)["']/gi)) {
      if (name.startsWith('.')) paths.add(path.resolve(path.dirname(file), name));
      if (name.startsWith('/')) paths.add(path.join(root, 'public', name));
      if (name.startsWith('@/')) paths.add(path.join(root, 'src', name.slice(2)));
      if (name.startsWith('data/') || name.startsWith('public/')) paths.add(path.join(root, name));
    }
  }
  for (const file of files(path.join(root, 'public/players/football')).filter(f => f.endsWith('.json'))) paths.add(file);
  const violations = [...paths].filter(file => /fotmob/i.test(file) || /fotmob/i.test(fs.readFileSync(file, 'utf8')));
  assert.deepEqual(violations.map(file => path.relative(root, file)), []);
});

test('tip and penalty-guide share cards contain only brand artwork', () => {
  const renderers = ['src/lib/tip-share-image.tsx', 'src/app/penalty-takers/[leagueSlug]/[teamSlug]/opengraph-image.tsx'];
  for (const file of renderers) {
    const code = fs.readFileSync(path.join(root, file), 'utf8');
    assert.doesNotMatch(code, /getTipArtwork|team\.logoPath|backgroundImage|<Image\b/);
    const images = code.match(/<img\b[^>]*>/g) ?? [];
    assert.equal(images.length, 1, file);
    assert.match(images[0], /\bsrc=\{SITE_BRAND_IMAGE\}/);
  }
  for (const dir of ['tips', 'betting-tips']) {
    const route = fs.readFileSync(path.join(root, 'src/app', dir, '[slugId]/opengraph-image.tsx'), 'utf8');
    assert.match(route, /return renderTipShareImage\(/);
    assert.doesNotMatch(route, /<img\b|<Image\b|getTipArtwork/);
  }
});

test('social metadata requests a new card after photos and badges are removed', () => {
  for (const dir of ['tips/[slugId]', 'betting-tips/[slugId]', 'penalty-takers/[leagueSlug]/[teamSlug]']) {
    const page = fs.readFileSync(path.join(root, 'src/app', dir, 'page.tsx'), 'utf8');
    const urls = [...page.matchAll(/\/opengraph-image([^\x60]*)\x60/g)].map(match => match[1]);
    assert.ok(urls.length > 0, dir);
    assert.ok(urls.every(query => query.startsWith('?v=') && query !== '?v=share-v3'), dir);
  }
});
