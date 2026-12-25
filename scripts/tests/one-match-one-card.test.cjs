const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const ts=require('typescript');
const root=path.join(__dirname,'../..');
const read=file=>fs.readFileSync(path.join(root,file),'utf8');
const m={exports:{}};
new Function('module','exports','require',ts.transpileModule(read('src/lib/tip-match.ts'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText)(m,m.exports,name=>{
 if(name==='@/lib/tip-seo'||name==='./tip-seo')return {tipFixtureKey:t=>`${t.market}::${t.match_date}::${t.event.toLowerCase()}`};
 throw Error('Unexpected dependency '+name);
});
const {groupTipsByMatch,matchName}=m.exports;
const bet=(id,event,home,away,date='2026-12-26')=>({id,market:'props',event,match_date:date,home_club_identity_id:home,away_club_identity_id:away});

test('one match is one group, however the club name was typed',()=>{
 const groups=groupTipsByMatch([bet(1,'Hull City vs Liverpool','A','B'),bet(2,'Fulham vs Brighton','C','D'),bet(3,'Hull City vs Liverpool FC','A','B')]);
 assert.deepEqual(groups.map(g=>g.map(b=>b.id)),[[1,3],[2]]);
 assert.equal(matchName(groups[0]),'Hull City vs Liverpool');
});
test('a tip with no club link joins the others by name, and other dates or reversed clubs stay apart',()=>{
 const groups=groupTipsByMatch([bet(1,'Lazio vs Roma',null,null),bet(2,'Lazio vs Roma','L','R'),bet(3,'Lazio vs AS Roma','L','R'),bet(4,'Lazio vs Roma','L','R','2027-01-02'),bet(5,'Roma vs Lazio','R','L')]);
 assert.deepEqual(groups.map(g=>g.map(b=>b.id)),[[1,2,3],[4],[5]]);
});
test('the tips page and the match page both use it',()=>{
 assert.match(read('src/components/PlayerPropsMatchGroups.tsx'),/groupTipsByMatch/);
 assert.match(read('src/lib/tip-seo-server.ts'),/groupTipsByMatch/);
});
test('the old tennis odds page and its data need the admin login, and nothing shared keeps a copy',()=>{
 assert.match(read('src/app/fair-odds/layout.tsx'),/if \(!\(await isAdminSession\(\)\)\) redirect\("\/admin"\)/);
 const api=read('src/app/api/fair-odds/route.ts');
 assert.match(api.slice(api.indexOf('export async function GET()')),/!\(await isAdminSession\(\)\)/);
 assert.doesNotMatch(api.slice(api.indexOf('export async function GET()')),/s-maxage|"public, /);
});
test('empty old pages send visitors to the real one',()=>{
 const config=read('next.config.ts');
 assert.match(config,/source: "\/atp-tennis", destination: "\/tennis-tips", permanent: true/);
 assert.match(config,/source: "\/fair-odds-lab\/world-cup", destination: "\/fair-odds-lab", permanent: true/);
 for(const page of ['src/app/atp-tennis/page.tsx','src/app/fair-odds-lab/world-cup/page.tsx'])assert.equal(fs.existsSync(path.join(root,page)),false);
 for(const list of ['src/app/llms.txt/route.ts','src/app/llms-full.txt/route.ts'])assert.doesNotMatch(read(list),/atp-tennis/);
});
