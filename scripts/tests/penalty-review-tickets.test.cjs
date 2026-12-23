const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('typescript');
const root=path.resolve(__dirname,'../..');
function load(file,imports={}) {const module={exports:{}};vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(root,file),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,esModuleInterop:true}}).outputText,{module,exports:module.exports,require:n=>Object.hasOwn(imports,n)?imports[n]:require(n),Date,Intl,URL,structuredClone});return module.exports;}
const plain=x=>JSON.parse(JSON.stringify(x));
const names=load('src/lib/player-name-matching.ts');
const editorial=load('src/lib/penalty-editorial.ts');
const api=load('src/lib/penalty-review-tickets.ts',{'./player-name-matching':names});
const news=load('src/lib/penalty-news.ts');
const archive=require('../../data/penalty-news/articles.json').articles;
const now=new Date('2026-12-23T10:00:00Z');
const report=(over={})=>({id:'p1',slug:'2026-12-20-enes-unal-1',date:'2026-12-20',league:'la-liga',leagueLabel:'La Liga',player:'Enes Ünal',club:'Getafe',clubUrl:'/penalty-takers/la-liga/getafe',opponent:'Levante UD',home:'Getafe',away:'Levante UD',minute:'90+1',outcome:'scored',publishedAt:'2026-12-20T23:32:02Z',...over});
const club={id:'la-liga|getafe',team:'Getafe',league:'La Liga',leagueKey:'la-liga',url:'/penalty-takers/la-liga/getafe'};
const missing=(articles,over={})=>plain(api.missingReviewTickets({articles,clubs:[club],tickets:[],decisions:{},savedAt:{},now,...over}));

test('a published penalty with no ticket becomes an open ticket (Unal, Getafe v Levante, 20 Dec 2026)',()=>{
  const [t,...rest]=missing([report()]);
  assert.equal(rest.length,0);
  assert.equal(t.id,'news|2026-12-20-enes-unal-1');
  assert.equal(t.clubId,'la-liga|getafe');
  assert.equal(t.status,'active');
  assert.deepEqual(t.incident,{date:'2026-12-20',opponent:'Levante UD',player:'Enes Ünal',minute:'90+1',outcome:'scored'});
  assert.match(t.evidence.join(' '),/could not confirm who was on the pitch/i);
});
test('a normal ticket for the same club, day and player prevents a second one',()=>{
  assert.deepEqual(missing([report()],{tickets:[{id:'x',clubId:'la-liga|getafe',date:'2026-12-20',taker:'E. Ünal'}]}),[]);
  assert.equal(missing([report()],{tickets:[{id:'x',clubId:'la-liga|getafe',date:'2026-12-20',taker:'Borja Mayoral'}]}).length,1);
});
test('a decision made on a ticket that has since left the feed is remembered',()=>{
  const cases=[
    [{club:'Alaves',league:'la-liga',player:'Toni Martínez',date:'2026-12-12'},'2026-12-12|la-liga|alavs|levante|martnez'],
    [{club:'Borussia M.Gladbach',league:'bundesliga',player:'Kevin Diks',date:'2026-12-12'},'2026-12-12|bundesliga|borussia mnchengladbach|werder bremen|diks'],
    [{club:'Monaco',league:'ligue-1',player:'Folarin Balogun',date:'2026-12-13'},'2026-12-13|ligue-1|as monaco|stade rennais|balogun'],
    [{club:'Hamburger SV',league:'bundesliga',player:'Fábio Vieira',date:'2026-12-05'},'2026-12-05|bundesliga|hamburg sv|1 fc union berlin|vieira'],
    [{club:'Arsenal',league:'epl',player:'Martin Ødegaard',date:'2026-12-13'},'2026-12-13|epl|arsenal|bournemouth|degaard'],
    [{club:'Atalanta',league:'serie-a',player:'Franck Kessié',date:'2026-12-20'},'2026-12-20|serie-a|atalanta|napoli|kessi'],
  ];
  for(const [over,id] of cases){
    const clubs=[{...club,id:'c',team:over.club,leagueKey:over.league,url:'/c'}];
    assert.deepEqual(missing([report({...over,clubUrl:'/c'})],{clubs,decisions:{[id]:{status:'ignored'}}}),[],id);
    assert.equal(missing([report({...over,clubUrl:'/c'})],{clubs}).length,1,id);
  }
});
test('brothers on the same day stay separate (Sebastiano and Pio Esposito)',()=>{
  const clubs=[{...club,id:'i',team:'Inter',leagueKey:'serie-a',url:'/i'}];
  const a=report({club:'Inter',league:'serie-a',clubUrl:'/i',player:'Pio Esposito',date:'2026-12-19'});
  assert.equal(missing([a],{clubs,decisions:{'2026-12-19|serie-a|sassuolo|parma|esposito':{status:'ignored'}}}).length,1);
});
test('its own decision is kept, an order saved after the report closes it, one saved before does not',()=>{
  const own=missing([report()],{decisions:{'news|2026-12-20-enes-unal-1':{status:'ignored'}}});
  assert.equal(own[0].status,'ignored');
  assert.deepEqual(missing([report()],{savedAt:{'la-liga|getafe':'2026-12-23T09:00:00Z'}}),[]);
  assert.equal(missing([report()],{savedAt:{'la-liga|getafe':'2026-12-19T09:00:00Z'}}).length,1);
});
test('a decision on a report ticket still counts when the scan catches up later',()=>{
  const late={clubId:'la-liga|getafe',date:'2026-12-20',taker:'E. Ünal'};
  assert.equal(api.reportDecision(late,[report()],[club],{'news|2026-12-20-enes-unal-1':{status:'ignored'}}),'ignored');
  assert.equal(api.reportDecision(late,[report()],[club],{}),undefined);
  assert.equal(api.reportDecision({...late,taker:'Borja Mayoral'},[report()],[club],{'news|2026-12-20-enes-unal-1':{status:'ignored'}}),undefined);
});
test('fresh reports wait six hours for the normal ticket; old, unknown and undated ones stay out',()=>{
  assert.equal(missing([report()],{now:new Date('2026-12-21T02:00:00Z')}).length,0);
  assert.equal(missing([report()],{now:new Date('2026-12-21T06:00:00Z')}).length,1);
  assert.equal(missing([report()],{now:new Date('2027-01-20T10:00:00Z')}).length,0);
  assert.equal(missing([report({clubUrl:'/other'})]).length,0);
  assert.equal(missing([report({publishedAt:''})]).length,0);
});
test('two penalties by one player in a match make one ticket',()=>{
  assert.equal(missing([report(),report({id:'p2',slug:'2026-12-20-enes-unal-2',minute:'70'})]).length,1);
});

const row={actual_taker:'Trai Hume',actual_role_pre_match:'none',team:'Sunderland',opponent:'Newcastle United',date:'2026-12-06',
  primary_pre_match:'Enzo Le Fée',secondary_pre_match:'Habib Diarra',tertiary_pre_match:'Granit Xhaka',
  primary_on_pitch_at_penalty:'No - unavailable',secondary_on_pitch_at_penalty:'No - unavailable',tertiary_on_pitch_at_penalty:'No, unavailable'};
test('a surprise taker gets one factual line built only from known pitch status',()=>{
  assert.equal(api.surpriseTakerNote(row),'Trai Hume took the penalty against Newcastle United on 6 Dec 2026 with Enzo Le Fée, Habib Diarra and Granit Xhaka off the pitch.');
  assert.equal(api.surpriseTakerNote({...row,actual_role_pre_match:'secondary',actual_taker:'Habib Diarra',tertiary_on_pitch_at_penalty:''}),'Habib Diarra took the penalty against Newcastle United on 6 Dec 2026 with Enzo Le Fée off the pitch.');
  assert.equal(api.surpriseTakerNote({...row,primary_on_pitch_at_penalty:'Yes - started'}),'Trai Hume took the penalty against Newcastle United on 6 Dec 2026 with Enzo Le Fée on the pitch, and Habib Diarra and Granit Xhaka off it.');
});
test('no line for the first choice, or when any status above the taker is unknown',()=>{
  assert.equal(api.surpriseTakerNote({...row,actual_role_pre_match:'primary'}),'');
  assert.equal(api.surpriseTakerNote({...row,secondary_on_pitch_at_penalty:'Unknown'}),'');
  assert.equal(api.surpriseTakerNote({...row,primary_pre_match:'',secondary_pre_match:'',tertiary_pre_match:''}),'');
  assert.equal(api.surpriseTakerNote({...row,actual_role_pre_match:''}),'');
});

const order={primary:'A',secondary:'B',tertiary:'C'};
const state=()=>({revision:1,payload:{tickets:{},clubs:{},audit:[{id:'1',at:'2026-12-07T09:45:00Z',action:'done',ticket:'t0',club:'epl|leeds',before:order,after:null,reason:''},{id:'2',at:'2026-12-08T09:45:00Z',action:'defer',ticket:'t1',club:'epl|fulham',before:order,after:null,reason:''}]}});
const change=(s,c,at='2026-12-23T10:00:00Z')=>plain(editorial.editorialChange(s,c,order,'2026/27',at,'id',c.incident));
test('Done records a review date and the public line, without touching the order',()=>{
  const n=change(state(),{action:'done',ticket:'t',club:'epl|sunderland',note:'Line.',incident:{date:'2026-12-06',player:'Trai Hume'}});
  assert.deepEqual(n.reviews['epl|sunderland'],{at:'2026-12-23T10:00:00Z',ticket:'t',note:'Line.',date:'2026-12-06',player:'Trai Hume'});
  assert.deepEqual(n.clubs,{});
  assert.deepEqual(n.reviews['epl|leeds'],{at:'2026-12-07T09:45:00Z'},'earlier Done clicks count too');
  assert.equal(n.reviews['epl|fulham'],undefined,'deferring is not a review');
});
test('reopening removes the review that ticket made; saving an order drops the old line',()=>{
  const done=change(state(),{action:'done',ticket:'t',club:'epl|sunderland',note:'Line.',incident:{date:'2026-12-06',player:'Trai Hume'}});
  assert.equal(change({revision:2,payload:done},{action:'reopen',ticket:'t',club:'epl|sunderland'}).reviews['epl|sunderland'],undefined);
  const saved=change({revision:2,payload:done},{action:'save',ticket:'',club:'epl|sunderland',order,reason:'New order',source:''},'2026-12-24T10:00:00Z');
  assert.deepEqual(saved.reviews['epl|sunderland'],{at:'2026-12-24T10:00:00Z'});
});

test('page and sitemap dates move for a new order or a new penalty, never for a review alone',()=>{
  const team={publicUpdatedAt:'2026-09-02',checkedAt:'2026-12-20',relativeUrl:'/x'};
  assert.equal(news.clubPenaltyContentDate(team),'2026-09-02');
  assert.equal(news.clubPenaltyContentDate(team,{publishedAt:'2026-11-08T21:00:00Z'}),'2026-11-08');
  assert.equal(news.clubPenaltyContentDate({...team,publicUpdatedAt:'2026-12-23'},{publishedAt:'2026-11-08T21:00:00Z'}),'2026-12-23');
  assert.equal(news.clubPenaltyContentDate({publicUpdatedAt:''}),'');
});
test('the public line shows only while it describes the latest recorded penalty',()=>{
  const r={at:'x',note:'Line.',date:'2026-12-06',player:'Trai Hume'};
  assert.equal(api.publicTakerNote(r,{date:'2026-12-06',player:'Trai Hume'}),'Line.');
  assert.equal(api.publicTakerNote(r,{date:'2026-12-20',player:'Enzo Le Fée'}),'');
  assert.equal(api.publicTakerNote(r,undefined),'');
  assert.equal(api.publicTakerNote(undefined,{date:'2026-12-06',player:'Trai Hume'}),'');
});
test('every saved report still names a club page and a publication time',()=>{
  assert.ok(archive.length>100);
  assert.ok(archive.every(a=>a.clubUrl&&Number.isFinite(Date.parse(a.publishedAt))&&a.slug));
});
