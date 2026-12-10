const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm'), ts = require('typescript');
const root = path.resolve(__dirname, '../..');

function harness({ archived = false, savedSquads = true } = {}) {
  const modules = new Map(); let fetches = 0;
  const cached = fn => { const entries = new Map(); return (...args) => {
    const key = JSON.stringify(args);
    if (!entries.has(key)) entries.set(key, Promise.resolve().then(() => fn(...args)).catch(e => { entries.delete(key); throw e; }));
    return entries.get(key);
  }; };
  function load(file) {
    if (!path.extname(file)) file += '.ts';
    if (file.endsWith('.json')) return JSON.parse(fs.readFileSync(file, 'utf8'));
    if (modules.has(file)) return modules.get(file).exports;
    const module = { exports: {} }; modules.set(file, module);
    const req = id => {
      if (id === 'server-only') return {};
      if (id === '../data/football-squad-portraits.json' && !savedSquads) return [];
      if (id === 'next/cache') return { unstable_cache: cached };
      if (id === '@/lib/club-penalty-takers') return { getClubPenaltyTeam: async (league, club) => league === 'bundesliga' && club === 'sv-elversberg' ? { team: 'SV Elversberg', logoPath:'/team-logos/bundesliga/sv-elversberg.png', isArchived: archived, verifiedNames: ['Noel Futkeu', 'Lukas Petkov'] } : undefined };
      return load(id.startsWith('@/') ? path.join(root, 'src', id.slice(2)) : path.resolve(path.dirname(file), id));
    };
    const fetch = () => { fetches++; throw new Error('Unexpected network access'); };
    const code = ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true } }).outputText;
    vm.runInThisContext('(function(require,module,exports,fetch){'+code+'\n})', { filename: file })(req, module, module.exports, fetch);
    return module.exports;
  }
  const route = load(path.join(root, 'src/app/api/penalty-portrait/[league]/[club]/[player]/route.ts'));
  return { load, fetches: () => fetches, get: (params = {}) => route.GET(new Request('https://example.test'), { params: Promise.resolve({ league: 'bundesliga', club: 'sv-elversberg', player: 'noelfutkeu', ...params }) }) };
}

test('published penalty takers resolve to the saved photo or their own club badge', async () => {
  for (const savedSquads of [true, false]) {
    const h = harness({savedSquads});
    const response = await h.get();
    assert.equal(response.status, 307);
    if (savedSquads) assert.ok(response.headers.get('location').startsWith('/players/football/'));
    else assert.equal(response.headers.get('location'), '/team-logos/bundesliga/sv-elversberg.png');
    assert.equal(h.fetches(), 0);
  }
});
test('unknown or archived takers cannot trigger external lookups', async () => {
  const h = harness();
  for (const params of [{ player: 'unknown' }, { club: 'unknown' }, { league: 'unknown' }]) assert.equal((await h.get(params)).status, 404);
  assert.equal((await h.get({ player: '../noelfutkeu' })).status, 400);
  assert.equal(h.fetches(), 0);
  const old = harness({ archived: true }); assert.equal((await old.get()).status, 404); assert.equal(old.fetches(), 0);
});
