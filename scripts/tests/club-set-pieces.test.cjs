const {test,before}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const ts=require('typescript');
const root=path.join(__dirname,'../..');
const read=file=>fs.readFileSync(path.join(root,file),'utf8');
const saved=()=>JSON.parse(read('src/data/club-set-pieces.json'));
const lib=(()=>{const m={exports:{}};new Function('module','exports','require',ts.transpileModule(read('src/lib/club-set-pieces.ts'),{compilerOptions:{module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText)(m,m.exports,()=>saved());return m.exports;})();
let build;
before(async()=>{build=await import('../build-club-set-pieces.mjs');});

/* the file */
const player=(id,team,corners)=>({id,name:'N '+id,team,s:corners===undefined?{}:{corners}});
const match=(id,date,players,shots=[],home='t1',away='t2')=>({id,date,status:'finished',home:{id:home},away:{id:away},players,shots,lineups:{home:{starters:[],subs:[]},away:{starters:[],subs:[]}}});
const kick=(p,team,ev='Miss',sit='FreeKick')=>({p,team,ev,sit});
const spell=(club,to=null)=>({club,to});
const person=(id,name,...clubs)=>({name,clubs,ids:{pitchapi:{value:id}}});
const map={clubs:{'IMC-1':{ids:{pitchapi:{value:'t1'}}},'IMC-2':{ids:{pitchapi:{value:'t2'}}}},
 players:{'IMP-1':person('a','Ann One',spell('IMC-1')),'IMP-2':person('b','Bob Two',spell('IMC-1')),'IMP-3':person('g','Gone Guy',spell('IMC-1','2026-12-01'),spell('IMC-2'))}};
const pages={'/penalty-takers/epl/one':'IMC-1','/penalty-takers/epl/two':'IMC-2'};
const board=games=>build.setPieces(games,pages,map).clubs;

test('corners and direct free kicks are counted by player ID, most first',()=>{
 const one=board([match('m1','2026-12-01',[player('a','t1',3),player('b','t1',5),player('z','t2',2)],[kick('a','t1','Goal'),kick('a','t1'),kick('b','t1','Miss','SetPiece'),kick('z','t2')]),
  match('m2','2026-12-08',[player('a','t1',4)],[kick('b','t1')])])['/penalty-takers/epl/one'];
 assert.deepEqual(one,{matches:2,through:'2026-12-08',
  freeKicks:{total:3,takers:[{id:'IMP-1',name:'Ann One',taken:2,goals:1,last:'2026-12-01'},{id:'IMP-2',name:'Bob Two',taken:1,goals:0,last:'2026-12-08'}]},
  corners:{total:12,takers:[{id:'IMP-1',name:'Ann One',taken:7,last:'2026-12-08'},{id:'IMP-2',name:'Bob Two',taken:5,last:'2026-12-01'}]}});
 assert.equal(one.corners.now,undefined);
});
test('a player who left stays in the total but is not shown',()=>{
 const one=board([match('m1','2026-11-20',[player('g','t1',6),player('a','t1',2)])])['/penalty-takers/epl/one'];
 assert.equal(one.corners.total,8);
 assert.deepEqual(one.corners.takers.map(t=>t.id),['IMP-1']);
});
test('a player with no entry in the map shows only while his club still names him',()=>{
 const old=match('m0','2026-08-20',[player('x','t1',9),player('a','t1',1)]);
 const later=Array.from({length:6},(_,i)=>match('n'+i,`2026-12-0${i+1}`,[player('a','t1',1)]));
 assert.deepEqual(board([old,...later])['/penalty-takers/epl/one'].corners.takers.map(t=>t.id),['IMP-1']);
 const benched={...later[5],lineups:{home:{starters:[],subs:[{id:'x'}]},away:{starters:[],subs:[]}}};
 assert.deepEqual(board([old,...later.slice(0,5),benched])['/penalty-takers/epl/one'].corners.takers.map(t=>t.id),['x','IMP-1']);
});
test('a leader who took none in the last three matches brings up who takes them now',()=>{
 const games=[match('m1','2026-11-01',[player('a','t1',20)]),match('m2','2026-11-08',[player('b','t1',2)]),match('m3','2026-11-15',[player('b','t1',3)]),match('m4','2026-11-22',[player('b','t1',1)])];
 assert.deepEqual(board(games)['/penalty-takers/epl/one'].corners.now,{id:'IMP-2',name:'Bob Two',taken:6});
 assert.equal(board(games.slice(0,3))['/penalty-takers/epl/one'].corners.now,undefined);
});
test('each league lists its busiest corner takers and every free-kick goal, players who left included',()=>{
 const {leagues}=build.setPieces([match('m1','2026-11-20',[player('g','t1',6),player('a','t1',2),player('z','t2',3)],[kick('g','t1','Goal'),kick('a','t1'),kick('z','t2','Goal','SetPiece')]),
  match('m2','2026-12-08',[player('a','t1',5)],[kick('a','t1','Goal')])],pages,map);
 assert.deepEqual(leagues,{epl:{matches:2,through:'2026-12-08',corners:16,freeKicks:3,
  cornerTakers:[{id:'IMP-1',name:'Ann One',club:'/penalty-takers/epl/one',taken:7},{id:'IMP-3',name:'Gone Guy',club:'/penalty-takers/epl/one',taken:6},{id:'z',name:'N z',club:'/penalty-takers/epl/two',taken:3}],
  freeKickGoals:[{id:'IMP-1',name:'Ann One',club:'/penalty-takers/epl/one',goals:1,last:'2026-12-08'},{id:'IMP-3',name:'Gone Guy',club:'/penalty-takers/epl/one',goals:1,last:'2026-11-20'}]}});
});
test('the club table shows who takes them now, then the others, and says when the season leader has stopped',()=>{
 const order=lib.setPieceOrder;
 assert.deepEqual(order(row(80,t('Declan Rice',32),t('Martin Ødegaard',23),t('C',9),t('D',2))).map(p=>[p.name,p.note]),[['Declan Rice','32 of 80'],['Martin Ødegaard','23'],['C','9']]);
 const now={id:'Morgan Gibbs-White',name:'Morgan Gibbs-White',taken:9};
 assert.deepEqual(order({...row(63,t('Neco Williams',21),t('Morgan Gibbs-White',20),t('C',5)),now}).map(p=>[p.name,p.note]),[['Morgan Gibbs-White','9 in the last 3 matches'],['Neco Williams','21 of 63, none in the last 3'],['C','5']]);
 assert.deepEqual(order(row(0)),[]);
});
test('a player the map does not link yet is joined by the checked list, never by his name',()=>{
 const people={...map,players:{...map.players,'IMP-9':{name:'Nine Full',clubs:[spell('IMC-1')],ids:{}}}},games=[match('m1','2026-12-01',[player('q','t1',4)])];
 assert.deepEqual(build.setPieces(games,pages,people,{q:'IMP-9'}).clubs['/penalty-takers/epl/one'].corners.takers.map(x=>[x.id,x.name]),[['IMP-9','Nine Full']]);
 assert.throws(()=>build.setPieces(games,pages,people,{q:'IMP-404'}),/IMP-404/);
 const all=Object.values(saved().clubs).flatMap(c=>[...c.corners.takers,...c.freeKicks.takers]);
 assert.deepEqual([...new Set(all.filter(x=>!x.id.startsWith('IMP-')).map(x=>x.name))],[],'every taker needs a player ID, so he gets his own photo');
});
test('a photo kept under a player ID is written with the counts, because the live pages cannot open the player map',()=>{
 const people={...map,players:{...map.players,'IMP-1':{...map.players['IMP-1'],image:{saved:true,blocked:false,version:'0123456789ab'}},'IMP-2':{...map.players['IMP-2'],image:{saved:true,blocked:true,version:'0123456789ab'}}}};
 const games=[match('m1','2026-12-01',[player('a','t1',4),player('b','t1',2)],[kick('a','t1','Goal')])];
 const {clubs,leagues}=build.setPieces(games,pages,people);
 assert.deepEqual(clubs['/penalty-takers/epl/one'].corners.takers.map(x=>x.photo),['0123456789ab',undefined]);
 assert.equal(leagues.epl.freeKickGoals[0].photo,'0123456789ab');
});
test('an unknown club or an empty season is a fault, not an empty page',()=>{
 assert.throws(()=>build.setPieces([match('m1','2026-12-01',[])],{...pages,'/penalty-takers/epl/three':'IMC-3'},map),/IMC-3/);
 assert.throws(()=>board([]),/No matches/);
});

/* the words */
const t=(name,taken)=>({id:name,name,taken,goals:0,last:'2026-12-20'}),row=(total,...takers)=>({total,takers});
test('corners: one clear taker, a leader, a pair and nobody',()=>{
 const say=lib.cornerAnswer;
 assert.equal(say('Liverpool',row(110,t('Dominik Szoboszlai',77),t('Florian Wirtz',11))),'Dominik Szoboszlai takes most of them. He has taken 77 of Liverpool’s 110 corners in the league this season.');
 assert.equal(say('Arsenal',row(79,t('Declan Rice',32),t('Martin Ødegaard',23))),'Declan Rice takes them most often, with 32 of Arsenal’s 79 corners in the league this season. Martin Ødegaard is next with 23.');
 assert.equal(say('Arsenal',row(79,t('A',20),t('B',20))),'A and B take them most often, with 20 each of Arsenal’s 79 corners in the league this season.');
 assert.equal(say('Arsenal',{...row(63,t('A',21),t('B',20)),now:{name:'C',taken:9}}),'A has taken the most, 21 of Arsenal’s 63 corners in the league this season, but none in the last three matches. C has taken the most in those, with 9.');
 assert.match(say('Rennes',row(9,t('A',8))),/8 of Rennes’ 9 corners/);
 assert.equal(say('Arsenal',row(9)),'The players who took them earlier this season have left Arsenal.');
});
test('free kicks: the same rules, and few shots never make a main taker',()=>{
 const say=lib.freeKickAnswer;
 assert.equal(say('Liverpool',row(14,t('Dominik Szoboszlai',11),t('Alexis Mac Allister',2))),'Dominik Szoboszlai takes most of them. He has taken 11 of Liverpool’s 14 direct free kicks shot at goal in the league this season.');
 assert.equal(say('Arsenal',row(3,t('Eberechi Eze',2),t('Martin Ødegaard',1))),'Eberechi Eze takes them most often, with 2 of Arsenal’s 3 direct free kicks shot at goal in the league this season. Martin Ødegaard is next with 1.');
 assert.equal(say('Arsenal',row(3,t('A',1),t('B',1),t('C',1))),'No single taker. A, B and C have one each of Arsenal’s 3 direct free kicks shot at goal in the league this season.');
 assert.equal(say('Arsenal',row(1,t('A',1))),'A took Arsenal’s only direct free kick shot at goal in the league this season.');
 assert.equal(say('Arsenal',row(0)),'Arsenal have not shot a direct free kick at goal in the league this season.');
});

/* the saved file and the page */
test('all 96 clubs are in the file, the counts add up and no source is named',()=>{
 const text=read('src/data/club-set-pieces.json'),{season,clubs,leagues,...rest}=JSON.parse(text);
 assert.deepEqual(Object.keys(leagues).sort(),['bundesliga','epl','la-liga','ligue-1','serie-a']);
 for(const [key,l] of Object.entries(leagues)){assert.equal(l.cornerTakers.length,10,key);assert.ok([...l.cornerTakers,...l.freeKickGoals].every(x=>clubs[x.club]&&x.club.includes(`/${key}/`)),key);
  assert.equal(l.corners,Object.entries(clubs).filter(([u])=>u.includes(`/${key}/`)).reduce((n,[,c])=>n+c.corners.total,0),key);}
 assert.deepEqual(rest,{});assert.equal(season,'2026/27');
 assert.deepEqual(Object.keys(clubs).sort(),Object.keys(JSON.parse(read('config/set-piece-clubs.json'))).sort());
 assert.equal(Object.keys(clubs).length,96);
 for(const [url,club] of Object.entries(clubs))for(const kind of ['freeKicks','corners']){
  const {total,takers}=club[kind];
  assert.ok(takers.reduce((n,x)=>n+x.taken,0)<=total,url);
  assert.equal(new Set(takers.map(x=>x.id)).size,takers.length,url);
  assert.ok(takers.every((x,i)=>x.name&&x.taken>0&&(!i||takers[i-1].taken>=x.taken)),url);
 }
 assert.ok(Object.values(clubs).every(c=>c.corners.total>=c.matches),'corners');
});
test('every club in the file has a page',()=>{
 const slug=v=>v.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]+/g,' ').trim().replace(/ /g,'-');
 for(const league of ['epl','la-liga','serie-a','bundesliga','ligue-1']){
  const names=new Set(Object.keys(JSON.parse(read(`data/goalscorer/${league}-penalty-takers.json`))).map(slug));
  for(const url of Object.keys(saved().clubs).filter(u=>u.startsWith(`/penalty-takers/${league}/`)))assert.ok(names.has(url.split('/')[3]),url);
 }
});
test('the section is on live clubs only, never touches the penalty order and follows the page rules',()=>{
 const page=read('src/app/penalty-takers/[leagueSlug]/[teamSlug]/page.tsx');
 assert.match(page,/<ClubSetPieces/);
 assert.match(page,/team\.isArchived \? null : clubSetPieces/);
 assert.doesNotMatch(read('src/components/ClubSetPieces.tsx')+read('src/lib/club-set-pieces.ts'),/verifiedNames|hierarch|font-mono|uppercase|—/i);
 assert.match(JSON.parse(read('package.json')).scripts.prebuild,/build-club-set-pieces\.mjs/);
});
test('corners and free kicks each have a main page and league pages, linked to each other and to penalties',()=>{
 for(const [slug,kind] of [['corner-takers','corners'],['free-kick-takers','freeKicks']]){
  assert.match(read(`src/app/${slug}/page.tsx`),new RegExp(`"${kind}"`));assert.match(read(`src/app/${slug}/[leagueSlug]/page.tsx`),new RegExp(`"${kind}"`));
  assert.match(read('src/components/GlobalNav.tsx'),new RegExp(`href: "/${slug}", mark: "`));assert.match(read('src/components/Footer.tsx'),new RegExp(`"/${slug}"`));
 }
 const page=read('src/components/SetPieceTakersPage.tsx');
 assert.doesNotMatch(page+read('src/lib/set-piece-pages.ts'),/hierarch|font-mono|uppercase|—/i);
 for(const file of ['src/components/SetPieceTakersPage.tsx','src/app/penalty-takers/PenaltyTakersClient.tsx','src/app/penalty-takers/[leagueSlug]/page.tsx'])assert.match(read(file),/<TakerTabs /,file);
 assert.match(read('src/components/TakerTabs.tsx'),/>Set-piece takers</);assert.match(read('src/lib/set-piece-pages.ts'),/set-piece takers: who takes/);
 assert.match(page,/"ItemList"/);
 assert.match(read('src/app/sitemap.ts'),/SET_PIECE_KINDS/);
 assert.match(read('src/components/ClubSetPieces.tsx'),/SET_PIECE_KINDS/);
});
