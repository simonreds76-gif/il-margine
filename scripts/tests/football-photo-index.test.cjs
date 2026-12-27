const {test,before}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),zlib=require('node:zlib'),ts=require('typescript');
const root=path.join(__dirname,'../..'),read=file=>fs.readFileSync(path.join(root,file),'utf8'),json=file=>JSON.parse(read(file));
const seen=new Map();
function load(file){
 if(file.endsWith('.json'))return JSON.parse(fs.readFileSync(file,'utf8'));
 if(!file.endsWith('.ts'))file+='.ts';
 if(seen.has(file))return seen.get(file).exports;
 const m={exports:{}};seen.set(file,m);
 new Function('module','exports','require',ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,esModuleInterop:true}}).outputText)(m,m.exports,id=>load(path.resolve(path.dirname(file),id)));
 return m.exports;
}
const {localFootballPortrait}=load(path.join(root,'src/lib/local-football-portrait.ts')),{foldNameText}=load(path.join(root,'src/lib/player-name-matching.ts'));
let build;before(async()=>{build=await import('../build-football-photo-index.mjs');});

const image=(version='0123456789ab',more={})=>({saved:true,blocked:false,version,...more});
const man=(name,spellings=[],more={})=>({name,status:'confirmed',clubs:[{club:'IMC-1',to:null}],spellings,image:image(),...more});
const pages={'/penalty-takers/epl/hull-city':'IMC-1'},club={'IMC-1':{name:'Hull City',spellings:[{text:'Hull'}]}};
const index=(players,squads=[],extra={})=>build.photoIndex(pages,{clubs:club,players},squads,extra);

test('every spelling the map holds for a player ID at his club leads to his photo',()=>{
 const doc=index({'IMP-1':man('Oliver McBurnie',[{club:'IMC-1',text:'Oli McBurnie',status:'confirmed'},{club:'IMC-9',text:'Elsewhere',status:'confirmed'},{club:'IMC-1',text:'Not sure',status:'review'}])},[],{'IMP-1':['Ollie']});
 assert.deepEqual(doc.players['IMC-1'],{olimcburnie:'IMP-1/0123456789ab',olivermcburnie:'IMP-1/0123456789ab',ollie:'IMP-1/0123456789ab'});
 assert.deepEqual(doc.clubs,{hull:'IMC-1',hullcity:'IMC-1'});
});
test('no photo for a shared spelling, a player who left, a blocked image or an unconfirmed record',()=>{
 assert.deepEqual(index({'IMP-1':man('A Smith'),'IMP-2':man('Á Smith'),'IMP-3':man('Gone',[],{clubs:[{club:'IMC-1',to:'2026-09-01'}]}),'IMP-4':man('Held',[],{image:image('0123456789ab',{blocked:true})}),'IMP-5':man('Maybe',[],{status:'review'})}).players['IMC-1'],{});
});
test('a name the saved files already answer is not written twice',()=>{
 assert.deepEqual(Object.keys(index({'IMP-1':man('Oliver McBurnie',[{club:'IMC-1',text:'Oli McBurnie',status:'confirmed'}])},[{clubs:['Hull City'],players:[{name:'Oliver McBurnie',aliases:[],file:'x.webp'}]}]).players['IMC-1']),['olimcburnie']);
});
test('the build and the pages make the same key from a name',()=>{
 for(const p of json('src/data/football-squad-portraits.json').flatMap(t=>t.players))for(const name of [p.name,...p.aliases])assert.equal(build.nameKey(name),foldNameText(name).toLowerCase().replace(/[^a-z0-9]/g,''),name);
});
test('Oli and Oliver McBurnie both show his face on every page that uses the shared lookup',()=>{
 for(const [name,club] of [['Oli McBurnie','Hull City'],['Oliver McBurnie','Hull City'],['David Raum','RasenBallsport Leipzig'],['Christopher Nkunku','RasenBallsport Leipzig'],['Adrián Bernabé','Parma Calcio 1913'],['Antonio "Toni" Martínez','Alaves'],['Chupe','Malaga']])
  assert.match(localFootballPortrait(name,[club])?.src??'',/^\/(players\/football|api\/img\/player\/IMP-\d{6})\//,`${name}, ${club}`);
 assert.equal(localFootballPortrait('Oli McBurnie',['Arsenal']),null);
});
