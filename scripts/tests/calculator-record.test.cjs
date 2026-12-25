const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const ts=require('typescript');
function load(path, dependencies={}) {
 const m={exports:{}};
 new Function('module','exports','require',ts.transpileModule(fs.readFileSync(path,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText)(m,m.exports,name=>{
  if(name in dependencies)return dependencies[name];
  throw Error('Unexpected dependency '+name);
 });
 return m.exports;
}
const baseline=load('src/lib/baseline.ts');
const counts=load('src/lib/settled-record-count.ts');
const {summarizeCalculatorRecord}=load('src/lib/calculator/record.ts',{'@/lib/baseline':baseline,'@/lib/settled-record-count':counts});
const {buildCombinedStats}=load('src/lib/homepage-record.ts',{'./baseline':baseline,'./settled-record-count':counts});

test('pending and void picks never inflate settled count; the calculator leaves out the earlier summary',()=>{
 const rows=[
  {market:'tennis',total_bets:437,wins:206,losses:231,total_profit:-2.34,total_stake:312.25},
  {market:'props',total_bets:808,wins:392,losses:413,total_profit:72.13,total_stake:519.45},
 ];
 const before=summarizeCalculatorRecord(rows);
 const home=buildCombinedStats(rows).overall;
 const earlier=baseline.BASELINE_STATS.overall;
 assert.equal(before.totalBets,1242);
 assert.equal(before.totalBets+earlier.total_bets,home.total_bets);
 assert.ok(Math.abs(before.totalProfit+earlier.total_profit-home.total_profit)<1e-9);
 assert.ok(Math.abs(before.roi-69.79/831.7*100)<1e-9);
 const after=summarizeCalculatorRecord(rows.map(r=>({...r,total_bets:r.total_bets+10})));
 assert.deepEqual(after,before);
 // A real settlement increments the count once, while a void does not.
 assert.equal(summarizeCalculatorRecord([{...rows[0],wins:207},rows[1]]).totalBets,1243);
});
test('current record uses stake-weighted returns and excludes other markets',()=>{
 const r=summarizeCalculatorRecord([
  {market:'tennis',total_bets:2,wins:1,losses:1,total_profit:1,total_stake:3},
  {market:'props',total_bets:3,wins:2,losses:1,total_profit:-.5,total_stake:1.5},
  {market:'other',total_bets:1000,wins:1000,losses:0,total_profit:1000,total_stake:1000},
 ]);
 assert.equal(r.totalBets,5);
 assert.equal(r.totalStake,4.5);
 assert.equal(r.wins,3);
 assert.equal(r.losses,2);
 assert.ok(Math.abs(r.roi-.5/4.5*100)<1e-9);
 assert.equal(r.source,'live');
});
test('missing configuration is labelled as baseline; zero stake is not invented',()=>{
 assert.equal(summarizeCalculatorRecord(null).source,'fallback');
 const r=summarizeCalculatorRecord([{market:'tennis',total_bets:1,wins:0,losses:0,total_profit:0,total_stake:0}]);
 assert.equal(r.totalStake,0);
 assert.equal(r.roi,0);
});
