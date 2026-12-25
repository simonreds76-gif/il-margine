const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const ts=require('typescript');
const root=path.join(__dirname,'../..');
const read=file=>fs.readFileSync(path.join(root,file),'utf8');
const saved=require('../../src/data/world-cup-2026-takers.json');
const research=require('../../data/goalscorer/world-cup-2026-penalty-takers.json').teams;
const key=text=>text.replace(/ø/g,'o').replace(/Ø/g,'O').replace(/ı/g,'i').normalize('NFKD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();
const lib=(()=>{const m={exports:{}};new Function('module','exports','require','process',ts.transpileModule(read('src/lib/world-cup-penalties.ts'),{compilerOptions:{module:ts.ModuleKind.CommonJS,esModuleInterop:true,target:'ES2022'}}).outputText)(m,m.exports,id=>id.startsWith('@/data')?saved:id==='@/lib/config'?{BASE_URL:'https://ilmargine.bet'}:require(id),{cwd:()=>root});return m.exports;})();
const pages=['src/app/penalty-takers/world-cup-2026/page.tsx','src/app/penalty-takers/world-cup-2026/[teamSlug]/page.tsx','src/app/world-cup-2026-free-picks/page.tsx'];
const parts=['src/components/WorldCupBoard.tsx','src/components/WorldCupPenaltyList.tsx'];

test('every country keeps the order from the research file, whatever the spelling',()=>{
 assert.equal(research.length,48);
 assert.deepEqual(Object.keys(saved.teams).sort(),research.map(row=>row.team).sort());
 for(const row of research){const team=saved.teams[row.team];assert.equal(key(team.first),key(row.likely_primary),row.team);assert.equal(key(team.second),key(row.likely_secondary),row.team);}
});
test('addresses and Google titles stay as they were',async()=>{
 const teams=await lib.readWorldCupTeams(),old=name=>name.normalize('NFKD').replace(/[\u0300-\u036f]/g,'').replace(/[^a-zA-Z0-9]+/g,'-').replace(/-$/,'').toLowerCase();
 assert.equal(new Set(teams.map(team=>team.slug)).size,48);
 for(const team of teams){
  assert.equal(team.url,`/penalty-takers/world-cup-2026/${old(team.key)}`);
  assert.equal(lib.worldCupTeamTitle(team),`${team.key} Penalty Taker | World Cup 2026`);
  assert.ok(lib.worldCupTeamDescription(team).length<=175,team.name);
  assert.ok(team.group,team.name);
  assert.ok(fs.existsSync(path.join(root,'public',team.crest)),team.crest);
  for(const photo of team.photos)if(photo)assert.ok(fs.existsSync(path.join(root,'public',photo)),photo);
 }
 assert.match(read(pages[0]),/World Cup 2026 Penalty Takers by Nation/);
 assert.match(read(pages[2]),/World Cup 2026 Free Picks: Final Record/);
});
test('the 22 penalties of the tournament, and where each taker stood in our order',()=>{
 assert.deepEqual(lib.worldCupTotals(),{taken:22,scored:16,first:15,second:3,firstOnPitch:17});
 let last='';
 for(const row of saved.penalties){
  const team=saved.teams[row.team];
  assert.ok(team&&saved.teams[row.opponent],row.team+row.opponent);
  assert.ok(row.date>=last&&row.date>='2026-06-11'&&row.date<='2026-07-19',row.date);last=row.date;
  assert.equal(row.rank,row.taker===team.first?1:row.taker===team.second?2:0,row.taker);
  assert.equal(Boolean(row.note),row.rank!==1,row.taker);
  if(row.round.startsWith('Group '))for(const side of [row.team,row.opponent])assert.ok(lib.WORLD_CUP_GROUPS[row.round.slice(6)].includes(side),side);
  const [own,theirs]=row.score.split('-').map(Number);assert.ok(own>=0&&theirs>=0);
  if(row.outcome==='scored')assert.ok(own>0,row.taker);
 }
 assert.equal(saved.shootouts.length,4);
});
test('words for readers: no working language, no sources, no long dashes',()=>{
 const text=Object.values(saved.teams).flatMap(team=>[team.why,...team.log.flat()]);
 for(const line of text)assert.doesNotMatch(line,/hierarch|\bfile\b|filed|primary|secondary|evidence|audit|bucket|board|market-facing|SofaScore|Transfermarkt|ESPN|UEFA|FIFA|—|–|\.\.\./i,line);
 for(const file of [...pages,...parts])assert.doesNotMatch(read(file).replace(/className=\S+/g,''),/hierarch|audit|evidence|intelligence|[→↗]|&rarr;/i,file);
});
test('the World Cup pages share the new look and the old parts are gone',()=>{
 for(const file of pages){const source=read(file);assert.match(source,/<PageHeading/,file);assert.match(source,/<RelatedLinks/,file);}
 for(const file of [...pages,...parts])assert.doesNotMatch(read(file),/font-mono|uppercase|bg-slate|text-\[\d|text-xs|rounded-\[/,file);
 for(const old of ['src/app/penalty-takers/world-cup-2026/WorldCupTeamIndex.tsx','src/components/RouteScopedOverlays.tsx','src/components/WorldCupTelegramOverlay.tsx','src/components/PageHomeLink.tsx','src/components/ClubPenaltyLeagueLinks.tsx','src/components/FlagMark.tsx','public/fifa-logo.svg','public/world-cup-2026-logo.png'])assert.equal(fs.existsSync(path.join(root,old)),false,old);
});
test('short country names in old tips still find a crest',()=>{
 const source=read('src/lib/team-logos.ts');
 for(const [short,file] of [['bosnia','bosnia-and-herzegovina'],['congo','congo-dr'],['south-korea','korea-republic']]){assert.ok(source.includes(`"${short}": "${file}"`),short);assert.ok(fs.existsSync(path.join(root,'public/team-logos/world-cup',`${file}.png`)));}
});
test('a player without a photo shows his country crest, never bare initials',()=>{
 assert.match(read(pages[1]),/photos\[0\] \?\? team\.crest/);assert.match(read(pages[1]),/photos\[1\] \?\? team\.crest/);
});
test('the words people search for in Google stay on the pages',async()=>{
 const teams=await lib.readWorldCupTeams();
 for(const team of teams){
  const who=lib.inSentence(team.name),questions=lib.worldCupTeamFaq(team).map(item=>item.question);
  assert.equal(questions[0],`Who is ${team.name}'s penalty taker?`);
  assert.equal(questions[1],`Who takes penalties for ${who} at World Cup 2026?`);
  assert.match(lib.worldCupTeamLead(team),/ penalty taker at the 2026 World Cup, with /);
 }
 assert.deepEqual(teams.filter(lib.worldCupOfficialName).map(lib.worldCupOfficialName).sort(),['Cabo Verde','Congo DR',"Cote d'Ivoire",'IR Iran','Korea Republic']);
 assert.match(read(pages[0]),/\{team\.name\} penalty taker<\/Link>/);assert.match(read(pages[1]),/\{row\.name\} penalty taker/);
});
