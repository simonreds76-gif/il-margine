const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const root=path.resolve(__dirname,'../..');
const read=file=>fs.readFileSync(path.join(root,file),'utf8');
const parts=fs.readdirSync(path.join(root,'src/components/tips')).map(f=>'src/components/tips/'+f);
const pages=['src/app/player-props/PlayerPropsClient.tsx','src/app/tennis-tips/TennisTipsClient.tsx','src/app/tips/[slugId]/page.tsx','src/app/betting-tips/[slugId]/page.tsx'];
const code=[...pages,...parts.filter(f=>f.endsWith('.tsx'))];

test('the tips pages have no tiny text, capital labels, typewriter figures or text arrows',()=>{
 for(const file of code){
  const source=read(file).replace(/^\s*(\/\/|\*|\/\*).*$/gm,'');
  assert.doesNotMatch(source,/uppercase|tracking-\[|font-mono|text-\[\d|text-xs/,file);
  assert.doesNotMatch(source,/[←→↑↓↗]|&#8594;|—/,file);
 }
 for(const file of parts.filter(f=>f.endsWith('.css'))){
  const css=read(file);
  assert.doesNotMatch(css,/text-transform:\s*uppercase/,file);
  for(const [,size] of css.matchAll(/font-size:\s*([\d.]+)px/g))assert.ok(Number(size)>=13,`${file}: ${size}px`);
 }
});

test('one row design shows every tip, with the bookmaker named in words',()=>{
 const row=read('src/components/tips/TipRow.tsx');
 assert.match(row,/<BookmakerMark /);
 assert.match(row,/displayName/);
 assert.match(row,/<TipPortraits playerName=/);
 for(const file of ['src/components/tips/MatchTips.tsx','src/components/tips/PropRecord.tsx','src/app/tennis-tips/TennisTipsClient.tsx','src/app/betting-tips/[slugId]/page.tsx'])assert.match(read(file),/<TipRow /,file);
 for(const old of ['src/app/tips-pages.css','src/app/tips-pages-refine.css','src/app/tip-detail.css','src/components/tips-competition-cards.css','src/components/PropSelectionCard.tsx','src/components/PlayerPropsMatchGroups.tsx','src/components/PublicRecordMetricGrid.tsx','src/components/PropPerformancePanel.tsx','src/components/SampleSizeBadge.tsx','src/components/TipsCompetitionToolbar.tsx','src/components/TipsHubIntro.tsx'])
  assert.equal(fs.existsSync(path.join(root,old)),false,old);
});

test('headings people search for stay the same',()=>{
 assert.match(read(pages[0]),/title="Football Player Props Betting Tips"/);
 assert.match(read(pages[1]),/title="Tennis Betting Tips"/);
 assert.match(read(pages[3]),/Prediction & Betting Tips - /);
 assert.match(read(pages[3]),/Player Props & Betting Tips - /);
});

test('the page never talks about how the record was put together',()=>{
 for(const file of code){
  const shown=[...read(file).matchAll(/>([^<>{}]{12,})</g)].map(m=>m[1]).filter(text=>!/[;=]/.test(text)).join('\n');
  assert.doesNotMatch(shown,/aggregate|reconstruct|estimate[ds]? record|archive|baseline|ledger/i,file);
 }
});

test('the saved decisions list shows first, second and third in that order',()=>{
 const desk=read('src/app/admin/penalties/PenaltyReviewDesk.tsx');
 assert.doesNotMatch(desk,/Object\.values\((a\.before|a\.after|club\.order|c\.order|editing\.club\.order)\)/);
});
