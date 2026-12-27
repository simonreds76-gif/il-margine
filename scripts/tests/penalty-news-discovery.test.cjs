const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');
const root = path.resolve(__dirname, '../..');
const source = require('../../data/penalty-news/articles.json');
function load(file, imports = {}) {
  const module = { exports: {} };
  const code = ts.transpileModule(fs.readFileSync(path.join(root, file), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
  vm.runInNewContext(code, { module, exports: module.exports, Request, Response, URL, Intl, Date, console, process, require: name => Object.hasOwn(imports, name) ? imports[name] : require(name) });
  return module.exports;
}
const helpers = load('src/lib/penalty-news.ts');
const portraits = load('src/lib/local-football-portrait.ts', {
  '../data/football-squad-portraits.json': require('../../src/data/football-squad-portraits.json'),
  '../data/football-player-portraits.json': require('../../src/data/football-player-portraits.json'),
  '../data/football-photo-index.json': require('../../src/data/football-photo-index.json'),
  './football-club-names': load('src/lib/football-club-names.ts'),
  './player-name-matching': load('src/lib/player-name-matching.ts'),
});
const { penaltyNews } = load('src/lib/penalty-news-data.ts', { './local-football-portrait': portraits, 'server-only': {}, '../../data/penalty-news/articles.json': source, './penalty-news': helpers });
const Link = ({ children, prefetch, ...props }) => React.createElement('a', props, children);
const Image = ({ unoptimized, ...props }) => React.createElement('img', props);
const shared = { 'next/link': Link, 'next/image': Image, '@/lib/penalty-news': helpers, '@/lib/penalty-news-data': { penaltyNews }, './PenaltyNews.module.css': {}, '@/components/PenaltyNews.module.css': {}, '@/components/ToolEmblem': () => null, '@/components/Footer': () => null, '@/components/PageHeading': () => null, '@/components/RelatedLinks': () => null };
const feed = load('src/components/PenaltyNewsFeed.tsx', shared);
shared['@/components/PenaltyReportRows'] = load('src/components/PenaltyReportRows.tsx', { ...shared, '@/components/PenaltyNewsFeed': feed }).default;

let idMap;
const identity = load('src/lib/identity-map.ts', { './player-name-matching': load('src/lib/player-name-matching.ts'), './identity-image-params': load('src/lib/identity-image-params.ts') });
const takers = load('src/lib/penalty-taker-identity.ts', { 'server-only': {}, './identity-images': { siteIdentities: () => (idMap ??= identity.IdentityMap.load(path.join(root, 'data/identity/map.json.gz'))) }, './player-name-matching': load('src/lib/player-name-matching.ts') });
const seasonPenalties = load('src/lib/club-season-penalties.ts', { '../../data/goalscorer/club-penalties-2026-27-opening.json': require('../../data/goalscorer/club-penalties-2026-27-opening.json'), './penalty-news': helpers });

test('presentation preserves all source records, dates and incident evidence', () => {
  assert.equal(penaltyNews.articles.length, source.articles.length);
  for (const a of penaltyNews.articles) {
    const original = source.articles.find(r => r.id === a.id);
    const { title, portrait, sourceUrl, sourceHash, incident, ...rest } = original;
    const { title: shown, portrait: shownPortrait, ...actual } = a;
    assert.equal(shownPortrait, portraits.localFootballPortrait(a.player, [a.club])?.src ?? a.crest);
    assert.equal(JSON.stringify(actual), JSON.stringify(rest));
    assert.equal(a.title, helpers.distinctNewsTitle(original, source.articles));
  }
});

test('repeated Fullkrug penalties have distinct verified-minute headlines without new URLs', () => {
  const reports = penaltyNews.articles.filter(a => a.matchId === '5881202' && a.player.includes('llkrug'));
  assert.equal(reports.length, 2);
  assert.equal(new Set(reports.map(a => a.title)).size, 2);
  for (const a of reports) assert.ok(a.title.includes(`${a.minute}′`));
  const extra = { ...source.articles[0], id: 'test-second', eventId: '9999999999', minute: '90+3' };
  const future = [...source.articles, extra];
  assert.ok(helpers.distinctNewsTitle(extra, future).includes('90+3′'));
});

test('all reports are server rendered exactly once across archive pages with real navigation', () => {
  const seen = new Map();
  const pages = Math.ceil(penaltyNews.articles.length / helpers.NEWS_PAGE_SIZE);
  for (let page = 1; page <= pages; page++) {
    const html = renderToStaticMarkup(React.createElement(feed.default, { articles: penaltyNews.articles, page }));
    for (const a of penaltyNews.articles) if (html.includes(`href="/penalty-news/${a.slug}"`)) seen.set(a.id, (seen.get(a.id) || 0) + 1);
    assert.ok(html.includes(`aria-current="page"`));
    if (page < pages) assert.ok(html.includes(`href="${helpers.newsPagePath(page + 1)}#reports"`));
  }
  assert.equal(seen.size, penaltyNews.articles.length);
  assert.ok([...seen.values()].every(n => n === 1));
});

test('club block matches historical club URL and omits clubs with no reports', () => {
  const ClubReports = load('src/components/ClubPenaltyReports.tsx', shared).default;
  const html = renderToStaticMarkup(React.createElement(ClubReports, { clubUrl: '/penalty-takers/la-liga/rayo-vallecano', club: 'Rayo Vallecano' }));
  const ciss = penaltyNews.articles.find(a => a.club === 'Rayo Vallecano');
  assert.ok(ciss && html.includes(ciss.slug));
  assert.ok(!html.includes(penaltyNews.articles.find(a => a.club === 'Elche').slug));
  assert.equal(renderToStaticMarkup(React.createElement(ClubReports, { clubUrl: '/not-a-club', club: 'Missing' })), '');
});

test('archive metadata is self-canonical, page 1 redirects and invalid pages fail', async () => {
  const route = load('src/app/penalty-news/page/[pageNumber]/page.tsx', { ...shared, '@/components/PenaltyNewsFeed': feed.default, 'next/navigation': { notFound: () => { throw Error('404'); }, permanentRedirect: url => { throw Error(`308 ${url}`); } } });
  const params = pageNumber => ({ params: Promise.resolve({ pageNumber }) });
  assert.equal((await route.generateMetadata(params('2'))).alternates.canonical, 'https://ilmargine.bet/penalty-news/page/2');
  await assert.rejects(() => route.default(params('1')), /308 \/penalty-news/);
  for (const n of ['0', '999', '-1', '02', '1.5']) await assert.rejects(() => route.default(params(n)), /404/);
});

test('article metadata uses a consistent compact title and preserves the incident dates and URL', async () => {
  const route = load('src/app/penalty-news/[slug]/page.tsx', { ...shared, '@/components/PenaltyNewsFeed': feed, 'next/navigation': { notFound: () => { throw Error('404'); } }, '@/lib/club-season-penalties': seasonPenalties, '@/lib/penalty-taker-identity': takers, '@/lib/club-penalty-takers': { CLUB_PENALTY_SEASON: '2026/27' } });
  for (const a of penaltyNews.articles) {
    const meta = await route.generateMetadata({ params: Promise.resolve({ slug: a.slug }) });
    assert.equal(meta.openGraph.title, helpers.newsSeoTitle(a));
    assert.equal(meta.title.absolute, meta.openGraph.title);
    assert.equal(meta.twitter.title, meta.openGraph.title);
    assert.equal(meta.openGraph.images[0].url, helpers.newsImageUrl(a.slug));
    assert.equal(meta.openGraph.publishedTime, a.publishedAt);
    assert.equal(meta.alternates.canonical, `https://ilmargine.bet/penalty-news/${a.slug}`);
  }
});

test('reports read in plain words, and the saved record is untouched', () => {
  const before = JSON.stringify(source.articles);
  for (const a of penaltyNews.articles) {
    const text = helpers.newsText(a);
    assert.equal(text.length, a.paragraphs.length);
    for (const line of text) assert.doesNotMatch(line, /converted a penalty|in minute \d|pre-match listed|extended the lead|reduced the deficit|spot kick|—|\b1 shots\b/, line);
  }
  assert.equal(JSON.stringify(source.articles), before);
  const plain = line => helpers.newsText({ paragraphs: [line] })[0];
  assert.equal(plain('Vitinha scored a penalty for PSG in minute 11 against Paris FC.'), 'Vitinha scored a penalty for PSG in the 11th minute against Paris FC.');
  assert.equal(plain('X scored a penalty for Y in minute 90+4 against Z.'), 'X scored a penalty for Y in added time (90+4) against Z.');
  assert.equal(plain('The goal put the team ahead at 1–0.'), 'It put them ahead, 1–0.');
});

test('the news pages share the new look, and the publishing job can still read them', () => {
  const read = file => fs.readFileSync(path.join(root, file), 'utf8');
  const files = ['src/app/penalty-news/page.tsx', 'src/app/penalty-news/[slug]/page.tsx', 'src/app/penalty-news/page/[pageNumber]/page.tsx', 'src/components/PenaltyNewsFeed.tsx', 'src/components/PenaltyReportRows.tsx', 'src/components/ClubPenaltyReports.tsx'];
  for (const file of files) assert.doesNotMatch(read(file), /eyebrow|uppercase|font-mono|[←→↑↓↗]|—|hierarch|evidence|\bspot\b/i, file);
  for (const [, size] of read('src/components/PenaltyNews.module.css').matchAll(/font-size: ([\d.]+)px/g)) assert.ok(Number(size) >= 14, size);
  assert.match(read(files[0]), /data-news-version=\{penaltyNews\.generatedAt\}/);
  assert.match(read(files[1]), /data-article-id=\{a\.id\}/);
  assert.match(read(files[0]), /title: "Penalty News \| Latest penalty takers, goals and misses"/);
});

test('every report shows the taker\'s own penalties this season, with that penalty among them', async () => {
  const route = load('src/app/penalty-news/[slug]/page.tsx', { ...shared, '@/components/PenaltyNewsFeed': feed, 'next/navigation': { notFound: () => { throw Error('404'); } }, '@/lib/club-season-penalties': seasonPenalties, '@/lib/penalty-taker-identity': takers, '@/lib/club-penalty-takers': { CLUB_PENALTY_SEASON: '2026/27' } });
  for (const a of penaltyNews.articles) {
    const html = renderToStaticMarkup(await route.default({ params: Promise.resolve({ slug: a.slug }) }));
    const [, scored, taken] = html.match(/this season: (\d+) scored from (\d+)/) ?? [];
    assert.ok(Number(taken) >= 1 && Number(scored) <= Number(taken), a.slug);
    assert.ok(html.includes('penalty record 2026/27'), a.slug);
  }
});

test('takers are matched by our player ID: two spellings count once, two players never do', () => {
  const date = penaltyNews.checkedThrough.slice(0, 10), opening = require('../../data/goalscorer/club-penalties-2026-27-opening.json');
  const hull = takers.takerMatcher('Hull City', '/penalty-takers/epl/hull-city', date);
  assert.ok(hull('Oli McBurnie', 'Oliver McBurnie'));
  assert.ok(!hull('Oli McBurnie', 'Somebody Else'));
  const unknown = takers.takerMatcher('No Such Club', '/penalty-takers/epl/no-such-club', date);
  assert.ok(unknown('Adam Hlozek', 'Adam Hložek') && !unknown('Oli McBurnie', 'Oliver McBurnie'));
  const clubs = {};
  for (const row of [...opening.penalties, ...opening.later, ...source.articles]) (clubs[row.clubUrl] ??= new Set()).add(row.player);
  const names = Object.fromEntries(source.articles.map(a => [a.clubUrl, a.club])), joined = [];
  for (const [url, players] of Object.entries(clubs)) {
    if (!names[url]) continue;
    const same = takers.takerMatcher(names[url], url, date);
    [...players].forEach((a, i, all) => all.slice(i + 1).forEach(b => { if (same(a, b)) joined.push([a, b].sort().join(' / ')); }));
  }
  // Every pair joined is the same surname: an ID never merges two different men.
  const surname = name => name.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').replace(/ß/g, 'ss').split(' ').at(-1).toLowerCase();
  for (const pair of joined) { const [a, b] = pair.split(' / '); assert.equal(surname(a), surname(b), pair); }
  assert.ok(joined.includes('Oli McBurnie / Oliver McBurnie'));
});
