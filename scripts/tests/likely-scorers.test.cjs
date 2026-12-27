const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),ts=require('typescript');
const root=path.join(__dirname,'../..'),read=file=>fs.readFileSync(path.join(root,file),'utf8');
const m={exports:{}};
new Function('module','exports','require',ts.transpileModule(read('src/components/fair-odds-lab/LikelyScorers.tsx'),{compilerOptions:{module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.ReactJSX}}).outputText)(m,m.exports,()=>({}));
const row=(name,displayFair)=>({p:{name},a:{displayFair}});

test('the list is the shortest fair odds first, and never a player we have not priced',()=>{
 assert.deepEqual(m.exports.mostLikely([row('B',3),row('A',3),row('None',null),row('C',1.8),row('D',9)],3).map(x=>x.p.name),['C','A','B']);
});
test('it ranks chances only: no value figure, no tip, and the frozen winners list is gone',()=>{
 const list=read('src/components/fair-odds-lab/LikelyScorers.tsx'),board=read('src/components/fair-odds-lab/DailyPitchBoard.tsx'),page=read('src/app/fair-odds-lab/page.tsx');
 assert.doesNotMatch(list,/\bedge\b|signedMetric|priceGap|\bEV\b|—/);
 assert.match(list,/not a list of tips/);
 assert.match(board,/<LikelyScorers /);
 // A player from another day opens too: the day filter moves to his match first.
 assert.match(board,/if \(!inScope\(f\)\) \{ setDate\(f\.date\); setLeague\("all"\); \} open\(f/);
 assert.doesNotMatch(board+page,/lab-hits|LabHits|highlights|latest winners/i);
});
