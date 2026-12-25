const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const root=path.join(__dirname,'../..');
const read=file=>fs.readFileSync(path.join(root,file),'utf8');
const pages=['src/app/penalty-takers/PenaltyTakersClient.tsx','src/app/penalty-takers/[leagueSlug]/page.tsx','src/app/penalty-takers/[leagueSlug]/[teamSlug]/page.tsx','src/app/penalty-takers/methodology/page.tsx'];
const parts=['src/components/PenaltyBoard.tsx','src/components/ClubSeasonPenalties.tsx','src/components/ClubPenaltyLatestUpdates.tsx','src/components/ClubPenaltyLog.tsx','src/components/ClubPenaltyNextFixture.tsx'];

test('every club penalty page uses the shared heading and none of the old look',()=>{
 for(const file of pages){
  const source=read(file);
  assert.match(source,/<PageHeading/,file);
  assert.doesNotMatch(source,/PageHomeLink/,file);
 }
 for(const file of [...pages,...parts])assert.doesNotMatch(read(file),/font-mono|uppercase|-&gt;|[→↗↓⌕]|bg-slate|rounded-\[/,file);
});
test('no text on these pages is under 13px',()=>{
 for(const file of ['src/components/penalty-pages.module.css','src/components/ClubPenaltyLog.module.css'])
  for(const [,size] of read(file).matchAll(/font-size: ([\d.]+)px/g))assert.ok(Number(size)>=13,`${file}: ${size}px`);
});
test('the board only shows the filed order and never sorts or edits it',()=>{
 const board=read('src/components/PenaltyBoard.tsx'),lib=read('src/lib/penalty-board.ts');
 assert.match(lib,/players: team\.verifiedNames\.map/);
 assert.doesNotMatch(board+lib,/\.sort\(|\.reverse\(/);
});
test('words for readers, not for the filing cabinet',()=>{
 for(const file of [...pages,...parts])assert.doesNotMatch(read(file).replace(/const PAGE_DESCRIPTION.*|className=\S+|import .*|hierarchy(Depth|Note|Status)|[a-zA-Z]*Hierarchy[a-zA-Z]*|editorial_hierarchy_review/g,''),/hierarch|audit trail|evidence trail|source trail|—/i,file);
});
test('a note shows only while the order is the one it was written for, and says nothing in working language',()=>{
 const {notes}=JSON.parse(read('src/data/penalty-order-notes.json'));
 const ts=require('typescript'),m={exports:{}};
 new Function('module','exports','require',ts.transpileModule(read('src/lib/penalty-order-notes.ts'),{compilerOptions:{module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText)(m,m.exports,()=>({notes}));
 for(const [url,note] of Object.entries(notes)){
  assert.equal(m.exports.penaltyOrderNote(url,note.order),note.text);
  assert.equal(m.exports.penaltyOrderNote(url,[...note.order].reverse()),'',url);
  assert.doesNotMatch(note.text,/hierarch|filed|primary|deputy|evidence|incumbent|call\b|same-pitch|confirmed as|—|\.\.\./i,url);
  assert.ok(note.text.length<=190,`${url}: ${note.text.length}`);
 }
 assert.equal(m.exports.penaltyOrderNote('/nobody',['A']),'');
});
