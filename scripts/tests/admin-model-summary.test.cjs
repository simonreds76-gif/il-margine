const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('typescript');
function load(file, dependencies = {}) {
  const exports = {};
  const code = ts.transpileModule(fs.readFileSync(file, 'utf8'), {compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2021}}).outputText;
  vm.runInNewContext(code, {exports, require: id => {if (id in dependencies) return dependencies[id]; if(id==='@/lib/admin-football-models')return load('src/lib/admin-football-models.ts'); if(id==='@/lib/goalkeeper-book-roi')return load('src/lib/goalkeeper-book-roi.ts'); if(id==='@/lib/tennis-input-freshness')return {parseFreshness:()=>null}; if(id==='./model-profit-history')return {compactHistory:x=>x}; if(id==='@/lib/player-props-record')return load('src/lib/player-props-record.ts'); if(id==='@/lib/corners-opus-report')return load('src/lib/corners-opus-report.ts'); if(id==='@/lib/monitor-csv')return load('src/lib/monitor-csv.ts'); if(id==='@/lib/corners-live-files')return {readCornersLiveFile:async()=>null}; if(id==='@/lib/team-shots-live-files')return {readTeamShotsLiveFile:async()=>null}; if(id==='@/lib/model-profit-history')return {compactHistory:()=>({}),reconciledHistory:()=>({})}; if(id==='@/lib/monitor-breakdowns')return {propsBreakdowns:()=>({rows:[],histories:{}}),footballModel:(id,name)=>({row:{id,name},history:{}})}; throw new Error(id);}, AbortSignal, Date, Error});
  return exports;
}
const summary = load('src/lib/admin-model-summary.ts');
test('Volume 200 uses the published lane key', () => {
  const r = summary.modelRows({tennis_model_evidence: {lanes: {volume_200: {settled: 125, roi_pct: -1.0252}}}}, {}).find(r => r.id === 'volume_200');
  assert.equal(r.settled, 125); assert.equal(r.roi, -1.0252);
});
test('missing reports stay unavailable; no fabricated zeros', () => {
  const rows = summary.modelRows(null, null);
  for (const r of rows) for (const k of ['roi', 'profit', 'settled', 'pending']) assert.equal(r[k], null, `${r.id}.${k}`);
});
test('football ratios convert once and exclude warm up evidence', () => {
  const rows = summary.modelRows({}, {football_counts_vnext: {team_shots_v4: {prospective: {settled: 3, pending: 0, roi: -1, pnl_units: -3}, warmup_tracking: {roi: .8, settled: 100}}}, goalkeeper_saves_v1: {settled: 60, roi: .531767}});
  assert.equal(rows.find(r => r.id === 'team_shots_v4').roi, -100);
  assert.equal(rows.find(r => r.id === 'team_shots_v4').settled, 3);
  assert.equal(rows.find(r => r.id === 'gk').roi, 53.1767);
  assert.equal(rows.find(r => r.id === 'gk').profit, null);
});
test('Astra uses corrected forward selections, not all fixtures or replay', () => {
  const r = summary.modelRows({tennis_context_forward: {settled: 39, candidate: {settled: 2, roi_pct: -100, pending: 1}, historical_replay_bets: 69}}, {}).find(r => r.id === 'astra');
  assert.equal(r.settled, 2); assert.equal(r.pending, 1); assert.equal(r.roi, -100);
});
test('v4 observations are not bets and empty ROI stays unavailable', () => {
  const r = summary.modelRows({tennis_props_v4: {rows_settled: 301, rows_pending: 10, signals_settled: 0, roi_pct: 0}}, {}).find(r => r.id === 'aces-v4');
  assert.equal(r.settled, 0); assert.equal(r.pending, null); assert.equal(r.roi, null);
});
test('freshness flags stale, missing and future dates', () => {
  const now = Date.parse('2026-10-14T12:00:00Z');
  assert.equal(summary.snapshotAge('2026-10-13T12:00:00Z', now), 'Recent');
  assert.equal(summary.snapshotAge('2026-05-18T12:00:00Z', now), 'Stale');
  assert.equal(summary.snapshotAge(null, now), 'Date unavailable');
  assert.equal(summary.snapshotAge('2026-10-16', now), 'Date unavailable');
});
test('reader checks authentication before creating a database client', async () => {
  let dbCalls = 0;
  const reader = load('src/lib/admin-model-reader.ts', {'server-only': {}, '@/lib/admin-auth': {isAdminSession: async () => false}, '@/lib/supabase-server': {getSupabaseAdmin: () => {dbCalls++;}}, '@/lib/admin-model-summary': summary});
  await assert.rejects(reader.readAdminModels(), /Unauthorized/); assert.equal(dbCalls, 0);
});
test('one failed source does not hide the other source', async () => {
  const reader = load('src/lib/admin-model-reader.ts', {'server-only': {}, '@/lib/admin-auth': {isAdminSession: async () => true}, '@/lib/admin-model-summary': summary,
    '@/lib/team-shots-live-files': {readTeamShotsLiveFile: async (path) =>
      path.endsWith('gk-saves-v1-shadow-report.json')
        ? JSON.stringify({generated_at:'2026-10-14', evidence:{settled:60,pnl_units:30,roi:.5}})
        : null},

    '@/lib/supabase-server': {getSupabaseAdmin: () => ({from: () => ({select: () => ({eq: (_, key) => ({abortSignal: () => ({maybeSingle: async () => key === 'tennis_evidence_v1' ? {error: {message: 'unavailable'}} : {data: {report: {content: JSON.stringify({generated_at: '2026-10-14', goalkeeper_saves_v1: {settled: 30, roi: .2}})}}}})})})})})}});
  const result = await reader.readAdminModels();
  assert.equal(result.sources[0].available, false); assert.equal(result.sources[2].available, true);
  assert.equal(result.rows.find(r => r.id === 'gk').roi, 50);
});

test('keeper ROI uses the saved quote file matched to each model ledger', async () => {
  const at = '2026-12-12T11:54:15Z';
  const price = (model, id, book, odds) => JSON.stringify({version: 1, model, signals: {
    [id]: {signal_at: at, backfilled: true, quotes: [
      {bookmaker: book, odds_decimal: odds, captured_at: '2026-12-12T11:53:00Z', verification: 'verified'},
    ]},
  }});
  const fixtures = {
    'gk-saves-v1-shadow-signals.csv': `signal_id,created_at,status,stake_units\nv,${at},won,0.5\n`,
    'gk-saves-fable-shadow.csv': `pick_id,published_at_utc,result,stake_units\nf,${at},lost,1\n`,
    'gk-saves-v1-pre-signal-quotes.json': price('v1', 'v', 'Grosvenor', 2.5),
    'gk-saves-fable-pre-signal-quotes.json': price('fable', 'f', 'Bet365', 3.1),
  };
  const reader = load('src/lib/admin-model-reader.ts', {
    'server-only': {},
    '@/lib/admin-auth': {isAdminSession: async () => true},
    '@/lib/admin-model-summary': summary,
    '@/lib/team-shots-live-files': {readTeamShotsLiveFile: async (path) => fixtures[path.split('/').at(-1)] ?? null},
    '@/lib/supabase-server': {getSupabaseAdmin: () => { throw new Error('unavailable'); }},
  });
  const { goalkeeperRoi } = await reader.readAdminModels();
  assert.equal(goalkeeperRoi[0].lines.find(line => line.book === 'Grosvenor').roi, 1.5);
  assert.equal(goalkeeperRoi[1].lines.find(line => line.book === 'Bet365').roi, -1);
  assert.equal(goalkeeperRoi[1].lines[0].backfilled, 1);
});
test('the corners record gets a card when its file is good, and is named as a problem when it is broken', async () => {
  const record = {bets:1,settled:0,wins:0,losses:0,pending:1,void:0,profit:0,roi:null,profit_best:null,range:null,expected_wins:0,fair_wins:0};
  const good = JSON.stringify({version:'corners-opus-1',at:'2027-01-02T12:00:00Z',started:'2027-01-02T11:30:00Z',record,days:[],bets:[],unknown_clubs:[],accuracy:{}});
  const read = text => load('src/lib/admin-model-reader.ts', {'server-only': {}, '@/lib/admin-auth': {isAdminSession: async () => true}, '@/lib/admin-model-summary': summary,
    '@/lib/supabase-server': {getSupabaseAdmin: () => ({from: () => ({select: () => ({eq: () => ({abortSignal: () => ({maybeSingle: async () => ({data: {}})})})})}),
      storage: {from: () => ({download: async path => ({data: text !== null && path.endsWith('corners-opus/report.json') ? {text: async () => text} : null})})}})}}).readAdminModels();
  const shown = await read(good), broken = await read('{"version":"corners-opus-1"}'), none = await read(null);
  assert.equal(shown.rows.find(r => r.id === 'corners_opus').pending, 1); assert.equal(shown.activeWarnings.length, 0);
  assert.equal(broken.rows.some(r => r.id === 'corners_opus'), false); assert.ok(broken.activeWarnings.includes('Corners Opus 5.6'));
  assert.equal(none.rows.some(r => r.id === 'corners_opus'), false); assert.equal(none.activeWarnings.length, 0);
});
