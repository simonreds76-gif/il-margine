const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('typescript');
let reports=[];
function load(file,imports={}) {imports={'@/lib/penalty-club-aliases.json':require('../../src/lib/penalty-club-aliases.json'),...(file.endsWith('penalty-admin-reader.ts')?{'@/lib/penalty-news-data':{penaltyNews:{articles:reports}},'@/lib/penalty-review-tickets':load('src/lib/penalty-review-tickets.ts',{'./player-name-matching':load('src/lib/player-name-matching.ts')})}:{}),...imports};const module={exports:{}};vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.resolve(file),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,esModuleInterop:true}}).outputText,{module,exports:module.exports,require:n=>imports[n]??require(n),structuredClone,Intl,URL,Request,Response,AbortSignal,Date,process:{env:{}}});return module.exports;}
const model=load('src/lib/penalty-editorial.ts');
const newsImports = {
  '@/lib/penalty-news-data': {penaltyNews: require('../../data/penalty-news/articles.json')},
  '@/lib/penalty-review-news': load('src/lib/penalty-review-news.ts', {
    './penalty-club-aliases.json': require('../../src/lib/penalty-club-aliases.json'),
    './player-name-matching': load('src/lib/player-name-matching.ts'),
  }),
};
const order={primary:'First',secondary:'Second',tertiary:'Third'};
const state=()=>({revision:3,payload:{tickets:{other:{status:'deferred',updated_at:'old'}},clubs:{existing:{order,season:'2026/27',at:'old',reason:'evidence',source:''}},audit:[]}});

function reportReader(rows, decisions={}) {
  const query={select:()=>query,eq:()=>query,abortSignal:()=>query,single:async()=>({data:{generated:'today',watchlist:{rows}}})};
  const leagues=['epl','serie-a','la-liga','bundesliga','ligue-1'].map(key=>({key,label:key,short:key,teams:Object.keys(JSON.parse(fs.readFileSync(`data/goalscorer/${key}-penalty-takers.json`,'utf8'))).filter(t=>!t.startsWith('_')).map(team=>({team,...order,relativeUrl:'/test',conditionNote:''}))}));
  return load('src/lib/penalty-admin-reader.ts',{'server-only':{},'@/lib/supabase-server':{getSupabaseAdmin:()=>({from:()=>query})},'@/lib/club-penalty-takers':{readClubPenaltyData:async()=>leagues},'@/lib/goalscorer-penalty-review-state':{readPenaltyReviewState:async()=>decisions},'@/lib/penalty-editorial-store':{readPenaltyEditorial:async()=>state()},'@/lib/penalty-editorial':model});
}

test('Leipzig, Bayern and Parma tickets resolve to existing editable clubs without changing ticket decisions',async()=>{
  const rows=[{row_id:'nusa',league:'bundesliga',team:'RB Leipzig'},{row_id:'kane',league:'bundesliga',team:'Bayern München'},{row_id:'bernabe',league:'serie-a',team:'Parma'}];
  const decisions={nusa:{status:'ignored'},kane:{status:'applied'},bernabe:{status:'deferred'}};
  const report=await reportReader(rows,decisions).penaltyAdminReport();
  assert.deepEqual(Array.from(report.tickets,t=>t.clubId),['bundesliga|rasenballsportleipzig','bundesliga|bayernmunich','serie-a|parmacalcio1913']);
  assert.deepEqual(Array.from(report.tickets,t=>t.status),['ignored','applied','deferred']);
  assert.deepEqual(Array.from(report.tickets,t=>t.id),['nusa','kane','bernabe']);
});

test('all registered aliases resolve to their canonical club within the same league',async()=>{
  const aliases=require('../../src/lib/penalty-club-aliases.json');
  const rows=Object.entries(aliases).map(([key])=>({row_id:key,league:key.split('|')[0],team:key.split('|')[1]}));
  const report=await reportReader(rows).penaltyAdminReport();
  for(const ticket of report.tickets) assert.equal(ticket.clubId,model.penaltyKey(ticket.league,aliases[ticket.id]),ticket.id);
});

test('unknown display labels can fall back to a verified source name; conflicts and wrong leagues stay blocked',async()=>{
  const rows=[
    {row_id:'fallback',league:'bundesliga',public_team:'Unmapped display label',team:'RB Leipzig'},
    {row_id:'conflict',league:'bundesliga',public_team:'Bayern Munich',team:'RB Leipzig'},
    {row_id:'league',league:'serie-a',team:'RB Leipzig'},
    {row_id:'unknown',league:'bundesliga',team:'Leipzig academy'},
  ];
  const report=await reportReader(rows).penaltyAdminReport();
  assert.equal(report.tickets[0].clubId,'bundesliga|rasenballsportleipzig');
  assert.ok(report.tickets.slice(1).every(t=>t.clubId===null));
});
test('Done closes only its ticket and never changes hierarchy or original state',()=>{const s=state();const n=model.editorialChange(s,{action:'done',ticket:'ticket',club:'existing'},order,'2026/27','today','audit');assert.equal(n.tickets.ticket.status,'ignored');assert.deepEqual(n.clubs,s.payload.clubs);assert.deepEqual(n.tickets.other,s.payload.tickets.other);assert.equal(s.payload.tickets.ticket,undefined);assert.equal(n.audit[0].after,null);});
test('save changes order and closes ticket in one payload; reopen preserves that order',()=>{const next={primary:'Third',secondary:'First',tertiary:'Second'};const n=model.editorialChange(state(),{action:'save',ticket:'ticket',club:'existing',order:next,reason:'New verified evidence',source:'https://example.com/match'},order,'2026/27','today','audit');assert.deepEqual(JSON.parse(JSON.stringify(n.clubs.existing.order)),next);assert.equal(n.tickets.ticket.status,'applied');assert.equal(n.audit[0].before.primary,'First');const r=model.editorialChange({revision:4,payload:n},{action:'reopen',ticket:'ticket',club:'existing'},next,'2026/27','later','a2');assert.equal(r.tickets.ticket.status,'active');assert.equal(JSON.stringify(r.clubs),JSON.stringify(n.clubs));});
test('invalid names, duplicate players, gaps and unsafe source URLs are rejected',()=>{for(const bad of [{primary:'',secondary:'B',tertiary:''},{primary:'B',secondary:'b',tertiary:''},{primary:'A',secondary:'',tertiary:'C'},{primary:'<script>',secondary:'',tertiary:''}])assert.throws(()=>model.validOrder(bad));assert.throws(()=>model.editorialChange(state(),{action:'save',ticket:'t',club:'c',order,reason:'evidence',source:'javascript:alert(1)'},order,'2026/27','today','a'));});
test('storage uses compare and swap and rejects concurrent changes',async()=>{const conditions=[];const q={update:()=>q,eq:(...a)=>{conditions.push(a);return q;},select:()=>q,abortSignal:()=>q,maybeSingle:async()=>({data:null,error:null})};const store=load('src/lib/penalty-editorial-store.ts',{'server-only':{},'next/cache':{unstable_cache:f=>f},'@/lib/supabase-server':{getSupabaseAdmin:()=>({from:()=>q})}});await assert.rejects(store.savePenaltyEditorial(3,state().payload),/CONFLICT/);assert.deepEqual(conditions,[['id','editorial'],['revision',3]]);});
test('API rejects unauthenticated, cross-origin, unknown tickets, wrong clubs and stale edits without writes',async()=>{let auth=false,writes=0;const report={tickets:[{id:'t',clubId:'c'}],clubs:[{id:'c',order}]};const route=load('src/app/api/admin/penalty-reviews/route.ts',{...newsImports,'next/server':{NextResponse:{json:(b,o)=>Response.json(b,o)}},'next/cache':{revalidatePath:()=>{},revalidateTag:()=>{}},'@/lib/admin-auth':{isAdminSession:async()=>auth},'@/lib/admin-same-origin':load('src/lib/admin-same-origin.ts'),'@/lib/penalty-admin-reader':{penaltyAdminReport:async()=>report},'@/lib/penalty-editorial-store':{readPenaltyEditorial:async()=>state(),savePenaltyEditorial:async()=>{writes++;return 4;}},'@/lib/penalty-editorial':model,'@/lib/club-penalty-takers':{CLUB_PENALTY_SEASON:'2026/27'}});const req=(c,origin='https://site.test')=>new Request('https://site.test/api/admin/penalty-reviews',{method:'POST',headers:{origin},body:JSON.stringify(c)});const c={action:'done',ticket:'t',club:'c',revision:3};assert.equal((await route.GET()).status,401);assert.equal((await route.POST(req(c))).status,401);auth=true;assert.equal((await route.POST(req(c,'https://other.test'))).status,403);assert.equal((await route.POST(req({...c,ticket:'unknown'}))).status,409);assert.equal((await route.POST(req({...c,revision:2}))).status,409);assert.equal((await route.POST(req({...c,action:'save',club:'wrong'}))).status,400);assert.equal(writes,0);assert.equal((await route.POST(req(c))).status,200);assert.equal(writes,1);});
test('public pages use a saved order only for its season, preserving archived records',async()=>{const read=p=>JSON.parse(fs.readFileSync(p,'utf8'));const season=read('data/goalscorer/club-penalty-season.json');let overrides={};const api=load('src/lib/club-penalty-takers.ts',{'./local-football-portrait':{localFootballPortrait:()=>null},'server-only':{},react:{cache:f=>f},'@/lib/config':{BASE_URL:'https://ilmargine.bet'},'@/lib/penalty-editorial-store':{readPenaltyOverrides:async()=>overrides, readPenaltyReviews: async () => ({}) },'@/lib/penalty-editorial':model,'@/lib/player-name-matching':load('src/lib/player-name-matching.ts'),'@/lib/football-club-names':load('src/lib/football-club-names.ts'),'@/lib/project-file-paths':{getKnownProjectFilePath:p=>path.resolve(p)},'../data/club-badges.json':read('src/data/club-badges.json'),'../../data/goalscorer/club-penalty-season.json':season});const baseline=await api.readClubPenaltyData();const league=baseline[0],club=league.teams[0],key=model.penaltyKey(league.key,club.team);overrides={[key]:{order:{primary:'Test player',secondary:'',tertiary:''},season:season.label,at:'2026-10-14T12:00:00Z',reason:'Verified editorial test',source:''}};const changed=await api.readClubPenaltyData();assert.equal(changed[0].teams[0].primary,'Test player');assert.equal(JSON.stringify(changed[0].archivedTeams),JSON.stringify(league.archivedTeams));overrides[key].season='old';assert.equal((await api.readClubPenaltyData())[0].teams[0].primary,club.primary);});
test('known Spanish club aliases resolve exact review identities',async()=>{const query={select:()=>query,eq:()=>query,abortSignal:()=>query,single:async()=>({data:{generated:'today',watchlist:{rows:[{row_id:'a',league:'la-liga',team:'Deportivo Alavés'},{row_id:'b',league:'la-liga',team:'Deportivo A Coruña'}]}}})};const api=load('src/lib/penalty-admin-reader.ts',{'server-only':{},'@/lib/supabase-server':{getSupabaseAdmin:()=>({from:()=>query})},'@/lib/club-penalty-takers':{readClubPenaltyData:async()=>[{key:'la-liga',label:'La Liga',short:'La Liga',teams:['Alaves','Deportivo La Coruna'].map(team=>({team,...order,relativeUrl:'/test',conditionNote:''}))}]},'@/lib/goalscorer-penalty-review-state':{readPenaltyReviewState:async()=>({})},'@/lib/penalty-editorial-store':{readPenaltyEditorial:async()=>state()},'@/lib/penalty-editorial':model});const r=await api.penaltyAdminReport();assert.ok(r.tickets.every(t=>t.clubId));assert.notEqual(r.tickets[0].clubId,r.tickets[1].clubId);});
test('same-origin accepts the browser Host behind a proxy but rejects cross-site and absent origins',()=>{const {isAdminSameOrigin}=load('src/lib/admin-same-origin.ts');const req=origin=>new Request('http://localhost:3021/api/admin/penalty-reviews',{headers:{host:'127.0.0.1:3021',...(origin?{origin}:{})}});assert.equal(isAdminSameOrigin(req('http://127.0.0.1:3021')),true);assert.equal(isAdminSameOrigin(req('https://attacker.test')),false);assert.equal(isAdminSameOrigin(req()),false);});

test('AS Monaco review tickets open the Monaco hierarchy (Balogun, Rennes v Monaco, 13 Dec 2026)',async()=>{const query={select:()=>query,eq:()=>query,abortSignal:()=>query,single:async()=>({data:{generated:'today',watchlist:{rows:[{row_id:'m',league:'ligue-1',team:'AS Monaco'}]}}})};const api=load('src/lib/penalty-admin-reader.ts',{'server-only':{},'@/lib/supabase-server':{getSupabaseAdmin:()=>({from:()=>query})},'@/lib/club-penalty-takers':{readClubPenaltyData:async()=>[{key:'ligue-1',label:'Ligue 1',short:'Ligue 1',teams:['Monaco'].map(team=>({team,...order,relativeUrl:'/test',conditionNote:''}))}]},'@/lib/goalscorer-penalty-review-state':{readPenaltyReviewState:async()=>({})},'@/lib/penalty-editorial-store':{readPenaltyEditorial:async()=>state()},'@/lib/penalty-editorial':model});const r=await api.penaltyAdminReport();assert.equal(r.tickets[0].clubId,model.penaltyKey('ligue-1','Monaco'));});

test('Admin queues a published penalty the match scan held back, and Done stores the server-built line only',async()=>{
  reports=[{slug:'s1',date:new Date(Date.now()-2*864e5).toISOString().slice(0,10),league:'la-liga',player:'Enes Ünal',club:'Getafe',clubUrl:'/test',opponent:'Levante UD',home:'Getafe',away:'Levante UD',minute:'90+1',outcome:'scored',publishedAt:new Date(Date.now()-864e5).toISOString()}];
  try {
    const r=await reportReader([]).penaltyAdminReport();
    assert.equal(r.tickets.length,1);
    assert.equal(r.tickets[0].id,'news|s1');
    assert.equal(r.tickets[0].status,'active');
    const done=await reportReader([],{'news|s1':{status:'ignored'}}).penaltyAdminReport();
    assert.equal(done.tickets[0].status,'ignored');
  } finally {reports=[];}
  let saved;const report={tickets:[{id:'t',clubId:'c',publicNote:'Server line.',incident:{date:'2026-12-06',player:'P'}}],clubs:[{id:'c',order}]};
  const route=load('src/app/api/admin/penalty-reviews/route.ts',{...newsImports,'next/server':{NextResponse:{json:(b,o)=>Response.json(b,o)}},'next/cache':{revalidatePath:()=>{},revalidateTag:()=>{}},'@/lib/admin-auth':{isAdminSession:async()=>true},'@/lib/admin-same-origin':load('src/lib/admin-same-origin.ts'),'@/lib/penalty-admin-reader':{penaltyAdminReport:async()=>report},'@/lib/penalty-editorial-store':{readPenaltyEditorial:async()=>state(),savePenaltyEditorial:async(_,p)=>{saved=p;return 4;}},'@/lib/penalty-editorial':model,'@/lib/club-penalty-takers':{CLUB_PENALTY_SEASON:'2026/27'}});
  const res=await route.POST(new Request('https://site.test/api/admin/penalty-reviews',{method:'POST',headers:{origin:'https://site.test'},body:JSON.stringify({action:'done',ticket:'t',club:'c',revision:3,note:'Browser line.'})}));
  assert.equal(res.status,200);
  assert.equal(saved.reviews.c.note,'Server line.');
});
