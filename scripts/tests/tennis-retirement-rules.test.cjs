const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('typescript');
const root=path.resolve(__dirname,'../..');
const read=f=>fs.readFileSync(path.join(root,f),'utf8');
const m={exports:{}};
vm.runInNewContext(ts.transpileModule(read('src/lib/tennis-retirement-rules.ts'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,{module:m,exports:m.exports});
const {TENNIS_RETIREMENT_RULES:rules,RETIREMENT_FAMILIES:families,RETIREMENT_REVIEW_DATE:review,RETIREMENT_PUBLISHED_DATE:published,retirementAnswer}=m.exports;
const page=read('src/app/resources/tennis-retirement-rules/page.tsx');
const by=name=>rules.find(r=>r.name===name);

test('every bookmaker has one anchor, an https source and its own check date',()=>{
  assert.equal(new Set(rules.map(r=>r.slug)).size,rules.length);
  for(const r of rules){
    assert.match(r.slug,/^[a-z0-9-]+$/);
    assert.match(r.source,/^https:\/\//);
    assert.match(r.checked,/^2026-\d{2}-\d{2}$/);
    assert.ok(r.checked>=published&&r.checked<=review,r.name);
    assert.ok(families[r.family],r.name);
  }
});
test('bookmakers we could not re-read keep their older date',()=>{
  for(const name of ['bet365','Betfred','Betway','10bet','QuinnBet']) assert.equal(by(name).checked,'2026-10-07',name);
});
test('each rule type gives one set of results',()=>{
  const results=Object.fromEntries(Object.entries(families).map(([k,v])=>[k,[v.early.own,v.early.opponent,v.late.own,v.late.opponent].join()]));
  assert.deepEqual(results,{match:'Refund,Refund,Refund,Refund',set:'Refund,Refund,Loses,Paid',protection:'Refund,Refund,Refund,Paid',advance:'Loses,Paid,Loses,Paid'});
});
test('rules match what each bookmaker publishes',()=>{
  assert.deepEqual(rules.filter(r=>r.family==='set').map(r=>r.name).sort().join(),'Betfair Exchange,Coral,Ladbrokes');
  assert.deepEqual(rules.filter(r=>r.family==='protection').map(r=>r.name).sort().join(),'Betfair Sportsbook,Paddy Power,Sky Bet');
  assert.equal(rules.filter(r=>r.family==='advance').map(r=>r.name).join(),'Unibet');
  for(const name of ['bet365','William Hill','Betfred','Betway','BetVictor','BetMGM UK','BoyleSports']) assert.equal(by(name).family,'match',name);
  // Unibet ties "first point" to the game market, not to the match winner.
  assert.doesNotMatch(JSON.stringify(by('Unibet'))+retirementAnswer(by('Unibet')),/first point must|after the first point/i);
  assert.match(by('BetMGM UK').note,/ITF/);
  assert.doesNotMatch(page+JSON.stringify(rules),/888/);
  for(const name of ['Sky Bet','Paddy Power','Betfair Sportsbook']) assert.match(by(name).note,/ITF, UTR and exhibition/);
});
test('the answer names the bookmaker first and is plain text a search engine can read',()=>{
  for(const r of rules) assert.ok(retirementAnswer(r).startsWith(r.name),r.name);
  assert.match(page,/<table/);
  assert.match(page,/tennis retirement rules<\/h3>/);
  assert.doesNotMatch(page,/use client|TennisRetirementComparison/);
});
test('title fits a phone result and the count is taken from the data',()=>{
  const title=`Tennis Retirement Rules: ${rules.length} UK Bookmakers Compared | Il Margine`;
  assert.ok(title.length<=65,String(title.length));
  assert.match(page,/Tennis Retirement Rules: \$\{TENNIS_RETIREMENT_RULES\.length\} UK Bookmakers Compared/);
  assert.match(read('src/lib/resources.ts'),new RegExp(`Compare ${rules.length} UK bookmakers`));
});
