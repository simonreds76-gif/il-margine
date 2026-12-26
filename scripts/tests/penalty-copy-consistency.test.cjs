const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const root = path.resolve(__dirname, '../..');
function load(file, imports = {}) {
  const module = { exports: {} };
  const code = ts.transpileModule(fs.readFileSync(path.join(root, file), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true },
  }).outputText;
  vm.runInNewContext(code, { module, exports: module.exports, Date, Intl, URL, process: { env: {} },
    require: name => Object.hasOwn(imports, name) ? imports[name] : require(name) });
  return module.exports;
}
const clubImports = {
  './local-football-portrait': {localFootballPortrait: () => null},
  'server-only': {}, react: { cache: f => f },
  '@/lib/config': { BASE_URL: 'https://ilmargine.bet' },
  '@/lib/project-file-paths': { getKnownProjectFilePath: p => path.join(root, p) },
  '@/lib/penalty-editorial-store': { readPenaltyOverrides: async () => ({}), readPenaltyReviews: async () => ({}) },
  '@/lib/penalty-editorial': load('src/lib/penalty-editorial.ts'),
  '@/lib/player-name-matching': load('src/lib/player-name-matching.ts'),
  '@/lib/football-club-names': load('src/lib/football-club-names.ts'),
  '../data/club-badges.json': require('../../src/data/club-badges.json'),
  '../../data/goalscorer/club-penalty-season.json': require('../../data/goalscorer/club-penalty-season.json'),
};
const api = load('src/lib/club-penalty-takers.ts', clubImports);
const news = load('src/lib/penalty-news.ts');
const articles = require('../../data/penalty-news/articles.json').articles;

test('every current club has the same confidence in metadata, lead, first FAQ and directory labels', async () => {
  const leagues = await api.readClubPenaltyData();
  assert.equal(leagues.length, 5);
  let clubs = 0;
  for (const league of leagues) for (const team of league.teams) {
    const before = JSON.stringify(team);
    const status = api.clubPenaltyOrderStatus(team);
    const latest = news.latestClubPenaltyReport(articles, team.relativeUrl);
    const lead = api.buildClubPenaltyLead(team, latest);
    assert.equal(api.buildClubPenaltyDescription(team, latest), lead);
    assert.equal(api.buildClubPenaltyFaq(team, latest)[0].answer, lead);
    assert.equal(api.buildClubPenaltyCardSummary(team), api.buildClubPenaltyLead(team));
    if (status !== 'confirmed') {
      assert.match(lead, /provisional|conditional|disputed|unconfirmed/);
      assert.ok(api.clubPenaltyRankLabels(team).every(s => !/choice/.test(s)));
      assert.doesNotMatch(api.buildClubPenaltyHierarchyNote(team), /^If .* is unavailable/);
    }
    const directory = api.buildPenaltyDirectory([league])[0].teams.find(t => t.url === team.relativeUrl);
    assert.equal(directory.status, status);
    assert.equal(JSON.stringify(directory.rankLabels), JSON.stringify(api.clubPenaltyRankLabels(team)));
    assert.equal(JSON.stringify(team), before, 'copy must not mutate any saved hierarchy or date');
    clubs++;
  }
  assert.ok(clubs >= 90);
});

test('missing, weak and carried-over evidence cannot become confirmed by default', () => {
  const team = { team: 'Example', primary: 'Player A', secondary: 'Player B', tertiary: 'Player C', hierarchyDepth: 3 };
  assert.equal(api.clubPenaltyOrderStatus(team), 'provisional');
  for (const flags of [{ weakEvidence: true }, { isCarryover: true }, { primaryConfidence: 'low' }]) {
    assert.equal(api.clubPenaltyOrderStatus({ ...team, hierarchyStatus: 'confirmed', ...flags }), 'provisional');
  }
  for (const status of ['disputed', 'conditional']) {
    const t = { ...team, hierarchyStatus: status };
    assert.match(api.buildClubPenaltyFaq(t)[1].answer, new RegExp(status));
    assert.doesNotMatch(api.buildClubPenaltyFaq(t)[1].answer, /is second choice/);
  }
});

test('archived orders remain explicitly historical', async () => {
  for (const league of await api.readClubPenaltyData()) for (const team of league.archivedTeams) {
    assert.match(api.buildClubPenaltyDescription(team), /^Archived/);
    assert.match(api.buildClubPenaltyLead(team), /archived/);
    assert.match(api.buildClubPenaltyFaq(team)[1].answer, /not presented as the current/);
  }
});

test('all saved news titles preserve players, clubs, outcome semantics and immutable article bodies', () => {
  for (const a of articles) {
    const before = JSON.stringify(a);
    const title = news.newsSeoTitle(a);
    assert.ok(title.includes(a.player));
    assert.ok(title.includes(a.club));
    assert.match(title, /penalty/);
    const outcome = { scored: /scores/, missed: /misses/, saved: /saved/, woodwork: /woodwork/ };
    assert.match(title, outcome[a.outcome] || /report/);
    assert.ok(!title.includes('| Penalty News'));
    assert.equal(JSON.stringify(a), before);
  }
});

test('saved, missed, woodwork, repeated and retaken incidents remain distinct without inventing a keeper', () => {
  const base = { ...articles[0], player: 'Player', club: 'Club', keeper: null };
  for (const outcome of ['saved', 'missed', 'woodwork']) {
    assert.match(news.newsSeoTitle({ ...base, outcome }), new RegExp(outcome === 'missed' ? 'misses' : outcome));
  }
  const repeated = [
    { ...base, id: 'a', eventId: '1', minute: '19', title: 'Player scores' },
    { ...base, id: 'b', eventId: '2', minute: '81', title: 'Player scores' },
  ];
  const titles = repeated.map(a => news.newsSeoTitle({ ...a, title: news.distinctNewsTitle(a, repeated) }));
  assert.equal(new Set(titles).size, 2);
  assert.match(titles[0], /19′/);
  assert.match(news.newsSeoTitle({ ...base, title: 'Player scores retaken penalty' }), /retake/);
  const long = { ...base, player: 'A deliberately very long complete player name', club: 'A long club name', outcome: 'saved' };
  assert.equal(news.newsSeoTitle(long), `${long.player}'s ${long.club} penalty saved`);
});

test('latest recorded penalty is selected by the club URL and event time, without mutating the archive', () => {
  const base = articles[0];
  const rows = [
    { ...base, id: 'old', kickoff: '2026-10-01T12:00:00Z', eventId: '9' },
    { ...base, id: 'new', kickoff: '2026-10-31T12:00:00Z', eventId: '11' },
    { ...base, id: 'another', kickoff: '2026-11-01T12:00:00Z', clubUrl: '/another-club' },
  ];
  const before = JSON.stringify(rows);
  assert.equal(news.latestClubPenaltyReport(rows, base.clubUrl).id, 'new');
  assert.equal(news.latestClubPenaltyReport(rows, '/missing'), undefined);
  assert.equal(JSON.stringify(rows), before);
});

const example = { team: 'Example', primary: 'Player A', secondary: 'Player B', tertiary: 'Player C', hierarchyDepth: 3,
  hierarchyStatus: 'confirmed', primaryConfidence: 'high' };
const penalty = { player: 'Player D', outcome: 'scored', date: '2026-11-08' };

test('every named club opens with the listed first taker, then the next, the last recorded penalty and the status', async () => {
  let withPenalty = 0;
  for (const league of await api.readClubPenaltyData()) for (const team of league.teams) {
    if (!team.primary) continue;
    const latest = news.latestClubPenaltyReport(articles, team.relativeUrl);
    const lead = api.buildClubPenaltyLead(team, latest);
    assert.ok(lead.startsWith(`${team.primary} is `), `${team.team}: ${lead}`);
    let at = 0;
    if (team.secondary) {
      at = lead.indexOf(`, then ${team.secondary}.`);
      assert.ok(at > 0, `${team.team}: ${lead}`);
    }
    if (latest) {
      const last = lead.indexOf('Last league penalty: ');
      assert.ok(lead.includes(latest.player) || team.verifiedNames.some(name => lead.includes(`Last league penalty: ${name} `)), lead);
      assert.ok(last > at && lead.includes(api.formatClubPenaltyDate(latest.date)), `${team.team}: ${lead}`);
      at = last;
      withPenalty++;
    } else assert.doesNotMatch(lead, /Last league penalty/);
    const status = api.clubPenaltyOrderStatus(team);
    if (status !== 'confirmed') assert.ok(lead.lastIndexOf(`Order ${status}.`) > at, `${team.team}: ${lead}`);
    assert.doesNotMatch(lead, /undefined|null|\.\./);
    assert.ok(lead.length <= 170, `${lead.length}: ${lead}`);
  }
  assert.ok(withPenalty >= 50);
});

test('opening line wording for each status and penalty outcome', () => {
  assert.equal(api.buildClubPenaltyLead(example, penalty),
    "Player A is Example's first-choice penalty taker, then Player B. Last league penalty: Player D scored, 8 Nov 2026.");
  for (const status of ['disputed', 'conditional']) assert.equal(
    api.buildClubPenaltyLead({ ...example, hierarchyStatus: status }, penalty),
    `Player A is Example's most likely penalty taker, then Player B. Last league penalty: Player D scored, 8 Nov 2026. Order ${status}.`);
  assert.equal(api.buildClubPenaltyLead({ ...example, hierarchyStatus: 'probable', secondary: '' }),
    "Player A is Example's most likely penalty taker. Order provisional.");
  const said = outcome => api.buildClubPenaltyLead(example, { ...penalty, outcome });
  assert.match(said('missed'), /Player D missed, 8 Nov 2026\./);
  assert.match(said('saved'), /Player D had it saved, 8 Nov 2026\./);
  assert.match(said('woodwork'), /Player D hit the woodwork, 8 Nov 2026\./);
  assert.match(said('retaken'), /Player D, 8 Nov 2026\./);
  assert.match(api.buildClubPenaltyLead({ ...example, primary: '', hierarchyDepth: 0 }, penalty), /^Example's penalty taker is unconfirmed\. Last league penalty: Player D scored/);
  assert.match(api.buildClubPenaltyLead({ ...example, hierarchyStatus: 'unknown' }), /^Player A is listed first for Example's penalties, but the order is unconfirmed\./);
});

test('current titles lead with the club, use the searched singular and fit a phone with the brand', async () => {
  const seen = new Set();
  for (const league of await api.readClubPenaltyData()) {
    for (const team of league.teams) {
      const title = api.buildClubPenaltyTitle(team);
      assert.equal(title, `${team.team} Penalty Taker ${api.CLUB_PENALTY_SEASON}`);
      assert.ok(`${title} | Il Margine`.length <= 60, title);
      assert.ok(!seen.has(title)); seen.add(title);
    }
    for (const team of league.archivedTeams) assert.match(api.buildClubPenaltyTitle(team), /\(Archived\)$/);
  }
});

test('the club page feeds the same last penalty to its description, opening line and FAQ, with no title cohort left', () => {
  const page = fs.readFileSync(path.join(root, 'src/app/penalty-takers/[leagueSlug]/[teamSlug]/page.tsx'), 'utf8');
  assert.equal(page.match(/buildClubPenaltyDescription\(team, latestPenalty\)/g).length, 2);
  assert.match(page, /buildClubPenaltyLead\(team, latestPenalty\)/);
  assert.match(page, /buildClubPenaltyFaq\(team, latestPenalty\)/);
  assert.doesNotMatch(page, /unbrandedTitlePages/);
});

test('a listed player keeps one spelling when the last penalty record writes the name differently', () => {
  const says = (primary, player) => api.buildClubPenaltyLead({ ...example, primary, verifiedNames: [primary, 'Player B'] }, { ...penalty, player });
  assert.match(says('Pascal Gross', 'Pascal Groß'), /Last league penalty: Pascal Gross scored/);
  assert.match(says('Enzo Le Fee', 'Enzo Le Fée'), /Last league penalty: Enzo Le Fee scored/);
  assert.match(says('Player A', 'Trai Hume'), /Last league penalty: Trai Hume scored/);
});

test('an owner review moves the reviewed date only: order, update date and wording stay', async () => {
  const reviews = {};
  const reviewed = load('src/lib/club-penalty-takers.ts', { ...clubImports, '@/lib/penalty-editorial-store': { readPenaltyOverrides: async () => ({}), readPenaltyReviews: async () => reviews } });
  const before = (await reviewed.readClubPenaltyData())[0].teams[0];
  reviews[load('src/lib/penalty-editorial.ts').penaltyKey(before.leagueKey, before.team)] = { at: '2026-12-22T21:00:00Z' };
  const after = (await reviewed.readClubPenaltyData())[0].teams[0];
  assert.equal(after.checkedAt, '2026-12-22');
  assert.equal(after.publicUpdatedAt, before.publicUpdatedAt);
  assert.equal(after.lastUpdated, before.lastUpdated);
  assert.deepEqual([...after.verifiedNames], [...before.verifiedNames]);
  assert.equal(reviewed.buildClubPenaltyLead(after), reviewed.buildClubPenaltyLead(before));
});
